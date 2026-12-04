"""Origami Intelligence: the assistant's audit trail (ADR-011).

Revision ID: a1c3e5f7b9d2
Revises: f6c8e0a2b4d6
Create Date: 2026-12-03

Schema
- ai_interactions: a question asked of Origami, the evidence gathered for it
  (as it was then), the evidence answer, the model's narrative when one was
  used and passed the checks, the model and its latency, and why a narrative
  was not used. A tablet's resend is recognised by its client_ref (partial
  unique index on farm_id, user_id, client_ref).

Data: nothing existing is read or rewritten. Downgrade drops the table.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a1c3e5f7b9d2"
down_revision = "f6c8e0a2b4d6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_interactions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("user_id", sa.String(36), sa.ForeignKey("users.id"), nullable=False),
        sa.Column("question", sa.Text(), nullable=False),
        sa.Column("language", sa.String(5), nullable=False),
        sa.Column("context_type", sa.String(20), nullable=True),
        sa.Column("context_id", sa.String(36), nullable=True),
        sa.Column("intents", sa.JSON(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("evidence_answer", sa.Text(), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("provider", sa.String(20), nullable=True),
        sa.Column("model", sa.String(80), nullable=True),
        sa.Column("validation", sa.JSON(), nullable=False),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("latency_ms", sa.Integer(), nullable=True),
        sa.Column("prompt_tokens", sa.Integer(), nullable=True),
        sa.Column("completion_tokens", sa.Integer(), nullable=True),
        sa.Column("client_ref", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("answered_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('explaining', 'answered', 'evidence_only', 'fallback', 'refused')", name="ck_ai_interactions_status"),
    )
    op.create_index("ix_ai_interactions_farm_created", "ai_interactions", ["farm_id", "created_at"])
    op.create_index("uq_ai_interactions_client_ref", "ai_interactions", ["farm_id", "user_id", "client_ref"], unique=True,
                    sqlite_where=sa.text("client_ref IS NOT NULL"), postgresql_where=sa.text("client_ref IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_ai_interactions_client_ref", table_name="ai_interactions")
    op.drop_index("ix_ai_interactions_farm_created", table_name="ai_interactions")
    op.drop_table("ai_interactions")
