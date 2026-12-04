"""Milk intelligence: the herd's trend, forecast and missing records, and
each cow in context. Every figure comes from the milk records; per-cow
drops and their explanations are the milk investigation's (W4), reused,
never recomputed differently.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import models
from app.domain import reproduction_models as rm
from app.intelligence import forecast as fc
from app.intelligence.evidence import Fact, Insight, completeness, uncertainty
from app.repositories.base import ensure_utc, now
from app.services import farm_time
from app.services import milk_investigation_service as mi

HISTORY_DAYS = 56
RECENT_DAYS = 7
BASELINE_DAYS = 14
COVERAGE_OK = 0.8   # a day counts when at least this share of the cows in milk have a record
HERD_DROP_PCT = 10.0


def _in_milk(db: Session, farm_id: str, lo, hi) -> list[rm.LactationEpisode]:
    return list(db.scalars(select(rm.LactationEpisode).where(rm.LactationEpisode.farm_id == farm_id, rm.LactationEpisode.started_at < hi)
                           .where((rm.LactationEpisode.ended_at.is_(None)) | (rm.LactationEpisode.ended_at >= lo))))


def herd_days(db: Session, farm_id: str, days: int = HISTORY_DAYS) -> list[dict]:
    """Per whole farm day: litres, cows recorded, milkings, cows in milk."""
    tz = farm_time.farm_tz(db, farm_id)
    first, last, lo, hi = farm_time.complete_days(db, farm_id, days)
    by_day: dict[date, dict] = defaultdict(lambda: {"liters": 0.0, "cows": set(), "milkings": set(), "records": 0})
    rows = db.execute(select(models.MilkRecord.animal_id, models.MilkRecord.session, models.MilkRecord.liters, models.MilkRecord.recorded_at)
                      .join(models.Animal, models.Animal.id == models.MilkRecord.animal_id)
                      .where(models.Animal.farm_id == farm_id, models.MilkRecord.recorded_at >= lo, models.MilkRecord.recorded_at < hi)).all()
    for aid, session, liters, at in rows:
        d = farm_time.local_day(tz, at)
        b = by_day[d]
        b["liters"] += liters or 0
        b["cows"].add(aid)
        b["milkings"].add((aid, session))
        b["records"] += 1
    episodes = _in_milk(db, farm_id, lo, hi)
    out, d = [], first
    while d <= last:
        dlo, dhi = farm_time.day_bounds(tz, d)
        in_milk = {e.animal_id for e in episodes if ensure_utc(e.started_at) < dhi and (e.ended_at is None or ensure_utc(e.ended_at) >= dlo)}
        b = by_day.get(d)
        cows = b["cows"] if b else set()
        expected = len(in_milk | cows)
        out.append({"day": d, "liters": round(b["liters"], 2) if b else 0.0, "cows_recorded": len(cows), "cows_in_milk": expected,
                    "milkings": len(b["milkings"]) if b else 0, "records": b["records"] if b else 0,
                    "missing_cows": sorted(in_milk - cows), "complete": bool(expected) and len(cows) / expected >= COVERAGE_OK})
        d += timedelta(days=1)
    return out


def _avg(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _names(db: Session, ids) -> dict[str, str]:
    ids = list(ids)
    if not ids:
        return {}
    return {a.id: a.name for a in db.scalars(select(models.Animal).where(models.Animal.id.in_(ids)))}


def herd_insights(db: Session, farm_id: str) -> list[Insight]:
    days = herd_days(db, farm_id)
    generated = now()
    recent, base = days[-RECENT_DAYS:], days[-(RECENT_DAYS + BASELINE_DAYS):-RECENT_DAYS]
    per_cow = lambda rows: [r["liters"] / r["cows_recorded"] for r in rows if r["complete"] and r["cows_recorded"]]  # noqa: E731
    r_pc, b_pc = per_cow(recent), per_cow(base)
    r_herd = _avg([r["liters"] for r in recent if r["complete"]])
    expected = sum(r["cows_in_milk"] for r in recent)
    present = sum(r["cows_recorded"] for r in recent)
    names = _names(db, {a for r in recent for a in r["missing_cows"]})
    missing = [f"{r['day'].isoformat()}: {', '.join(names.get(a, a) for a in r['missing_cows'])}" for r in recent if r["missing_cows"]]
    out: list[Insight] = []
    window = f"{recent[0]['day'].isoformat()} to {recent[-1]['day'].isoformat()}" if recent else ""
    records = [{"type": "milk_records", "farm_id": farm_id, "from": days[0]["day"].isoformat() if days else None,
                "to": days[-1]["day"].isoformat() if days else None}]

    # 1. Trend: litres per cow, recent week against the two weeks before.
    if not r_pc or len(b_pc) < 5:
        out.append(Insight(
            key="milk.herd.trend", domain="milk", title="Not enough milk records to judge the herd's trend",
            summary=f"{len(r_pc)} complete day(s) in the last {RECENT_DAYS} and {len(b_pc)} in the {BASELINE_DAYS} before; "
                    f"a day is complete when at least {int(COVERAGE_OK * 100)} % of the cows in milk have a record.",
            severity="watch", facts=[Fact(f"{present} of {expected} cow-days in the last {RECENT_DAYS} days have a milk record.", records=records, kind="completeness")],
            completeness=completeness(expected, present, missing, "cow-days"),
            uncertainty=uncertainty("high", ["Too few complete days to compare."]),
            actions=[{"kind": "record", "text": "Record every cow at every milking for a week."}], method="litres per recorded cow, complete days only",
            generated_at=generated))
    else:
        r_avg, b_avg = _avg(r_pc), _avg(b_pc)
        change = (r_avg - b_avg) / b_avg * 100 if b_avg else None
        facts = [
            Fact(f"Last {len(r_pc)} complete day(s) ({window}): {r_avg:.1f} L per cow per day.", round(r_avg, 1), "L/cow/day", records),
            Fact(f"The {len(b_pc)} complete day(s) before: {b_avg:.1f} L per cow per day.", round(b_avg, 1), "L/cow/day", records),
        ]
        if change is not None:
            facts.append(Fact(f"Change: {change:+.1f} % per cow.", round(change, 1), "%", records, kind="change"))
        if r_herd is not None:
            facts.append(Fact(f"Herd total on complete days of the last week: {r_herd:.1f} L per day.", round(r_herd, 1), "L/day", records))
        reasons = []
        if len(r_pc) < RECENT_DAYS:
            reasons.append(f"{RECENT_DAYS - len(r_pc)} day(s) of the last week left out for missing records.")
        if len(b_pc) < BASELINE_DAYS:
            reasons.append(f"Only {len(b_pc)} of {BASELINE_DAYS} earlier days are complete.")
        drop = change is not None and change <= -HERD_DROP_PCT
        rise = change is not None and change >= HERD_DROP_PCT
        title = (f"Herd milk per cow down {abs(change):.0f} %" if drop else f"Herd milk per cow up {change:.0f} %" if rise
                 else "Herd milk per cow is steady")
        actions = []
        if drop:
            actions.append({"kind": "check_shared", "text": "A herd-wide fall points to something the cows share: check water, the ration and its mix, the milking machine, heat stress."})
        out.append(Insight(
            key="milk.herd.trend", domain="milk", title=title,
            summary=f"{r_avg:.1f} L per cow per day in the last week against {b_avg:.1f} L in the two weeks before ({change:+.1f} %).",
            severity="act" if drop else "info", facts=facts,
            assumptions=["Litres per recorded cow, so a cow without a record does not count as a cow giving nothing.",
                         f"Only days on which at least {int(COVERAGE_OK * 100)} % of the cows in milk were recorded."],
            completeness=completeness(expected, present, missing, "cow-days"),
            uncertainty=uncertainty("low" if not reasons else "moderate", reasons or ["Every day of both periods is complete."]),
            actions=actions, method="mean litres per recorded cow per farm day, last 7 complete days against the 14 before",
            generated_at=generated))

    # 2. Forecast: the herd per cow, chosen by backtest, times the cows in milk now.
    series = per_cow(days)
    f = fc.forecast(series)
    in_milk_now = days[-1]["cows_in_milk"] if days else 0
    if f is None:
        out.append(Insight(
            key="milk.herd.forecast", domain="milk", title="No milk forecast yet",
            summary=f"A forecast needs at least {fc.MIN_POINTS} complete days of records; there are {len(series)}.",
            facts=[Fact(f"{len(series)} complete day(s) of herd milk records in the last {HISTORY_DAYS} days.", len(series), "days", records, kind="completeness")],
            completeness=completeness(len(days), len(series), unit="complete days"),
            uncertainty=uncertainty("high", ["Too short a history."]), method="none", generated_at=generated))
    else:
        herd_next = round(sum(f.values) / len(f.values) * in_milk_now, 1)
        per_cow_next = round(sum(f.values) / len(f.values), 1)
        facts = [
            Fact(f"Forecast for the next {f.horizon} days: {per_cow_next:.1f} L per cow per day.", per_cow_next, "L/cow/day", records, kind="forecast"),
            Fact(f"With the {in_milk_now} cows in milk now: about {herd_next:.1f} L per day for the herd.", herd_next, "L/day", records, kind="forecast"),
            Fact(f"Method chosen by backtest: {f.method.replace('_', ' ')}; on the last {f.backtest_origins} week(s) it was off by "
                 f"{f.mae:.1f} L per cow per day on average.", f.mae, "L/cow/day", [{"type": "backtest", "candidates": f.candidates}], kind="method"),
        ]
        if f.error_range is not None:
            facts.append(Fact(f"Four in five of those past forecasts were within {f.error_range:.1f} L per cow per day.", f.error_range, "L/cow/day", kind="range"))
        level = "low" if (f.mape or 99) < 5 and f.points >= 28 else "moderate" if (f.mape or 99) < 15 else "high"
        out.append(Insight(
            key="milk.herd.forecast", domain="milk", title=f"Next week: about {herd_next:.0f} L a day",
            summary=f"{per_cow_next:.1f} L per cow per day for {in_milk_now} cows in milk, ±{f.error_range or f.mae:.1f} L per cow from past accuracy.",
            facts=facts,
            assumptions=["The cows in milk now stay in milk next week (no calving or drying off is modelled).",
                         "Next week behaves like the recent past: a change of feed, weather or health is not foreseen."],
            completeness=completeness(len(days), len(series), unit="complete days"),
            uncertainty=uncertainty(level, [f"Backtest mean error {f.mape:.1f} % on {f.points} complete days." if f.mape is not None else "Backtest error unknown."]),
            method=f"backtested baselines ({', '.join(f.candidates)}), best: {f.method}", generated_at=generated))

    # 3. Cows whose milk fell: the milk investigation's own findings.
    drops = mi.milk_drop_signals(db, farm_id)
    if drops:
        facts = [Fact(f"{s.title}: {s.description}", s.metadata.get("change_pct"), "%", [{"type": "animal", "id": s.entity_id},
                      {"type": "milk_investigation", "path": s.metadata.get("investigation")}], kind="anomaly") for s in drops]
        shared = len(drops) >= 3 and r_pc and b_pc and _avg(r_pc) < _avg(b_pc) * (1 - HERD_DROP_PCT / 100)
        out.append(Insight(
            key="milk.cows.drops", domain="milk",
            title=f"{len(drops)} cow(s) giving less milk" + (" — with the herd" if shared else ""),
            summary="Each drop is judged on her last 3 whole days against her 14 before, with what her records show around it.",
            severity="act", facts=facts,
            assumptions=["A drop is 10 % or more; missing milkings are named as such, not counted as a drop."],
            uncertainty=uncertainty("moderate", ["Explanations are associations in time read from her records, not a diagnosis."]),
            actions=[{"kind": "open", "text": f"Open {s.title.split(chr(39))[0]}'s investigation", "entity_type": "animal", "entity_id": s.entity_id} for s in drops[:5]],
            method="milk investigation (W4) per cow in milk", generated_at=generated))

    # 4. Missing records, said as missing.
    if missing:
        out.append(Insight(
            key="milk.records.missing", domain="milk", title=f"{expected - present} cow-day(s) without a milk record this week",
            summary="Missing records are not zero milk: these days are left out of every average and forecast.",
            severity="watch", facts=[Fact(m, kind="missing", records=records) for m in missing[:7]],
            completeness=completeness(expected, present, missing, "cow-days"),
            uncertainty=uncertainty("low", ["Counted from the records and the cows in milk."]),
            actions=[{"kind": "record", "text": "Complete the missing milk records, or record why a cow was not milked."}],
            method="cows in milk (lactation episodes) without a milk record that farm day", generated_at=generated))
    return out


def cow_series(db: Session, animal: models.Animal, days: int = HISTORY_DAYS) -> list[dict]:
    tz = farm_time.farm_tz(db, animal.farm_id)
    first, last, lo, hi = farm_time.complete_days(db, animal.farm_id, days)
    by: dict[date, dict] = defaultdict(lambda: {"liters": 0.0, "sessions": set()})
    for r in db.scalars(select(models.MilkRecord).where(models.MilkRecord.animal_id == animal.id, models.MilkRecord.recorded_at >= lo,
                                                        models.MilkRecord.recorded_at < hi)):
        d = farm_time.local_day(tz, r.recorded_at)
        by[d]["liters"] += r.liters or 0
        by[d]["sessions"].add(r.session)
    out, d = [], first
    while d <= last:
        b = by.get(d)
        out.append({"day": d.isoformat(), "liters": round(b["liters"], 2) if b else None, "milkings": len(b["sessions"]) if b else 0})
        d += timedelta(days=1)
    return out


def cow_insights(db: Session, animal: models.Animal) -> list[Insight]:
    generated = now()
    inv = mi.investigate(db, animal)
    series = cow_series(db, animal)
    recorded = [s for s in series if s["liters"] is not None]
    rec = [{"type": "milk_records", "animal_id": animal.id, "from": series[0]["day"] if series else None, "to": series[-1]["day"] if series else None}]
    out: list[Insight] = []
    if inv["status"] == "insufficient_data":
        out.append(Insight(key=f"milk.cow.{animal.id}", domain="milk", subject={"type": "animal", "id": animal.id},
                           title=f"Not enough records to judge {animal.name}'s milk", summary=inv["unknowns"][0], severity="watch",
                           facts=[Fact(f"{len(recorded)} of the last {len(series)} days have a milk record for {animal.name}.", len(recorded), "days", rec, "completeness")],
                           completeness=completeness(len(series), len(recorded), unit="days"),
                           uncertainty=uncertainty("high", ["Too few days recorded."]),
                           actions=[{"kind": a["kind"], "text": a["text"]} for a in inv["actions"]], method="milk investigation (W4)", generated_at=generated))
    else:
        facts = [Fact(f"Last 3 whole days ({inv['windows']['recent'][0]} to {inv['windows']['recent'][1]}): {inv['recent_avg_l']} L per day.",
                      inv["recent_avg_l"], "L/day", rec),
                 Fact(f"The 14 days before: {inv['baseline_avg_l']} L per day.", inv["baseline_avg_l"], "L/day", rec),
                 Fact(f"Change: {inv['change_pct']:+.1f} %.", inv["change_pct"], "%", rec, "change")]
        for i, e in enumerate(inv["explanations"]):
            facts.append(Fact(f"Possible explanation {i + 1} — {e['title']}: {'; '.join(e['evidence'][:3])}. {e['meaning']}", kind="explanation",
                              records=[{"type": "milk_investigation", "path": f"/animals/{animal.id}/milk-investigation"}]))
        for u in inv["unknowns"]:
            facts.append(Fact(f"Unknown: {u}", kind="unknown"))
        drop = inv["status"] == "drop"
        out.append(Insight(
            key=f"milk.cow.{animal.id}", domain="milk", subject={"type": "animal", "id": animal.id},
            title=(f"{animal.name}'s milk down {abs(inv['change_pct']):.0f} %" if drop else f"{animal.name}'s milk is steady"),
            summary=f"{inv['recent_avg_l']} L per day against {inv['baseline_avg_l']} L ({inv['change_pct']:+.1f} %).",
            severity="act" if drop else "info", facts=facts,
            assumptions=["Whole farm days only; today is not counted until it is over."],
            completeness=completeness(len(series), len(recorded), unit="days"),
            uncertainty=uncertainty("moderate" if inv["explanations"] or inv["unknowns"] else "low",
                                    (["Explanations are associations in time from her records, ranked by how well the records support them; not a diagnosis."]
                                     if inv["explanations"] else []) + inv["unknowns"][:2] or ["Her records are complete for both periods."]),
            actions=[{"kind": a["kind"], "text": a["text"]} for a in inv["actions"]], method="milk investigation (W4): last 3 whole days against the 14 before",
            generated_at=generated))
    y = [s["liters"] for s in recorded]
    f = fc.forecast(y)
    if f is not None:
        avg = round(sum(f.values) / len(f.values), 1)
        out.append(Insight(
            key=f"milk.cow.{animal.id}.forecast", domain="milk", subject={"type": "animal", "id": animal.id},
            title=f"{animal.name} next week: about {avg:.1f} L a day",
            summary=f"From {f.points} recorded days; past forecasts were off by {f.mae:.1f} L a day on average.",
            facts=[Fact(f"Forecast for the next {f.horizon} days: {avg:.1f} L per day.", avg, "L/day", rec, "forecast"),
                   Fact(f"Method chosen by backtest: {f.method.replace('_', ' ')}; mean error {f.mae:.1f} L per day on past weeks.", f.mae, "L/day",
                        [{"type": "backtest", "candidates": f.candidates}], "method")],
            assumptions=["Recorded days only; days without a record are left out, not counted as zero.",
                         "No change of lactation stage, feed or health is foreseen."],
            completeness=completeness(len(series), len(recorded), unit="days"),
            uncertainty=uncertainty("moderate" if (f.mape or 99) < 15 else "high", [f"Backtest mean error {f.mape:.1f} %." if f.mape is not None else "Backtest error unknown."]),
            method=f"backtested baselines, best: {f.method}", generated_at=generated))
    return out
