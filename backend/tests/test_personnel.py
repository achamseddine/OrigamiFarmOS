"""Personnel (vision gap W9): attendance, pay rates, labour hours and cost.

    Karim present 8 h → the same record sent again is one record → a
    different record for that day is refused (void it first) → voided with
    its reason, then recorded sick
    → the rules: no future day, times on the day and after each other, hours
      matching the times, no hours on a day away, someone else's farm unseen,
      a worker cannot record others but reads their own days
    → pay rates from a date, the previous one closed, never back-dated; the
      labour summary prices each day at the rate in force, says what is
      unpriced, and sets hours attended against hours booked on work
    → Karim is sick, he milks the dairy herd, nobody else does: an item; once
      someone else present is responsible, no item
    → after 10:00, people due at work with no attendance: one item
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.domain import crop_models as cpm
from app.domain import models
from app.domain import personnel_models as pm
from app.services import personnel_service as ps
from tests.conftest import auth_headers

API = "/api/v1"
KARIM = "user-worker-1"
LAYLA = "user-vet-1"
TZ = ZoneInfo("Asia/Beirut")


def _today() -> date:
    return datetime.now(TZ).date()


def _post(client, email="rami@origami.farm", **body):
    return client.post(f"{API}/attendance", headers=auth_headers(client, email), json=body)


def _items(client):
    return client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]


def test_one_record_per_day_corrected_by_a_void(client, db_session):
    db, _ = db_session
    day = (_today() - timedelta(days=1)).isoformat()
    r = _post(client, user_id=KARIM, work_date=day, status="present", hours=8)
    assert r.status_code == 201, r.text
    first = r.json()
    assert first["name"] == "Karim Youssef" and first["hours"] == 8 and first["state"] == "active"
    again = _post(client, user_id=KARIM, work_date=day, status="present", hours=8)
    assert again.status_code == 201 and again.json()["id"] == first["id"]  # a retry: one record
    other = _post(client, user_id=KARIM, work_date=day, status="absent")
    assert other.status_code == 409 and "void that record" in other.json()["detail"]
    h = auth_headers(client)
    assert client.post(f"{API}/attendance/{first['id']}/void", headers=h, json={"reason": " "}).status_code == 422
    v = client.post(f"{API}/attendance/{first['id']}/void", headers=h, json={"reason": "He went home sick at 7"})
    assert v.status_code == 200 and v.json()["state"] == "voided"
    assert client.post(f"{API}/attendance/{first['id']}/void", headers=h, json={"reason": "again"}).status_code == 409
    sick = _post(client, user_id=KARIM, work_date=day, status="sick", reason="Fever")
    assert sick.status_code == 201, sick.text
    listed = client.get(f"{API}/attendance", headers=h, params={"start": day, "end": day}).json()
    assert [x["status"] for x in listed] == ["sick"]
    both = client.get(f"{API}/attendance", headers=h, params={"start": day, "end": day, "include_voided": True}).json()
    assert {x["state"] for x in both} == {"active", "voided"}
    db.expire_all()
    actions = {a.action for a in db.scalars(select(models.AuditLog).where(models.AuditLog.entity_type == "attendance"))}
    assert actions == {"attendance_recorded", "attendance_voided"}
    assert db.scalar(select(models.Event).where(models.Event.event_type == "attendance_voided")) is not None


def test_the_rules_of_an_attendance_record(client):
    today = _today()
    day = today - timedelta(days=2)
    assert _post(client, user_id=KARIM, work_date=(today + timedelta(days=1)).isoformat(), status="present").status_code == 422
    t_in = datetime(day.year, day.month, day.day, 7, 0, tzinfo=TZ)
    t_out = datetime(day.year, day.month, day.day, 15, 30, tzinfo=TZ)
    bad = _post(client, user_id=KARIM, work_date=day.isoformat(), status="present", check_in=t_out.isoformat(), check_out=t_in.isoformat())
    assert bad.status_code == 422 and "after the time in" in bad.json()["detail"]
    off = _post(client, user_id=KARIM, work_date=(day - timedelta(days=1)).isoformat(), status="present",
                check_in=t_in.isoformat(), check_out=t_out.isoformat())
    assert off.status_code == 422 and "on the day recorded" in off.json()["detail"]
    mismatch = _post(client, user_id=KARIM, work_date=day.isoformat(), status="present", hours=6,
                     check_in=t_in.isoformat(), check_out=t_out.isoformat())
    assert mismatch.status_code == 422
    assert _post(client, user_id=KARIM, work_date=day.isoformat(), status="present", hours=25).status_code == 422
    assert _post(client, user_id=KARIM, work_date=day.isoformat(), status="absent", hours=4).status_code == 422
    assert _post(client, user_id="no-such-user", work_date=day.isoformat(), status="present").status_code == 404
    ok = _post(client, user_id=KARIM, work_date=day.isoformat(), status="present", check_in=t_in.isoformat(), check_out=t_out.isoformat())
    assert ok.status_code == 201 and ok.json()["hours"] == 8.5
    # A worker does not record the others' days, but reads their own.
    assert _post(client, "karim.worker@origami.farm", user_id=LAYLA, work_date=day.isoformat(), status="present").status_code == 403
    mine = client.get(f"{API}/me/attendance", headers=auth_headers(client, "karim.worker@origami.farm")).json()
    assert [x["hours"] for x in mine] == [8.5]
    assert client.get(f"{API}/attendance", headers=auth_headers(client, "karim.worker@origami.farm")).status_code == 403


def test_pay_rates_and_the_labour_summary(client, db_session):
    db, _ = db_session
    h = auth_headers(client)
    today = _today()
    d = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
    r1 = client.post(f"{API}/employees/{KARIM}/pay-rates", headers=h, json={"basis": "hourly", "amount": 5, "currency": "USD", "valid_from": d(40)})
    assert r1.status_code == 201, r1.text
    r2 = client.post(f"{API}/employees/{KARIM}/pay-rates", headers=h, json={"basis": "daily", "amount": 30, "currency": "USD", "valid_from": d(10)})
    assert r2.status_code == 201
    back = client.post(f"{API}/employees/{KARIM}/pay-rates", headers=h, json={"basis": "daily", "amount": 99, "currency": "USD", "valid_from": d(20)})
    assert back.status_code == 409
    rates = client.get(f"{API}/employees/{KARIM}/pay-rates", headers=h).json()
    assert [(x["basis"], x["valid_to"]) for x in rates] == [("daily", None), ("hourly", d(11))]
    assert client.get(f"{API}/employees/{KARIM}/pay-rates", headers=auth_headers(client, "nadine.acct@origami.farm")).status_code == 403
    assert client.post(f"{API}/employees/{KARIM}/pay-rates", headers=h, json={"basis": "weekly", "amount": 1, "valid_from": d(1)}).status_code == 422

    for n, status, hours in ((12, "present", 8), (5, "present", 6), (4, "present", None), (3, "absent", None)):
        body = {"user_id": KARIM, "work_date": d(n), "status": status}
        if hours:
            body["hours"] = hours
        assert _post(client, **body).status_code == 201
    planting = db.scalar(select(models.CropPlanting))
    db.add(cpm.FieldOperation(farm_id=planting.farm_id, crop_planting_id=planting.id, field_id=planting.field_id, operation_type="weeding",
                              completed_at=datetime.now(timezone.utc) - timedelta(days=5), labour_hours=4, performed_by=KARIM, status="completed"))
    db.commit()

    s = client.get(f"{API}/labour/summary", headers=h, params={"start": d(14), "end": d(0)}).json()
    karim = next(p for p in s["people"] if p["user_id"] == KARIM)
    assert (karim["days_present"], karim["days_absent"], karim["days_without_hours"]) == (3, 1, 1)
    assert karim["hours_attended"] == 14 and karim["booked_by_work"] == {"crops": 4.0} and karim["hours_booked"] == 4
    assert karim["hours_unbooked"] is None  # a day without hours: not guessed
    # 8 h × $5 (the hourly rate then) + 2 days × $30 (the daily rate since).
    assert karim["cost"] == {"USD": 100.0} and karim["unpriced_days"] == 0
    assert s["with_money"] is True and s["total_cost"]["USD"] >= 100

    # The accountant sees the money; someone with Employees view only does not.
    assert client.get(f"{API}/labour/summary", headers=auth_headers(client, "nadine.acct@origami.farm")).json()["with_money"] is True
    db.add(models.UserModulePermission(farm_id=planting.farm_id, user_id=LAYLA, module_code="employees", can_view=True))
    db.commit()
    plain = client.get(f"{API}/labour/summary", headers=auth_headers(client, "layla.vet@origami.farm"), params={"start": d(14)}).json()
    assert plain["with_money"] is False and "cost" not in plain["people"][0] and "total_cost" not in plain
    assert client.get(f"{API}/labour/summary", headers=auth_headers(client, "karim.worker@origami.farm")).status_code == 403


def test_a_monthly_salary_accrues_by_calendar_day():
    rate = pm.PayRate(user_id=LAYLA, basis="monthly", amount=3000, currency="USD", valid_from=date(2026, 11, 1))
    present = [pm.Attendance(user_id=LAYLA, work_date=date(2026, 11, 10), status="present", hours=8)]
    assert ps._cost([rate], present, date(2026, 11, 1), date(2026, 11, 30)) == {"cost": {"USD": 3000.0}, "unpriced_days": 0}
    assert ps._cost([rate], present, date(2026, 11, 1), date(2026, 11, 15))["cost"] == {"USD": 1500.0}
    # No rate: unpriced, never zero.
    assert ps._cost([], present, date(2026, 11, 1), date(2026, 11, 30)) == {"cost": {}, "unpriced_days": 1}


def test_an_absence_that_leaves_a_duty_uncovered(client):
    h = auth_headers(client)
    # The demo farm: Karim milks, feeds and watches the dairy herd; nobody else does.
    assert not [i for i in _items(client) if i["source_type"] == "attendance_cover"]
    assert _post(client, user_id=KARIM, work_date=_today().isoformat(), status="sick").status_code == 201
    items = [i for i in _items(client) if i["source_type"] == "attendance_cover"]
    assert sorted(i["title"] for i in items) == [
        "Feeding of Dairy Herd: nobody today — Karim Youssef is sick",
        "Milking of Dairy Herd: nobody today — Karim Youssef is sick",
        "Observations of Dairy Herd: nobody today — Karim Youssef is sick",
    ]
    assert all(i["priority"] == "high" and i["module_code"] == "employees" for i in items)
    # Layla takes the milking: the feeding and the observations are left.
    assert client.post(f"{API}/employees/{LAYLA}/responsibilities", headers=h,
                       json={"scope_type": "group", "scope_id": "grp-dairy-herd", "duties": ["milking"]}).status_code == 201
    left = sorted(i["title"] for i in _items(client) if i["source_type"] == "attendance_cover")
    assert left == ["Feeding of Dairy Herd: nobody today — Karim Youssef is sick",
                    "Observations of Dairy Herd: nobody today — Karim Youssef is sick"]


def test_attendance_not_recorded_after_ten(db_session, monkeypatch):
    db, _ = db_session
    karim = db.get(models.User, KARIM)
    karim.working_days = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
    day = date(2026, 11, 20)
    db.add(pm.Attendance(farm_id=karim.farm_id, user_id=LAYLA, work_date=day - timedelta(days=1), status="present", hours=8,
                         state="active", recorded_by="user-rami"))
    db.commit()
    monkeypatch.setattr(ps, "now", lambda: datetime(2026, 11, 20, 6, 0, tzinfo=timezone.utc))  # 08:00 in Beirut
    assert ps.missing_attendance_signals(db, karim.farm_id) == []
    monkeypatch.setattr(ps, "now", lambda: datetime(2026, 11, 20, 9, 0, tzinfo=timezone.utc))  # 11:00
    [item] = ps.missing_attendance_signals(db, karim.farm_id)
    assert item.title == "Attendance not recorded today for 1 person" and "Karim Youssef" in item.description
    db.add(pm.Attendance(farm_id=karim.farm_id, user_id=KARIM, work_date=day, status="present", hours=8, state="active", recorded_by="user-rami"))
    db.commit()
    assert ps.missing_attendance_signals(db, karim.farm_id) == []
