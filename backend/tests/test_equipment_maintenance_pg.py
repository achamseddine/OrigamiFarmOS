"""Equipment preventive maintenance (master prompt Package 9) on a real PostgreSQL 16.

The same tests as tests/test_equipment_maintenance.py — a tractor's oil
change from the meter to the next due, a calendar plan overdue, parts out
of the stock, a repair cancelled, readings synced late and rollovers, farm
isolation and roles — against the demo farm seeded in PostgreSQL, through
the API. And a real race: two work orders taking the last oil filter at the
same moment; the stock line's row lock lets one through and refuses the
other, so the stock never goes below zero.

Runs when FARMOS_TEST_POSTGRES_URL names a disposable PostgreSQL database;
each test works in a schema of its own, so parallel workers never meet.
"""
from __future__ import annotations

import os
import threading
import time
import uuid

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import normalize_database_url
from app.db.base import Base, get_db
from app.domain import maintenance_models as mm
from app.domain import models
from app.domain.registry import import_all
from app.main import app
from app.seed import seed_demo_data
from app.services import maintenance_service as mnt
from tests import test_equipment_maintenance as eq
from tests.test_equipment_maintenance import tractor  # noqa: F401 - the same fixture, on PostgreSQL

pytestmark = pytest.mark.skipif(not os.environ.get("FARMOS_TEST_POSTGRES_URL"), reason="needs FARMOS_TEST_POSTGRES_URL (PostgreSQL 16)")


@pytest.fixture()
def db_session():
    import_all()
    url = normalize_database_url(os.environ["FARMOS_TEST_POSTGRES_URL"])
    schema = f"maintenance_{uuid.uuid4().hex[:10]}"
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    admin.dispose()
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, pool_size=4)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = factory()
    seed_demo_data(session)
    session.commit()
    try:
        yield session, factory
    finally:
        session.close()
        engine.dispose()
        admin = create_engine(url)
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        admin.dispose()


@pytest.fixture()
def client(db_session):
    _session, factory = db_session

    def _override_get_db():
        db = factory()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    app.state.idempotency_session_factory = factory
    with TestClient(app) as c:
        yield c
    app.dependency_overrides.clear()
    app.state.idempotency_session_factory = None


class TestTheAcceptanceScenarioOnPostgres(eq.TestTheAcceptanceScenario):
    pass


class TestRefusalsOnPostgres(eq.TestRefusals):
    pass


class TestCorrectionsCostsAndAssignmentOnPostgres(eq.TestCorrectionsCostsAndAssignment):
    pass


class TestWhoAndWhichFarmOnPostgres(eq.TestWhoAndWhichFarm):
    pass


def test_two_work_orders_taking_the_last_filter_at_once_cannot_both(client, db_session, tractor):  # noqa: F811
    _, factory = db_session
    t = tractor
    with factory() as db:
        item = db.get(models.InventoryItem, t["filter"])
        item.current_qty = 1  # the last filter
        db.commit()
    wos = [client.post(f"{eq.API}/maintenance/work-orders", headers=eq._h(client), json={"asset_id": t["asset"]["id"], "work_type": "corrective",
                                                                                         "problem_description": f"Filter {n}"}).json()["id"]
           for n in (1, 2)]
    barrier = threading.Barrier(2)
    outcomes: list = []
    lock = threading.Lock()

    def take(wo_id: str) -> None:
        with factory() as db:
            try:
                user = db.scalar(select(models.User).where(models.User.email == "rami@origami.farm"))
                stale = db.get(models.InventoryItem, t["filter"])  # read before the race and held
                assert stale.current_qty == 1
                wo = mnt.get_work_order(db, wo_id, user.farm_id, lock=True)
                barrier.wait(timeout=10)
                mnt.add_part(db, user, wo, inventory_item_id=t["filter"], quantity=1)
                time.sleep(1.0)  # hold the transaction open while the other decides
                db.commit()
                result = ("ok", wo_id)
            except mnt.MaintenanceError as exc:
                db.rollback()
                result = ("refused", exc.message)
            except Exception as exc:  # noqa: BLE001 - a thread that dies fails the test with its reason
                db.rollback()
                result = ("error", repr(exc))
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=take, args=(w,)) for w in wos]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=30)
    assert sorted(o[0] for o in outcomes) == ["ok", "refused"], outcomes
    with factory() as db:
        assert db.get(models.InventoryItem, t["filter"]).current_qty == 0
        assert db.scalar(select(func.count(mm.MaintenancePart.id)).where(mm.MaintenancePart.inventory_item_id == t["filter"])) == 1


def test_two_people_returning_the_same_part_at_once_return_it_once(client, db_session, tractor):  # noqa: F811
    """A filter recorded by mistake, sent back to stock from two tablets at
    once: one return goes through, the other is told it is already back."""
    _, factory = db_session
    t = tractor
    wo_id = client.post(f"{eq.API}/maintenance/work-orders", headers=eq._h(client), json={"asset_id": t["asset"]["id"], "work_type": "corrective",
                                                                                          "problem_description": "Wrong filter"}).json()["id"]
    r = client.post(f"{eq.API}/maintenance/work-orders/{wo_id}/parts", headers=eq._h(client), json={"inventory_item_id": t["filter"], "quantity": 1})
    assert r.status_code in (200, 201), r.text
    part_id = r.json()["parts"][0]["id"]
    with factory() as db:
        before = db.get(models.InventoryItem, t["filter"]).current_qty
    barrier = threading.Barrier(2)
    outcomes: list = []
    lock = threading.Lock()

    def give_back() -> None:
        with factory() as db:
            try:
                user = db.scalar(select(models.User).where(models.User.email == "rami@origami.farm"))
                stale = db.get(mm.MaintenancePart, part_id)  # read before the race and held
                assert stale.status == "used"
                barrier.wait(timeout=10)
                wo = mnt.get_work_order(db, wo_id, user.farm_id, lock=True)
                mnt.return_part(db, user, wo, stale, reason="Recorded twice")
                time.sleep(1.0)  # hold the transaction open while the other decides
                db.commit()
                result = ("ok", None)
            except mnt.MaintenanceError as exc:
                db.rollback()
                result = ("refused", exc.message)
            except Exception as exc:  # noqa: BLE001 - a thread that dies fails the test with its reason
                db.rollback()
                result = ("error", repr(exc))
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=give_back) for _ in (1, 2)]
    for th in threads:
        th.start()
    for th in threads:
        th.join(timeout=30)
    assert sorted(o[0] for o in outcomes) == ["ok", "refused"], outcomes
    with factory() as db:
        assert db.get(models.InventoryItem, t["filter"]).current_qty == before + 1
        assert db.scalar(select(func.count(models.InventoryTransaction.id)).where(models.InventoryTransaction.reason == "maintenance_return")) == 1
