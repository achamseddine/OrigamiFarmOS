"""Personnel (vision gap W9): attendance, pay rates, labour hours and cost.

Attendance: one record per person per farm day (the farm's calendar, in its
time zone). Present with the hours worked — given, or from the times in and
out — or away: absent, on leave, sick. The same record sent again is one
record; a different record for a day already recorded is refused, because a
correction is a void (with its reason) and a new record, never an edit.

Pay rates: by the hour, the day or the month, in USD or LBP, from a date. A
new rate closes the one before it the day before it starts; a rate is never
edited, so past work keeps the cost it had.

Labour summary, per person over a period:
- days present, absent, on leave and sick; hours attended;
- hours booked against work — crop cycle operations (`performed_by`),
  equipment work orders (`maintenance_labour.user_id`), visit rosters — and the
  hours attended that are booked against nothing;
- the cost at the rate in force each day: hourly × hours; daily × days present;
  a monthly salary accrued per calendar day of the period (absences are not
  deducted: the farm's leave policy is not recorded). A day present without
  hours on an hourly rate, or any day without a rate, is unpriced — counted
  and said, never priced at zero. Amounts stay in each rate's currency.

What the farm is told (Today's Priorities):
- an absence that leaves a duty with nobody: Karim is sick, he milks the
  dairy group, and no one else present is responsible for milking it;
- attendance not recorded by 10:00 for people due at work that day (only on
  a farm that records attendance at all).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, time, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import permissions as perms
from app.domain import crop_models as cpm
from app.domain import maintenance_models as mm
from app.domain import models
from app.domain import personnel_models as pm
from app.domain import visits_models as vm
from app.repositories.base import ensure_utc, new_id, now, write_audit_log, write_event
from app.services import farm_time
from app.services.responsibility_service import scope_name

MODULE = perms.EMPLOYEES
STATUSES = ("present", "absent", "leave", "sick")
AWAY = ("absent", "leave", "sick")
BASES = ("hourly", "daily", "monthly")
CURRENCIES = ("USD", "LBP")
# After this local hour, a working day without attendance is an item.
ATTENDANCE_DUE_HOUR = 10
# A farm that has recorded no attendance in this many days does not use it.
IN_USE_DAYS = 14
MAX_PERIOD_DAYS = 366
WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
DUTY_LABEL = {"milking": "Milking", "feeding": "Feeding", "observation": "Observations", "health_care": "Health care",
              "egg_collection": "Egg collection", "crop_care": "Crop care", "harvest": "Harvest"}
AWAY_LABEL = {"absent": "absent", "leave": "on leave", "sick": "sick"}


class PersonnelError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _employee(db: Session, farm_id: str, user_id: str) -> models.User:
    u = db.get(models.User, user_id)
    if u is None or u.farm_id != farm_id:
        raise PersonnelError("Employee not found", 404)
    return u


# ---------------------------------------------------------------- attendance
def record_attendance(db: Session, by: models.User, *, user_id: str, work_date: date, status: str, hours: float | None = None,
                      check_in: datetime | None = None, check_out: datetime | None = None, reason: str | None = None,
                      event: str = "attendance_recorded") -> pm.Attendance:
    if status not in STATUSES:
        raise PersonnelError(f"status must be one of {list(STATUSES)}")
    emp = _employee(db, by.farm_id, user_id)
    if not emp.active or emp.employment_status not in ("active", None):
        raise PersonnelError(f"{emp.name} is not an active employee.")
    tz = farm_time.farm_tz(db, by.farm_id)
    if work_date > farm_time.local_day(tz):
        raise PersonnelError("Attendance is recorded for today or a past day, not a future one.")
    reason = (reason or "").strip()[:300] or None
    if status in AWAY:
        if hours or check_in or check_out:
            raise PersonnelError(f"{emp.name} is {AWAY_LABEL[status]}: no hours or times for that day.")
        hours = None
    else:
        check_in = ensure_utc(check_in) if check_in else None
        check_out = ensure_utc(check_out) if check_out else None
        for t in (check_in, check_out):
            if t is not None and farm_time.local_day(tz, t) != work_date:
                raise PersonnelError("The times in and out must be on the day recorded.")
        if check_in and check_out:
            if check_out <= check_in:
                raise PersonnelError("The time out must be after the time in.")
            derived = round((check_out - check_in).total_seconds() / 3600, 2)
            if hours is None:
                hours = derived
            elif abs(hours - derived) > 0.01:
                raise PersonnelError(f"{hours} h does not match the times in and out ({derived} h).")
        if hours is not None and not 0 < hours <= 24:
            raise PersonnelError("Hours worked are more than 0 and at most 24.")
    existing = db.scalar(select(pm.Attendance).where(pm.Attendance.user_id == emp.id, pm.Attendance.work_date == work_date,
                                                     pm.Attendance.state == "active"))
    if existing is not None:
        if existing.status == status and existing.hours == hours:
            return existing  # the same record sent again (a retry, an offline replay): one record
        raise PersonnelError(f"{emp.name} is already recorded {_said(existing)} on {work_date.isoformat()}. "
                             "To correct it, void that record with the reason, then record the day again.", 409)
    rec = pm.Attendance(id=new_id(), farm_id=by.farm_id, user_id=emp.id, work_date=work_date, status=status, hours=hours,
                        check_in=check_in, check_out=check_out, reason=reason, state="active", recorded_by=by.id, recorded_at=now())
    db.add(rec)
    try:
        with db.begin_nested():
            db.flush()
    except IntegrityError as exc:  # recorded at the same moment from another tablet
        raise PersonnelError(f"{emp.name} was just recorded for {work_date.isoformat()} by someone else.", 409) from exc
    said = f"clocked in at {_hm(db, check_in, by.farm_id)}" if event == "attendance_clocked_in" else _said(rec)
    write_audit_log(db, farm_id=by.farm_id, user_id=by.id, action=event, entity_type="attendance", entity_id=rec.id,
                    module_code=MODULE, summary=f"{emp.name} {said} on {work_date.isoformat()}")
    write_event(db, farm_id=by.farm_id, entity_type="attendance", entity_id=rec.id, event_type=event,
                payload={"user_id": emp.id, "work_date": work_date.isoformat(), "status": status, "hours": hours,
                         "check_in": check_in.isoformat() if check_in else None}, created_by=by.id)
    return rec


# ---------------------------------------------------------------- clock in / out (W12)
# A person clocks in and out on their own tablet. Clocking in is the day's
# attendance record (present, time in); clocking out completes that open
# record once (time out, hours) — it is never rewritten afterwards: a wrong
# day is voided with the reason and recorded again, as before. The time is
# the tablet's at the tap, so a clock-in made offline keeps its real time.
CLOCK_SKEW = timedelta(minutes=5)
MAX_SHIFT_HOURS = 24
OPEN_SHIFT_HOURS = 14
_SAME = timedelta(seconds=1)


def _hm(db: Session, t: datetime | None, farm_id: str | None = None) -> str:
    if t is None:
        return "?"
    return ensure_utc(t).strftime("%H:%M") if farm_id is None else ensure_utc(t).astimezone(farm_time.farm_tz(db, farm_id)).strftime("%H:%M")


def _not_future(at: datetime, what: str) -> datetime:
    at = ensure_utc(at)
    if at > now() + CLOCK_SKEW:
        raise PersonnelError(f"The time {what} is in the future: check the tablet's date and time.")
    return at


def open_shift(db: Session, farm_id: str, user_id: str) -> pm.Attendance | None:
    """The person's latest active record with a time in and no time out."""
    return db.scalar(select(pm.Attendance).where(pm.Attendance.farm_id == farm_id, pm.Attendance.user_id == user_id,
                                                 pm.Attendance.state == "active", pm.Attendance.status == "present",
                                                 pm.Attendance.check_in.is_not(None), pm.Attendance.check_out.is_(None))
                     .order_by(pm.Attendance.work_date.desc()).limit(1))


