"""Why did her milk drop? (vision gap W4)

    Luna gave 24 L a day for two weeks, then 16 L for three days
    → a drop of a third, read from whole farm days
    → lameness noted the day before, and her feed changed from the dairy mix
      to barley: both are explanations, each with its evidence and confidence
    → what the records cannot say is listed as unknown
    → practical checks, never a diagnosis; one item in Today's Priorities
    and: missing milkings explain a "drop" that is not one; too few records
    is insufficient data; a steady cow raises nothing
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import delete

from app.domain import feed_models as fm
from app.domain import models
from app.repositories.base import new_id
from app.services import farm_time
from tests.conftest import auth_headers

API = "/api/v1"
LUNA = "cow-214"


def _at(db, days_ago: int, hour: int):
    tz = farm_time.farm_tz(db, "farm-origami")
    day = farm_time.today(db, "farm-origami") - timedelta(days=days_ago)
    lo, _ = farm_time.day_bounds(tz, day)
    return lo + timedelta(hours=hour)


def _milk(db, animal_id, per_day: dict[int, tuple[float, ...]]):
    """{days_ago: (litres per milking, ...)}"""
    for d, milkings in per_day.items():
        for i, liters in enumerate(milkings):
            db.add(models.MilkRecord(id=new_id(), animal_id=animal_id, session="morning" if i == 0 else "evening", liters=liters, destination="stored",
                                     recorded_at=_at(db, d, 6 if i == 0 else 17), recorded_by="user-worker-1"))
    db.commit()


def _fresh(db, animal_id):
    db.execute(delete(models.MilkRecord).where(models.MilkRecord.animal_id == animal_id))
    db.commit()


def _feed(db, animal_id, product_id, days_ago, kg=10.0):
    e = fm.FeedingEvent(id=new_id(), farm_id="farm-origami", subject_type="animal", subject_id=animal_id, occurred_at=_at(db, days_ago, 7), event_type="delivered")
    e.components.append(fm.FeedingEventComponent(id=new_id(), feed_product_id=product_id, quantity_offered=kg, unit="kg"))
    db.add(e)
    db.commit()


def _investigate(client, animal_id=LUNA):
    r = client.get(f"{API}/animals/{animal_id}/milk-investigation", headers=auth_headers(client))
    assert r.status_code == 200, r.text
    return r.json()


def test_a_drop_with_its_explanations_evidence_and_next_checks(client, db_session):
    db, _ = db_session
    _fresh(db, LUNA)
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(4, 18)})
    _milk(db, LUNA, {d: (8.0, 8.0) for d in range(1, 4)})
    db.add(models.Observation(id=new_id(), farm_id="farm-origami", entity_type="animal", entity_id=LUNA, observation_type="lameness",
                              observed_at=_at(db, 4, 9), observer_id="user-worker-1"))
    for d in range(6, 16):
        _feed(db, LUNA, "fp-dairy-mix", d)
    for d in range(1, 5):
        _feed(db, LUNA, "fp-barley", d)
    r = _investigate(client)
    assert r["status"] == "drop" and r["change_pct"] == -33.3 and r["recent_avg_l"] == 16 and r["baseline_avg_l"] == 24
    kinds = {e["kind"]: e for e in r["explanations"]}
    assert "health" in kinds and any("lameness" in ev for ev in kinds["health"]["evidence"])
    assert "feed_change" in kinds and any("Barley" in ev or "barley" in ev for ev in kinds["feed_change"]["evidence"])
    assert all(0 < e["confidence"] <= 1 for e in r["explanations"])
    assert [e["confidence"] for e in r["explanations"]] == sorted((e["confidence"] for e in r["explanations"]), reverse=True)
    assert "recording" not in kinds  # every milking was recorded
    acts = {a["kind"] for a in r["actions"]}
    assert {"check_health", "check_feed"} <= acts
    assert "Not a diagnosis" in r["note"]
    # One item in Today's Priorities, opening her.
    feed = client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]
    item = next(i for i in feed if i["source_type"] == "milk_drop" and i["entity_id"] == LUNA)
    assert item["priority"] == "high" and "33 %" in item["title"] and "Likeliest" in item["description"]


def test_missing_milkings_are_not_a_drop(client, db_session):
    db, _ = db_session
    _fresh(db, LUNA)
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(4, 18)})
    _milk(db, LUNA, {d: (12.0,) for d in range(1, 4)})  # the evening milking not recorded
    r = _investigate(client)
    # Not a drop: her litres per milking held up, her evenings were not recorded.
    assert r["status"] == "incomplete_records"
    top = r["explanations"][0]
    assert top["kind"] == "recording" and top["confidence"] >= 0.8 and "not a real drop" in top["meaning"]
    assert {"record"} <= {a["kind"] for a in r["actions"]}
    # Today's priorities say what is missing, never "milk down 50 %".
    feed = client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]
    items = [i for i in feed if i.get("entity_id") == LUNA and i.get("source_type") == "milk_drop"]
    assert items and all(i["title"] == "Luna: milkings not recorded" and "%" not in i["title"] for i in items)


def test_a_real_drop_with_a_milking_missing_is_still_a_drop(client, db_session):
    db, _ = db_session
    _fresh(db, LUNA)
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(4, 18)})
    _milk(db, LUNA, {d: (6.0,) for d in range(1, 4)})  # an evening missing AND half the milk per milking
    r = _investigate(client)
    assert r["status"] == "drop"
    rec = next(e for e in r["explanations"] if e["kind"] == "recording")
    assert rec["confidence"] < 0.8 and "may be missing records" in rec["meaning"]


def test_too_few_records_is_insufficient_data_and_a_steady_cow_raises_nothing(client, db_session):
    db, _ = db_session
    _fresh(db, LUNA)
    _milk(db, LUNA, {1: (12.0, 12.0)})
    r = _investigate(client)
    assert r["status"] == "insufficient_data" and r["change_pct"] is None and r["unknowns"]
    _fresh(db, LUNA)
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(1, 18)})
    r = _investigate(client)
    assert r["status"] == "no_drop" and r["explanations"] == []
    feed = client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]
    assert not any(i["source_type"] == "milk_drop" and i["entity_id"] == LUNA for i in feed)


def test_another_farm_cannot_read_her(client, db_session):
    db, _ = db_session
    from app.core.security import hash_password

    db.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
    db.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                       role="manager", language="en"))
    db.commit()
    r = client.get(f"{API}/animals/{LUNA}/milk-investigation", headers=auth_headers(client, "m@other.farm"))
    assert r.status_code == 404
