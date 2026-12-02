"""Equipment preventive maintenance (master prompt Package 9;
database/ASSET-MAINTENANCE-SCHEMA.md, Pass 6C §3–§7).

Revision ID: f1b3d5a7c9e2
Revises: e3f5a7c9b1d4
Create Date: 2026-11-26

Schema
- asset_meters / asset_meter_readings: an asset's counters (engine hours,
  pump hours, km, kWh) and what they read; the cumulative value adds back
  any rollover.
- maintenance_plans: calendar, meter or combined preventive maintenance,
  with the next due date and meter.
- maintenance_work_orders: preventive, corrective or inspection work,
  numbered per farm (WO-000001), with its downtime.
- maintenance_parts: the parts a work order used, each with the inventory
  movement that took it out of stock and its cost; a part recorded by
  mistake is returned (status, reason, the movement that brought it back).
- maintenance_labour: who worked on it (an employee or an outside
  mechanic), the hours and the cost; an outside mechanic's charge is linked
  to the expense it posted (once).

Data: nothing existing is rewritten; no stock moves. Downgrade drops what
this adds.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f1b3d5a7c9e2"
down_revision = "e3f5a7c9b1d4"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "asset_meters",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("asset_id", sa.String(36), sa.ForeignKey("farm_assets.id"), nullable=False),
        sa.Column("meter_type", sa.String(50), nullable=False),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("rollover_value", sa.Float(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_asset_meters_asset_id", "asset_meters", ["asset_id"])
    op.create_table(
        "asset_meter_readings",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("asset_meter_id", sa.String(36), sa.ForeignKey("asset_meters.id"), nullable=False),
        sa.Column("reading_value", sa.Float(), nullable=False),
        sa.Column("cumulative_value", sa.Float(), nullable=False),
        sa.Column("measured_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_by", sa.String(36), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_asset_meter_readings_meter", "asset_meter_readings", ["asset_meter_id", "measured_at"])
    op.create_table(
        "maintenance_plans",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("asset_id", sa.String(36), sa.ForeignKey("farm_assets.id"), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("plan_type", sa.String(40), nullable=False),
        sa.Column("interval_days", sa.Integer(), nullable=True),
        sa.Column("meter_id", sa.String(36), sa.ForeignKey("asset_meters.id"), nullable=True),
        sa.Column("interval_meter_quantity", sa.Float(), nullable=True),
        sa.Column("next_due_date", sa.DateTime(timezone=True), nullable=True),
        sa.Column("next_due_meter", sa.Float(), nullable=True),
        sa.Column("last_done_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("warn_days", sa.Integer(), nullable=False),
        sa.Column("instructions", sa.Text(), nullable=True),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("interval_days IS NULL OR interval_days > 0", name="ck_maintenance_plans_days"),
        sa.CheckConstraint("interval_meter_quantity IS NULL OR interval_meter_quantity > 0", name="ck_maintenance_plans_meter"),
    )
    op.create_index("ix_maintenance_plans_asset_id", "maintenance_plans", ["asset_id"])
    op.create_table(
        "maintenance_work_orders",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("asset_id", sa.String(36), sa.ForeignKey("farm_assets.id"), nullable=False),
        sa.Column("work_order_no", sa.String(80), nullable=False),
        sa.Column("maintenance_plan_id", sa.String(36), sa.ForeignKey("maintenance_plans.id"), nullable=True),
        sa.Column("work_type", sa.String(50), nullable=False),
        sa.Column("priority", sa.String(30), nullable=False),
        sa.Column("status", sa.String(30), nullable=False),
        sa.Column("requested_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("scheduled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("requested_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("assigned_to", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("problem_description", sa.Text(), nullable=True),
        sa.Column("resolution_notes", sa.Text(), nullable=True),
        sa.Column("downtime_minutes", sa.Integer(), nullable=True),
        sa.Column("took_out_of_service", sa.Boolean(), nullable=False),
        sa.Column("meter_reading_at_completion", sa.Float(), nullable=True),
        sa.Column("cancel_reason", sa.Text(), nullable=True),
        sa.UniqueConstraint("farm_id", "work_order_no", name="uq_maintenance_work_orders_no"),
        sa.CheckConstraint("downtime_minutes IS NULL OR downtime_minutes >= 0", name="ck_maintenance_work_orders_downtime"),
    )
    op.create_index("ix_maintenance_work_orders_asset_id", "maintenance_work_orders", ["asset_id"])
    op.create_table(
        "maintenance_parts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("work_order_id", sa.String(36), sa.ForeignKey("maintenance_work_orders.id"), nullable=False),
        sa.Column("inventory_item_id", sa.String(36), sa.ForeignKey("inventory_items.id"), nullable=False),
        sa.Column("actual_quantity", sa.Float(), nullable=False),
        sa.Column("unit", sa.String(20), nullable=False),
        sa.Column("unit_cost", sa.Float(), nullable=True),
        sa.Column("cost", sa.Float(), nullable=True),
        sa.Column("consumption_transaction_id", sa.String(36), sa.ForeignKey("inventory_transactions.id"), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("returned_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("return_reason", sa.Text(), nullable=True),
        sa.Column("return_transaction_id", sa.String(36), sa.ForeignKey("inventory_transactions.id"), nullable=True),
        sa.CheckConstraint("actual_quantity > 0", name="ck_maintenance_parts_quantity"),
    )
    op.create_index("ix_maintenance_parts_work_order_id", "maintenance_parts", ["work_order_id"])
    op.create_table(
        "maintenance_labour",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("work_order_id", sa.String(36), sa.ForeignKey("maintenance_work_orders.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("external_provider", sa.String(180), nullable=True),
        sa.Column("hours", sa.Float(), nullable=True),
        sa.Column("cost_amount", sa.Float(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("expense_id", sa.String(36), sa.ForeignKey("expenses.id"), nullable=True),
        sa.Column("recorded_by", sa.String(36), nullable=True),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_maintenance_labour_work_order_id", "maintenance_labour", ["work_order_id"])


def downgrade() -> None:
    op.drop_index("ix_maintenance_labour_work_order_id", table_name="maintenance_labour")
    op.drop_table("maintenance_labour")
    op.drop_index("ix_maintenance_parts_work_order_id", table_name="maintenance_parts")
    op.drop_table("maintenance_parts")
    op.drop_index("ix_maintenance_work_orders_asset_id", table_name="maintenance_work_orders")
    op.drop_table("maintenance_work_orders")
    op.drop_index("ix_maintenance_plans_asset_id", table_name="maintenance_plans")
    op.drop_table("maintenance_plans")
    op.drop_index("ix_asset_meter_readings_meter", table_name="asset_meter_readings")
    op.drop_table("asset_meter_readings")
    op.drop_index("ix_asset_meters_asset_id", table_name="asset_meters")
    op.drop_table("asset_meters")
