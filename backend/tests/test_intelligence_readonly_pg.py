"""The read-only boundary of Origami Intelligence on a real PostgreSQL 16.

On PostgreSQL the read session is a READ ONLY transaction: the server
itself refuses an INSERT, UPDATE or DELETE ("cannot execute … in a
read-only transaction"), whatever the code above it does. The insights,
context panels and Ask gathering run there against the seeded demo farm;
any write on that path would fail these tests. Afterwards the pooled
connection writes normally for the farm's own work.

Runs when FARMOS_TEST_POSTGRES_URL names a disposable PostgreSQL database;
each test works in a schema of its own.
"""
from __future__ import annotations

import os
import uuid

import pytest
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import sessionmaker

from app.core.config import normalize_database_url
from app.core import permissions as perms
from app.db.base import Base
from app.domain import feed_models as fm
from app.domain import models
from app.domain.registry import import_all
from app.intelligence import ask as ask_svc
from app.intelligence import dairy as dairy_intel
from app.intelligence import feed as feed_intel
from app.intelligence import milk as milk_intel
from app.intelligence.readonly import ReadOnlyViolation, read_only_session
from app.seed import seed_demo_data
from app.services import signals_service
from tests.test_milk_investigation import LUNA, _fresh, _milk

pytestmark = pytest.mark.skipif(not os.environ.get("FARMOS_TEST_POSTGRES_URL"), reason="needs FARMOS_TEST_POSTGRES_URL (PostgreSQL 16)")
FARM = "farm-origami"


@pytest.fixture()
def pg():
    import_all()
    url = normalize_database_url(os.environ["FARMOS_TEST_POSTGRES_URL"])
    schema = f"ai_ro_{uuid.uuid4().hex[:10]}"
    admin = create_engine(url)
    with admin.begin() as conn:
        conn.execute(text(f"CREATE SCHEMA {schema}"))
    admin.dispose()
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"}, pool_size=2)
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    s = factory()
    seed_demo_data(s)
    s.commit()
    _fresh(s, LUNA)
    _milk(s, LUNA, {d: (12.0, 12.0) for d in range(4, 18)} | {d: (8.0, 8.0) for d in range(1, 4)})
    try:
        yield s, engine
    finally:
        s.close()
        engine.dispose()
        admin = create_engine(url)
        with admin.begin() as conn:
            conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        admin.dispose()


@pytest.mark.parametrize("sql", ["UPDATE animals SET name = 'x'", "DELETE FROM milk_records",
                                 "INSERT INTO audit_log (id, farm_id, user_id, action, entity_type, entity_id) "
                                 "VALUES ('a', 'farm-origami', 'user-manager-1', 'x', 'x', 'x')"])
def test_postgresql_refuses_writes_in_the_read_session(pg, sql):
    db, engine = pg
    milk = db.scalar(select(func.count(models.MilkRecord.id)))
    with read_only_session(engine) as ro, pytest.raises(DBAPIError, match="read-only transaction"):
        ro.execute(text(sql))
    db.expire_all()
    assert db.scalar(select(func.count(models.MilkRecord.id))) == milk > 0
    assert db.get(models.Animal, LUNA).name != "x"


def test_the_orm_guard_holds_on_postgresql_too(pg):
    _db, engine = pg
    with read_only_session(engine) as ro:
        ro.get(models.Animal, LUNA).name = "x"
        with pytest.raises(ReadOnlyViolation):
            ro.flush()


def test_every_intelligence_read_runs_in_a_read_only_transaction(pg):
    """Insights, signals and Ask's gathering on the seeded farm: none of them tries to write."""
    _db, engine = pg
    full = {m: {perms.VIEW: True, perms.APPROVE: True} for m in (perms.MILK_PRODUCTION, perms.FEED_NUTRITION, perms.ANIMALS,
                                                                    perms.ANIMAL_HEALTH, perms.AI_INTELLIGENCE)}
    with read_only_session(engine) as ro:
        assert ro.scalar(text("SHOW transaction_read_only")) == "on"
        herd = milk_intel.herd_insights(ro, FARM)
        feed = feed_intel.insights(ro, FARM)
        dairy = dairy_intel.insights(ro, FARM)
        active = ro.scalar(select(fm.FeedFormulaVersion.id).where(fm.FeedFormulaVersion.status == "active").limit(1))
        what_if = dairy_intel.scenario(ro, FARM, active, prices={"fp-barley": 0.2}, substitute={"fp-dairy-concentrate": "fp-goat-mix"})
        signals_service.collect_signals(ro, FARM)
        signals_service.open_task_signals(ro, FARM)
        routed = ask_svc.route(ro, FARM, "Why did Luna's milk drop, what does the feed cost and what is our margin?", None, None)
        found, _withheld = ask_svc.gather(ro, FARM, full, routed)
    assert any(LUNA in str(i.to_dict()) for i in found)
    assert isinstance(herd, list) and isinstance(feed, list) and isinstance(dairy, list)
    assert what_if["writes"] == "none" and what_if["cost_per_kg_now"] is not None


