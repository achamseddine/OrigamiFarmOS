"""Labour cost attribution: work time entries (vision gap W10).

Revision ID: f6c8e0a2b4d6
Revises: e2a4c6e8f0b1
Create Date: 2026-12-03

Schema
- work_time_entries: time a person spent on an animal, a group, a crop cycle,
  a work order or an activity on a farm day — only work no other record
  holds (crop operations, maintenance labour and visit rosters keep their own
  hours). Voided with a reason, never edited or deleted; a tablet's resend is
  recognised by its client_ref (partial unique index on farm_id, client_ref).

Data: nothing existing is read or rewritten. Downgrade drops the table.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "f6c8e0a2b4d6"
down_revision = "e2a4c6e8f0b1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "work_time_entries",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("work_date", sa.Date(), nullable=False),
        sa.Column("hours", sa.Float(), nullable=False),
        sa.Column("target_type", sa.String(20), nullable=False),
        sa.Column("target_id", sa.String(36), nullable=False),
        sa.Column("task", sa.String(20), nullable=True),
        sa.Column("notes", sa.String(300), nullable=True),
        sa.Column("client_ref", sa.String(64), nullable=True),
        sa.Column("state", sa.String(10), nullable=False),
        sa.Column("void_reason", sa.String(300), nullable=True),
        sa.Column("voided_by", sa.String(36), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recorded_by", sa.String(36), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("hours > 0 AND hours <= 24", name="ck_work_time_entries_hours"),
        sa.CheckConstraint("target_type IN ('animal', 'group', 'crop_cycle', 'work_order', 'activity')", name="ck_work_time_entries_target"),
        sa.CheckConstraint("state IN ('active', 'voided')", name="ck_work_time_entries_state"),
    )
    op.create_index("ix_work_time_entries_farm_day", "work_time_entries", ["farm_id", "work_date"])
    op.create_index("ix_work_time_entries_user_day", "work_time_entries", ["user_id", "work_date"])
    op.create_index("uq_work_time_entries_client_ref", "work_time_entries", ["farm_id", "client_ref"], unique=True,
                    sqlite_where=sa.text("client_ref IS NOT NULL"), postgresql_where=sa.text("client_ref IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_work_time_entries_client_ref", table_name="work_time_entries")
    op.drop_index("ix_work_time_entries_user_day", table_name="work_time_entries")
    op.drop_index("ix_work_time_entries_farm_day", table_name="work_time_entries")
    op.drop_table("work_time_entries")
