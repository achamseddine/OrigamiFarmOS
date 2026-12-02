"""Laboratory and quality: samples and their results (vision gap W5).

Revision ID: c6e8a0b2d4f5
Revises: b4d6f8a0c2e3
Create Date: 2026-12-02

Schema
- lab_samples: a sample of a cow's milk, the tank, water or a feed lot — its
  subject, when it was taken, the lab and its reference, notes; recorded or
  voided (with the reason, who and when), never edited.
- lab_results: one per analyte of a sample — a value with its unit, or a
  qualitative positive / negative (residue screens).

Data: nothing is rewritten. Downgrade drops both tables.
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "c6e8a0b2d4f5"
down_revision = "b4d6f8a0c2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lab_samples",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("sample_type", sa.String(20), nullable=False),
        sa.Column("subject_type", sa.String(20), nullable=False),
        sa.Column("subject_id", sa.String(36), nullable=False),
        sa.Column("sampled_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("lab_name", sa.String(120), nullable=True),
        sa.Column("reference", sa.String(120), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("void_reason", sa.String(300), nullable=True),
        sa.Column("voided_by", sa.String(36), nullable=True),
        sa.Column("voided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("recorded_by", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("sample_type IN ('milk_animal', 'milk_tank', 'water', 'feed_lot')", name="ck_lab_samples_type"),
        sa.CheckConstraint("status IN ('recorded', 'voided')", name="ck_lab_samples_status"),
    )
    op.create_index("ix_lab_samples_subject", "lab_samples", ["farm_id", "subject_type", "subject_id", "sampled_at"])
    op.create_table(
        "lab_results",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("sample_id", sa.String(36), sa.ForeignKey("lab_samples.id"), nullable=False),
        sa.Column("analyte_code", sa.String(30), nullable=False),
        sa.Column("value", sa.Float(), nullable=True),
        sa.Column("unit", sa.String(30), nullable=True),
        sa.Column("qualitative", sa.String(20), nullable=True),
    )
    op.create_index("ix_lab_results_sample", "lab_results", ["sample_id"])


def downgrade() -> None:
    op.drop_index("ix_lab_results_sample", table_name="lab_results")
    op.drop_table("lab_results")
    op.drop_index("ix_lab_samples_subject", table_name="lab_samples")
    op.drop_table("lab_samples")
