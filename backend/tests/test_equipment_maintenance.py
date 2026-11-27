"""Equipment preventive maintenance (master prompt Package 9;
database/ASSET-MAINTENANCE-SCHEMA.md, Pass 6C §3–§7).

    a tractor and its engine-hour meter → an oil change every 250 hours or
    180 days, whichever comes first → the readings make it due soon, then
    due (the managers hear of it once) → a work order from the plan: out of
    service, started, oil and a filter out of the stock, the labour of the
    farm's mechanic and of an outside one → completed: downtime, the next
    due from the meter at completion, back in service, the cost on record

Parts are inventory: they leave stock by their own movements, never more
than there is, and a work order keeps no stock of its own.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.domain import models
from app.domain import platform_models as plm
from app.repositories.base import new_id
from tests.conftest import auth_headers

API = "/api/v1"
WORKER = "karim.worker@origami.farm"
ACCOUNTANT = "nadine.acct@origami.farm"


def _h(client, email="rami@origami.farm", **extra):
    return {**auth_headers(client, email), **extra}


def _ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()


@pytest.fixture()
def tractor(client, db_session):
    session, _ = db_session
    r = client.post(f"{API}/assets", headers=_h(client), json={"name": "Tractor MF 375", "asset_type": "tractor", "manufacturer": "Massey Ferguson"})
    assert r.status_code == 201, r.text
    asset = r.json()
    r = client.post(f"{API}/assets/{asset['id']}/meters", headers=_h(client), json={"meter_type": "engine_hours", "unit": "h"})
    assert r.status_code == 201, r.text
    meter = r.json()
    r = client.post(f"{API}/meters/{meter['id']}/readings", headers=_h(client), json={"reading_value": 1200, "measured_at": _ago(10)})
    assert r.status_code == 201, r.text
    oil = models.InventoryItem(id=new_id(), farm_id="farm-origami", name="Engine oil 15W-40", category="spare_part", unit="L", current_qty=40, unit_cost=6.0)
    flt = models.InventoryItem(id=new_id(), farm_id="farm-origami", name="Oil filter MF", category="spare_part", unit="piece", current_qty=3, unit_cost=25.0)
    session.add_all([oil, flt])
    session.commit()
    return {"asset": asset, "meter": meter, "oil": oil.id, "filter": flt.id}


def _plan(client, t, **extra):
    body = {"asset_id": t["asset"]["id"], "title": "Oil and filter change", "plan_type": "combined", "interval_days": 180, "meter_id": t["meter"]["id"],
            "interval_meter_quantity": 250, **extra}
    return client.post(f"{API}/maintenance/plans", headers=_h(client), json=body)


def _read(client, t, value, days_ago=0.0, email="rami@origami.farm"):
    return client.post(f"{API}/meters/{t['meter']['id']}/readings", headers=_h(client, email),
                       json={"reading_value": value, "measured_at": _ago(days_ago)})


def _due(client, plan_id):
    rows = client.get(f"{API}/maintenance/due", headers=_h(client)).json()
    return next(r for r in rows if r["plan_id"] == plan_id)


class TestTheAcceptanceScenario:
    def test_a_tractor_s_oil_change_from_the_meter_to_the_next_due(self, client, db_session, tractor):
        session, _ = db_session
        t = tractor
        r = _plan(client, t)
        assert r.status_code == 201, r.text
        plan = r.json()
        # Whichever comes first: 1,200 h + 250 = 1,450 h, or 180 days from now.
        assert plan["next_due_meter"] == 1450
        assert _due(client, plan["id"])["status"] == "ok"

        assert _read(client, t, 1300, 5).status_code == 201
        assert _read(client, t, 1440, 3).json()["plans"][0]["status"] == "soon"  # within 10% of the interval
        r = _read(client, t, 1455, 1)
        assert r.status_code == 201 and r.json()["plans"][0]["status"] == "due", r.text
        due = _due(client, plan["id"])
        assert due["status"] == "due" and due["meter_over"] == 5
        # The managers hear of it once, not at every reading after.
        _read(client, t, 1457, 0.5)
        notes = session.scalars(select(models.Notification).where(models.Notification.notification_type == "maintenance_due")).all()
        assert notes and len({n.user_id for n in notes}) == len(notes)

        # A reading lower than the last is refused (the meter only goes up).
        low = _read(client, t, 1400, 0.2)
        assert low.status_code == 422 and "lower" in low.json()["detail"]

        # The work order from the plan: out of service while it is done.
        r = client.post(f"{API}/maintenance/work-orders", headers=_h(client), json={
            "asset_id": t["asset"]["id"], "maintenance_plan_id": plan["id"], "work_type": "preventive", "priority": "high",
            "take_out_of_service": True})
        assert r.status_code == 201, r.text
        wo = r.json()
        assert wo["work_order_no"] == "WO-000001" and wo["status"] == "open"
        session.expire_all()
        assert session.get(plm.FarmAsset, t["asset"]["id"]).status == "out_of_service"
        assert client.post(f"{API}/maintenance/work-orders/{wo['id']}/start", headers=_h(client), json={}).json()["status"] == "in_progress"

        # Parts out of the stock, by their own movements, at their cost.
        r = client.post(f"{API}/maintenance/work-orders/{wo['id']}/parts", headers=_h(client), json={"inventory_item_id": t["oil"], "quantity": 15})
        assert r.status_code == 201, r.text
        assert client.post(f"{API}/maintenance/work-orders/{wo['id']}/parts", headers=_h(client),
                           json={"inventory_item_id": t["filter"], "quantity": 1}).status_code == 201
        session.expire_all()
        assert session.get(models.InventoryItem, t["oil"]).current_qty == 25
        assert session.get(models.InventoryItem, t["filter"]).current_qty == 2
        outs = session.scalars(select(models.InventoryTransaction).where(models.InventoryTransaction.reason == "maintenance")).all()
        assert sorted(o.quantity for o in outs) == [1, 15] and all(o.linked_entity_type == "maintenance_work_order" for o in outs)
        # Labour: the farm's mechanic, and an outside one.
        for body in ({"user_id": "user-worker-1", "hours": 2, "cost_amount": 20}, {"external_provider": "Abu Fadi garage", "hours": 1, "cost_amount": 30}):
            assert client.post(f"{API}/maintenance/work-orders/{wo['id']}/labour", headers=_h(client), json=body).status_code == 201

        # Completed: downtime, the meter at completion sets the next due; back in service.
        r = client.post(f"{API}/maintenance/work-orders/{wo['id']}/complete", headers=_h(client), json={
            "resolution_notes": "Oil and filter changed", "downtime_minutes": 180, "meter_reading": 1458})
        assert r.status_code == 200, r.text
        done = r.json()
        assert done["status"] == "completed" and done["costs"] == {"parts": 115.0, "labour": 50.0, "total": 165.0, "unpriced": []}
        session.expire_all()
        assert session.get(plm.FarmAsset, t["asset"]["id"]).status == "active"
        due = _due(client, plan["id"])
        assert due["status"] == "ok" and due["next_due_meter"] == 1708
        assert datetime.fromisoformat(due["next_due_date"]) > datetime.now(timezone.utc) + timedelta(days=179)

        # The asset's history: the work, its cost, its downtime.
        h = client.get(f"{API}/assets/{t['asset']['id']}/maintenance", headers=_h(client)).json()
        assert h["totals"] == {"work_orders": 1, "cost": 165.0, "downtime_minutes": 180}
        assert h["meters"][0]["latest"] == 1458
        assert client.post(f"{API}/maintenance/work-orders/{wo['id']}/complete", headers=_h(client), json={}).status_code == 409

    def test_a_calendar_plan_is_overdue_by_its_date(self, client, tractor):
        r = client.post(f"{API}/maintenance/plans", headers=_h(client), json={
            "asset_id": tractor["asset"]["id"], "title": "Safety inspection", "plan_type": "calendar", "interval_days": 365, "last_done_at": _ago(370)})
        assert r.status_code == 201, r.text
        d = _due(client, r.json()["id"])
        assert d["status"] == "overdue" and d["days_over"] >= 5


class TestRefusals:
    def test_more_parts_than_in_stock_are_refused_and_nothing_moves(self, client, db_session, tractor):
        session, _ = db_session
        wo = client.post(f"{API}/maintenance/work-orders", headers=_h(client), json={"asset_id": tractor["asset"]["id"], "work_type": "corrective",
                                                                                     "problem_description": "Hydraulic leak"}).json()
        r = client.post(f"{API}/maintenance/work-orders/{wo['id']}/parts", headers=_h(client), json={"inventory_item_id": tractor["filter"], "quantity": 5})
        assert r.status_code == 409 and "Not enough" in r.json()["detail"], r.text
        session.expire_all()
        assert session.get(models.InventoryItem, tractor["filter"]).current_qty == 3

    def test_feed_medicine_or_produce_are_not_spare_parts(self, client, db_session, tractor):
        session, _ = db_session
        wo = client.post(f"{API}/maintenance/work-orders", headers=_h(client), json={"asset_id": tractor["asset"]["id"], "work_type": "corrective"}).json()
        hay = models.InventoryItem(id=new_id(), farm_id="farm-origami", name="Hay bale", category="feed", unit="kg", current_qty=100)
        session.add(hay)
        session.commit()
        r = client.post(f"{API}/maintenance/work-orders/{wo['id']}/parts", headers=_h(client), json={"inventory_item_id": hay.id, "quantity": 1})
        assert r.status_code == 422, r.text
        offered = {p["name"] for p in client.get(f"{API}/maintenance/parts", headers=_h(client)).json()}
        assert {"Engine oil 15W-40", "Oil filter MF"} <= offered and "Hay bale" not in offered

    def test_a_repair_cancelled_returns_the_asset_to_service_and_keeps_its_record(self, client, db_session, tractor):
        session, _ = db_session
        wo = client.post(f"{API}/maintenance/work-orders", headers=_h(client), json={
            "asset_id": tractor["asset"]["id"], "work_type": "corrective", "priority": "urgent", "take_out_of_service": True}).json()
        assert client.post(f"{API}/maintenance/work-orders/{wo['id']}/cancel", headers=_h(client), json={}).status_code == 422
        r = client.post(f"{API}/maintenance/work-orders/{wo['id']}/cancel", headers=_h(client), json={"reason": "false alarm"})
        assert r.status_code == 200 and r.json()["status"] == "cancelled" and r.json()["cancel_reason"] == "false alarm"
        session.expire_all()
        assert session.get(plm.FarmAsset, tractor["asset"]["id"]).status == "active"
        r = client.post(f"{API}/maintenance/work-orders/{wo['id']}/parts", headers=_h(client), json={"inventory_item_id": tractor["oil"], "quantity": 1})
        assert r.status_code == 409

    def test_a_reading_entered_offline_keeps_its_time_and_must_fit_between_its_neighbours(self, client, tractor):
        assert _read(client, tractor, 1300, 2).status_code == 201
        # An older reading synced late fits between 1,200 (10 days ago) and 1,300 (2 days ago).
        late = _read(client, tractor, 1250, 6)
        assert late.status_code == 201 and late.json()["measured_at"].startswith(_ago(6)[:10])
        assert _read(client, tractor, 1350, 7).status_code == 422  # more than a later reading
        # A meter that rolled over counts on from its rollover value.
        # A five-digit km counter goes back to zero at 100,000.
        r = client.post(f"{API}/assets/{tractor['asset']['id']}/meters", headers=_h(client), json={"meter_type": "km", "unit": "km", "rollover_value": 100000})
        km = r.json()
        assert client.post(f"{API}/meters/{km['id']}/readings", headers=_h(client), json={"reading_value": 99990, "measured_at": _ago(2)}).status_code == 201
        r = client.post(f"{API}/meters/{km['id']}/readings", headers=_h(client), json={"reading_value": 15, "measured_at": _ago(1), "rolled_over": True})
        assert r.status_code == 201 and r.json()["cumulative_value"] == 100015


class TestCorrectionsCostsAndAssignment:
    def test_a_part_recorded_by_mistake_goes_back_to_stock_once(self, client, db_session, tractor):
        session, _ = db_session
        wo = client.post(f"{API}/maintenance/work-orders", headers=_h(client), json={"asset_id": tractor["asset"]["id"], "work_type": "corrective"}).json()
        part = client.post(f"{API}/maintenance/work-orders/{wo['id']}/parts", headers=_h(client),
                           json={"inventory_item_id": tractor["filter"], "quantity": 1}).json()["parts"][0]
        session.expire_all()
        assert session.get(models.InventoryItem, tractor["filter"]).current_qty == 2
        back = f"{API}/maintenance/work-orders/{wo['id']}/parts/{part['id']}/return"
        assert client.post(back, headers=_h(client), json={}).status_code == 422
        r = client.post(back, headers=_h(client), json={"reason": "the wrong filter"})
        assert r.status_code == 200, r.text
        assert r.json()["parts"][0]["status"] == "returned" and r.json()["costs"]["parts"] == 0
        session.expire_all()
        assert session.get(models.InventoryItem, tractor["filter"]).current_qty == 3
        assert client.post(back, headers=_h(client), json={"reason": "again"}).status_code == 409
        moves = session.scalars(select(models.InventoryTransaction).where(models.InventoryTransaction.item_id == tractor["filter"],
                                                                           models.InventoryTransaction.linked_entity_id == wo["id"])).all()
        assert sorted((m.direction, m.reason) for m in moves) == [("in", "maintenance_return"), ("out", "maintenance")]

    def test_an_outside_mechanic_is_an_expense_once_and_the_farm_s_own_time_is_not(self, client, db_session, tractor):
        session, _ = db_session
        wo = client.post(f"{API}/maintenance/work-orders", headers=_h(client), json={"asset_id": tractor["asset"]["id"], "work_type": "corrective"}).json()
        key = {"Idempotency-Key": "garage-bill-1"}
        for _ in range(2):  # a retry of the same request
            r = client.post(f"{API}/maintenance/work-orders/{wo['id']}/labour", headers=_h(client, **key),
                            json={"external_provider": "Abu Fadi garage", "hours": 3, "cost_amount": 75})
            assert r.status_code == 201, r.text
        assert client.post(f"{API}/maintenance/work-orders/{wo['id']}/labour", headers=_h(client),
                           json={"user_id": "user-worker-1", "hours": 2, "cost_amount": 20}).status_code == 201
        expenses = session.scalars(select(models.Expense).where(models.Expense.linked_entity_type == "maintenance_labour")).all()
        assert len(expenses) == 1
        e = expenses[0]
        assert (e.category, e.amount, e.payment_status, e.supplier_label) == ("repairs", 75.0, "pending", "Abu Fadi garage")
        labour = client.get(f"{API}/maintenance/work-orders/{wo['id']}", headers=_h(client)).json()["labour"]
        assert [l["expense_id"] is not None for l in labour] == [True, False]
        # The work order's cost counts each charge once: 75 + 20.
        assert client.get(f"{API}/maintenance/work-orders/{wo['id']}", headers=_h(client)).json()["costs"]["labour"] == 95.0

    def test_the_manager_gives_the_work_to_someone_and_it_becomes_their_task(self, client, db_session, tractor):
        session, _ = db_session
        wo = client.post(f"{API}/maintenance/work-orders", headers=_h(client), json={
            "asset_id": tractor["asset"]["id"], "work_type": "corrective", "problem_description": "Hydraulic leak", "priority": "urgent"}).json()
        # Karim (a worker with stock rights for this test) cannot give work to anyone.
        assert client.post(f"{API}/maintenance/work-orders/{wo['id']}/assign", headers=_h(client, WORKER),
                           json={"user_id": "user-worker-1"}).status_code == 403
        r = client.post(f"{API}/maintenance/work-orders/{wo['id']}/assign", headers=_h(client), json={"user_id": "user-worker-1"})
        assert r.status_code == 200 and r.json()["assigned_to"] == "user-worker-1", r.text
        task = session.scalar(select(models.Task).where(models.Task.source_type == "maintenance_work_order", models.Task.source_id == wo["id"]))
        assert task is not None and task.assigned_to == "user-worker-1" and task.status == "open" and task.priority == "high"
        assert "Hydraulic leak" in task.title
        client.post(f"{API}/maintenance/work-orders/{wo['id']}/complete", headers=_h(client), json={"downtime_minutes": 45})
        session.expire_all()
        assert session.get(models.Task, task.id).status == "done"
        # Opening a work order already assigned is the manager's too.
        assert client.post(f"{API}/maintenance/work-orders", headers=_h(client, WORKER), json={
            "asset_id": tractor["asset"]["id"], "work_type": "corrective", "assigned_to": "user-worker-1"}).status_code == 403

    def test_pumps_sprinklers_greenhouse_and_solar_equipment_are_assets_too(self, client):
        for kind in ("crusher", "sprinkler", "greenhouse_equipment", "solar_inverter", "pump", "cooling_tank"):
            r = client.post(f"{API}/assets", headers=_h(client), json={"name": f"Our {kind}", "asset_type": kind})
            assert r.status_code == 201, (kind, r.text)


class TestWhoAndWhichFarm:
    def test_another_farm_sees_nothing_and_roles_are_checked(self, client, db_session, tractor):
        session, _ = db_session
        from app.core.security import hash_password

        plan = _plan(client, tractor).json()
        session.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
        session.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                                role="manager", language="en"))
        session.commit()
        other = _h(client, "m@other.farm")
        assert client.get(f"{API}/assets/{tractor['asset']['id']}/maintenance", headers=other).status_code == 404
        assert client.post(f"{API}/meters/{tractor['meter']['id']}/readings", headers=other, json={"reading_value": 5000}).status_code == 404
        assert all(r["plan_id"] != plan["id"] for r in client.get(f"{API}/maintenance/due", headers=other).json())
        # Nadine (accounts) opens no work order and sets no plan.
        assert client.post(f"{API}/maintenance/work-orders", headers=_h(client, ACCOUNTANT), json={"asset_id": tractor["asset"]["id"],
                                                                                                   "work_type": "corrective"}).status_code == 403
        assert _plan(client, tractor, title="x").status_code == 201  # the manager may
        r = client.post(f"{API}/maintenance/plans", headers=_h(client, ACCOUNTANT), json={"asset_id": tractor["asset"]["id"], "title": "x",
                                                                                          "plan_type": "calendar", "interval_days": 30})
        assert r.status_code == 403
