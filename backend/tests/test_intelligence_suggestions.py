"""v0.8.31 Track B1 and B4: suggestions a person decides on, measured at follow-up, raised once.

On the herd_drop farm (Luna and Clover down a third after a new mix; Bella held),
with Luna seen lame on two days:

    refresh  → a milk check for Luna and for Clover, a vet review for Luna, one
               herd investigation; each with issue, evidence, sources, assumptions,
               uncertainty, impact, role, expected outcome, follow-up and workflow;
               no farm record changed; a second refresh stores nothing new
    decide   → accept returns the workflow to open and changes no farm record;
               a stale version is 409; the same client_ref is one decision;
               modify changes only what may change; a rejection is not raised again
    vet      → only the veterinarian accepts or rejects a vet review
    measure  → at follow-up the outcome is read from the records
    priorities → the vet review and the herd investigation are raised; the milk
               checks are not raised twice (milk_drop items already say it)
    boundary → the suggestion writer refuses any other row; the question pipeline
               (the language model's path) cannot write a suggestion
"""
from __future__ import annotations

from datetime import timedelta

import pytest
from sqlalchemy import delete, func, select

from app.domain import health_models as hm
from app.domain import intelligence_models as im
from app.domain import lab_models as lb
from app.domain import models
from app.intelligence import ask
from app.intelligence.readonly import ReadOnlyViolation, audit_only, audit_scope
from app.repositories.base import new_id, now
from app.services import suggestion_service as svc
from tests.conftest import auth_headers
from tests.test_intelligence_readonly import _farm
from tests.test_intelligence_track_b_v0831 import BELLA, CLOVER, FARM, LUNA, herd_drop  # noqa: F401 - fixture
from tests.test_milk_investigation import _at, _milk

API = "/api/v1"
OWN = {im.IntelligenceSuggestion.__tablename__, im.IntelligenceSuggestionEvent.__tablename__, models.Event.__tablename__}
VET = "layla.vet@origami.farm"
WORKER = "karim.worker@origami.farm"


def _farm_records(db) -> dict:
    return {t: v for t, v in _farm(db).items() if t not in OWN}


# v0.8.32: the herd_drop farm's lot NEW-7 also failed its aflatoxin test. With that lab result, Luna's and Clover's
# milk checks and the herd investigation are folded into one investigation of the lot (test_intelligence_v0832.py and
# test_a_failed_lot_leads_one_investigation below). The decision mechanics here are about the v0.8.31 suggestions
# standing alone, so the fixture is the same farm without that lab result. The demo farm's own stock, crop and money
# suggestions are left out of the counts (LIVESTOCK).
LIVESTOCK = {"milk_drop_check", "vet_review", "herd_shared_cause", "complete_milk_records", "lot_exposure_check"}


def _without_lab(db, lot):
    for sample in db.scalars(select(lb.LabSample).where(lb.LabSample.subject_id == lot.id)):
        db.execute(delete(lb.LabResult).where(lb.LabResult.sample_id == sample.id))
        db.delete(sample)
    db.commit()


def _lame_and_refresh(client, db):
    for d in (2, 3):
        db.add(models.Observation(id=new_id(), farm_id=FARM, entity_type="animal", entity_id=LUNA, observation_type="lameness",
                                  severity="moderate", observed_at=_at(db, d, 9), observer_id="user-worker-1"))
    db.commit()
    before = _farm_records(db)
    r = client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client))
    assert r.status_code == 200, r.text
    assert _farm_records(db) == before, "storing suggestions changed a farm record"
    return db, r.json()


@pytest.fixture()
def suggested(client, herd_drop):
    db, _old, _new, lot = herd_drop
    _without_lab(db, lot)
    return _lame_and_refresh(client, db)


@pytest.fixture()
def suggested_with_lab(client, herd_drop):
    db, *_ = herd_drop
    return _lame_and_refresh(client, db)


def _livestock(client, email="rami@origami.farm"):
    return [s for s in _list(client, email) if s["kind"] in LIVESTOCK]


def _list(client, email="rami@origami.farm", status="open"):
    r = client.get(f"{API}/intelligence/suggestions", params={"status": status}, headers=auth_headers(client, email))
    assert r.status_code == 200, r.text
    return r.json()["suggestions"]


