"""Today's Priorities: what a person did about an item, and its outcome.

Revision ID: b4d6f8a0c2e3
Revises: a2c4e6f8b0d1
Create Date: 2026-12-02

Schema
- priority_actions: one row per action on an item of the priority feed —
  the feed's key for it (`source_type:source_id`), what it was about (module,
  entity, title, priority at the time), the action (done | snoozed |
  dismissed), the note, until when the item stays out of the feed, who and
  when. The feed itself is computed from the farm's records; the outcome of
  an action is read from it (resolved when the item is gone).

Data: nothing is rewritten. Downgrade drops the table.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "b4d6f8a0c2e3"
down_revision = "a2c4e6f8b0d1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "priority_actions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("item_key", sa.String(160), nullable=False),
        sa.Column("module_code", sa.String(40), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=True),
        sa.Column("entity_id", sa.String(80), nullable=True),
        sa.Column("title", sa.String(300), nullable=False),
        sa.Column("priority", sa.String(20), nullable=False),
        sa.Column("action", sa.String(20), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("hidden_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("acted_by", sa.String(36), nullable=False),
        sa.Column("acted_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("action IN ('done', 'snoozed', 'dismissed')", name="ck_priority_actions_action"),
    )
    op.create_index("ix_priority_actions_item", "priority_actions", ["farm_id", "item_key", "acted_at"])


def downgrade() -> None:
    op.drop_index("ix_priority_actions_item", table_name="priority_actions")
    op.drop_table("priority_actions")
