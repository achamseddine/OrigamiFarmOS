"""Intelligence suggestions and their decisions (v0.8.31).

Revision ID: c4e6f8a0b2d3
Revises: b2d4f6a8c0e1
Create Date: 2026-12-04

Schema
- intelligence_suggestions: a proposal the records support, written by
  deterministic rules, for a person to accept, modify or reject. Not an
  operational record: accepting it opens the ordinary workflow, it changes
  nothing itself. One row per farm and fingerprint (kind, subject, window).
- intelligence_suggestion_events: its history (created, refreshed, modified,
  accepted, rejected, expired, measured), a client reference unique per farm
  so a decision replayed from an offline tablet is recorded once.

Data: nothing existing is read or rewritten. Downgrade drops both tables.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c4e6f8a0b2d3"
down_revision = "b2d4f6a8c0e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "intelligence_suggestions",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("fingerprint", sa.String(200), nullable=False),
        sa.Column("kind", sa.String(40), nullable=False),
        sa.Column("source_key", sa.String(80), nullable=False),
        sa.Column("subject_type", sa.String(30), nullable=False),
        sa.Column("subject_id", sa.String(36), nullable=False),
        sa.Column("subject_label", sa.String(200), nullable=True),
        sa.Column("issue", sa.Text(), nullable=False),
        sa.Column("proposed_action", sa.Text(), nullable=False),
        sa.Column("evidence", sa.JSON(), nullable=False),
        sa.Column("sources", sa.JSON(), nullable=False),
        sa.Column("assumptions", sa.JSON(), nullable=False),
        sa.Column("uncertainty", sa.JSON(), nullable=False),
        sa.Column("impact", sa.JSON(), nullable=False),
        sa.Column("responsible_role", sa.String(20), nullable=False),
        sa.Column("requires_vet", sa.Boolean(), nullable=False),
        sa.Column("expected_outcome", sa.Text(), nullable=False),
        sa.Column("follow_up_days", sa.Integer(), nullable=False),
        sa.Column("workflow", sa.JSON(), nullable=False),
        sa.Column("baseline", sa.JSON(), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("generated_by", sa.String(40), nullable=False),
        sa.Column("decided_by", sa.String(36), nullable=True),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("decision_note", sa.Text(), nullable=True),
        sa.Column("follow_up_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("outcome", sa.String(30), nullable=True),
        sa.Column("outcome_detail", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('open', 'accepted', 'rejected', 'expired', 'closed')", name="ck_intelligence_suggestions_status"),
        sa.CheckConstraint("responsible_role IN ('manager', 'vet', 'worker', 'nutritionist')", name="ck_intelligence_suggestions_role"),
        sa.CheckConstraint("version >= 1", name="ck_intelligence_suggestions_version"),
    )
    op.create_index("uq_intelligence_suggestions_fingerprint", "intelligence_suggestions", ["farm_id", "fingerprint"], unique=True)
    op.create_index("ix_intelligence_suggestions_farm_status", "intelligence_suggestions", ["farm_id", "status", "created_at"])
    op.create_table(
        "intelligence_suggestion_events",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("suggestion_id", sa.String(36), sa.ForeignKey("intelligence_suggestions.id"), nullable=False),
        sa.Column("event", sa.String(20), nullable=False),
        sa.Column("actor_id", sa.String(36), nullable=True),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("note", sa.Text(), nullable=True),
        sa.Column("changes", sa.JSON(), nullable=False),
        sa.Column("client_ref", sa.String(64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_intelligence_suggestion_events_suggestion", "intelligence_suggestion_events", ["suggestion_id", "created_at"])
    op.create_index("uq_intelligence_suggestion_events_client_ref", "intelligence_suggestion_events", ["farm_id", "client_ref"], unique=True,
                    sqlite_where=sa.text("client_ref IS NOT NULL"), postgresql_where=sa.text("client_ref IS NOT NULL"))


def downgrade() -> None:
    op.drop_index("uq_intelligence_suggestion_events_client_ref", table_name="intelligence_suggestion_events")
    op.drop_index("ix_intelligence_suggestion_events_suggestion", table_name="intelligence_suggestion_events")
    op.drop_table("intelligence_suggestion_events")
    op.drop_index("ix_intelligence_suggestions_farm_status", table_name="intelligence_suggestions")
    op.drop_index("uq_intelligence_suggestions_fingerprint", table_name="intelligence_suggestions")
    op.drop_table("intelligence_suggestions")
