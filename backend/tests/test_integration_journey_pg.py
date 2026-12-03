"""The final integration acceptance (master prompt Group F) on a real PostgreSQL 16.

Every package on one farm, through the API, in the order a farm lives it:

    1. barley bought on a purchase order from the cheaper supplier and
       received (Packages 1–2): a lot with its supplier, price and order, and
       the supplier's bill;
    2. a numbered mix made from that lot, its output traced back to the order;
    3. a cow fed from the mix and milked (feeding, milk), her week's
       profitability counting that feed (Package 3);
    4. the mix's formula assessed against the cows' requirements (Package 11)
       and least-cost drafts found; one approved as a *draft* version — the
       active version, the batch and its costs unchanged (Package 12);
    5. a feed performance alert acted on and its outcome measured once
       (Package 13);
    6. the mixer's repair by an outside mechanic: its expense posted once
       (Package 9);
    7. the cow's photo, kept by the server and shown on her record (Package 10);
    8. every step on the farm's audit log, and another farm sees none of it.

The crop cycles and silage (Packages 7–8), offline sign-in and milk (4–5)
and the staging scripts (6) have their own PostgreSQL and device steps;
this journey proves the packages share one schema and one farm.
"""
from __future__ import annotations

import base64
import io
import os
import uuid
from datetime import datetime, timedelta, timezone

import pytest
from fastapi.testclient import TestClient
from PIL import Image
from sqlalchemy import create_engine, func, select, text
from sqlalchemy.orm import sessionmaker

from app.core.config import normalize_database_url
from app.db.base import Base, get_db
from app.domain import feed_models as fm
from app.domain import models
from app.domain.registry import import_all
from app.main import app
from app.repositories.base import new_id
from app.seed import seed_demo_data
from tests.conftest import auth_headers
from tests.test_feed_actions import _decline_alert
from tests.test_feed_performance import _now

pytestmark = pytest.mark.skipif(not os.environ.get("FARMOS_TEST_POSTGRES_URL"), reason="needs FARMOS_TEST_POSTGRES_URL (PostgreSQL 16)")

API = "/api/v1"
BARLEY = "fp-barley"
BELLA = "cow-744"
WORKER = "karim.worker@origami.farm"


@pytest.fixture()
def db_session():
    import_all()
    url = normalize_database_url(os.environ["FARMOS_TEST_POSTGRES_URL"])
    schema = f"journey_{uuid.uuid4().hex[:10]}"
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
def client(db_session, tmp_path, monkeypatch):
    monkeypatch.setenv("FARMOS_MEDIA_DIR", str(tmp_path / "media"))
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


def _h(client, email="rami@origami.farm", **extra):
    return {**auth_headers(client, email), **extra}


def _ok(r, code=(200, 201)):
    assert r.status_code in ((code,) if isinstance(code, int) else code), r.text
    return r.json()


