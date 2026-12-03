"""Personnel: attendance per farm day and pay rates (vision gap W9).

Revision ID: e2a4c6e8f0b1
Revises: d8f0a2c4e6b7
Create Date: 2026-12-02

Schema
- employee_pay_rates: what a person is paid (hourly, daily or monthly; USD or
  LBP) from a date to the day before the next rate; never edited.
- attendance_records: one active record per person and farm day (partial
  unique index on user_id, work_date where state = 'active'): present with
  hours or times in and out, or absent / on leave / sick; voided with a
  reason, never deleted.

Data: nothing existing is read or rewritten. Downgrade drops both tables.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "e2a4c6e8f0b1"
down_revision = "d8f0a2c4e6b7"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "employee_pay_rates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("basis", sa.String(10), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.Column("valid_to", sa.Date(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("basis IN ('hourly', 'daily', 'monthly')", name="ck_employee_pay_rates_basis"),
        sa.CheckConstraint("amount >= 0", name="ck_employee_pay_rates_amount"),
    )
    op.create_index("ix_employee_pay_rates_user", "employee_pay_rates", ["user_id", "valid_from"])
    op.create_table(
        "attendance_records",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("status", sa.String(10), nullable=False),
        sa.Column("check_in", sa.DateTime(timezone=True), nullable=True),
        sa.Column("check_out", sa.DateTime(timezone=True), nullable=True),
        sa.Column("hours", sa.Float(), nullable=True),
        sa.Column("reason", sa.String(300), nullable=True),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("void_reason", sa.String(300), nullable=True),
        sa.Column("voided_by", sa.String(36), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recorded_by", sa.String(36), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('present', 'absent', 'leave', 'sick')", name="ck_attendance_records_status"),
        sa.CheckConstraint("state IN ('active', 'voided')", name="ck_attendance_records_state"),
    )
    op.create_index("uq_attendance_records_active_day", "attendance_records", ["user_id", "work_date"], unique=True,
                    sqlite_where=sa.text("state = 'active'"), postgresql_where=sa.text("state = 'active'"))
    op.create_index("ix_attendance_records_farm_day", "attendance_records", ["farm_id", "work_date"])


def downgrade() -> None:
    op.drop_index("ix_attendance_records_farm_day", table_name="attendance_records")
    op.drop_index("uq_attendance_records_active_day", table_name="attendance_records")
    op.drop_table("attendance_records")
    op.drop_index("ix_employee_pay_rates_user", table_name="employee_pay_rates")
    op.drop_table("employee_pay_rates")
