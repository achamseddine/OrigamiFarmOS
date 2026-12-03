"""Personnel (vision gap W9): who came to work, who was away, and what an
hour of their work costs.

* `employee_pay_rates` — what a person is paid (by the hour, the day or the
  month, in USD or LBP) from a date. A new rate closes the one before; a rate
  is never edited, so the cost of last March's work stays what it was.
* `attendance_records` — one record per person per farm day: present (with
  the hours, or the times in and out) or away (absent, on leave, sick). A
  wrong record is voided with a reason and a new one recorded; only one
  active record per person and day.
* `payroll_runs` / `payroll_lines` (W10) — a month's wages posted once: a line
  per person and currency, each one labour expense owed to that person.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import JSON, CheckConstraint, Date, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PayRate(Base):
    __tablename__ = "employee_pay_rates"
    __table_args__ = (
        CheckConstraint("basis IN ('hourly', 'daily', 'monthly')", name="ck_employee_pay_rates_basis"),
        CheckConstraint("amount >= 0", name="ck_employee_pay_rates_amount"),
        Index("ix_employee_pay_rates_user", "user_id", "valid_from"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    basis: Mapped[str] = mapped_column(String(10))
    amount: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3), default="USD")
    valid_from: Mapped[date] = mapped_column(Date)
    # The day before the next rate starts; null while it is the current rate.
    valid_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class Attendance(Base):
    __tablename__ = "attendance_records"
    __table_args__ = (
        CheckConstraint("status IN ('present', 'absent', 'leave', 'sick')", name="ck_attendance_records_status"),
        CheckConstraint("state IN ('active', 'voided')", name="ck_attendance_records_state"),
        # One active record per person and day (a correction voids first).
        Index("uq_attendance_records_active_day", "user_id", "work_date", unique=True,
              sqlite_where=text("state = 'active'"), postgresql_where=text("state = 'active'")),
        Index("ix_attendance_records_farm_day", "farm_id", "work_date"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    # The farm's calendar day (its time zone), not the UTC date.
    work_date: Mapped[date] = mapped_column(Date)
    status: Mapped[str] = mapped_column(String(10))
    check_in: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    check_out: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Hours worked; null for a day present without hours (shown as unknown).
    hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    state: Mapped[str] = mapped_column(String(10), default="active")
    void_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    voided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(36))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PayrollRun(Base):
    """A month's wages, posted once (vision gap W10): one line per person and
    currency, each posted as one labour expense owed to that person. Voided
    with a reason (its expenses cancelled) while nothing is paid; one posted
    run per farm and month."""

    __tablename__ = "payroll_runs"
    __table_args__ = (
        CheckConstraint("state IN ('posted', 'voided')", name="ck_payroll_runs_state"),
        Index("uq_payroll_runs_posted_month", "farm_id", "month", unique=True,
              sqlite_where=text("state = 'posted'"), postgresql_where=text("state = 'posted'")),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    # The first day of the month paid.
    month: Mapped[date] = mapped_column(Date)
    state: Mapped[str] = mapped_column(String(10), default="posted")
    # People left out of this run on purpose, each with the reason given.
    excluded: Mapped[list] = mapped_column(JSON, default=list)
    posted_by: Mapped[str] = mapped_column(String(36))
    posted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    void_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    voided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)


class PayrollLine(Base):
    """One person's wages in one currency for a run, as computed at posting
    (kept as it was, whatever rates or attendance change later)."""

    __tablename__ = "payroll_lines"
    __table_args__ = (
        UniqueConstraint("run_id", "user_id", "currency", name="uq_payroll_lines_person"),
        CheckConstraint("amount > 0", name="ck_payroll_lines_amount"),
        Index("ix_payroll_lines_user", "user_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    run_id: Mapped[str] = mapped_column(String(36), ForeignKey("payroll_runs.id"))
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    amount: Mapped[float] = mapped_column(Float)
    currency: Mapped[str] = mapped_column(String(3))
    days_present: Mapped[int] = mapped_column(Integer, default=0)
    days_away: Mapped[int] = mapped_column(Integer, default=0)
    hours_attended: Mapped[float] = mapped_column(Float, default=0)
    # How it was paid in the month: hourly, daily, monthly (or several).
    bases: Mapped[str] = mapped_column(String(40))
    activity: Mapped[str] = mapped_column(String(20))
    # The labour expense this line was posted as (owed until paid).
    expense_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("expenses.id"), nullable=True)