def shift_too_long(rec: pm.Attendance) -> bool:
    return rec.check_in is not None and now() - ensure_utc(rec.check_in) > timedelta(hours=OPEN_SHIFT_HOURS)


def clock_in(db: Session, by: models.User, *, at: datetime) -> tuple[pm.Attendance, bool]:
    """(record, new). The same tap sent again (an offline replay) is the same record."""
    at = _not_future(at, "in")
    tz = farm_time.farm_tz(db, by.farm_id)
    day = farm_time.local_day(tz, at)
    existing = db.scalar(select(pm.Attendance).where(pm.Attendance.user_id == by.id, pm.Attendance.work_date == day,
                                                     pm.Attendance.state == "active"))
    if existing is not None:
        if existing.status == "present" and existing.check_in is not None and abs(ensure_utc(existing.check_in) - at) <= _SAME:
            return existing, False
        if existing.status == "present" and existing.check_in is not None:
            raise PersonnelError(f"You already clocked in at {_hm(db, existing.check_in, by.farm_id)} on {day.isoformat()}.", 409)
        raise PersonnelError(f"You are already recorded {_said(existing)} on {day.isoformat()}. "
                             "Ask the farm manager to correct it if that is wrong.", 409)
    # A shift forgotten open on an earlier day does not block today: it stays
    # open for the manager to close (open_shift_signals), never guessed.
    rec = record_attendance(db, by, user_id=by.id, work_date=day, status="present", check_in=at, event="attendance_clocked_in")
    return rec, True


