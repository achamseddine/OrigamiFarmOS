"""Milk series that tell the truth about missing records (Track A1).

    five cows milked morning and evening at 10 L each, 20 L a day
    → one cow's evening not recorded for 3 days: those are partial cow-days,
      left out and named ("evening missing"), and the herd's litres per cow
      stay 20 — not 18 from counting a half-recorded cow as a whole one
    → a week with no records is a gap in the calendar: not zero, and the
      days either side are not joined up; the forecast says how many gaps
    → the backtest scores only recorded days, from the same cut-offs for
      every method, and skips a cut-off with nothing recorded around it
    → a drift is fitted at calendar positions, so a gap does not bend it
    → AutoETS only on the latest unbroken run of days
    → too stale a series gets no forecast and says why
    → her forecast and her comparison with the herd use her complete days
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from app.domain import models
from app.domain import reproduction_models as rm
from app.intelligence import forecast as fc
from app.intelligence import milk as milk_intel
from app.intelligence.readonly import read_only_session
from app.repositories.base import new_id
from tests.test_milk_investigation import _at, _milk

FARM = "farm-origami"


@pytest.fixture()
def herd(db_session):
    """Five cows in milk, nothing else: every litre of the farm is the test's."""
    db, _ = db_session
    db.execute(delete(models.MilkRecord))
    db.execute(delete(rm.LactationEpisode))
    cows = list(db.scalars(select(models.Animal).where(models.Animal.farm_id == FARM, models.Animal.species == "cow")
                           .order_by(models.Animal.id)).all())
    for n in range(5 - len(cows)):
        cow = models.Animal(id=f"cow-series-{n}", farm_id=FARM, tag=f"S-{n}", name=f"Series {n}", species="cow", sex="female",
                            status="healthy", life_stage="adult", management_profile="dairy", lactating=True)
        db.add(cow)
        cows.append(cow)
    db.flush()
    cows = cows[:5]
    for c in cows:
        db.add(rm.LactationEpisode(id=new_id(), farm_id=FARM, animal_id=c.id, started_at=_at(db, 120, 0), status="active", lactation_number=2))
    db.commit()
    return db, cows


def _all_days(db, cows, days=range(1, 57), skip=None):
    for c in cows:
        _milk(db, c.id, {d: (10.0, 10.0) for d in days if not (skip and skip(c, d))})


def test_a_morning_without_its_evening_is_not_a_whole_cow_day(herd):
    db, cows = herd
    a = cows[0]
    _all_days(db, cows, skip=lambda c, d: c is a and d <= 3)
    _milk(db, a.id, {d: (10.0,) for d in (1, 2, 3)})  # her mornings only
    days = milk_intel.herd_days(db, FARM)
    assert days[-1]["routine"] == ["evening", "morning"]
    assert {r["per_cow"] for r in days} == {20.0}  # not (4 × 20 + 10) / 5 = 18
    last = days[-1]
    assert last["partial_cows"] == {a.id: ["evening"]} and last["complete_cows"] == 4 and not last["fully_recorded"]
    assert last["liters"] == 90.0 and last["liters_complete"] == 80.0
    with read_only_session(db.get_bind()) as ro:
        ins = {i.key: i for i in milk_intel.herd_insights(ro, FARM)}
    trend = ins["milk.herd.trend"]
    assert trend.title == "Herd milk per cow is steady"
    assert trend.completeness["expected"] == 35 and trend.completeness["present"] == 32
    missing = ins["milk.records.missing"]
    assert missing.title.startswith("3 with a milking missing")
    assert any(f"{a.name} (evening missing)" in f.statement for f in missing.facts)
    # The herd total is given only for days on which every cow was fully recorded.
    total = next(f for f in trend.facts if "Herd total" in f.statement)
    assert "4 fully recorded day(s)" in total.statement and total.value == 100.0


def test_a_week_without_records_is_a_gap_not_zero(herd):
    db, cows = herd
    _all_days(db, cows, skip=lambda c, d: 10 <= d <= 16)
    days = milk_intel.herd_days(db, FARM)
    series = [r["per_cow"] for r in days]
    assert series.count(None) == 7 and all(v in (None, 20.0) for v in series)
    f = fc.forecast(series)
    assert f.gaps == 7 and f.calendar_days == 56 and f.points == 49
    assert all(v == pytest.approx(20.0) for v in f.values)
    with read_only_session(db.get_bind()) as ro:
        fcast = next(i for i in milk_intel.herd_insights(ro, FARM) if i.key == "milk.herd.forecast")
    assert any("7 of the last 56 days" in x.statement and "not counted as zero" in x.statement for x in fcast.facts)
    assert fcast.completeness["present"] == 49 and len(fcast.completeness["missing"]) == 7
    assert all(m.endswith(": 0 of 5 cows fully recorded") for m in fcast.completeness["missing"])


