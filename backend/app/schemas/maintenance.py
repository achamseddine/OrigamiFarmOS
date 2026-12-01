"""Request bodies for equipment preventive maintenance (Package 9; ASSET-MAINTENANCE-SCHEMA.md)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class MeterIn(BaseModel):
    meter_type: str
    unit: str = Field(min_length=1, max_length=20)
    # The value the meter goes back to zero at (100000 for a five-digit km counter); none if it never does.
    rollover_value: float | None = Field(None, gt=0)


class ReadingIn(BaseModel):
    reading_value: float = Field(ge=0)
    measured_at: datetime | None = None
    # The meter went back to zero since the last reading.
    rolled_over: bool = False


class PlanIn(BaseModel):
    asset_id: str
    title: str = Field(min_length=1, max_length=200)
    plan_type: str = Field(description="calendar | meter | combined")
    interval_days: int | None = Field(None, gt=0)
    meter_id: str | None = None
    interval_meter_quantity: float | None = Field(None, gt=0)
    last_done_at: datetime | None = None
    warn_days: int = Field(7, ge=0, le=365)
    instructions: str | None = Field(None, max_length=2000)


class WorkOrderIn(BaseModel):
    asset_id: str
    work_type: str = Field(description="preventive | corrective | inspection")
    maintenance_plan_id: str | None = None
    priority: str = "medium"
    problem_description: str | None = Field(None, max_length=2000)
    scheduled_at: datetime | None = None
    assigned_to: str | None = None
    take_out_of_service: bool = False


class WorkOrderStartIn(BaseModel):
    started_at: datetime | None = None


class PartIn(BaseModel):
    inventory_item_id: str
    quantity: float = Field(gt=0)
    unit: str | None = None


class LabourIn(BaseModel):
    user_id: str | None = None
    external_provider: str | None = Field(None, max_length=180)
    hours: float | None = Field(None, ge=0)
    # USD; leave it out when the work was not priced (it shows as unpriced).
    cost_amount: float | None = Field(None, ge=0)
    notes: str | None = Field(None, max_length=1000)
    # An outside mechanic's charge becomes the farm's expense: owed (pending) or paid.
    payment: str = "pending"


class AssignIn(BaseModel):
    user_id: str


class PartReturnIn(BaseModel):
    reason: str | None = Field(None, max_length=500)


class WorkOrderCompleteIn(BaseModel):
    resolution_notes: str | None = Field(None, max_length=2000)
    downtime_minutes: int | None = Field(None, ge=0)
    meter_reading: float | None = Field(None, ge=0)
    completed_at: datetime | None = None


class WorkOrderCancelIn(BaseModel):
    reason: str | None = Field(None, max_length=500)
