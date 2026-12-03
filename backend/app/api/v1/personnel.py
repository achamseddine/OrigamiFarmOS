"""Personnel (vision gap W9): attendance per farm day, pay rates and the labour
summary. Attendance is recorded under Employees (create; a void needs edit);
pay rates need the Employees approval right; the summary shows money only to
someone with that right or with Finance.

Payroll (W10): a month's wages posted once as labour expenses — posted and
voided with the Employees approval right; read also with Finance; each person
reads their own."""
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
from app.services import payroll_service as payroll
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


class LeftOut(BaseModel):
    user_id: str
    reason: str = Field(..., max_length=300)


class PayrollIn(BaseModel):
    month: str = Field(description="YYYY-MM, a month that is over")
    exclude: list[LeftOut] = Field(default_factory=list)


class VoidIn(BaseModel):
    reason: str = Field(..., max_length=300)


class PayRateIn(BaseModel):
    basis: str = Field(description="hourly | daily | monthly")
    amount: float
    currency: str = "USD"
    valid_from: date
    notes: str | None = Field(None, max_length=1000)


def _payroll_reader(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> models.User:
    if not (user_can(db, user, perms.EMPLOYEES, perms.APPROVE) or user_can(db, user, perms.FINANCE, perms.VIEW)):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Payroll is the farm manager's (Employees approval) or Finance's.")
    return user


def _run(fn):
    try:
        return fn()
    except ps.PersonnelError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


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
    money = user_can(db, user, perms.EMPLOYEES, perms.APPROVE) or user_can(db, user, perms.FINANCE, perms.VIEW)
    out = _run(lambda: ps.labour_summary(db, user.farm_id, start, end, with_money=money))
    out["with_money"] = money
    return out


# ---------------------------------------------------------------- payroll (W10)
@router.get("/payroll/preview")
def payroll_preview(month: str, db: Session = Depends(get_db), user: models.User = Depends(_payroll_reader)) -> dict:
    """What the month's run would post, person by person, and what stops it."""
    return _run(lambda: payroll.preview(db, user.farm_id, payroll.parse_month(month)))


@router.get("/payroll/runs")
def payroll_runs(db: Session = Depends(get_db), user: models.User = Depends(_payroll_reader)) -> list[dict]:
    return payroll.runs(db, user.farm_id)


@router.get("/payroll/runs/{run_id}")
def payroll_run(run_id: str, db: Session = Depends(get_db), user: models.User = Depends(_payroll_reader)) -> dict:
    return payroll.run_dict(db, _run(lambda: payroll.get_run(db, user.farm_id, run_id)))


@router.post("/payroll/runs", status_code=status.HTTP_201_CREATED)
def post_payroll(payload: PayrollIn, response: Response, db: Session = Depends(get_db), user: models.User = Depends(_PAY)) -> dict:
    """Posts the month once; the month already posted answers 200 with that run."""
    run, created = _run(lambda: payroll.post_run(db, user, month=payroll.parse_month(payload.month),
                                                 exclude=[x.model_dump() for x in payload.exclude]))
    db.commit()
    if not created:
        response.status_code = status.HTTP_200_OK
    return payroll.run_dict(db, run)


@router.post("/payroll/runs/{run_id}/void")
def void_payroll(run_id: str, payload: VoidIn, db: Session = Depends(get_db), user: models.User = Depends(_PAY)) -> dict:
    run = _run(lambda: payroll.void_run(db, user, payroll.get_run(db, user.farm_id, run_id), reason=payload.reason))
    db.commit()
    return payroll.run_dict(db, run)


@router.get("/me/pay")
def my_pay(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> list[dict]:
    """A person's own wages, month by month, whatever their grants."""
    return payroll.my_pay(db, user)
