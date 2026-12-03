"""Personnel (vision gap W9): attendance per farm day, pay rates and the labour
summary. Attendance is recorded under Employees (create; a void needs edit);
pay rates need the Employees approval right; the summary shows money only to
someone with that right or with Finance."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from fastapi import APIRouter, Depends, HTTPException, Response, status
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_any_permission, require_permission, user_can
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import models
from app.services import farm_time
from app.services import labour_attribution_service as la
from app.services import personnel_service as ps

router = APIRouter(tags=["personnel"])
_VIEW = require_permission(perms.EMPLOYEES, perms.VIEW)
_RECORD = require_permission(perms.EMPLOYEES, perms.CREATE)
_VOID = require_permission(perms.EMPLOYEES, perms.EDIT)
_PAY = require_permission(perms.EMPLOYEES, perms.APPROVE)
# Labour hours are the Employees screen's; their cost is also Finance's.
_SUMMARY = require_any_permission(perms.EMPLOYEES, perms.FINANCE, action=perms.VIEW)


class AttendanceIn(BaseModel):
    user_id: str
    work_date: date
    status: str = Field(description="present | absent | leave | sick")
    hours: float | None = None
    check_in: datetime | None = None
    check_out: datetime | None = None
    reason: str | None = Field(None, max_length=300)


class WorkTimeIn(BaseModel):
    user_id: str | None = Field(None, description="Whose time; omitted: the person recording it")
    work_date: date
    hours: float
    target_type: str = Field(description="animal | group | crop_cycle | work_order | activity")
    target_id: str = Field(..., max_length=36)
    task: str | None = None
    notes: str | None = Field(None, max_length=300)
    client_ref: str | None = Field(None, max_length=64, description="Generated on the tablet; a resend is the same entry")


class ClockIn(BaseModel):
    at: datetime = Field(description="The tablet's time at the tap (with its offset); an offline tap keeps its real time")


class VoidIn(BaseModel):
    reason: str = Field(..., max_length=300)


class PayRateIn(BaseModel):
    basis: str = Field(description="hourly | daily | monthly")
    amount: float
    currency: str = "USD"
    valid_from: date
    notes: str | None = Field(None, max_length=1000)


def _run(fn):
    try:
        return fn()
    except (ps.PersonnelError, la.AttributionError) as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


def _money(db: Session, user: models.User) -> bool:
    return user_can(db, user, perms.EMPLOYEES, perms.APPROVE) or user_can(db, user, perms.FINANCE, perms.VIEW)


def _period(db: Session, farm_id: str, start: date | None, end: date | None) -> tuple[date, date]:
    end = end or farm_time.today(db, farm_id)
    return start or end - timedelta(days=29), end


def _names(db: Session, farm_id: str) -> dict[str, str]:
    return dict(db.execute(select(models.User.id, models.User.name).where(models.User.farm_id == farm_id)).all())


@router.get("/attendance/day")
def day_sheet(day: date | None = None, db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> dict:
    """Everyone active, with their record of the day or none yet."""
    day = day or farm_time.today(db, user.farm_id)
    return {"date": day.isoformat(), "people": ps.day_sheet(db, user.farm_id, day)}


@router.get("/attendance")
def attendance(start: date | None = None, end: date | None = None, user_id: str | None = None, include_voided: bool = False,
               db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> list[dict]:
    start, end = _period(db, user.farm_id, start, end)
    names = _names(db, user.farm_id)
    return [ps.attendance_dict(r, names) for r in ps.attendance_list(db, user.farm_id, start, end, user_id=user_id, include_voided=include_voided)]


@router.get("/me/attendance")
def my_attendance(start: date | None = None, end: date | None = None, db: Session = Depends(get_db),
                  user: models.User = Depends(get_current_user)) -> list[dict]:
    """A person's own days, whatever their grants."""
    start, end = _period(db, user.farm_id, start, end)
    return [ps.attendance_dict(r, {user.id: user.name}) for r in ps.attendance_list(db, user.farm_id, start, end, user_id=user.id)]


@router.post("/attendance", status_code=status.HTTP_201_CREATED)
def record(payload: AttendanceIn, db: Session = Depends(get_db), user: models.User = Depends(_RECORD)) -> dict:
    rec = _run(lambda: ps.record_attendance(db, user, user_id=payload.user_id, work_date=payload.work_date, status=payload.status,
                                            hours=payload.hours, check_in=payload.check_in, check_out=payload.check_out, reason=payload.reason))
    db.commit()
    return ps.attendance_dict(rec, _names(db, user.farm_id))


