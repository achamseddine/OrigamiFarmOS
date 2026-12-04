"""Milk against feed (Track B1), on five cows whose every figure is worked by hand.

    five cows, 10 L morning and evening every day (100 L a day)
    the 14 days before: each cow fed 10 kg of mix #1 (formula v1) at 4 USD
        → 20 USD a day / 100 L = 0.200 USD of feed per litre
    the last 14 days: mix #2 (formula v2); four cows 10 kg at 5 USD, the
      first cow 16 kg at 8 USD → 28 USD / 100 L = 0.280 USD (+40 %)
        → she costs 0.400 USD a litre against the herd's median 0.250
    one cow's intake weighed (9 of 10 kg eaten) → 140 of 784 kg measured
    barley bought from North Mill at 0.30, then Bekaa Hay Co. at 0.36
        → +20 %, and one supplier 20 % dearer than the other
    the mix changed while milk per cow held at 20 L: said as an association
    a scenario on the active formula at another barley price or with a
      substitute: its cost per kg and per litre, and nothing written
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import select, update

from app.domain import feed_models as fm
from app.domain import milk_models as mm
from app.domain import models
from app.intelligence import dairy
from app.intelligence import templates
from app.intelligence.evidence import _numbers
from app.intelligence.readonly import read_only_session
from app.intelligence.verify import verify
from app.repositories.base import new_id, now
from tests.conftest import auth_headers
from tests.test_intelligence_milk_series import _all_days, herd  # noqa: F401 - fixture
from tests.test_intelligence_readonly import _changed, _farm
from tests.test_milk_investigation import _at

API = "/api/v1"
FARM = "farm-origami"


def _versions(db):
    f = db.scalar(select(fm.FeedFormula).where(fm.FeedFormula.farm_id == FARM, fm.FeedFormula.feed_product_id == "fp-dairy-mix"))
    by = {v.version: v for v in f.versions}
    return by[1], by[2]


@pytest.fixture()
def dairy_farm(herd):  # noqa: F811
    db, cows = herd
    _all_days(db, cows, days=range(1, 29))
    # The demo farm's own feedings and sales are moved out of the 28 days: every figure below is the test's.
    long_ago = now() - timedelta(days=400)
    db.execute(update(fm.FeedingEvent).values(occurred_at=long_ago))
    db.execute(update(mm.MilkSale).values(sold_at=long_ago))
    v1, v2 = _versions(db)
    batches = {b.formula_version_id: b for b in db.scalars(select(fm.FeedBatch).where(fm.FeedBatch.farm_id == FARM))}
    for d in range(1, 29):
        recent = d <= 14
        batch = batches[(v2 if recent else v1).id]
        for i, c in enumerate(cows):
            kg, cost = (16.0, 8.0) if recent and i == 0 else (10.0, 5.0) if recent else (10.0, 4.0)
            e = fm.FeedingEvent(id=new_id(), farm_id=FARM, subject_type="animal", subject_id=c.id, occurred_at=_at(db, d, 7),
                                event_type="offered", status="recorded")
            db.add(e)
            db.flush()
            db.add(fm.FeedingEventComponent(id=new_id(), event_id=e.id, feed_product_id="fp-dairy-mix", batch_id=batch.id, quantity_offered=kg,
                                            quantity_consumed=9.0 if recent and i == 1 else None, unit="kg", unit_cost=cost / kg, cost=cost))
        db.add(mm.MilkSale(id=new_id(), farm_id=FARM, sold_at=_at(db, d, 18), liters=100, price_per_liter=0.5, amount=50.0, currency="USD",
                           buyer_name="Co-op", payment_status="paid", status="recorded"))
    # Barley: the seeded lot (Bekaa Hay Co., 0.36, 12 days ago) and an earlier one from North Mill at 0.30, used up.
    db.add(fm.FeedLot(id="lot-bar-north", farm_id=FARM, feed_product_id="fp-barley", lot_code="BAR-NORTH-01", source_type="purchased",
                      supplier_label="North Mill", received_at=now() - timedelta(days=40), received_quantity=500, accepted_quantity=500,
                      quantity_on_hand=0, unit="kg", unit_cost=0.30, status="depleted"))
    db.commit()
    return db, cows


def _insights(db) -> dict:
    with read_only_session(db.get_bind()) as ro:
        return {i.key: i for i in verify(ro, FARM, dairy.insights(ro, FARM))}


def _fact(ins, text):
    return next(f for f in ins.facts if text in f.statement)


def test_feed_cost_per_litre_against_the_period_before(dairy_farm):
    db, _ = dairy_farm
    herd_ins = _insights(db)["dairy.economics.herd"]
    assert herd_ins.title == "Feed cost per litre up 40 %"
    assert herd_ins.summary == "0.280 USD of feed per litre over the last 14 days against 0.200 USD the 14 before."
    assert _fact(herd_ins, "Feed cost:").value == 0.28 and _fact(herd_ins, "Change in feed cost").value == 40.0
    assert _fact(herd_ins, "100.0 L a day").value == 100.0
    over = _fact(herd_ins, "Milk value less feed cost")
    assert over.value == pytest.approx((1400 * 0.5 - 392) / 1400, abs=1e-3)  # 0.220
    assert herd_ins.completeness["expected"] == 70 and herd_ins.completeness["present"] == 70
    assert herd_ins.uncertainty["level"] == "low"
    assert all(f.verified in ("records", "recounted", "none") for f in herd_ins.facts)
    assert _fact(herd_ins, "100.0 L a day").verified == "recounted"
    assert any("Look at which feeds and prices moved" in a["text"] for a in herd_ins.actions)


def test_a_missing_milking_is_said_to_make_each_litre_look_dearer(dairy_farm):
    db, cows = dairy_farm
    from sqlalchemy import delete
    for d in range(1, 15):
        lo = _at(db, d, 12)
        db.execute(delete(models.MilkRecord).where(models.MilkRecord.animal_id.in_([c.id for c in cows[:2]]),
                                                   models.MilkRecord.recorded_at > lo, models.MilkRecord.recorded_at < lo + timedelta(hours=8)))
    db.commit()
    herd_ins = _insights(db)["dairy.economics.herd"]
    assert herd_ins.completeness["present"] == 42  # 70 cow-days, 28 of them without their evening
    assert any("unrecorded milk makes each litre look dearer" in r for r in herd_ins.uncertainty["reasons"])
    assert herd_ins.uncertainty["level"] != "low"


def test_the_cow_that_costs_most_per_litre(dairy_farm):
    db, cows = dairy_farm
    ins = _insights(db)["dairy.economics.cows"]
    assert ins.title == "1 cow(s) cost more in feed per litre than the herd"
    assert _fact(ins, "Herd median").value == 0.25
    dear = _fact(ins, f"{cows[0].name}:")
    assert dear.value == 0.4 and "on 280.0 L" in dear.statement
    assert ins.actions[0]["entity_id"] == cows[0].id and "before judging her" in ins.actions[0]["text"]
    assert any("shared equally" in a for a in ins.assumptions)


def test_measured_intake_and_refusals_are_kept_apart_from_offered_feed(dairy_farm):
    db, _ = dairy_farm
    ins = _insights(db)["dairy.feed.measurement"]
    assert ins.title == "18 % of the feed fed has a measured intake"  # 140 of 784 kg
    assert "126.0 kg was eaten and 14.0 kg refused (10 %)" in _fact(ins, "Of the measured feed").statement
    est = _fact(ins, "offered only")
    assert est.value == 644.0 and est.kind == "completeness" and "an estimate, not a measure" in est.statement


def test_a_price_change_and_a_supplier_difference(dairy_farm):
    db, _ = dairy_farm
    ins = _insights(db)["dairy.feed.prices"]
    change = _fact(ins, "lot BAR-2609-01")
    assert change.value == 20.0 and "against 0.300 (lot BAR-NORTH-01)" in change.statement and change.kind == "change"
    sup = _fact(ins, "Bekaa Hay Co. averaged")
    assert sup.value == 20.0 and "North Mill at 0.300" in sup.statement and sup.kind == "comparison"
    assert "Procurement" in ins.actions[0]["text"]


def test_a_mix_change_beside_the_milk_is_an_association_not_a_cause(dairy_farm):
    db, _ = dairy_farm
    ins = _insights(db)["dairy.mix.changes"]
    assert "the herd was fed Dairy Mix 24L v2; before: Dairy Mix 24L v1" in ins.facts[0].statement
    assert _fact(ins, "Dairy Mix 24L v2:").statement.startswith("Dairy Mix 24L v2: 38 % Corn Silage")
    assert _fact(ins, "Herd litres per cow").value == 0.0
    why = _fact(ins, "do not show that one caused the other")
    assert why.kind == "explanation" and why.category == "hypothesis"


def test_a_price_scenario_on_the_active_formula_writes_nothing(client, dairy_farm):
    db, _ = dairy_farm
    _, v2 = _versions(db)
    before = _farm(db)
    r = client.get(f"{API}/intelligence/dairy/scenario", headers=auth_headers(client),
                   params={"formula_version_id": v2.id, "price": "fp-barley:0.25"})
    assert r.status_code == 200, r.text
    s = r.json()
    # 38 % silage 0.18 + 22 % alfalfa 0.31 + 35 % concentrate 0.52 + 4 % barley 0.36 + 1 % premix 2.40
    assert s["cost_per_kg_now"] == pytest.approx(0.357, abs=1e-4)
    assert s["cost_per_kg_scenario"] == pytest.approx(0.357 - 0.04 * 0.11, abs=1e-4)
    assert s["kg_per_litre"] == pytest.approx(784 / 1400, abs=1e-3)
    assert s["cost_per_litre_change"] == pytest.approx(-0.0044 * 0.56, abs=1e-4)
    assert s["writes"] == "none" and s["nutrients_checked"] is False and s["status"] == "active"
    sub = client.get(f"{API}/intelligence/dairy/scenario", headers=auth_headers(client),
                     params={"formula_version_id": v2.id, "substitute": "fp-dairy-concentrate:fp-goat-mix"}).json()
    line = next(x for x in sub["lines"] if x["feed_product_id"] == "fp-dairy-concentrate")
    assert line["substituted"] and line["scenario_product"] == "Goat Mix"
    assert sub["cost_per_kg_scenario"] == pytest.approx(0.357 - 0.35 * 0.08, abs=1e-4)
    assert any("not checked for nutrients" in n for n in sub["notes"])
    assert _changed(before, _farm(db)) == []
    db.expire_all()
    assert db.get(fm.FeedFormulaVersion, v2.id).status == "active"


def test_a_scenario_is_refused_for_another_farm_or_bad_input(client, dairy_farm):
    db, _ = dairy_farm
    _, v2 = _versions(db)
    h = auth_headers(client)
    assert client.get(f"{API}/intelligence/dairy/scenario", headers=h, params={"formula_version_id": "nope"}).status_code == 404
    assert client.get(f"{API}/intelligence/dairy/scenario", headers=h,
                      params={"formula_version_id": v2.id, "price": "fp-barley"}).status_code == 422
    assert client.get(f"{API}/intelligence/dairy/scenario", headers=h,
                      params={"formula_version_id": v2.id, "price": "fp-barley:-1"}).status_code == 422
    assert client.get(f"{API}/intelligence/dairy/scenario", headers=h,
                      params={"formula_version_id": v2.id, "substitute": "fp-barley:fp-nowhere"}).status_code == 404


def test_milk_against_feed_needs_both_milk_and_feed_access(client, dairy_farm):
    db, _ = dairy_farm
    manager = client.get(f"{API}/intelligence/context/dairy", headers=auth_headers(client))
    assert manager.status_code == 200 and manager.json()["audience"] == "manager"
    assert {i["key"] for i in manager.json()["insights"]} >= {"dairy.economics.herd", "dairy.feed.prices"}
    workspace = client.get(f"{API}/intelligence/insights", headers=auth_headers(client)).json()
    assert any(i["key"] == "dairy.economics.herd" for i in workspace["insights"])
    # A worker without feed & nutrition access gets nothing of it.
    worker = models.User(id="dairy-worker", farm_id=FARM, name="Milker", email="milker@dairy.test",
                         password_hash=db.scalar(select(models.User.password_hash).where(models.User.farm_id == FARM)), role="worker", language="en")
    db.add(worker)
    db.commit()
    r = client.get(f"{API}/intelligence/context/dairy", headers=auth_headers(client, "milker@dairy.test"))
    assert r.status_code == 403


def test_ask_about_the_margin_answers_from_the_dairy_insights(client, dairy_farm):
    db, _ = dairy_farm
    before = _farm(db)
    r = client.post(f"{API}/intelligence/ask", headers=auth_headers(client), json={"question": "What is our margin per litre over feed?"})
    assert r.status_code == 201, r.text
    keys = {i["key"] for i in r.json()["evidence"]}
    assert "dairy.economics.herd" in keys
    ar = client.post(f"{API}/intelligence/ask", headers=auth_headers(client), json={"question": "شو الربح على كل ليتر؟", "language": "ar"}).json()
    assert "dairy.economics.herd" in {i["key"] for i in ar["evidence"]}
    assert _changed(before, _farm(db)) == []


def test_every_dairy_insight_has_its_arabic_wording_with_the_same_numbers(dairy_farm):
    db, _ = dairy_farm
    found = list(_insights(db).values())
    assert {i.key for i in found} == {"dairy.economics.herd", "dairy.economics.cows", "dairy.feed.measurement", "dairy.feed.prices",
                                      "dairy.mix.changes"}
    for ins in found:
        ar = templates.arabic(ins.title, ins.summary)
        assert ar["title"], f"no Arabic title for: {ins.title!r}"
        assert ar["summary"], f"no Arabic summary for: {ins.summary!r}"
        assert sorted(_numbers(ar["title"])) == sorted(_numbers(ins.title)), (ins.title, ar["title"])
        assert sorted(_numbers(ar["summary"])) == sorted(_numbers(ins.summary)), (ins.summary, ar["summary"])


def test_no_feed_costs_says_what_is_missing(herd):  # noqa: F811
    db, cows = herd
    _all_days(db, cows, days=range(1, 29))
    db.execute(update(fm.FeedingEvent).values(occurred_at=now() - timedelta(days=400)))
    db.commit()
    ins = _insights(db)
    h = ins["dairy.economics.herd"]
    assert h.title == "Feed cost per litre cannot be worked out yet" and h.uncertainty["level"] == "high"
    ar = templates.arabic(h.title, h.summary)
    assert ar["title"] and ar["summary"]
    assert "dairy.feed.measurement" not in ins and "dairy.economics.cows" not in ins
