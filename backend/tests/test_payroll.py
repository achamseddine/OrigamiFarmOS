"""Payroll (vision gap W10): a month's wages posted once as labour expenses.

    Last month: Karim paid $30 a day, 3 days present and 1 absent; Layla on
    a $900 salary; Nadine present a day with no pay rate
    → the preview: Karim $90 (dairy — he looks after the dairy herd), Layla
      $900, Nadine stops the run; a labour expense already recorded by hand is
      pointed out
    → this month is refused (not over); last month refused while Nadine is
      unpriced; left out with a reason, it posts: one pending labour expense
      per person, in the month, linked to its line
    → posted again: the same run; Karim reads his own wages; the accountant
      reads the runs but cannot post; a worker reads none
    → voided with its reason: its expenses cancelled; posted again: a new run
    → Karim's wages paid: the run can no longer be voided
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.domain import models
from app.domain import personnel_models as pm
from tests.conftest import auth_headers

API = "/api/v1"
KARIM = "user-worker-1"
LAYLA = "user-vet-1"
NADINE_EMAIL = "nadine.acct@origami.farm"
TZ = ZoneInfo("Asia/Beirut")


def _last_month() -> date:
    first = datetime.now(TZ).date().replace(day=1)
    return (first - timedelta(days=1)).replace(day=1)


def _user_id(db, email: str) -> str:
    return db.scalar(select(models.User.id).where(models.User.email == email))


def test_a_month_of_wages_posted_once(client, db_session):
    db, _ = db_session
    h = auth_headers(client)
    month = _last_month()
    key = month.isoformat()[:7]
    day = lambda n: (month + timedelta(days=n)).isoformat()  # noqa: E731
    nadine = _user_id(db, NADINE_EMAIL)
    # Karim's dairy herd responsibility was his all last month.
    for r in db.scalars(select(models.WorkResponsibility).where(models.WorkResponsibility.user_id == KARIM)):
        r.valid_from = datetime(month.year, month.month, 1, tzinfo=timezone.utc) - timedelta(days=40)
    db.commit()

    start = (month - timedelta(days=10)).isoformat()
    assert client.post(f"{API}/employees/{KARIM}/pay-rates", headers=h,
                       json={"basis": "daily", "amount": 30, "currency": "USD", "valid_from": start}).status_code == 201
    assert client.post(f"{API}/employees/{LAYLA}/pay-rates", headers=h,
                       json={"basis": "monthly", "amount": 900, "currency": "USD", "valid_from": start}).status_code == 201
    for n, status in ((2, "present"), (3, "present"), (4, "present"), (5, "absent")):
        body = {"user_id": KARIM, "work_date": day(n), "status": status, **({"hours": 8} if status == "present" else {})}
        assert client.post(f"{API}/attendance", headers=h, json=body).status_code == 201
    assert client.post(f"{API}/attendance", headers=h, json={"user_id": nadine, "work_date": day(2), "status": "present", "hours": 6}).status_code == 201
    by_hand = client.post(f"{API}/finance/expenses", headers=h, json={
        "category": "labor", "amount": 50, "description": "Harvest help", "payment_status": "paid",
        "incurred_at": datetime(month.year, month.month, 10, 9, tzinfo=timezone.utc).isoformat()})
    assert by_hand.status_code == 201, by_hand.text

    p = client.get(f"{API}/payroll/preview", headers=h, params={"month": key}).json()
    people = {x["user_id"]: x for x in p["people"]}
    assert people[KARIM]["pay"] == {"USD": 90.0} and people[KARIM]["activity"] == "dairy" and people[KARIM]["problem"] is None
    assert (people[KARIM]["days_present"], people[KARIM]["days_away"], people[KARIM]["hours_attended"]) == (3, 1, 24)
    assert people[LAYLA]["pay"] == {"USD": 900.0} and people[LAYLA]["problem"] is None
    assert "without a pay rate" in people[nadine]["problem"]
    assert p["over"] is True and p["total"] == {"USD": 990.0} and p["posted_run_id"] is None
    assert any("counted twice" in w for w in p["warnings"])
    assert client.get(f"{API}/payroll/preview", headers=h, params={"month": "2026-13"}).status_code == 422

    this_month = datetime.now(TZ).date().isoformat()[:7]
    assert "not over" in client.post(f"{API}/payroll/runs", headers=h, json={"month": this_month}).json()["detail"]
    stopped = client.post(f"{API}/payroll/runs", headers=h, json={"month": key})
    assert stopped.status_code == 409 and "Nadine" in stopped.json()["detail"]
    assert client.post(f"{API}/payroll/runs", headers=h, json={"month": key, "exclude": [{"user_id": nadine, "reason": " "}]}).status_code == 422
    # Only the farm manager posts payroll; the accountant reads it.
    leave_out = [{"user_id": nadine, "reason": "Volunteer that day"}]
    assert client.post(f"{API}/payroll/runs", headers=auth_headers(client, NADINE_EMAIL), json={"month": key, "exclude": leave_out}).status_code == 403
    r = client.post(f"{API}/payroll/runs", headers=h, json={"month": key, "exclude": leave_out})
    assert r.status_code == 201, r.text
    run = r.json()
    assert run["state"] == "posted" and run["total"] == {"USD": 990.0} and run["excluded"][0]["reason"] == "Volunteer that day"
    lines = {x["user_id"]: x for x in run["lines"]}
    assert set(lines) == {KARIM, LAYLA} and lines[KARIM]["bases"] == ["daily"] and not lines[KARIM]["paid"]
    expense = db.get(models.Expense, lines[KARIM]["expense_id"])
    db.refresh(expense)
    assert (expense.category, expense.amount, expense.payment_status, expense.activity) == ("labor", 90.0, "pending", "dairy")
    assert (expense.linked_entity_type, expense.linked_entity_id) == ("payroll_line", lines[KARIM]["id"])
    earned = expense.incurred_at.replace(tzinfo=expense.incurred_at.tzinfo or timezone.utc).astimezone(TZ).date()
    assert earned.replace(day=1) == month  # the month it was earned

    again = client.post(f"{API}/payroll/runs", headers=h, json={"month": key, "exclude": leave_out})
    assert again.status_code == 200 and again.json()["id"] == run["id"]  # a retry: one run
    assert db.scalar(select(models.Expense.id).where(models.Expense.linked_entity_type == "payroll_line").limit(5)) is not None
    assert len(db.scalars(select(pm.PayrollLine)).all()) == 2

    mine = client.get(f"{API}/me/pay", headers=auth_headers(client, "karim.worker@origami.farm")).json()
    assert [(x["month"], x["amount"], x["currency"], x["paid"]) for x in mine] == [(key, 90.0, "USD", False)]
    assert client.get(f"{API}/payroll/runs", headers=auth_headers(client, "karim.worker@origami.farm")).status_code == 403
    assert client.get(f"{API}/payroll/runs", headers=auth_headers(client, NADINE_EMAIL)).status_code == 200

    # Voided with its reason: the wages are no longer owed.
    assert client.post(f"{API}/payroll/runs/{run['id']}/void", headers=h, json={"reason": ""}).status_code == 422
    v = client.post(f"{API}/payroll/runs/{run['id']}/void", headers=h, json={"reason": "Karim's rate was wrong"})
    assert v.status_code == 200 and v.json()["state"] == "voided"
    db.refresh(expense)
    assert expense.status == "cancelled" and "Karim's rate was wrong" in expense.cancel_reason
    assert client.post(f"{API}/payroll/runs/{run['id']}/void", headers=h, json={"reason": "again"}).status_code == 409
    assert client.get(f"{API}/me/pay", headers=auth_headers(client, "karim.worker@origami.farm")).json() == []

    # Posted again: a new run; once Karim is paid it cannot be voided.
    second = client.post(f"{API}/payroll/runs", headers=h, json={"month": key, "exclude": leave_out})
    assert second.status_code == 201 and second.json()["id"] != run["id"]
    karim_line = next(x for x in second.json()["lines"] if x["user_id"] == KARIM)
    assert client.post(f"{API}/finance/expenses/{karim_line['expense_id']}/paid", headers=h, json={}).status_code == 200
    got = client.get(f"{API}/payroll/runs/{second.json()['id']}", headers=h).json()
    assert got["paid_lines"] == 1
    blocked = client.post(f"{API}/payroll/runs/{got['id']}/void", headers=h, json={"reason": "Too late"})
    assert blocked.status_code == 409 and "Karim Youssef" in blocked.json()["detail"]
    assert [x["state"] for x in client.get(f"{API}/payroll/runs", headers=h).json()] == ["posted", "voided"]


def test_hourly_pay_without_attendance_stops_the_run(client, db_session):
    db, _ = db_session
    h = auth_headers(client)
    month = _last_month()
    start = (month - timedelta(days=3)).isoformat()
    assert client.post(f"{API}/employees/{KARIM}/pay-rates", headers=h,
                       json={"basis": "hourly", "amount": 5, "currency": "USD", "valid_from": start}).status_code == 201
    p = client.get(f"{API}/payroll/preview", headers=h, params={"month": month.isoformat()[:7]}).json()
    karim = next(x for x in p["people"] if x["user_id"] == KARIM)
    assert karim["pay"] == {} and "No attendance recorded" in karim["problem"]
    # Nothing else to pay once he is left out: nothing is posted.
    r = client.post(f"{API}/payroll/runs", headers=h, json={"month": month.isoformat()[:7],
                                                            "exclude": [{"user_id": KARIM, "reason": "Was away all month"}]})
    assert r.status_code == 422 and "Nothing to pay" in r.json()["detail"]
    assert db.scalar(select(pm.PayrollRun)) is None
