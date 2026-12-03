"""The morning command center: Today's Priorities sees what the farm's
records say needs a person today, and remembers what was done about it.

    milk held for review, an approval waiting, a pregnancy check due, a
      birth due in two days and the dry-off it needed, a tractor's service
      overdue, a health case open for ten days
    → each one an item of the feed, opening its record, for those whose
      module it is
    → done, snoozed or dismissed (with a reason, by someone with the
      approval right); hidden while it lasts, back when the condition outlives
      it, marked as such
    → the outcome read from the records: resolved when the condition is gone
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import select

from app.domain import approval_models as am
from app.domain import command_models as cm
from app.domain import health_models as hm
from app.domain import models
from app.domain import reproduction_models as rm
from app.repositories.base import new_id
from tests.conftest import auth_headers

API = "/api/v1"
MANAGER = "rami@origami.farm"
WORKER = "karim.worker@origami.farm"
ACCOUNTANT = "nadine.acct@origami.farm"


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _feed(client, email=MANAGER, **params) -> list[dict]:
    r = client.get(f"{API}/priorities", headers=auth_headers(client, email), params={"limit": 500, **params})
    assert r.status_code == 200, r.text
    return r.json()["priorities"]


def _item(items, source_type, source_id=None, entity_id=None):
    return next((i for i in items if i["source_type"] == source_type and (source_id is None or i["source_id"] == source_id)
                 and (entity_id is None or i["entity_id"] == entity_id)), None)


def _act(client, item_id, email=MANAGER, **body):
    return client.post(f"{API}/priorities/{item_id}/actions", headers=auth_headers(client, email), json=body)


def _held_milk(db, animal_id="cow-744", liters=11.0):
    db.add(models.MilkRecord(id=new_id(), animal_id=animal_id, session="morning", liters=liters, destination="stored", recorded_at=_now() - timedelta(hours=3),
                             recorded_by="user-worker-1", release_status="held", withdrawal_check="withdrawal"))
    db.commit()


class TestWhatTheFeedNowSees:
    def test_held_milk_is_an_item_until_it_is_released(self, client, db_session):
        db, _ = db_session
        _held_milk(db)
        item = _item(_feed(client), "held_milk", "cow-744")
        assert item and item["priority"] == "high" and item["entity_type"] == "animal" and item["entity_id"] == "cow-744"
        assert "Bella" in item["title"] and "11.0 L" in item["description"]
        for rec in db.scalars(select(models.MilkRecord).where(models.MilkRecord.release_status == "held")):
            rec.release_status = "released"
        db.commit()
        assert _item(_feed(client), "held_milk", "cow-744") is None

    def test_an_approval_waiting_is_the_manager_s_item(self, client, db_session):
        db, _ = db_session
        req = am.ApprovalRequest(id=new_id(), farm_id="farm-origami", kind="milk_correction", module_code="milk_production", status="pending",
                                 subject_type="animal", subject_id="cow-744", summary="Correct Bella's morning milk 14 L → 12 L",
                                 requested_by="user-worker-1", payload={})
        db.add(req)
        db.commit()
        item = _item(_feed(client), "approval_request", req.id)
        assert item and item["entity_type"] == "approval_request" and "14 L → 12 L" in item["title"]

    def test_reproduction_dates_become_work(self, client, db_session):
        db, _ = db_session
        # Luna served 35 days ago, never checked: a pregnancy check is due.
        r = client.post(f"{API}/animals/cow-214/breedings", headers=auth_headers(client),
                        json={"event_type": "ARTIFICIAL_INSEMINATION", "occurred_at": (_now() - timedelta(days=35)).isoformat()})
        assert r.status_code == 201, r.text
        assert _item(_feed(client), "pregnancy_check_due", r.json()["breeding"]["id"], entity_id="cow-214")
        # Clover, in milk, expected to calve in two days: the birth is urgent and the dry-off is overdue.
        # Days to due are calendar days, so the due date is two dates ahead (not now + 54 h, which is a third
        # date when the test runs after 18:00 UTC).
        ep = rm.PregnancyEpisode(id=new_id(), farm_id="farm-origami", animal_id="cow-clover", status="active",
                                 estimated_conception_at=_now() - timedelta(days=278), expected_due_date=(_now() + timedelta(days=2)).replace(hour=12, minute=0), source="test")
        db.add(ep)
        db.commit()
        feed = _feed(client)
        birth = _item(feed, "birth_due", ep.id)
        assert birth and birth["priority"] == "high" and birth["entity_id"] == "cow-clover" and "in 2 day(s)" in birth["title"]
        dry = _item(feed, "dry_off_due", "cow-clover")
        assert dry and dry["priority"] == "high"

    def test_overdue_maintenance_and_a_stale_health_case(self, client, db_session):
        db, _ = db_session
        h = auth_headers(client)
        asset = client.post(f"{API}/assets", headers=h, json={"name": "Milking machine", "asset_type": "milking_machine"}).json()
        plan = client.post(f"{API}/maintenance/plans", headers=h, json={"asset_id": asset["id"], "title": "Change the liners", "plan_type": "calendar",
                                                                         "interval_days": 30, "last_done_at": (_now() - timedelta(days=40)).isoformat()})
        assert plan.status_code == 201, plan.text
        item = _item(_feed(client), "maintenance_plan", plan.json()["id"])
        assert item and item["priority"] == "high" and item["entity_type"] == "farm_asset" and "Milking machine" in item["title"]
        case = hm.HealthCase(id=new_id(), farm_id="farm-origami", animal_id="cow-744", case_code="HC-STALE", opened_at=_now() - timedelta(days=10),
                             status="open", primary_problem_code="lameness")
        db.add(case)
        db.commit()
        item = _item(_feed(client), "health_case_review", case.id)
        assert item and item["entity_type"] == "health_case" and "10 days" in item["title"] and "lameness" in item["description"]

    def test_each_person_sees_their_modules_only(self, client, db_session):
        db, _ = db_session
        _held_milk(db)
        # The accountant has no milk module: the held milk is not theirs.
        assert _item(_feed(client, ACCOUNTANT), "held_milk", "cow-744") is None


class TestActingOnAnItem:
    def test_done_hides_it_and_it_comes_back_if_nothing_changed(self, client, db_session):
        db, _ = db_session
        _held_milk(db)
        item = _item(_feed(client), "held_milk", "cow-744")
        r = _act(client, item["id"], action="done", note="Vet called, waiting for the test")
        assert r.status_code == 201, r.text
        again = _act(client, item["id"], action="done", note="Vet called, waiting for the test")
        assert again.json()["id"] == r.json()["id"]  # a retried tap is one action
        assert _item(_feed(client), "held_milk", "cow-744") is None
        handled = client.get(f"{API}/priorities/handled", headers=auth_headers(client)).json()
        mine = next(h for h in handled if h["item_id"] == item["id"])
        assert mine["action"] == "done" and mine["outcome"] == "still_open" and mine["acted_by_name"]
        # A day later the milk is still held: the item is back, saying it was handled.
        row = db.scalar(select(cm.PriorityAction).where(cm.PriorityAction.item_key == item["id"]))
        row.hidden_until = _now() - timedelta(minutes=1)
        db.commit()
        back = _item(_feed(client), "held_milk", "cow-744")
        assert back and back["metadata"]["handled"]["action"] == "done" and back["metadata"]["handled"]["still_open_after_action"] is True
        # Released: the outcome is resolved.
        for rec in db.scalars(select(models.MilkRecord).where(models.MilkRecord.release_status == "held")):
            rec.release_status = "released"
        db.commit()
        handled = client.get(f"{API}/priorities/handled", headers=auth_headers(client)).json()
        assert next(h for h in handled if h["item_id"] == item["id"])["outcome"] == "resolved"

    def test_snooze_and_include_handled(self, client, db_session):
        db, _ = db_session
        _held_milk(db)
        item = _item(_feed(client), "held_milk", "cow-744")
        assert _act(client, item["id"], action="snoozed", snooze_hours=0).status_code == 422
        r = _act(client, item["id"], action="snoozed", snooze_hours=4)
        assert r.status_code == 201
        assert _item(_feed(client), "held_milk", "cow-744") is None
        shown = _item(_feed(client, include_handled=True), "held_milk", "cow-744")
        assert shown and shown["metadata"]["handled"]["action"] == "snoozed"

    def test_dismissing_needs_a_reason_and_the_approval_right(self, client, db_session):
        db, _ = db_session
        _held_milk(db)
        item = _item(_feed(client), "held_milk", "cow-744")
        assert _act(client, item["id"], action="dismissed").status_code == 422
        assert _act(client, item["id"], WORKER, action="dismissed", note="not mine").status_code == 403
        assert _act(client, item["id"], action="dismissed", note="Discarded by hand, records corrected").status_code == 201
        assert _act(client, item["id"], action="pray").status_code in (404, 422)
        audit = db.scalar(select(models.AuditLog).where(models.AuditLog.action == "priority_dismissed"))
        assert audit and "Bella" in audit.summary
        assert db.scalar(select(models.Event).where(models.Event.event_type == "priority_dismissed"))

    def test_an_item_that_is_not_yours_or_gone_cannot_be_acted_on(self, client, db_session):
        db, _ = db_session
        _held_milk(db)
        item = _item(_feed(client), "held_milk", "cow-744")
        assert _act(client, item["id"], ACCOUNTANT, action="done").status_code == 404
        assert _act(client, "held_milk:no-such-cow", action="done").status_code == 404
