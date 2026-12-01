"""Equipment preventive maintenance (master prompt Package 9;
database/ASSET-MAINTENANCE-SCHEMA.md, Pass 6C §3–§7).

    an asset (farm_assets: the tractor, the pump, the milking machine)
      → its meters (engine hours, pump hours, km, kWh) and their readings
      → maintenance plans: every N days, every N hours of a meter, or both
      → what is due: overdue, due, soon — from the plan's next due date or meter
      → a work order (preventive from a plan, or a repair): opened, started,
        the parts it used — out of the stock by the inventory ledger — and the
        labour, completed with its downtime; the plan's next due set from it

The machine is an asset; its oil, filters and parts are inventory (§1):
the parts a work order uses leave stock by their own movements, and a work
order never keeps a stock balance of its own.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


METER_TYPES = ("engine_hours", "pump_hours", "km", "energy_kwh", "cycles", "other")
PLAN_TYPES = ("calendar", "meter", "combined")
WORK_TYPES = ("preventive", "corrective", "inspection")
PRIORITIES = ("low", "medium", "high", "urgent")
WORK_ORDER_STATUSES = ("open", "in_progress", "completed", "cancelled")


class AssetMeter(Base):
    """A counter on an asset (§3): engine hours, pump hours, km, kWh."""

    __tablename__ = "asset_meters"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    asset_id: Mapped[str] = mapped_column(String(36), ForeignKey("farm_assets.id"), index=True)
    meter_type: Mapped[str] = mapped_column(String(50))
    unit: Mapped[str] = mapped_column(String(20))
    # The value it goes back to zero after (an old hour meter at 9,999.9); null when it never does.
    rollover_value: Mapped[float | None] = mapped_column(Float, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class AssetMeterReading(Base):
    """What the meter said, and when (§3). Readings only go up (unless the meter rolled over)."""

    __tablename__ = "asset_meter_readings"
    __table_args__ = (Index("ix_asset_meter_readings_meter", "asset_meter_id", "measured_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    asset_meter_id: Mapped[str] = mapped_column(String(36), ForeignKey("asset_meters.id"))
    reading_value: Mapped[float] = mapped_column(Float)
    # The reading as the meter counts in total (rollovers added back): what plans compare.
    cumulative_value: Mapped[float] = mapped_column(Float)
    measured_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MaintenancePlan(Base):
    """Preventive maintenance (§4): every [interval_days], every
    [interval_meter_quantity] of a meter, or whichever comes first."""

    __tablename__ = "maintenance_plans"
    __table_args__ = (
        CheckConstraint("interval_days IS NULL OR interval_days > 0", name="ck_maintenance_plans_days"),
        CheckConstraint("interval_meter_quantity IS NULL OR interval_meter_quantity > 0", name="ck_maintenance_plans_meter"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    asset_id: Mapped[str] = mapped_column(String(36), ForeignKey("farm_assets.id"), index=True)
    title: Mapped[str] = mapped_column(String(200))
    plan_type: Mapped[str] = mapped_column(String(40))
    interval_days: Mapped[int | None] = mapped_column(Integer, nullable=True)
    meter_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("asset_meters.id"), nullable=True)
    interval_meter_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    next_due_date: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    next_due_meter: Mapped[float | None] = mapped_column(Float, nullable=True)
    last_done_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Due soon: this many days before, or this share of the meter interval before (10%).
    warn_days: Mapped[int] = mapped_column(Integer, default=7)
    instructions: Mapped[str | None] = mapped_column(Text, nullable=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class MaintenanceWorkOrder(Base):
    """A piece of maintenance work (§5): preventive from a plan, a repair, an inspection."""

    __tablename__ = "maintenance_work_orders"
    __table_args__ = (UniqueConstraint("farm_id", "work_order_no", name="uq_maintenance_work_orders_no"),
                      CheckConstraint("downtime_minutes IS NULL OR downtime_minutes >= 0", name="ck_maintenance_work_orders_downtime"))

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    asset_id: Mapped[str] = mapped_column(String(36), ForeignKey("farm_assets.id"), index=True)
    work_order_no: Mapped[str] = mapped_column(String(80))
    maintenance_plan_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("maintenance_plans.id"), nullable=True)
    work_type: Mapped[str] = mapped_column(String(50))
    priority: Mapped[str] = mapped_column(String(30), default="medium")
    status: Mapped[str] = mapped_column(String(30), default="open")
    requested_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    requested_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    assigned_to: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    problem_description: Mapped[str | None] = mapped_column(Text, nullable=True)
    resolution_notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    downtime_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # The asset was taken out of service for this work (and returns to service when it is done).
    took_out_of_service: Mapped[bool] = mapped_column(Boolean, default=False)
    # The meter reading when the work was done (sets the plan's next due meter).
    meter_reading_at_completion: Mapped[float | None] = mapped_column(Float, nullable=True)
    cancel_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    parts: Mapped[list["MaintenancePart"]] = relationship(back_populates="work_order", cascade="all, delete-orphan")
    labour: Mapped[list["MaintenanceLabour"]] = relationship(back_populates="work_order", cascade="all, delete-orphan")


class MaintenancePart(Base):
    """A part, oil or filter a work order used (§6): out of stock by its own movement, at the item's cost."""

    __tablename__ = "maintenance_parts"
    __table_args__ = (CheckConstraint("actual_quantity > 0", name="ck_maintenance_parts_quantity"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    work_order_id: Mapped[str] = mapped_column(String(36), ForeignKey("maintenance_work_orders.id"), index=True)
    inventory_item_id: Mapped[str] = mapped_column(String(36), ForeignKey("inventory_items.id"))
    actual_quantity: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(20))
    unit_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    consumption_transaction_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("inventory_transactions.id"), nullable=True)
    # used | returned: a part recorded by mistake goes back to stock by its own movement; the row stays.
    status: Mapped[str] = mapped_column(String(20), default="used")
    returned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    return_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    return_transaction_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("inventory_transactions.id"), nullable=True)

    work_order: Mapped[MaintenanceWorkOrder] = relationship(back_populates="parts")


class MaintenanceLabour(Base):
    """Who worked on it and for how long (§7): a farm employee or an outside mechanic."""

    __tablename__ = "maintenance_labour"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    work_order_id: Mapped[str] = mapped_column(String(36), ForeignKey("maintenance_work_orders.id"), index=True)
    user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    external_provider: Mapped[str | None] = mapped_column(String(180), nullable=True)
    hours: Mapped[float | None] = mapped_column(Float, nullable=True)
    # In USD; null when not priced (shown as unpriced, never as free).
    cost_amount: Mapped[float | None] = mapped_column(Float, nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    # An outside mechanic's charge is the farm's expense, posted once (linked back to this row).
    expense_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("expenses.id"), nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    work_order: Mapped[MaintenanceWorkOrder] = relationship(back_populates="labour")