def clock_out(db: Session, by: models.User, rec: pm.Attendance, *, at: datetime) -> tuple[pm.Attendance, bool]:
    """Completes an open shift: time out and the hours between. (record, changed)."""
    at = _not_future(at, "out")
    if rec.state != "active" or rec.status != "present" or rec.check_in is None:
        raise PersonnelError("There is no open shift to clock out of.", 409)
    if rec.check_out is not None:
        if abs(ensure_utc(rec.check_out) - at) <= _SAME:
            return rec, False  # the same tap sent again
        raise PersonnelError(f"Already clocked out at {_hm(db, rec.check_out, rec.farm_id)}. "
                             "To correct it, void the day with the reason and record it again.", 409)
    check_in = ensure_utc(rec.check_in)
    if at <= check_in:
        raise PersonnelError(f"The time out must be after the time in ({_hm(db, check_in, rec.farm_id)}).")
    hours = round((at - check_in).total_seconds() / 3600, 2)
    if by.id == rec.user_id and hours > OPEN_SHIFT_HOURS:
        raise PersonnelError(f"That is {hours:g} h after clocking in at {_hm(db, check_in, rec.farm_id)} on {rec.work_date.isoformat()}. "
                             "If you forgot to clock out, ask the farm manager to set the time you left.")
    if hours > MAX_SHIFT_HOURS:
        raise PersonnelError(f"That is {hours:g} h after clocking in — more than {MAX_SHIFT_HOURS} h. "
                             "Ask the farm manager to record the day with its hours.")
    rec.check_out, rec.hours = at, hours
    who = "" if by.id == rec.user_id else f" (closed by {by.name})"
    write_audit_log(db, farm_id=rec.farm_id, user_id=by.id, action="attendance_clocked_out", entity_type="attendance", entity_id=rec.id,
                    module_code=MODULE, summary=f"Clocked out at {_hm(db, at, rec.farm_id)} on {rec.work_date.isoformat()}: {hours:g} h{who}"[:500])
    write_event(db, farm_id=rec.farm_id, entity_type="attendance", entity_id=rec.id, event_type="attendance_clocked_out",
                payload={"user_id": rec.user_id, "work_date": rec.work_date.isoformat(), "check_out": at.isoformat(), "hours": hours,
                         "by_self": by.id == rec.user_id}, created_by=by.id)
    return rec, True


def clock_out_self(db: Session, by: models.User, *, at: datetime) -> pm.Attendance:
    """The person's own clock-out: their open shift; a resend after it was
    closed at this same time returns that record."""
    rec = open_shift(db, by.farm_id, by.id)
    if rec is None:
        rec = db.scalar(select(pm.Attendance).where(pm.Attendance.farm_id == by.farm_id, pm.Attendance.user_id == by.id,
                                                    pm.Attendance.state == "active", pm.Attendance.check_out.is_not(None))
                        .order_by(pm.Attendance.check_out.desc()).limit(1))
        # Only a recent shift (today's or a night shift's): a replay, or "already clocked out".
        if rec is None or rec.work_date < farm_time.today(db, by.farm_id) - timedelta(days=1):
            raise PersonnelError("You have not clocked in.", 409)
    return clock_out(db, by, rec, at=at)[0]