def test_one_farm_from_the_supplier_to_the_cow_the_ration_the_repair_and_the_photo(client, db_session):
    session, _ = db_session
    session.add_all([models.Supplier(id="sup-bekaa", farm_id="farm-origami", name="Bekaa Grain Co."),
                     models.Supplier(id="sup-zahle", farm_id="farm-origami", name="Zahle Feeds")])
    session.commit()
    h = _h(client)

    # 1. Two quotes; the order goes to the cheaper; 500 kg received on credit.
    for sup, price in (("sup-bekaa", 0.50), ("sup-zahle", 0.46)):
        _ok(client.post(f"{API}/procurement/supplier-items", headers=h,
                        json={"supplier_id": sup, "feed_product_id": BARLEY, "unit_price": price, "currency": "USD", "purchase_uom": "kg"}))
    po = _ok(client.post(f"{API}/procurement/purchase-orders", headers=h, json={
        "supplier_id": "sup-zahle", "lines": [{"feed_product_id": BARLEY, "quantity": 500, "unit": "kg", "unit_price": 0.46}], "approve": True, "currency": "USD"}))
    got = _ok(client.post(f"{API}/procurement/purchase-orders/{po['id']}/receive", headers=_h(client, WORKER), json={
        "lines": [{"purchase_order_line_id": po["lines"][0]["id"], "received_quantity": 500, "rejected_quantity": 0, "quality_grade": "good"}],
        "delivery_note_no": "DN-J1", "payment": "credit"}))
    lot_id = got["receipt"]["lines"][0]["feed_lot_id"]
    match = _ok(client.get(f"{API}/procurement/purchase-orders/{po['id']}/match", headers=h))
    assert match["totals"]["accepted_value"] == pytest.approx(230.0) and match["totals"]["billed"] == pytest.approx(230.0)

    # 2. A numbered mix of the dairy formula from that barley; its output traced back to the order.
    formula = next(f for f in _ok(client.get(f"{API}/feed-formulas", headers=h)) if f["code"] == "DAIRY-MIX-24L")
    active_before = formula["active_version"]
    batch = _ok(client.post(f"{API}/feed-batches", headers=h, json={"formula_id": formula["id"], "target_quantity": 500}))
    actuals = [{"feed_product_id": c["feed_product_id"], "actual_quantity": c["target_quantity"], **({"lot_id": lot_id} if c["feed_product_id"] == BARLEY else {})}
               for c in batch["components"]]
    done = _ok(client.post(f"{API}/feed-batches/{batch['id']}/complete", headers=h, json={"actual_quantity": 500, "actuals": actuals}))
    out_lot = done["output_lot_id"]
    trace = _ok(client.get(f"{API}/feed-lots/{out_lot}/trace", headers=h))
    barley = next(u for u in trace["upstream_ingredient_lots"] if u["lot_id"] == lot_id)
    assert (barley["unit_cost"], barley["origin"]["po_no"], barley["origin"]["delivery_note_no"]) == (0.46, po["po_no"], "DN-J1")
    batch_cost = session.scalar(select(fm.FeedBatch.actual_cost).where(fm.FeedBatch.id == batch["id"]))

    # 3. Bella fed 20 kg of the mix and milked; her week's profitability counts that feed.
    now = datetime.now(timezone.utc) - timedelta(minutes=5)
    out_product = session.scalar(select(fm.FeedLot.feed_product_id).where(fm.FeedLot.id == out_lot))
    feeding = {"subject_type": "animal", "subject_id": BELLA, "event_type": "delivered", "occurred_at": now.isoformat(),
               "components": [{"feed_product_id": out_product, "quantity_offered": 20, "lot_id": out_lot}]}
    r = client.post(f"{API}/feeding-events", headers=h, json=feeding)
    # Bella is one of the Dairy Herd, which the demo farm feeds its ration at 08:00. Within an hour of that round
    # the server asks whether this is extra feed (I-12); it is, and the person recording it says so.
    if r.status_code == 409:
        assert r.json()["code"] == "feeding_overlap", r.text
        r = client.post(f"{API}/feeding-events", headers=h, json={**feeding, "confirm_additional_feeding": True,
                                                                    "additional_feeding_reason": "Extra mix for Bella on top of the herd's ration"})
    _ok(r)
    for session_name in ("morning", "evening"):
        session.add(models.MilkRecord(id=new_id(), animal_id=BELLA, session=session_name, liters=12.0, destination="stored",
                                      recorded_at=now - timedelta(hours=1 if session_name == "evening" else 10), recorded_by="user-worker-1"))
    session.commit()
    today = now.date()
    report = _ok(client.get(f"{API}/reports/profitability", headers=h, params={"start": (today - timedelta(days=6)).isoformat(), "end": today.isoformat(),
                                                                                "animal_id": BELLA}))
    bella = next(a for a in report["animals"] if a["animal_id"] == BELLA)
    assert bella["feed_kg"] >= 20 and bella["feed_cost"] > 0 and bella["feed_unpriced_kg"] == 0

    # 4. The formula assessed and least-cost drafts found; one approved as a draft version.
    version = next(v for v in formula["versions"] if v["version"] == active_before)
    analyses = {"DM": 60, "CP": 12.0, "NEL": 5.5, "NDF": 35.0}
    for c in version["components"]:
        _ok(client.post(f"{API}/feed-nutrient-profiles", headers=h, json={
            "subject_type": "feed_product", "subject_id": c["feed_product_id"], "basis": "as_fed", "source_type": "declared", "reference": "Journey fixture",
            "values": [{"nutrient_code": k, "value": v + (0.5 if c["feed_product_id"] == BARLEY else 0)} for k, v in analyses.items()]}))
    rs = _ok(client.post(f"{API}/nutrition/requirement-sets", headers=h, json={
        "code": "DAIRY-MID", "name": "Mid lactation", "species_code": "cow", "source_reference": "Journey fixture, nutritionist 2026-11",
        "values": [{"nutrient_code": "CP", "min_value": 15.0}, {"nutrient_code": "NDF", "min_value": 40.0}]}))
    assessed = _ok(client.post(f"{API}/nutrition/assessments", headers=h, json={
        "formula_version_id": version["id"], "requirement_set_id": rs["id"], "concentrate_kg_per_head": 30, "no_forage": True}))
    assert assessed["mix"]["base_total_kg"] == pytest.approx(1000) and assessed["status"] == "meets"
    run = _ok(client.post(f"{API}/nutrition/least-cost", headers=h, json={
        "requirement_set_id": rs["id"], "base_formula_version_id": version["id"], "concentrate_kg_per_head": 30, "no_forage": True}))
    assert run["status"] == "drafts" and {d["key"] for d in run["drafts"]} >= {"A", "C"}
    approved = _ok(client.post(f"{API}/nutrition/least-cost/{run['id']}/approve", headers=h, json={"draft": "A", "note": "Journey review"}))
    assert approved["formula_version"]["status"] == "draft"
    again = next(f for f in _ok(client.get(f"{API}/feed-formulas", headers=h)) if f["id"] == formula["id"])
    assert again["active_version"] == active_before, "an approved draft is never active by itself"
    session.expire_all()
    assert session.scalar(select(fm.FeedBatch.actual_cost).where(fm.FeedBatch.id == batch["id"])) == batch_cost
    assert session.scalar(select(fm.FeedBatch.formula_version_id).where(fm.FeedBatch.id == batch["id"])) == version["id"]

    # 5. A feed performance alert acted on, its outcome measured once.
    alert = _decline_alert(client, session)
    action = _ok(client.post(f"{API}/feed-performance/alerts/{alert['id']}/actions", headers=h, json={
        "action_type": "change_lot", "description": "Back to the previous lot", "expected_effect": "increase", "measure_after_days": 7, "baseline_days": 7}))
    for d in range(1, 8):
        session.add(models.MilkRecord(id=new_id(), animal_id="goat-gigi", session="morning", liters=3.1, destination="stored",
                                      recorded_at=_now() + timedelta(days=d), recorded_by="user-worker-1"))
    session.commit()
    decided = datetime.fromisoformat(action["decided_at"])  # measured from the decision as recorded, at any hour of the day
    measured = _ok(client.post(f"{API}/feed-performance/actions/{action['id']}/measure", headers=h, params={"as_of": (decided + timedelta(days=7.5)).isoformat()}))
    assert measured["outcome"] == "as_expected" and measured["confidence_score"] is not None
    assert client.post(f"{API}/feed-performance/actions/{action['id']}/measure", headers=h,
                       params={"as_of": (decided + timedelta(days=8)).isoformat()}).status_code == 409

    # 6. The mixer repaired by an outside mechanic: one expense, linked back.
    wo = _ok(client.post(f"{API}/maintenance/work-orders", headers=h, json={"asset_id": "asset-mixer-2", "work_type": "corrective",
                                                                           "problem_description": "Auger bearing noise"}))
    _ok(client.post(f"{API}/maintenance/work-orders/{wo['id']}/labour", headers=h, json={"external_provider": "Abu Fadi garage", "hours": 2,
                                                                                        "cost_amount": 40, "payment": "paid"}))
    _ok(client.post(f"{API}/maintenance/work-orders/{wo['id']}/complete", headers=h, json={"resolution_notes": "Bearing replaced", "downtime_minutes": 90}))
    expenses = session.scalars(select(models.Expense).where(models.Expense.linked_entity_type == "maintenance_labour")).all()
    assert len(expenses) == 1 and expenses[0].amount == pytest.approx(40)

    # 7. Bella's photo, kept by the server, shown on her record, only to her farm.
    buf = io.BytesIO()
    Image.new("RGB", (800, 600), (120, 90, 60)).save(buf, "JPEG")
    photo = _ok(client.post(f"{API}/animals/{BELLA}/photos", headers=h, json={"data_base64": base64.b64encode(buf.getvalue()).decode(), "content_type": "image/jpeg"}))
    assert _ok(client.get(f"{API}/animals/{BELLA}", headers=h))["photo_path"].startswith(f"{API}/animal-photos/{photo['id']}/")

    # 8. On the audit log; another farm sees none of it.
    actions = set(session.scalars(select(models.AuditLog.action).where(models.AuditLog.farm_id == "farm-origami")))
    for expected in ("nutrition_assessed", "least_cost_formulated", "feed_action_recorded", "feed_action_outcome_measured", "animal_photo_added"):
        assert expected in actions, expected
    from app.core.security import hash_password

    session.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
    session.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                            role="manager", language="en"))
    session.commit()
    other = _h(client, "m@other.farm")
    for path in (f"/procurement/purchase-orders/{po['id']}/match", f"/feed-lots/{out_lot}/trace", f"/nutrition/assessments/{assessed['id']}",
                 f"/nutrition/least-cost/{run['id']}", f"/feed-performance/actions/{action['id']}", f"/maintenance/work-orders/{wo['id']}",
                 f"/animal-photos/{photo['id']}/file"):
        assert client.get(f"{API}{path}", headers=other).status_code == 404, path
    assert session.scalar(select(func.count(models.Event.id)).where(models.Event.farm_id == "farm-other")) == 0