def _one(client, kind, subject_id=None, email="rami@origami.farm"):
    return next(s for s in _list(client, email) if s["kind"] == kind and (subject_id is None or s["subject_id"] == subject_id))


def _decide(client, s, action, *, email="rami@origami.farm", ref=None, version=None, **body):
    return client.post(f"{API}/intelligence/suggestions/{s['id']}/decision", headers=auth_headers(client, email),
                       json={"action": action, "expected_version": version or s["version"], "client_ref": ref, **body})


def test_refresh_stores_complete_suggestions_once_and_changes_nothing_else(client, suggested):
    db, out = suggested
    kinds = sorted((s["kind"], s["subject_id"]) for s in _livestock(client))
    assert kinds == sorted([("milk_drop_check", LUNA), ("milk_drop_check", CLOVER), ("vet_review", LUNA), ("herd_shared_cause", FARM)])
    stored = out["created"]
    for s in _list(client):
        for k in ("issue", "proposed_action", "evidence", "sources", "assumptions", "uncertainty", "responsible_role", "expected_outcome",
                  "follow_up_days", "workflow", "baseline"):
            assert s[k] not in (None, "", [], {}), (s["kind"], k)
        assert s["status"] == "open" and s["version"] == 1 and s["generated_by"] == "rules" and s["writes"] == "none"
    herd = _one(client, "herd_shared_cause")
    assert "mix #9002" in herd["issue"] and herd["workflow"]["entity_type"] == "feed_lot" and herd["impact"]["litres_per_day"] == 16.0
    vet = _one(client, "vet_review", LUNA)
    assert vet["requires_vet"] and vet["responsible_role"] == "vet" and "no diagnosis, medicine or dose" in vet["proposed_action"]
    # Read again: nothing new, nothing doubled.
    again = client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client)).json()
    assert again["created"] == 0 and again["expired"] == 0
    assert db.scalar(select(func.count()).select_from(im.IntelligenceSuggestion)) == stored == len(_list(client))
    new_events = db.scalars(select(models.Event).where(models.Event.entity_type == "intelligence_suggestion")).all()
    assert len(new_events) == stored and {e.event_type for e in new_events} == {"intelligence_suggestion_created"}


def test_accept_hands_back_the_workflow_and_changes_no_farm_record(client, suggested):
    db, _ = suggested
    s = _one(client, "milk_drop_check", LUNA)
    before = _farm_records(db)
    r = _decide(client, s, "accept", ref="ref-accept-luna-1", note="Checking her feet today")
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["suggestion"]["status"] == "accepted" and out["suggestion"]["version"] == 2 and not out["replayed"]
    assert out["handoff"]["workflow"]["route"] == f"/animals/{LUNA}/milk-investigation"
    assert "no farm record was changed" in out["handoff"]["note"]
    after = _farm_records(db)
    assert {t for t in before if before[t] != after[t]} == {models.AuditLog.__tablename__} or before == after
    # Sent again (a double tap, an offline replay): the first decision, nothing new.
    r2 = _decide(client, s, "accept", ref="ref-accept-luna-1")
    assert r2.status_code == 200 and r2.json()["replayed"] and r2.json()["suggestion"]["version"] == 2
    hist = client.get(f"{API}/intelligence/suggestions/{s['id']}", headers=auth_headers(client)).json()["history"]
    assert [h["event"] for h in hist] == ["created", "accepted"] and hist[1]["note"] == "Checking her feet today"
    assert db.scalar(select(func.count()).select_from(models.AuditLog).where(models.AuditLog.action == "ai_suggestion_accepted")) == 1
    # Decided: a later decision is refused, and the same ref on another suggestion is refused.
    assert _decide(client, s, "reject", version=2).status_code == 409
    other = _one(client, "milk_drop_check", CLOVER)
    assert _decide(client, other, "accept", ref="ref-accept-luna-1").status_code == 409


