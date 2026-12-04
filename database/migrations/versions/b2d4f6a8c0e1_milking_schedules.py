"""Milking schedules with effective dates (v0.8.31).

Revision ID: b2d4f6a8c0e1
Revises: a1c3e5f7b9d2
Create Date: 2026-12-04

Schema
- milking_schedules: the milkings (morning / midday / evening) a farm, or one
  group, is milked at from a date. A change is a new row; the previous one is
  closed the day before. Intelligence judges a complete cow-day against the
  schedule in force that day; without one it infers the routine from the
  records and marks its figures provisional.

Data: nothing existing is read or rewritten; farms start without a schedule
(the behaviour of v0.8.30). Downgrade drops the table.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b2d4f6a8c0e1"
down_revision = "a1c3e5f7b9d2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "milking_schedules",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("group_id", sa.String(36), sa.ForeignKey("flocks.id"), nullable=True),
        sa.Column("sessions", sa.JSON(), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("created_by", sa.String(36), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="ck_milking_schedules_range"),
    )
    op.create_index("ix_milking_schedules_scope", "milking_schedules", ["farm_id", "group_id", "effective_from"])


def downgrade() -> None:
    op.drop_index("ix_milking_schedules_scope", table_name="milking_schedules")
    op.drop_table("milking_schedules")
