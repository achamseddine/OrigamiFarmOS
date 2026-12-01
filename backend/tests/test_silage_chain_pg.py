"""The corn silage chain (master prompt Package 8) on a real PostgreSQL 16.

The same tests as tests/test_silage_chain.py — the corn field to the dairy
herd through one ledger, the harvest posted once, costs carried from the
field, refusals, early opening, checks, farm isolation and roles — against
the demo farm seeded in PostgreSQL, through the API. And a real race: two
people ensiling the same last forage lot at the same moment; the lot's row
lock lets one through and refuses the other, so the forage is never ensiled
twice — and both naming the same new silage share one product instead of
the second failing on the farm's one-code-per-feed rule.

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
from app.domain import feed_models as fm
from app.domain import models
from app.domain import silage_models as sm
from app.domain.registry import import_all
from app.main import app
from app.seed import seed_demo_data
from app.services import silage_service as silage
from tests import test_silage_chain as chain
from tests.test_silage_chain import corn  # noqa: F401 - the same fixture, on PostgreSQL

pytestmark = pytest.mark.skipif(not os.environ.get("FARMOS_TEST_POSTGRES_URL"), reason="needs FARMOS_TEST_POSTGRES_URL (PostgreSQL 16)")


@pytest.fixture()
def db_session():
    import_all()
    url = normalize_database_url(os.environ["FARMOS_TEST_POSTGRES_URL"])
    schema = f"silage_{uuid.uuid4().hex[:10]}"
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


class TestTheSilageChainOnPostgres(chain.TestTheSilageChain):
    pass


class TestRefusalsOnPostgres(chain.TestRefusals):
    pass


class TestWhoAndWhichFarmOnPostgres(chain.TestWhoAndWhichFarm):
    pass


def test_two_people_ensiling_the_same_last_forage_at_once_cannot_both(client, db_session, corn):  # noqa: F811
    _, factory = db_session
    lot_id = chain._harvest(client, corn).json()["feed_lot"]["id"]  # 39,600 kg of chopped corn
    barrier = threading.Barrier(2)
    outcomes: list = []
    lock = threading.Lock()

    def ensile(name: str) -> None:
        with factory() as db:
            try:
                user = db.scalar(select(models.User).where(models.User.email == "rami@origami.farm"))
                stale = db.get(fm.FeedLot, lot_id)  # read before the race and held, as a request may hold it
                assert stale.quantity_on_hand == 39600
                barrier.wait(timeout=10)
                silage.ensile(db, user, inputs=[{"feed_lot_id": lot_id, "quantity": 30000}], new_silo_name=f"Bunker {name}",
                              output_product_name="Corn silage (farm)", output_quantity=29000)
                time.sleep(1.0)  # hold the transaction open while the other decides
                db.commit()
                result = ("ok", name)
            except silage.FeedError as exc:
                db.rollback()
                result = ("refused", exc.message)
            except Exception as exc:  # noqa: BLE001 - a thread that dies fails the test with its reason
                db.rollback()
                result = ("error", repr(exc))
        with lock:
            outcomes.append(result)

    threads = [threading.Thread(target=ensile, args=(n,)) for n in ("first", "second")]
    for t in threads:
        t.start()
    for t in threads:
        t.join(timeout=30)
    assert sorted(o[0] for o in outcomes) == ["ok", "refused"], outcomes
    with factory() as db:
        assert db.get(fm.FeedLot, lot_id).quantity_on_hand == 9600
        assert db.scalar(select(func.count(sm.PostHarvestTransformation.id))) == 1
        # Both named the same new silage at the same moment: one product, not a crash.
        assert db.scalar(select(func.count(fm.FeedProduct.id)).where(fm.FeedProduct.name == "Corn silage (farm)")) == 1
