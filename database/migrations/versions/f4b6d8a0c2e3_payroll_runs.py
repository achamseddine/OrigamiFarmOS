"""Payroll: a month's wages posted once (vision gap W10).

Revision ID: f4b6d8a0c2e3
Revises: e2a4c6e8f0b1
Create Date: 2026-12-03

Schema
- payroll_runs: one posted run per farm and month (partial unique index on
  farm_id, month where state = 'posted'); voided with a reason, never deleted.
- payroll_lines: one line per person and currency in a run (unique), the
  amount computed at posting and the labour expense it was posted as.

Data: nothing existing is read or rewritten. Downgrade drops both tables
(the expenses posted by runs stay, as ordinary labour expenses).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f4b6d8a0c2e3"
down_revision = "e2a4c6e8f0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "payroll_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("month", sa.Date(), nullable=False),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("excluded", sa.JSON(), nullable=False),
        sa.Column("posted_by", sa.String(36), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("void_reason", sa.String(300), nullable=True),
        sa.Column("voided_by", sa.String(36), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("state IN ('posted', 'voided')", name="ck_payroll_runs_state"),
    )
    op.create_index("uq_payroll_runs_posted_month", "payroll_runs", ["farm_id", "month"], unique=True,
                    sqlite_where=sa.text("state = 'posted'"), postgresql_where=sa.text("state = 'posted'"))
    op.create_table(
        "payroll_lines",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("run_id", sa.String(36), sa.ForeignKey("payroll_runs.id"), nullable=False),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("amount", sa.Float(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("days_present", sa.Integer(), nullable=False),
        sa.Column("days_away", sa.Integer(), nullable=False),
        sa.Column("hours_attended", sa.Float(), nullable=False),
        sa.Column("bases", sa.String(40), nullable=False),
        sa.Column("activity", sa.String(20), nullable=False),
        sa.Column("expense_id", sa.String(36), sa.ForeignKey("expenses.id"), nullable=True),
        sa.UniqueConstraint("run_id", "user_id", "currency", name="uq_payroll_lines_person"),
        sa.CheckConstraint("amount > 0", name="ck_payroll_lines_amount"),
    )
    op.create_index("ix_payroll_lines_user", "payroll_lines", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_payroll_lines_user", table_name="payroll_lines")
    op.drop_table("payroll_lines")
    op.drop_index("uq_payroll_runs_posted_month", table_name="payroll_runs")
    op.drop_table("payroll_runs")