def _said(rec: pm.Attendance) -> str:
    if rec.status == "present":
        return f"present ({rec.hours:g} h)" if rec.hours is not None else "present"
    return AWAY_LABEL[rec.status]


def void_attendance(db: Session, by: models.User, rec: pm.Attendance, *, reason: str) -> pm.Attendance:
    reason = (reason or "").strip()
    if not reason:
        raise PersonnelError("Say why this attendance record is voided.")
    if rec.state == "voided":
        raise PersonnelError("This record is already voided.", 409)
    rec.state, rec.void_reason, rec.voided_by, rec.voided_at = "voided", reason[:300], by.id, now()
    write_audit_log(db, farm_id=rec.farm_id, user_id=by.id, action="attendance_voided", entity_type="attendance", entity_id=rec.id,
                    module_code=MODULE, summary=f"Attendance of {rec.work_date.isoformat()} voided: {reason}"[:500])
    write_event(db, farm_id=rec.farm_id, entity_type="attendance", entity_id=rec.id, event_type="attendance_voided",
                payload={"user_id": rec.user_id, "work_date": rec.work_date.isoformat(), "reason": reason}, created_by=by.id)
    return rec


def get_attendance(db: Session, farm_id: str, record_id: str) -> pm.Attendance:
    rec = db.get(pm.Attendance, record_id)
    if rec is None or rec.farm_id != farm_id:
        raise PersonnelError("Attendance record not found", 404)
    return rec


def attendance_list(db: Session, farm_id: str, start: date, end: date, *, user_id: str | None = None,
                    include_voided: bool = False) -> list[pm.Attendance]:
    q = select(pm.Attendance).where(pm.Attendance.farm_id == farm_id, pm.Attendance.work_date >= start, pm.Attendance.work_date <= end)
    if user_id:
        q = q.where(pm.Attendance.user_id == user_id)
    if not include_voided:
        q = q.where(pm.Attendance.state == "active")
    return list(db.scalars(q.order_by(pm.Attendance.work_date.desc(), pm.Attendance.recorded_at.desc())))


def attendance_dict(rec: pm.Attendance, names: dict[str, str] | None = None) -> dict:
    return {"id": rec.id, "user_id": rec.user_id, "name": (names or {}).get(rec.user_id), "work_date": rec.work_date.isoformat(),
            "status": rec.status, "hours": rec.hours, "check_in": ensure_utc(rec.check_in).isoformat() if rec.check_in else None,
            "check_out": ensure_utc(rec.check_out).isoformat() if rec.check_out else None, "reason": rec.reason, "state": rec.state,
            "void_reason": rec.void_reason, "recorded_by": rec.recorded_by, "self_recorded": rec.recorded_by == rec.user_id,
            "open": rec.state == "active" and rec.status == "present" and rec.check_in is not None and rec.check_out is None}


def day_sheet(db: Session, farm_id: str, day: date) -> list[dict]:
    """Every active employee with their record of the day (or none yet), and
    whether the day is one of their working days."""
    recs = {r.user_id: r for r in attendance_list(db, farm_id, day, day)}
    out = []
    for u in db.scalars(select(models.User).where(models.User.farm_id == farm_id, models.User.active.is_(True)).order_by(models.User.name)):
        rec = recs.get(u.id)
        out.append({"user_id": u.id, "name": u.name, "job_title": u.job_title, "role": u.role,
                    "working_day": _works_on(u, day), "record": attendance_dict(rec) if rec else None})
    return out


def _works_on(u: models.User, day: date) -> bool | None:
    """True/False from their working days; None when not set."""
    if not u.working_days:
        return None
    return WEEKDAYS[day.weekday()] in {str(d).lower()[:3] for d in u.working_days}


