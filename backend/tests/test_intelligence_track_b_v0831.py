"""v0.8.31 Track B2 and B3: early warnings per cow, and one investigation when several fall together.

The farm (seed): Luna, Clover and Bella in milk in the dairy herd; two goats in milk.

    Luna and Clover: 24 L a day for two weeks, then 16 L for three days (down a third)
    Bella: 24 L throughout (held)
    before (days 6–17): each cow fed mix #9001 (made from lot OLD-1, Al Mashreq)
    now (days 1–5): Luna and Clover fed mix #9002, made from lot NEW-7 from NutriPlus;
                    Bella keeps mix #9001
    a lab result on NEW-7: aflatoxin B1 12 µg/kg, over the farm's limit of 5

    → one herd investigation: the leading explanation is the new mix (or its lot or
      supplier), supported by both cows that fell and the lab result, not contradicted
      by Bella; it is "an association, not a proven cause", and nothing is written.
    → Luna, lame two days running with her milk down, gets an early warning that keeps
      the observation, the anomaly, the possible explanations and a confirmed vet
      finding apart, and gives no diagnosis, medicine or dose.
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import delete, select

from app.domain import feed_models as fm
from app.domain import health_models as hm
from app.domain import lab_models as lb
from app.domain import models
from app.intelligence import health as health_intel
from app.intelligence import herd as herd_intel
from app.intelligence import templates
from app.intelligence.readonly import read_only_session
from app.intelligence.verify import verify
from app.repositories.base import new_id
from tests.conftest import auth_headers
from tests.test_intelligence_readonly import _changed, _farm
from tests.test_milk_investigation import _at, _milk

API = "/api/v1"
FARM = "farm-origami"
LUNA, CLOVER, BELLA = "cow-214", "cow-clover", "cow-744"
DOSE_WORDS = ("mg/kg", "ml/kg", " dose", "inject", "antibiotic", "administer", "prescri")


def _mix(db, number: int, lot_code: str, supplier: str) -> fm.FeedBatch:
    sup = db.scalar(select(models.Supplier).where(models.Supplier.farm_id == FARM, models.Supplier.name == supplier))
    lot = fm.FeedLot(id=new_id(), farm_id=FARM, feed_product_id="fp-barley", lot_code=lot_code, supplier_id=sup.id,
                     received_at=_at(db, 30, 8), received_quantity=1000, accepted_quantity=1000, quantity_on_hand=500, unit="kg")
    b = fm.FeedBatch(id=new_id(), farm_id=FARM, feed_product_id="fp-dairy-mix", batch_code=f"B-{number}", mix_number=number,
                     mix_code=f"MIX-{number}", production_date=_at(db, 20, 6), status="completed")
    db.add_all([lot, b])
    db.flush()
    db.add(fm.FeedBatchComponent(id=new_id(), batch_id=b.id, feed_product_id="fp-barley", lot_id=lot.id, actual_quantity=400, unit="kg"))
    db.flush()
    return b


def _fed(db, animal_id, batch, day):
    e = fm.FeedingEvent(id=new_id(), farm_id=FARM, subject_type="animal", subject_id=animal_id, occurred_at=_at(db, day, 7),
                        event_type="delivered")
    e.components.append(fm.FeedingEventComponent(id=new_id(), feed_product_id="fp-dairy-mix", batch_id=batch.id, quantity_offered=20.0, unit="kg"))
    db.add(e)


@pytest.fixture()
def herd_drop(db_session):
    db, _ = db_session
    for c in (LUNA, CLOVER, BELLA):
        db.execute(delete(models.MilkRecord).where(models.MilkRecord.animal_id == c))
    db.commit()
    old, new = _mix(db, 9001, "OLD-1", "Al Mashreq"), _mix(db, 9002, "NEW-7", "NutriPlus")
    for c in (LUNA, CLOVER, BELLA):
        for d in range(6, 18):
            _fed(db, c, old, d)
        for d in range(1, 6):
            _fed(db, c, old if c == BELLA else new, d)
    lot = db.scalar(select(fm.FeedLot).where(fm.FeedLot.lot_code == "NEW-7"))
    s = lb.LabSample(id=new_id(), farm_id=FARM, sample_type="feed_lot", subject_type="feed_lot", subject_id=lot.id, sampled_at=_at(db, 3, 10),
                     status="recorded", recorded_by="user-worker-1")
    db.add(s)
    db.flush()
    db.add(lb.LabResult(id=new_id(), sample_id=s.id, analyte_code="AFLATOXIN_B1", value=12.0, unit="µg/kg"))
    db.commit()
    for c in (LUNA, CLOVER):
        _milk(db, c, {d: (12.0, 12.0) for d in range(4, 18)})
        _milk(db, c, {d: (8.0, 8.0) for d in range(1, 4)})
    _milk(db, BELLA, {d: (12.0, 12.0) for d in range(1, 18)})
    return db, old, new, lot


def _cow_investigations(db):
    insights = herd_intel.investigation(db, FARM)
    return [i for i in insights if i.key == "milk.herd.investigation.cow"]


def test_one_investigation_names_the_shared_new_mix_with_support_and_contradiction(herd_drop):
    db, _old, new, lot = herd_drop
    found = _cow_investigations(db)
    assert len(found) == 1
    ins = found[0]
    facts = {f.kind: [] for f in ins.facts}
    for f in ins.facts:
        facts[f.kind].append(f.statement)
    assert ins.title == "Milk fell in 2 animals together: one investigation"
    assert any("Luna" in s and "Clover" in s for s in facts["anomaly"])
    assert any("Bella" in s for s in facts["measure"])  # the comparison: she held her milk
    lead = facts["explanation"][0]
    assert lead.startswith("Leading explanation: ") and "not a proven cause" in lead
    # The lead is the chain new to both cows that fell and not to Bella: the mix, the lot in it, its supplier.
    assert "mix #9002 / feed lot NEW-7 / supplier NutriPlus" in lead
    assert any("2 of the 2 animals whose milk fell" in s for s in facts["supporting"])
    assert any("Aflatoxin B1 12" in s for s in facts["supporting"])
    assert "contradicting" not in facts  # Bella did not have it and held
    # The others it was weighed against are named, and weaker.
    assert facts.get("hypothesis")
    assert "not a proven cause" in ins.summary
    ar = templates.arabic(ins.title, ins.summary)
    assert ar["title"] and ar["summary"], (ins.title, ins.summary)
    assert {a["kind"] for a in ins.actions} >= {"check_feed", "check_shared"}
    assert not any(w in " ".join(a["text"] for a in ins.actions).lower() for w in DOSE_WORDS)


def test_a_cow_that_had_the_new_mix_and_held_her_milk_contradicts_it(herd_drop):
    db, old, new, _lot = herd_drop
    # Bella too is given the new mix, and holds her milk.
    db.execute(delete(fm.FeedingEvent).where(fm.FeedingEvent.subject_id == BELLA, fm.FeedingEvent.occurred_at >= _at(db, 5, 0)))
    for d in range(1, 6):
        _fed(db, BELLA, new, d)
    db.commit()
    ins = _cow_investigations(db)[0]
    contra = [f.statement for f in ins.facts if f.kind == "contradicting"]
    lead = next(f.statement for f in ins.facts if f.kind == "explanation")
    assert "mix #9002" in lead
    assert any("Bella" in s and "held their milk" in s for s in contra)
    assert "1 contradict it" in ins.summary and ins.uncertainty["level"] == "high"


def test_cows_that_cannot_be_judged_are_named_not_counted(herd_drop):
    db, *_ = herd_drop
    db.execute(delete(models.MilkRecord).where(models.MilkRecord.animal_id == BELLA))
    db.commit()
    _milk(db, BELLA, {d: (12.0, 12.0) for d in range(4, 18)})
    _milk(db, BELLA, {d: (12.0,) for d in range(1, 4)})  # evenings not recorded
    ins = _cow_investigations(db)[0]
    missing = [f.statement for f in ins.facts if f.kind == "missing"]
    assert any("Bella" in s and "Missing records are not a drop" in s for s in missing)
    assert "1 animal(s) could not be judged" in ins.summary


def test_one_cow_falling_is_not_a_herd_investigation(herd_drop):
    db, *_ = herd_drop
    db.execute(delete(models.MilkRecord).where(models.MilkRecord.animal_id == CLOVER))
    db.commit()
    _milk(db, CLOVER, {d: (12.0, 12.0) for d in range(1, 18)})
    assert _cow_investigations(db) == []


def test_luna_early_warning_keeps_the_four_kinds_apart_and_never_diagnoses(herd_drop):
    db, *_ = herd_drop
    for d in (2, 3):
        db.add(models.Observation(id=new_id(), farm_id=FARM, entity_type="animal", entity_id=LUNA, observation_type="lameness",
                                  severity="moderate", observed_at=_at(db, d, 9), observer_id="user-worker-1"))
    case = hm.HealthCase(id=new_id(), farm_id=FARM, animal_id=LUNA, case_code="HC-B2", opened_at=_at(db, 2, 10), status="open")
    db.add(case)
    db.flush()
    db.add(hm.Diagnosis(id=new_id(), health_case_id=case.id, diagnosis_code="sole_ulcer", diagnosis_text="Sole ulcer, left hind",
                        certainty_code="confirmed", diagnosed_at=_at(db, 2, 11), diagnosed_by="user-vet-1"))
    db.add(hm.Diagnosis(id=new_id(), health_case_id=case.id, diagnosis_code="mastitis", certainty_code="suspected", diagnosed_at=_at(db, 2, 12)))
    db.commit()
    luna = db.get(models.Animal, LUNA)
    w = health_intel.cow_warning(db, luna)
    assert w is not None and w.key == f"health.early.{LUNA}" and w.severity == "act"
    kinds = [f.kind for f in w.facts]
    assert {"observation", "anomaly", "possible_explanation", "confirmed_finding"} <= set(kinds)
    confirmed = [f.statement for f in w.facts if f.kind == "confirmed_finding"]
    assert confirmed == [next(s for s in confirmed if "Sole ulcer, left hind" in s)]
    # A suspected diagnosis is an observation, never a finding.
    assert any("not confirmed" in f.statement and "mastitis" in f.statement for f in w.facts if f.kind == "observation")
    assert all(f.category == "hypothesis" for f in w.facts if f.kind == "possible_explanation")
    assert all("not a diagnosis" in f.statement for f in w.facts if f.kind == "possible_explanation")
    assert "Not a diagnosis: the vet decides." in w.summary
    text = " ".join([w.title, w.summary, *(f.statement for f in w.facts), *(a["text"] for a in w.actions)]).lower()
    assert not any(word in text for word in DOSE_WORDS)
    assert [a["kind"] for a in w.actions] == ["vet_review"]
    ar = templates.arabic(w.title, w.summary)
    assert ar["title"] == "Luna: إنذار مبكر" and ar["summary"]
    # Every record it cites is in the farm.
    verify(db, FARM, [w])
    assert not w.withheld_facts


def test_a_steady_cow_with_nothing_observed_raises_no_warning(herd_drop):
    db, *_ = herd_drop
    assert health_intel.cow_warning(db, db.get(models.Animal, BELLA)) is None


def test_the_health_context_is_read_only_and_needs_health_access(client, herd_drop):
    db, *_ = herd_drop
    db.add(models.Observation(id=new_id(), farm_id=FARM, entity_type="animal", entity_id=LUNA, observation_type="off_feed",
                              observed_at=_at(db, 1, 8), observer_id="user-worker-1"))
    db.commit()
    before = _farm(db)
    r = client.get(f"{API}/intelligence/context/health", headers=auth_headers(client))
    assert r.status_code == 200, r.text
    keys = [i["key"] for i in r.json()["insights"]]
    assert "milk.herd.investigation.cow" in keys and f"health.early.{LUNA}" in keys
    for i in r.json()["insights"]:
        assert i["i18n"]["ar"]["title"] and i["i18n"]["ar"]["summary"], i["title"]
    assert _changed(before, _farm(db)) == []
    worker = client.get(f"{API}/intelligence/context/health", headers=auth_headers(client, "karim.worker@origami.farm"))
    assert worker.status_code in (200, 403)
    if worker.status_code == 200:  # a worker sees what to do, never the evidence
        assert all("facts" not in i for i in worker.json()["insights"])
    # The manager's workspace carries them too.
    ws = client.get(f"{API}/intelligence/insights", headers=auth_headers(client)).json()
    assert "milk.herd.investigation.cow" in [i["key"] for i in ws["insights"]]
