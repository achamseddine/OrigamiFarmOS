"""Clock in and out on the worker's own tablet (vision gap W12).

    Karim clocks in at the time of his tap → the same tap sent again (an
    offline replay) is one record → another time that day is refused →
    clocks out: the hours are the time between, priced like any other day
    → the same clock-out again is one; another time out is refused (void the
    day to correct it) → the rules: no time in the future, out after in
    → a day the manager recorded him absent cannot be clocked in over
    → a shift forgotten open: an item for the manager, it does not block the
      next day's clock-in, the worker cannot close it with a made-up length,
      the manager sets the time out (Employees edit) and the item goes
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.domain import models
from app.domain import personnel_models as pm
from tests.conftest import auth_headers

API = "/api/v1"
KARIM = "user-worker-1"
TZ = ZoneInfo("Asia/Beirut")
WORKER = "karim.worker@origami.farm"


def _at(dt: datetime) -> str:
    return dt.astimezone(TZ).isoformat()


def _now() -> datetime:
    return datetime.now(timezone.utc).replace(microsecond=0)


def _items(client):
    return client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]


def test_clock_in_and_out_is_the_days_attendance(client, db_session):
    db, _ = db_session
    w = auth_headers(client, WORKER)
    t_in = _now() - timedelta(hours=3)
    r = client.post(f"{API}/me/clock-in", headers=w, json={"at": _at(t_in)})
    assert r.status_code == 201, r.text
    rec = r.json()
    assert rec["user_id"] == KARIM and rec["status"] == "present" and rec["hours"] is None
    assert rec["open"] is True and rec["self_recorded"] is True
    again = client.post(f"{API}/me/clock-in", headers=w, json={"at": _at(t_in)})
    assert again.status_code == 200 and again.json()["id"] == rec["id"]  # an offline replay: one record
    other = client.post(f"{API}/me/clock-in", headers=w, json={"at": _at(t_in + timedelta(minutes=20))})
    assert other.status_code == 409 and "already clocked in" in other.json()["detail"]
    mine = client.get(f"{API}/me/clock", headers=w).json()
    assert mine["open"]["id"] == rec["id"] and mine["forgotten"] is None

    assert client.post(f"{API}/me/clock-out", headers=w, json={"at": _at(_now() + timedelta(hours=1))}).status_code == 422
    early = client.post(f"{API}/me/clock-out", headers=w, json={"at": _at(t_in - timedelta(minutes=5))})
    assert early.status_code == 422 and "after the time in" in early.json()["detail"]
    t_out = t_in + timedelta(hours=2, minutes=30)
    out = client.post(f"{API}/me/clock-out", headers=w, json={"at": _at(t_out)})
    assert out.status_code == 200, out.text
    assert out.json()["hours"] == 2.5 and out.json()["open"] is False and out.json()["id"] == rec["id"]
    replay = client.post(f"{API}/me/clock-out", headers=w, json={"at": _at(t_out)})
    assert replay.status_code == 200 and replay.json()["hours"] == 2.5
    moved = client.post(f"{API}/me/clock-out", headers=w, json={"at": _at(t_out + timedelta(minutes=30))})
    assert moved.status_code == 409 and "void the day" in moved.json()["detail"]
    assert client.get(f"{API}/me/clock", headers=w).json()["open"] is None

    # The hours are the day's hours at work, like any recorded day.
    day = rec["work_date"]
    sheet = client.get(f"{API}/me/work-time", headers=w, params={"day": day}).json()["people"][0]
    assert sheet["attendance"] == "present" and sheet["hours_at_work"] == 2.5 and sheet["hours_unallocated"] == 2.5
    manager = client.get(f"{API}/attendance/day", headers=auth_headers(client), params={"day": day}).json()["people"]
    [row] = [p for p in manager if p["user_id"] == KARIM]
    assert row["record"]["self_recorded"] is True and row["record"]["hours"] == 2.5

    db.expire_all()
    actions = [a.action for a in db.scalars(select(models.AuditLog).where(models.AuditLog.entity_id == rec["id"]))]
    assert sorted(actions) == ["attendance_clocked_in", "attendance_clocked_out"]
    kinds = {e.event_type for e in db.scalars(select(models.Event).where(models.Event.entity_id == rec["id"]))}
    assert kinds == {"attendance_clocked_in", "attendance_clocked_out"}


def test_no_clock_in_in_the_future_or_over_a_recorded_absence(client):
    w = auth_headers(client, WORKER)
    future = client.post(f"{API}/me/clock-in", headers=w, json={"at": _at(_now() + timedelta(hours=2))})
    assert future.status_code == 422 and "tablet's date and time" in future.json()["detail"]
    assert client.post(f"{API}/me/clock-out", headers=w, json={"at": _at(_now())}).status_code == 409  # not clocked in
    t = _now() - timedelta(minutes=10)
    day = t.astimezone(TZ).date().isoformat()
    assert client.post(f"{API}/attendance", headers=auth_headers(client),
                       json={"user_id": KARIM, "work_date": day, "status": "absent"}).status_code == 201
    r = client.post(f"{API}/me/clock-in", headers=w, json={"at": _at(t)})
    assert r.status_code == 409 and "already recorded absent" in r.json()["detail"]


def test_a_shift_forgotten_open_is_closed_by_the_manager(client, db_session):
    db, _ = db_session
    karim = db.get(models.User, KARIM)
    t_in = _now() - timedelta(hours=30)
    old = pm.Attendance(farm_id=karim.farm_id, user_id=KARIM, work_date=t_in.astimezone(TZ).date(), status="present",
                        check_in=t_in, state="active", recorded_by=KARIM)
    db.add(old)
    db.commit()
    [item] = [i for i in _items(client) if i["source_type"] == "attendance_open"]
    assert item["title"].startswith("Karim Youssef clocked in on") and item["title"].endswith("has not clocked out")
    assert "labour cost is partial" in item["description"]

    w = auth_headers(client, WORKER)
    mine = client.get(f"{API}/me/clock", headers=w).json()
    assert mine["open"] is None and mine["forgotten"]["id"] == old.id
    guessed = client.post(f"{API}/me/clock-out", headers=w, json={"at": _at(_now())})
    assert guessed.status_code == 422 and "ask the farm manager" in guessed.json()["detail"]
    today = client.post(f"{API}/me/clock-in", headers=w, json={"at": _at(_now() - timedelta(minutes=5))})
    assert today.status_code == 201, today.text  # yesterday's open shift does not block today

    close = {"at": _at(t_in + timedelta(hours=9))}
    assert client.post(f"{API}/attendance/{old.id}/clock-out", headers=w, json=close).status_code == 403
    too_long = client.post(f"{API}/attendance/{old.id}/clock-out", headers=auth_headers(client), json={"at": _at(t_in + timedelta(hours=25))})
    assert too_long.status_code == 422
    done = client.post(f"{API}/attendance/{old.id}/clock-out", headers=auth_headers(client), json=close)
    assert done.status_code == 200 and done.json()["hours"] == 9.0 and done.json()["open"] is False
    assert not [i for i in _items(client) if i["source_type"] == "attendance_open"]
    db.expire_all()
    log = db.scalar(select(models.AuditLog).where(models.AuditLog.entity_id == old.id, models.AuditLog.action == "attendance_clocked_out"))
    assert log is not None and "closed by" in log.summary