# --------------------------------------------- clock in / out (vision gap W12)
@router.post("/me/clock-in", status_code=status.HTTP_201_CREATED)
def clock_in(payload: ClockIn, response: Response, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> dict:
    """The signed-in person clocks in: the day's attendance, present from that
    time. The same tap sent again (an offline replay) is the same record."""
    rec, new = _run(lambda: ps.clock_in(db, user, at=payload.at))
    db.commit()
    if not new:
        response.status_code = status.HTTP_200_OK
    return ps.attendance_dict(rec, {user.id: user.name})


@router.post("/me/clock-out")
def clock_out(payload: ClockIn, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> dict:
    """Completes the person's open shift with the time out and its hours."""
    rec = _run(lambda: ps.clock_out_self(db, user, at=payload.at))
    db.commit()
    return ps.attendance_dict(rec, {user.id: user.name})


@router.post("/attendance/{record_id}/clock-out")
def close_shift(record_id: str, payload: ClockIn, db: Session = Depends(get_db), user: models.User = Depends(_VOID)) -> dict:
    """A shift left open (forgotten clock-out): the manager sets the time out."""
    rec = _run(lambda: ps.get_attendance(db, user.farm_id, record_id))
    rec, _ = _run(lambda: ps.clock_out(db, user, rec, at=payload.at))
    db.commit()
    return ps.attendance_dict(rec, _names(db, user.farm_id))


@router.get("/me/clock")
def my_clock(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> dict:
    """Today's record and any shift still open (from an earlier day too)."""
    day = farm_time.today(db, user.farm_id)
    today = ps.attendance_list(db, user.farm_id, day, day, user_id=user.id)
    left = ps.open_shift(db, user.farm_id, user.id)
    names = {user.id: user.name}
    # A shift open longer than they can close themselves waits for the manager.
    stale = left is not None and ps.shift_too_long(left)
    return {"date": day.isoformat(), "today": ps.attendance_dict(today[0], names) if today else None,
            "open": ps.attendance_dict(left, names) if left and not stale else None,
            "forgotten": ps.attendance_dict(left, names) if stale else None}


@router.post("/attendance/{record_id}/void")
def void(record_id: str, payload: VoidIn, db: Session = Depends(get_db), user: models.User = Depends(_VOID)) -> dict:
    rec = _run(lambda: ps.void_attendance(db, user, ps.get_attendance(db, user.farm_id, record_id), reason=payload.reason))
    db.commit()
    return ps.attendance_dict(rec, _names(db, user.farm_id))


@router.get("/employees/{employee_id}/pay-rates")
def pay_rates(employee_id: str, db: Session = Depends(get_db), user: models.User = Depends(_PAY)) -> list[dict]:
    _run(lambda: ps._employee(db, user.farm_id, employee_id))
    return [ps.rate_dict(r) for r in ps.rates(db, user.farm_id, employee_id)]


@router.post("/employees/{employee_id}/pay-rates", status_code=status.HTTP_201_CREATED)
def set_pay_rate(employee_id: str, payload: PayRateIn, db: Session = Depends(get_db), user: models.User = Depends(_PAY)) -> dict:
    rate = _run(lambda: ps.set_rate(db, user, user_id=employee_id, basis=payload.basis, amount=payload.amount, currency=payload.currency,
                                    valid_from=payload.valid_from, notes=payload.notes))
    db.commit()
    return ps.rate_dict(rate)


@router.get("/labour/summary")
def labour_summary(start: date | None = None, end: date | None = None, db: Session = Depends(get_db), user: models.User = Depends(_SUMMARY)) -> dict:
    start, end = _period(db, user.farm_id, start, end)
    money = _money(db, user)
    out = _run(lambda: ps.labour_summary(db, user.farm_id, start, end, with_money=money))
    out["with_money"] = money
    return out


# ------------------------------------------------- labour cost attribution (W10)
@router.get("/work-time/targets")
def work_time_targets(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> dict:
    """The groups, crop cycles, open work orders and activities time can be put against."""
    return la.targets(db, user.farm_id)


@router.get("/work-time/day")
def work_time_day(day: date | None = None, db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> dict:
    """Everyone active that day: hours at work, each piece of work, allocated and unallocated."""
    day = day or farm_time.today(db, user.farm_id)
    return {"date": day.isoformat(), "people": la.day_sheet(db, user.farm_id, day)}


@router.get("/me/work-time")
def my_work_time(day: date | None = None, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> dict:
    day = day or farm_time.today(db, user.farm_id)
    return {"date": day.isoformat(), "people": la.day_sheet(db, user.farm_id, day, user_id=user.id),
            "suggested": la.suggestions(db, user.farm_id, user.id)}


@router.post("/work-time", status_code=status.HTTP_201_CREATED)
def record_work_time(payload: WorkTimeIn, response: Response, db: Session = Depends(get_db),
                     user: models.User = Depends(get_current_user)) -> dict:
    """A person records their own time; someone else's needs Employees create."""
    whose = payload.user_id or user.id
    if whose != user.id and not user_can(db, user, perms.EMPLOYEES, perms.CREATE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Recording someone else's work time needs Employees — ask the farm manager.")
    entry, new = _run(lambda: la.record_entry(db, user, user_id=whose, work_date=payload.work_date, hours=payload.hours,
                                              target_type=payload.target_type, target_id=payload.target_id, task=payload.task,
                                              notes=payload.notes, client_ref=payload.client_ref))
    db.commit()
    if not new:
        response.status_code = status.HTTP_200_OK
    return la.entry_dict(entry)


@router.post("/work-time/{entry_id}/void")
def void_work_time(entry_id: str, payload: VoidIn, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> dict:
    """A correction: the person's own entry, or anyone's with Employees edit."""
    entry = _run(lambda: la.get_entry(db, user.farm_id, entry_id))
    if entry.user_id != user.id and not user_can(db, user, perms.EMPLOYEES, perms.EDIT):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Correcting someone else's work time needs Employees edit.")
    _run(lambda: la.void_entry(db, user, entry, reason=payload.reason))
    db.commit()
    return la.entry_dict(entry)


@router.get("/labour/attribution")
def labour_attribution(start: date | None = None, end: date | None = None, db: Session = Depends(get_db),
                       user: models.User = Depends(_SUMMARY)) -> dict:
    """Labour by animal, group, crop cycle, work order and activity: hours, cost
    at the rate in force, unallocated and unpriced, each line traceable to its
    person, rate and work record. Money for Employees approval or Finance."""
    start, end = _period(db, user.farm_id, start, end)
    return _run(lambda: la.report(db, user.farm_id, start, end, with_money=_money(db, user)))
