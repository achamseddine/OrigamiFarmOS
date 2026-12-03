"""Personnel (vision gap W9): who came to work, who was away, and what an
hour of their work costs.

* `employee_pay_rates` — what a person is paid (by the hour, the day or the
  month, in USD or LBP) from a date. A new rate closes the one before; a rate
  is never edited, so the cost of last March's work stays what it was.
* `attendance_records` — one record per person per farm day: present (with
  the hours, or the times in and out) or away (absent, on leave, sick). A
  wrong record is voided with a reason and a new one recorded; only one
  active record per person and day.
* `work_time_entries` (W10) — time spent on a piece of work no other record
  holds (the dairy herd, a crop cycle, a work order, an activity), so the
  labour cost lands where the work was done.
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import CheckConstraint, Date, DateTime, Float, ForeignKey, Index, String, Text, text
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


class WorkTimeEntry(Base):
    """Time a person spent on a piece of work no other record holds (vision
    gap W10): 3 hours on the dairy herd, 2 on a greenhouse cycle, 1 on the
    tractor's work order. Crop operations, maintenance labour and visit rosters
    already carry their own hours and are read as they are — never copied
    here. Corrected by a void (with its reason) and a new entry, never edited."""

    __tablename__ = "work_time_entries"
    __table_args__ = (
        CheckConstraint("hours > 0 AND hours <= 24", name="ck_work_time_entries_hours"),
        CheckConstraint("target_type IN ('animal', 'group', 'crop_cycle', 'work_order', 'activity')", name="ck_work_time_entries_target"),
        CheckConstraint("state IN ('active', 'voided')", name="ck_work_time_entries_state"),
        Index("ix_work_time_entries_farm_day", "farm_id", "work_date"),
        Index("ix_work_time_entries_user_day", "user_id", "work_date"),
        # A tablet's retry of the same entry is the same entry.
        Index("uq_work_time_entries_client_ref", "farm_id", "client_ref", unique=True,
              sqlite_where=text("client_ref IS NOT NULL"), postgresql_where=text("client_ref IS NOT NULL")),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    # The farm's calendar day the work was done.
    work_date: Mapped[date] = mapped_column(Date)
    hours: Mapped[float] = mapped_column(Float)
    # animal | group | crop_cycle | work_order | activity
    target_type: Mapped[str] = mapped_column(String(20))
    # The animal / group / crop cycle / work order id, or the activity code.
    target_id: Mapped[str] = mapped_column(String(36))
    # milking | feeding | cleaning | health_care | crop_care | harvest | repair | transport | other
    task: Mapped[str | None] = mapped_column(String(20), nullable=True)
    notes: Mapped[str | None] = mapped_column(String(300), nullable=True)
    # Generated on the tablet: a resend of the same entry is recognised.
    client_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    state: Mapped[str] = mapped_column(String(10), default="active")
    void_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    voided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(36))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