def test_a_stale_version_is_refused_and_modify_changes_only_what_may_change(client, suggested):
    _db, _ = suggested
    s = _one(client, "herd_shared_cause")
    r = _decide(client, s, "modify", changes={"proposed_action": "Sample lot NEW-7 and the water trough.", "follow_up_days": 5})
    assert r.status_code == 200, r.text
    m = r.json()["suggestion"]
    assert m["status"] == "open" and m["version"] == 2 and m["proposed_action"] == "Sample lot NEW-7 and the water trough." and m["follow_up_days"] == 5
    assert _decide(client, s, "accept").status_code == 409  # seen at version 1
    for bad in ({"workflow": {"route": "/finance"}}, {"status": "closed"}, {"follow_up_days": 0}, {"responsible_role": "owner"}):
        assert _decide(client, m, "modify", changes=bad).status_code == 422, bad
    assert _decide(client, m, "modify", changes={}).status_code == 422


def test_a_rejection_is_not_raised_again_and_a_finding_that_is_gone_expires(client, suggested):
    db, _ = suggested
    s = _one(client, "milk_drop_check", CLOVER)
    assert _decide(client, s, "reject", note="She was moved pens; known").status_code == 200
    out = client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client)).json()
    assert out["created"] == 0 and [x for x in _list(client) if x["subject_id"] == CLOVER and x["kind"] == "milk_drop_check"] == []
    # Luna's milk comes back: her open check is expired, with its history.
    db.execute(delete(models.MilkRecord).where(models.MilkRecord.animal_id == LUNA))
    db.commit()
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(1, 18)})
    out = client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client)).json()
    assert out["expired"] >= 1
    gone = db.scalar(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.kind == "milk_drop_check",
                                                            im.IntelligenceSuggestion.subject_id == LUNA))
    assert gone.status == "expired"


def test_only_the_veterinarian_accepts_a_vet_review(client, suggested):
    _db, _ = suggested
    s = _one(client, "vet_review", LUNA)
    r = _decide(client, s, "accept")
    assert r.status_code == 403 and "veterinarian" in r.json()["detail"]
    assert _decide(client, s, "reject").status_code == 403
    # The manager may still add a note or change the action; the vet decides.
    assert _decide(client, s, "modify", note="Vet due Tuesday").status_code == 200
    mine = _list(client, VET)
    assert [x["kind"] for x in mine] == ["vet_review"]  # the vet sees the veterinary ones only (no stock, crops or money)
    r = _decide(client, mine[0], "accept", email=VET, ref="vet-accept-luna")
    assert r.status_code == 200, r.text
    assert r.json()["handoff"]["workflow"]["route"] == "/health/cases/new"
    # A worker decides nothing and sees no suggestions.
    wl = client.get(f"{API}/intelligence/suggestions", headers=auth_headers(client, WORKER))
    assert wl.status_code == 403 or wl.json()["suggestions"] == []
    w = client.post(f"{API}/intelligence/suggestions/{_one(client, 'herd_shared_cause')['id']}/decision", headers=auth_headers(client, WORKER),
                    json={"action": "accept", "expected_version": 1})
    assert w.status_code in (403, 404)


def test_the_outcome_is_measured_from_the_records_at_follow_up(client, suggested):
    db, _ = suggested
    luna = _one(client, "milk_drop_check", LUNA)
    vet = _one(client, "vet_review", LUNA, email=VET)
    assert _decide(client, luna, "accept").status_code == 200
    assert _decide(client, vet, "accept", email=VET).status_code == 200
    db.expire_all()
    for row in db.scalars(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.status == "accepted")):
        row.follow_up_at = now() - timedelta(minutes=1)
    db.commit()
    # Her milk recovered; no health case was opened.
    db.execute(delete(models.MilkRecord).where(models.MilkRecord.animal_id == LUNA, models.MilkRecord.recorded_at >= _at(db, 3, 0)))
    db.commit()
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(1, 4)})
    before = _farm_records(db)
    out = svc.measure_due(db, FARM)
    db.commit()
    assert out == {"measured": 2}
    assert _farm_records(db) == before
    got = {s.kind: s for s in db.scalars(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.status == "closed"))}
    assert got["milk_drop_check"].outcome == "improved" and got["milk_drop_check"].outcome_detail["now"] == 24.0
    assert got["vet_review"].outcome == "workflow_not_followed"
    # A follow-up that did not work out is raised once in the priorities.
    feed = client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]
    assert [i for i in feed if i["source_type"] == "ai_suggestion_follow_up"] and all(
        i["source_id"] == got["vet_review"].id for i in feed if i["source_type"] == "ai_suggestion_follow_up")