def test_a_herd_day_with_too_few_complete_cows_is_a_gap(herd):
    db, cows = herd
    # Day 5: only two of five cows recorded at all → below 80 %, the day is a gap rather than 2 cows' average.
    _all_days(db, cows, skip=lambda c, d: d == 5 and c not in cows[:2])
    day5 = milk_intel.herd_days(db, FARM)[-5]
    assert day5["per_cow"] is None and not day5["complete"]
    assert day5["missing_cows"] == sorted(c.id for c in cows[2:])


# --- the forecast on a calendar ----------------------------------------------------

def test_a_gap_does_not_bend_the_drift(monkeypatch):
    monkeypatch.setattr(fc, "_statsforecast_available", lambda: False)
    y = [10 + 0.5 * i for i in range(56)]
    for i in range(40, 50):
        y[i] = None
    f = fc.forecast(y)
    assert f.method == "drift_14d"
    assert f.values[0] == pytest.approx(10 + 0.5 * 56)  # the next calendar day, gap and all
    # Compressing the gap away would have joined day 39 to day 50 and fitted a slope well under 0.5.


def test_the_backtest_scores_only_recorded_days_from_shared_cutoffs():
    y = [10 + 0.5 * i for i in range(56)]
    for i in range(40, 50):
        y[i] = None
    # Cut-offs at 28, 35, 42, 49: 42 has nothing recorded after it, 49 nothing just before it.
    assert fc.cutoffs(y) == [28, 35]
    _mae, _mape, errs = fc.backtest(y, fc._naive)
    assert len(errs) == 7 + 5  # the week after 28; after 35 only days 35–39 were recorded


def test_a_missing_day_is_never_scored_as_zero():
    y = [20.0] * 35
    y[30] = None  # had it counted as 0, naive would be 20 L off on that day
    mae, _mape, errs = fc.backtest(y, fc._naive)
    assert mae == 0.0 and len(errs) == 4 * 7 - 1


def test_too_stale_a_series_gets_no_forecast_and_says_why():
    y = [20.0] * 49 + [None] * 7
    assert fc.forecast(y) is None
    assert fc.why_not(y) == "Fewer than 3 of the last 7 days are recorded: too little recent history to forecast from."
    assert "at least 14 recorded days; there are 10" in fc.why_not([20.0] * 10 + [None] * 20)


def test_auto_ets_only_on_the_latest_unbroken_run(monkeypatch):
    monkeypatch.setattr(fc, "_statsforecast_available", lambda: True)
    long_run = [20.0] * 56
    long_run[20] = None  # 35 unbroken days at the end
    short_run = [20.0] * 56
    short_run[45] = None  # 10 unbroken days at the end
    assert fc.tail_run(long_run) == [20.0] * 35 and len(fc.tail_run(short_run)) == 10
    assert "auto_ets" in fc.forecast(long_run).candidates
    assert "auto_ets" not in fc.forecast(short_run).candidates


# --- one cow ------------------------------------------------------------------------

def test_her_forecast_and_her_comparison_use_her_complete_days(herd):
    db, cows = herd
    a = cows[0]
    _all_days(db, cows[1:])
    _milk(db, a.id, {d: (12.0, 12.0) for d in range(4, 57)} | {d: (12.0,) for d in (1, 2, 3)})
    with read_only_session(db.get_bind()) as ro:
        ins = {i.key: i for i in milk_intel.cow_insights(ro, ro.get(models.Animal, a.id))}
    f = ins[f"milk.cow.{a.id}.forecast"]
    assert f.title == f"{a.name} next week: about 24.0 L a day"  # her mornings alone would have pulled it towards 12
    assert any("3 of the last 56 days are gaps (3 with a milking missing)" in x.statement for x in f.facts)
    assert f.completeness["present"] == 53
    assert any("evening missing" in m for m in f.completeness["missing"])
    judged = ins[f"milk.cow.{a.id}"]
    # Her evenings missing are not a drop: her litres per milking held (milk investigation, incomplete_records).
    assert judged.title == f"{a.name}: milkings not recorded" and judged.severity == "watch"
    cmp = [x for x in judged.facts if x.kind == "comparison"]
    assert cmp, [x.statement for x in judged.facts]
    assert "11 complete day(s) of the last 14, she gave 24.0 L a day; the rest of the herd 20.0 L per cow" in cmp[0].statement and cmp[0].value == 4.0
    series = milk_intel.cow_series(db, db.get(models.Animal, a.id))
    assert [s["complete"] for s in series[-3:]] == [False] * 3 and series[-1]["missing_milkings"] == ["evening"]


def test_the_comparison_with_the_herd_matches_days(herd):
    db, cows = herd
    a = cows[0]
    _all_days(db, cows[1:])
    _milk(db, a.id, {d: (12.0, 12.0) for d in range(1, 57)})
    herd_rows = milk_intel.herd_days(db, FARM)
    series = milk_intel.cow_series(db, db.get(models.Animal, a.id))
    mine, theirs, n = milk_intel._compare_with_herd(series, herd_rows)
    assert (mine, n) == (24.0, 14)
    assert theirs == pytest.approx(20.0)  # the other four, not an average that includes her
