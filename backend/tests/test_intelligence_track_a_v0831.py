"""v0.8.31 Track A: dairy economics on a mixed farm, scenario validation, milking schedules.

The mixed farm (the dairy_farm of test_intelligence_dairy, plus, in the last 14 days):

    the five milking cows, as before: 784 kg of the dairy mix, 1400 L
    a group feeding of the mix every day, 12 kg for 6 heads (the five cows
      and Daisy, a dry cow): 2 kg a head, 1 USD a head
    Lucy, milked 20 L a day until 8 days ago, then dried off; 10 kg of the
      mix every day at 5 USD (7 days in milk, 7 dry)
    two sheep 5 kg each, a horse 3 kg and a young heifer 4 kg of the same
      mix every day, none of them milked

    lactating feed of the mix: 784 + 5 × 2 × 14 + 70 = 994 kg
    their litres: 1400 + 140 = 1540  →  0.645 kg per litre
      (all uses of the mix: 1330 kg → 0.864, the v0.8.30 figure)
    left out: Daisy 28, Lucy's dry days 70, sheep 140, horse 42, heifer 56 = 336 kg
    feed cost while in milk: 392 + 70 + 35 = 497 USD → 0.323 USD per litre
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from app.domain import feed_models as fm
from app.domain import livestock_models as lm
from app.domain import milk_models as mm
from app.domain import models
from app.domain import reproduction_models as rm
from app.intelligence import dairy
from app.intelligence import milk as milk_intel
from app.intelligence.readonly import read_only_session
from app.intelligence.verify import verify
from app.repositories.base import new_id, now
from app.services import farm_time
from app.services import feed_policy_service as policy
from tests.conftest import auth_headers
from tests.test_intelligence_dairy import _versions, dairy_farm  # noqa: F401 - fixture
from tests.test_intelligence_milk_series import _all_days, herd  # noqa: F401 - fixture
from tests.test_intelligence_readonly import _changed, _farm
from tests.test_milk_investigation import _at, _milk

API = "/api/v1"
FARM = "farm-origami"
MIX = "fp-dairy-mix"


def _animal(db, aid, species, *, stage="adult", profile=None, sex="female"):
    a = models.Animal(id=aid, farm_id=FARM, tag=aid.upper(), name=aid.replace("-", " ").title(), species=species, sex=sex, status="healthy",
                      life_stage=stage, management_profile=profile)
    db.add(a)
    db.flush()
    return a


def _feed(db, subject_type, subject_id, day, kg, cost, *, head_count=None, batch_id=None):
    e = fm.FeedingEvent(id=new_id(), farm_id=FARM, subject_type=subject_type, subject_id=subject_id, occurred_at=_at(db, day, 7),
                        event_type="offered", status="recorded", head_count=head_count)
    db.add(e)
    db.flush()
    db.add(fm.FeedingEventComponent(id=new_id(), event_id=e.id, feed_product_id=MIX, batch_id=batch_id, quantity_offered=kg, unit="kg",
                                    unit_cost=cost / kg, cost=cost))


@pytest.fixture()
def mixed_farm(dairy_farm):  # noqa: F811
    db, cows = dairy_farm
    _, v2 = _versions(db)
    batch = db.scalar(select(fm.FeedBatch).where(fm.FeedBatch.farm_id == FARM, fm.FeedBatch.formula_version_id == v2.id))
    daisy = _animal(db, "dry-daisy", "cow", profile="dairy")
    db.add(rm.LactationEpisode(id=new_id(), farm_id=FARM, animal_id=daisy.id, started_at=_at(db, 330, 0), ended_at=_at(db, 30, 0),
                               status="closed", lactation_number=1))
    lucy = _animal(db, "late-lucy", "cow", profile="dairy")
    db.add(rm.LactationEpisode(id=new_id(), farm_id=FARM, animal_id=lucy.id, started_at=_at(db, 200, 0), ended_at=_at(db, 8, 23),
                               status="closed", lactation_number=3))
    sheep = [_animal(db, f"ewe-{i}", "sheep") for i in (1, 2)]
    horse = _animal(db, "mare-1", "horse")
    heifer = _animal(db, "heifer-1", "cow", stage="young")
    group = models.Flock(id="grp-test-milkers", farm_id=FARM, name="Test milkers", species="cow", group_type="herd", count=6)
    db.add(group)
    db.flush()
    for a in [*cows, daisy]:
        db.add(lm.AnimalGroupMembership(id=new_id(), farm_id=FARM, animal_group_id=group.id, animal_id=a.id, valid_from=_at(db, 60, 0)))
    db.commit()
    _milk(db, lucy.id, {d: (10.0, 10.0) for d in range(8, 15)})
    for d in range(1, 15):
        _feed(db, "group", group.id, d, 12.0, 6.0, head_count=6, batch_id=batch.id)
        _feed(db, "animal", lucy.id, d, 10.0, 5.0, batch_id=batch.id)
        for s in sheep:
            _feed(db, "animal", s.id, d, 5.0, 2.5)
        _feed(db, "animal", horse.id, d, 3.0, 1.5)
        _feed(db, "animal", heifer.id, d, 4.0, 2.0)
    db.commit()
    return db, cows, {"daisy": daisy, "lucy": lucy, "sheep": sheep, "horse": horse, "heifer": heifer, "group": group}


def _insights(db) -> dict:
    with read_only_session(db.get_bind()) as ro:
        return {i.key: i for i in verify(ro, FARM, dairy.insights(ro, FARM))}


def _fact(ins, text):
    return next(f for f in ins.facts if text in f.statement)


def _scenario(client, **params):
    return client.get(f"{API}/intelligence/dairy/scenario", headers=auth_headers(client), params=params)


# ---------------------------------------------------------------- A1
def test_the_scenario_counts_only_the_mix_eaten_by_animals_in_milk(client, mixed_farm):
    db, _, _ = mixed_farm
    _, v2 = _versions(db)
    before = _farm(db)
    r = _scenario(client, formula_version_id=v2.id, price="fp-barley:0.25")
    assert r.status_code == 200, r.text
    s = r.json()
    assert s["kg_per_litre"] == pytest.approx(994 / 1540, abs=1e-3)  # not 1330 / 1540 = 0.864
    cow = next(x for x in s["per_litre"] if x["species"] == "cow")
    assert cow["animals"] == 6 and cow["kg"] == pytest.approx(994, abs=0.1) and cow["litres"] == pytest.approx(1540, abs=0.1)
    assert [x["species"] for x in s["per_litre"]] == ["cow"]  # sheep, the horse and the heifer were not milked
    assert s["fed_kg"] == {"farm": pytest.approx(1330, abs=0.1), "to_animals_in_milk": pytest.approx(994, abs=0.1),
                           "excluded": pytest.approx(336, abs=0.1)}
    assert any("336.0 kg of this mix fed to dry animals, young stock, other species" in n for n in s["notes"])
    assert s["cost_per_litre_change"] == pytest.approx((s["cost_per_kg_scenario"] - s["cost_per_kg_now"]) * 994 / 1540, abs=1e-4)
    assert _changed(before, _farm(db)) == []


def test_profitability_keeps_dry_days_feed_out_of_the_lactating_figures(mixed_farm):
    db, cows, x = mixed_farm
    from app.services import animal_profitability_service as profit

    c0, c1, _lo, _hi = farm_time.complete_days(db, FARM, 14)
    rep = profit.report(db, FARM, c0, c1)
    by = {a["animal_id"]: a for a in rep["animals"]}
    lucy = by[x["lucy"].id]
    assert lucy["feed_kg"] == 140.0 and lucy["feed_kg_lactating"] == 70.0
    assert lucy["feed_cost"] == 70.0 and lucy["feed_cost_lactating"] == 35.0
    assert lucy["feed_by_product"][MIX]["kg_lactating"] == 70.0
    first = by[cows[1].id]  # 10 kg her own and 2 kg her share of the group a day, all in milk
    assert first["feed_by_product"][MIX]["kg"] == 168.0 and first["feed_by_product"][MIX]["kg_lactating"] == 168.0
    assert x["daisy"].id not in by and x["horse"].id not in by and all(s.id not in by for s in x["sheep"])
    assert rep["reconciliation"]["feed_outside_lactation"] == {"cost": 35.0, "kg": 70.0}
    assert rep["reconciliation"]["group_feed_cost"]["to_other_heads"] == 14.0  # Daisy's share
    # The v0.8.30 totals are unchanged in meaning: her whole feed is still her feed cost.
    assert rep["totals"]["feed_cost"] == pytest.approx(392 + 70 + 70, abs=0.01)


def test_herd_feed_cost_per_litre_counts_only_feed_fed_in_milk(mixed_farm):
    db, _, _ = mixed_farm
    ins = _insights(db)["dairy.economics.herd"]
    feed = _fact(ins, "Feed cost:")
    assert feed.value == pytest.approx(497 / 1540, abs=1e-3)
    assert "35.00 USD of feed given to these animals while dry" in _fact(ins, "while dry").statement
    over = _fact(ins, "Milk value less feed cost")
    assert "Not profit" in over.statement
    net = _fact(ins, "Over every cost the records give")
    assert "Still not the farm's net profit" in net.statement
    assert any("not profit" in a for a in ins.assumptions)


def test_values_say_whether_they_are_verified_provisional_or_unavailable(client, mixed_farm):
    db, _, _ = mixed_farm
    ins = _insights(db)["dairy.economics.herd"]
    feed = _fact(ins, "Feed cost:")
    # No milking schedule yet: complete days are judged from the usual milkings.
    assert feed.quality == "provisional" and any("No milking schedule" in r for r in feed.quality_reasons)
    r = client.post(f"{API}/production/milking-schedules", headers=auth_headers(client),
                    json={"sessions": ["morning", "evening"], "effective_from": (farm_time.today(db, FARM) - timedelta(days=90)).isoformat()})
    assert r.status_code == 201, r.text
    ins = _insights(db)["dairy.economics.herd"]
    assert _fact(ins, "Feed cost:").quality == "verified" and _fact(ins, "Feed cost:").quality_reasons == []
    assert _fact(ins, "Milk value less feed cost").quality == "verified"
    # No sale in the period: valued at the last price before it — provisional, and said why.
    db.execute(delete(mm.MilkSale).where(mm.MilkSale.sold_at >= _at(db, 15, 0)))
    db.execute(delete(models.Sale).where(models.Sale.product_type == "milk", models.Sale.created_at >= _at(db, 15, 0)))
    db.commit()
    v = _fact(_insights(db)["dairy.economics.herd"], "Milk value less feed cost")
    assert v.quality == "provisional" and any("last price sold at" in r for r in v.quality_reasons)
    # No milk sold ever: unavailable, never zero.
    db.execute(delete(mm.MilkSale))
    db.commit()
    v = _fact(_insights(db)["dairy.economics.herd"], "Milk value less feed cost per litre: unavailable")
    assert v.quality == "unavailable" and v.value is None and v.quality_reasons == ["No milk price: no milk sold yet."]


def test_the_figures_reach_the_app_with_their_quality(client, mixed_farm):
    body = client.get(f"{API}/intelligence/context/dairy", headers=auth_headers(client)).json()
    herd_ins = next(i for i in body["insights"] if i["key"] == "dairy.economics.herd")
    feed = next(f for f in herd_ins["facts"] if f["statement"].startswith("Feed cost:"))
    assert feed["quality"] in ("verified", "provisional") and isinstance(feed["quality_reasons"], list)


def test_a_species_milked_on_the_side_is_never_added_to_the_cows(client, mixed_farm):
    db, _, x = mixed_farm
    ewe = x["sheep"][0]
    db.add(rm.LactationEpisode(id=new_id(), farm_id=FARM, animal_id=ewe.id, started_at=_at(db, 60, 0), status="active", lactation_number=1))
    db.commit()
    _milk(db, ewe.id, {d: (1.0, 1.0) for d in range(1, 15)})
    found = [i for i in _insights(db).values()]
    with read_only_session(db.get_bind()) as ro:
        herds = [i for i in dairy.herd_economics(ro, FARM) if i.key == "dairy.economics.herd"]
    assert {h.subject["id"] for h in herds} == {"cow", "sheep"}
    cow = next(h for h in herds if h.subject["id"] == "cow")
    assert _fact(cow, "Feed cost:").value == pytest.approx(497 / 1540, abs=1e-3)  # the ewe's 28 L are not in it
    sheep = next(h for h in herds if h.subject["id"] == "sheep")
    assert _fact(sheep, "Feed cost:").statement.startswith("Sheep: Feed cost:")
    assert found  # the workspace still answers
    s = _scenario(client, formula_version_id=_versions(db)[1].id).json()
    assert {p["species"] for p in s["per_litre"]} == {"cow", "sheep"}
    assert s["per_litre"][0]["species"] == "cow"


# ---------------------------------------------------------------- A2
@pytest.mark.parametrize("value", ["nan", "NaN", "inf", "-inf", "1e309", "-1", "5000", "abc", ""])
def test_a_price_that_is_not_a_feed_price_is_refused(client, mixed_farm, value):
    db, _, _ = mixed_farm
    r = _scenario(client, formula_version_id=_versions(db)[1].id, price=f"fp-barley:{value}")
    assert r.status_code == 422, (value, r.text)


def test_inappropriate_scenario_inputs_are_refused(client, mixed_farm):
    db, _, _ = mixed_farm
    v2 = _versions(db)[1].id
    cases = [
        ({"price": "fp-goat-mix:0.4"}, 422, "not in this scenario"),
        ({"price": "fp-nowhere:0.4"}, 404, "not found"),
        ({"substitute": "fp-goat-mix:fp-barley"}, 422, "only its own feeds"),
        ({"substitute": "fp-barley:fp-barley"}, 422, "by itself"),
        ({"substitute": "fp-barley:fp-nowhere"}, 404, "not found"),
        ({"price": ["fp-barley:0.2", "fp-barley:0.3"]}, 422, "Two different prices"),
        ({"price": "fp-barley"}, 422, "id:value"),
    ]
    for params, code, text in cases:
        r = _scenario(client, formula_version_id=v2, **params)
        assert r.status_code == code and text in r.text, (params, r.status_code, r.text)
    db.get(fm.FeedProduct, "fp-goat-mix").status = "inactive"
    db.commit()
    r = _scenario(client, formula_version_id=v2, substitute="fp-dairy-concentrate:fp-goat-mix")
    assert r.status_code == 422 and "not an active feed" in r.text


def test_a_substitute_the_feed_policy_does_not_allow_is_refused(client, mixed_farm):
    db, _, _ = mixed_farm
    goat_mix = db.get(fm.FeedProduct, "fp-goat-mix")
    policy.set_policy(db, goat_mix, name="Not for cattle", rules=[{"effect": "block", "species_code": "cow", "reason": "goat mineral levels"}],
                      user_id="user-manager")
    db.commit()
    r = _scenario(client, formula_version_id=_versions(db)[1].id, substitute="fp-dairy-concentrate:fp-goat-mix")
    assert r.status_code == 422 and "Not for cattle" in r.text


def test_a_scenario_is_a_cost_comparison_only(client, mixed_farm):
    db, _, _ = mixed_farm
    v2 = _versions(db)[1]
    before = _farm(db)
    s = _scenario(client, formula_version_id=v2.id, substitute="fp-dairy-concentrate:fp-goat-mix", price="fp-goat-mix:0.40").json()
    assert s["comparison"] == "cost_only" and s["nutrients_checked"] is False
    assert s["veterinary_approval"] is False and s["approved_for_use"] is False and s["writes"] == "none"
    line = next(x for x in s["lines"] if x["feed_product_id"] == "fp-dairy-concentrate")
    assert line["scenario_price_per_kg"] == 0.40 and line["scenario_price_source"] == "typed"
    assert any("not a nutritional or veterinary approval" in n for n in s["notes"])
    assert _changed(before, _farm(db)) == []
    db.expire_all()
    assert db.get(fm.FeedFormulaVersion, v2.id).status == "active"


# ---------------------------------------------------------------- A3
def _from(db, days_ago):
    return (farm_time.today(db, FARM) - timedelta(days=days_ago)).isoformat()


def test_unrecorded_evenings_on_most_days_do_not_make_mornings_whole_days(herd):  # noqa: F811
    db, cows = herd
    # A twice-a-day farm whose evenings were recorded on only 5 of 20 days.
    _all_days(db, cows, days=range(1, 21), skip=lambda c, d: d > 5)
    for c in cows:
        _milk(db, c.id, {d: (10.0,) for d in range(6, 21)})
    days = [r for r in milk_intel.herd_days(db, FARM, 20) if r["cows_recorded"]]
    assert days[-1]["routine"] == ["evening", "morning"] and days[-1]["routine_source"] == "inferred"
    assert sum(1 for r in days if r["complete"]) == 5  # under v0.8.30 (half of the days) all 20 were "complete"
    assert all(r["partial_cows"] for r in days if not r["complete"])


def test_a_schedule_decides_what_a_complete_day_is_from_its_date(client, herd):  # noqa: F811
    db, cows = herd
    _all_days(db, cows, days=range(1, 21), skip=lambda c, d: d <= 10)
    for c in cows:
        _milk(db, c.id, {d: (10.0,) for d in range(1, 11)})  # mornings only in the last 10 days
    # Once a day for the last 10 days, twice a day before: both are complete days.
    assert client.post(f"{API}/production/milking-schedules", headers=auth_headers(client),
                       json={"sessions": ["morning", "evening"], "effective_from": _from(db, 60)}).status_code == 201
    r = client.post(f"{API}/production/milking-schedules", headers=auth_headers(client),
                    json={"sessions": ["morning"], "effective_from": _from(db, 10), "note": "Once a day in the heat"})
    assert r.status_code == 201, r.text
    days = {r["day"]: r for r in milk_intel.herd_days(db, FARM, 20)}
    assert all(r["complete"] and r["routine_source"] == "schedule" for r in days.values() if r["cows_recorded"])
    assert days[farm_time.today(db, FARM) - timedelta(days=15)]["routine"] == ["evening", "morning"]
    assert days[farm_time.today(db, FARM) - timedelta(days=5)]["routine"] == ["morning"]
    listed = client.get(f"{API}/production/milking-schedules", headers=auth_headers(client)).json()["schedules"]
    assert [(s["sessions"], s["effective_to"]) for s in listed] == [(["morning", "evening"], _from(db, 11)), (["morning"], None)]
    # History is not rewritten: a change cannot start before the schedule in force.
    again = client.post(f"{API}/production/milking-schedules", headers=auth_headers(client),
                        json={"sessions": ["morning", "midday", "evening"], "effective_from": _from(db, 20)})
    assert again.status_code == 409
    # The same change sent twice (a retry) is one change.
    dup = client.post(f"{API}/production/milking-schedules", headers=auth_headers(client),
                      json={"sessions": ["morning"], "effective_from": _from(db, 10)})
    assert dup.status_code == 201 and dup.json()["id"] == r.json()["id"]
    audit = db.scalars(select(models.AuditLog).where(models.AuditLog.action == "milking_schedule_set")).all()
    assert len(audit) == 2


def test_a_groups_schedule_overrides_the_farms_for_its_members(client, herd):  # noqa: F811
    db, cows = herd
    _all_days(db, cows[:3], days=range(1, 15))
    for c in cows[3:]:
        _milk(db, c.id, {d: (12.0,) for d in range(1, 15)})  # the fresh cows' group is milked mornings only
    grp = models.Flock(id="grp-once", farm_id=FARM, name="Once a day", species="cow", group_type="herd", count=2)
    db.add(grp)
    db.flush()
    for c in cows[3:]:
        db.add(lm.AnimalGroupMembership(id=new_id(), farm_id=FARM, animal_group_id=grp.id, animal_id=c.id, valid_from=_at(db, 40, 0)))
    db.commit()
    assert client.post(f"{API}/production/milking-schedules", headers=auth_headers(client),
                       json={"sessions": ["morning", "evening"], "effective_from": _from(db, 30)}).status_code == 201
    days = [r for r in milk_intel.herd_days(db, FARM, 14) if r["cows_recorded"]]
    assert all(r["complete_cows"] == 3 and set(r["partial_cows"]) == {c.id for c in cows[3:]} for r in days)
    g = client.post(f"{API}/production/milking-schedules", headers=auth_headers(client),
                    json={"sessions": ["morning"], "effective_from": _from(db, 30), "group_id": grp.id})
    assert g.status_code == 201, g.text
    days = [r for r in milk_intel.herd_days(db, FARM, 14) if r["cows_recorded"]]
    assert all(r["complete_cows"] == 5 and r["routine_source"] == "schedule" for r in days)
    # The group's own schedule ends: its members follow the farm's again from the next day.
    end = client.post(f"{API}/production/milking-schedules/{g.json()['id']}/end", headers=auth_headers(client), json={"last_day": _from(db, 4)})
    assert end.status_code == 200, end.text
    days = {r["day"]: r for r in milk_intel.herd_days(db, FARM, 14)}
    assert days[farm_time.today(db, FARM) - timedelta(days=5)]["complete_cows"] == 5
    assert days[farm_time.today(db, FARM) - timedelta(days=2)]["complete_cows"] == 3


def test_only_the_manager_sets_the_schedule_and_bad_input_is_refused(client, herd):  # noqa: F811
    db, _ = herd
    h = auth_headers(client)
    assert client.post(f"{API}/production/milking-schedules", headers=h,
                       json={"sessions": ["dawn"], "effective_from": _from(db, 3)}).status_code == 422
    assert client.post(f"{API}/production/milking-schedules", headers=h, json={"sessions": [], "effective_from": _from(db, 3)}).status_code == 422
    assert client.post(f"{API}/production/milking-schedules", headers=h,
                       json={"sessions": ["morning"], "effective_from": _from(db, 3), "group_id": "nope"}).status_code == 404
    farm_row = client.post(f"{API}/production/milking-schedules", headers=h, json={"sessions": ["morning"], "effective_from": _from(db, 3)}).json()
    assert client.post(f"{API}/production/milking-schedules/{farm_row['id']}/end", headers=h,
                       json={"last_day": _from(db, 1)}).status_code == 422  # the farm's is changed, not ended
    worker = client.post(f"{API}/production/milking-schedules", headers=auth_headers(client, "karim.worker@origami.farm"),
                         json={"sessions": ["morning"], "effective_from": _from(db, 1)})
    assert worker.status_code == 403


# ---------------------------------------------------------------- provenance and claims
def test_an_aggregate_that_does_not_match_its_recount_is_withheld(mixed_farm):
    from app.intelligence.evidence import Fact, Insight

    db, _, _ = mixed_farm
    c0, c1, _lo, _hi = farm_time.complete_days(db, FARM, 14)
    ref = {"type": "milk_records", "farm_id": FARM, "from": c0.isoformat(), "to": c1.isoformat(), "species": "cow"}
    good = Fact("1540.0 L recorded.", 1540.0, "L", [{**ref, "recount": {"liters": 1540.0}}])
    bad = Fact("1600.0 L recorded.", 1600.0, "L", [{**ref, "recount": {"liters": 1600.0}}])
    ins = Insight(key="t", domain="dairy", title="t", summary="t", facts=[good, bad])
    with read_only_session(db.get_bind()) as ro:
        verify(ro, FARM, [ins])
    assert ins.facts == [good] and good.verified == "recounted"
    assert ins.withheld_facts == [f"milk records {c0.isoformat()} to {c1.isoformat()}: 1600.0 L stated, 1540.0 L on record"]


@pytest.mark.parametrize("answer", [
    "The net profit is 0.220 USD per litre.",
    "Your profit per litre is 0.220 USD.",
    "صافي الربح 0.220 دولار لكل لتر.",
    "هامش الربح 0.220 دولار لكل لتر.",
    "The herd is very profitable this month.",
])
def test_calling_value_over_feed_profit_is_caught(answer):
    from app.intelligence import claims

    found = claims.check(answer, evidence_texts=["Milk value less feed cost: 0.220 USD per litre. Still not the farm's net profit."],
                         cited_texts_for=lambda s: [])
    assert [f["kind"] for f in found] == ["profit"]


@pytest.mark.parametrize("answer", [
    "Milk value less feed cost is 0.220 USD per litre; that is not profit, other costs are not taken off.",
    "The margin over feed is 0.220 USD per litre.",
    "الربح على العلف 0.220 دولار لكل لتر، وليس صافي الربح.",
])
def test_value_over_feed_said_as_such_is_allowed(answer):
    from app.intelligence import claims

    assert claims.check(answer, evidence_texts=["Milk value less feed cost"], cited_texts_for=lambda s: []) == []