# ---------------------------------------------------------------- pay rates
def set_rate(db: Session, by: models.User, *, user_id: str, basis: str, amount: float, currency: str, valid_from: date,
             notes: str | None = None) -> pm.PayRate:
    if basis not in BASES:
        raise PersonnelError(f"basis must be one of {list(BASES)}")
    currency = (currency or "").upper()
    if currency not in CURRENCIES:
        raise PersonnelError(f"currency must be one of {list(CURRENCIES)}")
    if amount is None or amount < 0:
        raise PersonnelError("The amount is zero or more.")
    emp = _employee(db, by.farm_id, user_id)
    latest = db.scalar(select(pm.PayRate).where(pm.PayRate.user_id == emp.id).order_by(pm.PayRate.valid_from.desc()))
    if latest is not None:
        if valid_from <= latest.valid_from:
            raise PersonnelError(f"{emp.name} has a rate from {latest.valid_from.isoformat()}; a new rate starts after it "
                                 "(past rates are kept as they were).", 409)
        latest.valid_to = valid_from - timedelta(days=1)
    rate = pm.PayRate(id=new_id(), farm_id=by.farm_id, user_id=emp.id, basis=basis, amount=float(amount), currency=currency,
                      valid_from=valid_from, notes=(notes or "").strip() or None, created_by=by.id, created_at=now())
    db.add(rate)
    db.flush()
    write_audit_log(db, farm_id=by.farm_id, user_id=by.id, action="pay_rate_set", entity_type="user", entity_id=emp.id, module_code=MODULE,
                    summary=f"{emp.name}: {amount:g} {currency} {basis} from {valid_from.isoformat()}")
    write_event(db, farm_id=by.farm_id, entity_type="user", entity_id=emp.id, event_type="pay_rate_set",
                payload={"rate_id": rate.id, "basis": basis, "currency": currency, "valid_from": valid_from.isoformat()}, created_by=by.id)
    return rate


def rates(db: Session, farm_id: str, user_id: str) -> list[pm.PayRate]:
    return list(db.scalars(select(pm.PayRate).where(pm.PayRate.farm_id == farm_id, pm.PayRate.user_id == user_id)
                           .order_by(pm.PayRate.valid_from.desc())))


def rate_dict(r: pm.PayRate) -> dict:
    return {"id": r.id, "user_id": r.user_id, "basis": r.basis, "amount": r.amount, "currency": r.currency,
            "valid_from": r.valid_from.isoformat(), "valid_to": r.valid_to.isoformat() if r.valid_to else None, "notes": r.notes}


def _rate_on(user_rates: list[pm.PayRate], day: date) -> pm.PayRate | None:
    for r in user_rates:
        if r.valid_from <= day and (r.valid_to is None or day <= r.valid_to):
            return r
    return None


def _days_in_month(day: date) -> int:
    nxt = date(day.year + (day.month == 12), day.month % 12 + 1, 1)
    return (nxt - date(day.year, day.month, 1)).days