def test_a_health_case_opened_after_accepting_counts_as_the_workflow_followed(client, suggested):
    db, _ = suggested
    vet = _one(client, "vet_review", LUNA, email=VET)
    assert _decide(client, vet, "accept", email=VET).status_code == 200
    db.add(hm.HealthCase(id=new_id(), farm_id=FARM, animal_id=LUNA, case_code="HC-FOLLOW", opened_at=now(), status="open"))
    db.commit()
    row = db.get(im.IntelligenceSuggestion, vet["id"])
    db.refresh(row)
    row.follow_up_at = now() - timedelta(minutes=1)
    db.commit()
    svc.measure_due(db, FARM)
    db.commit()
    db.refresh(row)
    assert row.outcome == "workflow_followed" and row.outcome_detail["health_cases"] == ["HC-FOLLOW"]


def test_priorities_raise_each_finding_once(client, suggested):
    _db, _ = suggested
    feed = client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]
    ai = [i for i in feed if i["source_type"] == "ai_suggestion"]
    assert sorted(i["metadata"]["kind"] for i in ai if i["metadata"]["kind"] in LIVESTOCK) == ["herd_shared_cause", "vet_review"]
    # Luna's milk drop is one item; her vet review joins it as one situation, not a second alarm about the drop.
    drops = [i for i in feed if i["source_type"] == "milk_drop" and i["entity_id"] == LUNA]
    assert len(drops) == 1
    vet = next(i for i in ai if i["metadata"]["kind"] == "vet_review")
    assert vet["entity_id"] == LUNA and "Suggested, not done" in vet["description"]


def test_a_failed_lot_leads_one_investigation_raised_once_with_its_lab_result(client, suggested_with_lab):
    _db, _ = suggested_with_lab
    lot = _one(client, "lot_exposure_check")
    assert sorted(r["kind"] for r in lot["related"]) == ["herd_shared_cause", "milk_drop_check", "milk_drop_check"]
    assert not [s for s in _livestock(client) if s["kind"] in ("milk_drop_check", "herd_shared_cause")]  # folded, not repeated
    vet = _one(client, "vet_review", LUNA)  # the vet's own decision stays separate, linked to the lot
    assert [r["kind"] for r in vet["related"]] == ["lot_exposure_check"]
    feed = client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]
    raised = [i for i in feed if i["source_type"] == "ai_suggestion" and i["metadata"]["kind"] == "lot_exposure_check"]
    assert len(raised) == 1 and raised[0]["entity_type"] == "feed_lot"
    lab = [i for i in feed if i["source_type"] == "lab_result" and i["entity_id"] == raised[0]["entity_id"]]
    assert lab, "the lot's lab result is in the priorities"
    # One situation about the lot: its lab result and its investigation.
    assert lab[0]["metadata"]["situation"]["id"] == raised[0]["metadata"]["situation"]["id"]


def test_the_suggestion_writer_refuses_any_farm_record(db_session):
    db, _ = db_session
    luna = db.get(models.Animal, LUNA)
    with pytest.raises(ReadOnlyViolation):
        with audit_scope(db, svc.WRITES):
            luna.name = "Renamed by AI"
            db.flush()
    db.rollback()
    with pytest.raises(ReadOnlyViolation):
        with audit_scope(db, svc.WRITES):
            db.add(models.MilkRecord(id=new_id(), animal_id=LUNA, session="morning", liters=99.0, destination="stored",
                                     recorded_at=now(), recorded_by="user-worker-1"))
            db.flush()
    db.rollback()
    # After the block the session is a normal session again (a scheduler run goes on to its other jobs).
    luna = db.get(models.Animal, LUNA)
    luna.notes = (luna.notes or "") + " "
    db.flush()
    db.rollback()


def test_the_question_pipeline_cannot_write_a_suggestion(db_session):
    db, _ = db_session
    audit_only(db, ask.AUDIT_TYPES)
    db.add(im.IntelligenceSuggestion(farm_id=FARM, fingerprint="x", kind="vet_review", source_key="x", subject_type="animal", subject_id=LUNA,
                                     issue="injected", proposed_action="x", expected_outcome="x", responsible_role="vet"))
    with pytest.raises(ReadOnlyViolation):
        db.flush()
    db.rollback()