def test_the_connection_writes_again_after_the_read_session(pg):
    db, engine = pg
    for _ in range(3):
        with read_only_session(engine) as ro:
            ro.scalar(select(func.count(models.Animal.id)))
    w = sessionmaker(bind=engine)()
    try:
        assert w.scalar(text("SHOW transaction_read_only")) == "off"
        w.get(models.Animal, LUNA).name = "Luna II"
        w.commit()
    finally:
        w.close()
    db.expire_all()
    assert db.get(models.Animal, LUNA).name == "Luna II"


# --- v0.8.31 ----------------------------------------------------------------------------------------------------


def test_the_what_if_refuses_bad_input_inside_the_read_only_transaction(pg):
    """The what-if's checks (prices, feeds, the feed-usage policy) all run in the read-only session on PostgreSQL."""
    _db, engine = pg
    with read_only_session(engine) as ro:
        active = ro.scalar(select(fm.FeedFormulaVersion.id).where(fm.FeedFormulaVersion.status == "active").limit(1))
        for prices in ({"fp-barley": "nan"}, {"fp-barley": "inf"}, {"fp-barley": "-1"}, {"fp-barley": "5000"}):
            with pytest.raises(dairy_intel.ScenarioError):
                dairy_intel.scenario(ro, FARM, active, prices=prices)
        with pytest.raises(dairy_intel.ScenarioError) as e:
            dairy_intel.scenario(ro, FARM, active, prices={"fp-nowhere": "0.2"})
        assert e.value.status == 404
        ok = dairy_intel.scenario(ro, FARM, active, prices={"fp-barley": "0.2"})
        assert ro.scalar(text("SHOW transaction_read_only")) == "on"
    assert ok["comparison"] == "cost_only" and ok["approved_for_use"] is False and ok["quality"] in ("verified", "provisional", "unavailable")


def test_the_herd_litres_are_recounted_in_sql_on_postgresql(pg):
    _db, engine = pg
    from app.intelligence.verify import verify

    with read_only_session(engine) as ro:
        shown = verify(ro, FARM, dairy_intel.insights(ro, FARM))  # as the API shows them
        found = [f for i in shown for f in i.to_dict()["facts"] if "L recorded" in f["statement"]]
    assert found and all(f["verified"] == "recounted" for f in found)


def test_two_managers_saving_the_first_milking_schedule_at_once_make_one(pg):
    """The farm row is locked: two first schedules from the same day cannot both be inserted (409 for the second)."""
    import threading
    from datetime import timedelta

    from app.domain import milk_models as mm
    from app.services import farm_time
    from app.services import milking_schedule_service as ms

    db, engine = pg
    day = farm_time.today(db, FARM) - timedelta(days=3)
    factory = sessionmaker(bind=engine)
    barrier = threading.Barrier(2)
    outcome: list[str] = []

    def save(sessions):
        s = factory()
        try:
            user = s.scalar(select(models.User).where(models.User.email == "rami@origami.farm"))
            barrier.wait()
            ms.set_schedule(s, user, sessions=sessions, effective_from=day)
            s.commit()
            outcome.append("saved")
        except ms.ScheduleError as e:
            s.rollback()
            outcome.append(f"refused {e.status}")
        finally:
            s.close()

    threads = [threading.Thread(target=save, args=(x,)) for x in (["morning", "evening"], ["morning", "midday", "evening"])]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert sorted(outcome) == ["refused 409", "saved"]
    db.expire_all()
    rows = list(db.scalars(select(mm.MilkingSchedule).where(mm.MilkingSchedule.farm_id == FARM)))
    assert len(rows) == 1 and rows[0].effective_to is None
    audits = db.scalar(select(func.count(models.AuditLog.id)).where(models.AuditLog.action == "milking_schedule_set"))
    assert audits == 1


def test_the_same_schedule_sent_twice_at_once_is_one_row(pg):
    """An offline retry and the original arriving together: the second finds the first and returns it."""
    import threading
    from datetime import timedelta

    from app.domain import milk_models as mm
    from app.services import farm_time
    from app.services import milking_schedule_service as ms

    db, engine = pg
    day = farm_time.today(db, FARM) - timedelta(days=2)
    factory = sessionmaker(bind=engine)
    barrier = threading.Barrier(2)
    ids: list[str] = []

    def save():
        s = factory()
        try:
            user = s.scalar(select(models.User).where(models.User.email == "rami@origami.farm"))
            barrier.wait()
            ids.append(ms.set_schedule(s, user, sessions=["morning", "evening"], effective_from=day).id)
            s.commit()
        finally:
            s.close()

    threads = [threading.Thread(target=save) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join(30)
    assert len(ids) == 2 and ids[0] == ids[1]
    db.expire_all()
    assert db.scalar(select(func.count(mm.MilkingSchedule.id)).where(mm.MilkingSchedule.farm_id == FARM)) == 1