# ---------------------------------------------------------------- summary
def labour_summary(db: Session, farm_id: str, start: date, end: date, *, with_money: bool) -> dict:
    if end < start:
        raise PersonnelError("The period ends before it starts.")
    if (end - start).days >= MAX_PERIOD_DAYS:
        raise PersonnelError(f"A period is at most {MAX_PERIOD_DAYS} days.")
    tz = farm_time.farm_tz(db, farm_id)
    lo, _ = farm_time.day_bounds(tz, start)
    _, hi = farm_time.day_bounds(tz, end)
    users = {u.id: u for u in db.scalars(select(models.User).where(models.User.farm_id == farm_id))}
    att = attendance_list(db, farm_id, start, end)
    booked: dict[str, dict[str, float]] = defaultdict(lambda: defaultdict(float))
    for op in db.scalars(select(cpm.FieldOperation).where(cpm.FieldOperation.farm_id == farm_id, cpm.FieldOperation.status == "completed",
                                                          cpm.FieldOperation.performed_by.is_not(None), cpm.FieldOperation.labour_hours.is_not(None),
                                                          cpm.FieldOperation.completed_at >= lo, cpm.FieldOperation.completed_at < hi)):
        booked[op.performed_by]["crops"] += op.labour_hours
    for lab, wo in db.execute(select(mm.MaintenanceLabour, mm.MaintenanceWorkOrder).join(mm.MaintenanceWorkOrder)
                              .where(mm.MaintenanceWorkOrder.farm_id == farm_id, mm.MaintenanceLabour.user_id.is_not(None),
                                     mm.MaintenanceLabour.hours.is_not(None), mm.MaintenanceLabour.recorded_at >= lo,
                                     mm.MaintenanceLabour.recorded_at < hi)):
        booked[lab.user_id]["maintenance"] += lab.hours
    for roster, session in db.execute(select(vm.VisitStaffRoster, vm.VisitSession).join(vm.VisitSession, vm.VisitSession.id == vm.VisitStaffRoster.session_id)
                                      .where(vm.VisitStaffRoster.farm_id == farm_id, vm.VisitStaffRoster.deleted_at.is_(None),
                                             vm.VisitSession.date >= start, vm.VisitSession.date <= end)):
        span = (datetime.combine(session.date, roster.end_time) - datetime.combine(session.date, roster.start_time)).total_seconds() / 3600
        if span > 0:
            booked[roster.worker_id]["visits"] += span
    by_user: dict[str, list[pm.Attendance]] = defaultdict(list)
    for a in att:
        by_user[a.user_id].append(a)
    people = sorted(set(by_user) | set(booked), key=lambda uid: users[uid].name if uid in users else uid)
    totals: dict[str, float] = defaultdict(float)
    rows = []
    for uid in people:
        recs = by_user.get(uid, [])
        present = [r for r in recs if r.status == "present"]
        hours_known = [r.hours for r in present if r.hours is not None]
        attended = round(sum(hours_known), 2) if present else 0.0
        b = {k: round(v, 2) for k, v in booked.get(uid, {}).items()}
        booked_total = round(sum(b.values()), 2)
        row = {"user_id": uid, "name": users[uid].name if uid in users else uid,
               "days_present": len(present), "days_absent": sum(r.status == "absent" for r in recs),
               "days_leave": sum(r.status == "leave" for r in recs), "days_sick": sum(r.status == "sick" for r in recs),
               "days_without_hours": len(present) - len(hours_known), "hours_attended": attended,
               "hours_booked": booked_total, "booked_by_work": b,
               "hours_unbooked": round(attended - booked_total, 2) if present and len(hours_known) == len(present) else None}
        if with_money:
            row.update(_cost(rates(db, farm_id, uid), present, start, end))
            for cur, amt in row["cost"].items():
                totals[cur] += amt
        rows.append(row)
    out = {"start": start.isoformat(), "end": end.isoformat(), "people": rows,
           "notes": ["Hours booked: crop work, equipment work orders and visit rosters recorded with this person.",
                     "A monthly salary is counted per calendar day of the period; absences are not deducted."]}
    if with_money:
        out["total_cost"] = {k: round(v, 2) for k, v in totals.items()}
    return out


def _cost(user_rates: list[pm.PayRate], present: list[pm.Attendance], start: date, end: date) -> dict:
    cost: dict[str, float] = defaultdict(float)
    unpriced_days = 0
    for r in present:
        rate = _rate_on(user_rates, r.work_date)
        if rate is None or rate.basis == "monthly":
            unpriced_days += rate is None
            continue
        if rate.basis == "hourly":
            if r.hours is None:
                unpriced_days += 1
                continue
            cost[rate.currency] += r.hours * rate.amount
        else:
            cost[rate.currency] += rate.amount
    day = start
    while day <= end:  # salaries accrue by calendar day
        rate = _rate_on(user_rates, day)
        if rate is not None and rate.basis == "monthly":
            cost[rate.currency] += rate.amount / _days_in_month(day)
        day += timedelta(days=1)
    return {"cost": {k: round(v, 2) for k, v in cost.items()}, "unpriced_days": unpriced_days}


# ---------------------------------------------------------------- signals
def coverage_signals(db: Session, farm_id: str) -> list:
    """Today's absences that leave a duty with nobody responsible present."""
    from app.services.signals_service import Signal

    day = farm_time.today(db, farm_id)
    away = {r.user_id: r for r in attendance_list(db, farm_id, day, day) if r.status in AWAY}
    if not away:
        return []
    active = [r for r in db.scalars(select(models.WorkResponsibility).where(models.WorkResponsibility.farm_id == farm_id,
                                                                            models.WorkResponsibility.status == "active"))
              if r.valid_to is None or ensure_utc(r.valid_to) > now()]
    users = {u.id: u for u in db.scalars(select(models.User).where(models.User.farm_id == farm_id))}
    out = []
    for r in active:
        if r.user_id not in away:
            continue
        for duty in r.duties or []:
            covered = any(o.user_id not in away and o.user_id in users and users[o.user_id].active and duty in (o.duties or [])
                          and o.scope_type == r.scope_type and o.scope_id == r.scope_id for o in active if o.id != r.id)
            if covered:
                continue
            who = users[r.user_id].name if r.user_id in users else r.user_id
            what = scope_name(db, r)
            out.append(Signal(
                source_type="attendance_cover", source_id=f"{r.id}:{duty}:{day.isoformat()}", module_code=MODULE,
                notification_type="attendance_cover",
                title=f"{DUTY_LABEL.get(duty, duty)} of {what}: nobody today — {who} is {AWAY_LABEL[away[r.user_id].status]}",
                description=f"No one else present is responsible for {DUTY_LABEL.get(duty, duty).lower()} of {what}. "
                            "Give the duty to someone for today, or do it and record it.",
                priority="high", entity_type="user", entity_id=r.user_id,
                metadata={"duty": duty, "scope_type": r.scope_type, "scope_id": r.scope_id, "work_date": day.isoformat()}))
    return out


def missing_attendance_signals(db: Session, farm_id: str) -> list:
    """People due at work today with no attendance yet, after 10:00 — only on
    a farm that records attendance."""
    from app.services.signals_service import Signal

    tz = farm_time.farm_tz(db, farm_id)
    local_now = now().astimezone(tz)
    day = local_now.date()
    if local_now.time() < time(ATTENDANCE_DUE_HOUR):
        return []
    in_use = db.scalar(select(pm.Attendance.id).where(pm.Attendance.farm_id == farm_id,
                                                      pm.Attendance.work_date >= day - timedelta(days=IN_USE_DAYS)).limit(1))
    if in_use is None:
        return []
    missing = [p["name"] for p in day_sheet(db, farm_id, day) if p["record"] is None and p["working_day"]]
    if not missing:
        return []
    return [Signal(source_type="attendance_missing", source_id=day.isoformat(), module_code=MODULE, notification_type="attendance_missing",
                   title=f"Attendance not recorded today for {len(missing)} {'person' if len(missing) == 1 else 'people'}",
                   description=f"Due at work today: {', '.join(missing[:8])}{'…' if len(missing) > 8 else ''}. Record who came and who is away.",
                   priority="medium", entity_type="attendance", entity_id=day.isoformat(), metadata={"names": missing})]


def open_shift_signals(db: Session, farm_id: str) -> list:
    """Shifts clocked in more than 14 h ago and not clocked out: the hours of
    that day are unknown, so its labour cost is partial until someone sets
    the time out."""
    from app.services.signals_service import Signal

    rows = db.scalars(select(pm.Attendance).where(pm.Attendance.farm_id == farm_id, pm.Attendance.state == "active",
                                                  pm.Attendance.status == "present", pm.Attendance.check_in.is_not(None),
                                                  pm.Attendance.check_out.is_(None)))
    users = None
    out = []
    for r in rows:
        if not shift_too_long(r):
            continue
        if users is None:
            users = {u.id: u.name for u in db.scalars(select(models.User).where(models.User.farm_id == farm_id))}
        who = users.get(r.user_id, r.user_id)
        out.append(Signal(
            source_type="attendance_open", source_id=r.id, module_code=MODULE, notification_type="attendance_open",
            title=f"{who} clocked in on {r.work_date.isoformat()} at {_hm(db, r.check_in, farm_id)} and has not clocked out",
            description="Their hours for that day are unknown, so its labour cost is partial. Set the time they left on the "
                        "Employees page, or they clock out on their tablet.",
            priority="medium", entity_type="user", entity_id=r.user_id,
            metadata={"attendance_id": r.id, "work_date": r.work_date.isoformat(), "check_in": ensure_utc(r.check_in).isoformat()}))
    return out
