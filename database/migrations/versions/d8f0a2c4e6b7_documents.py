"""Documents attached to the farm's records (vision gap W7).

Revision ID: d8f0a2c4e6b7
Revises: c6e8a0b2d4f5
Create Date: 2026-12-02

Schema
- documents: a file kept under FARMOS_MEDIA_DIR (a PDF, or a photographed
  page re-encoded without metadata) attached to one record (animal, health
  case, expense, purchase order, supplier, lab sample, feed lot, crop cycle,
  equipment): its type, title, content type, size, SHA-256 and storage key;
  who added it and when; removed with a reason (who, when), never deleted.

Data: nothing is rewritten. Downgrade drops the table (files on disk are left
for the operator).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "d8f0a2c4e6b7"
down_revision = "c6e8a0b2d4f5"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "documents",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("entity_type", sa.String(40), nullable=False),
        sa.Column("entity_id", sa.String(36), nullable=False),
        sa.Column("doc_type", sa.String(30), nullable=False),
        sa.Column("title", sa.String(200), nullable=False),
        sa.Column("content_type", sa.String(40), nullable=False),
        sa.Column("size_bytes", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(200), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("removed_reason", sa.String(300), nullable=True),
        sa.Column("removed_by", sa.String(36), nullable=True),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("uploaded_by", sa.String(36), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('active', 'removed')", name="ck_documents_status"),
    )
    op.create_index("ix_documents_entity", "documents", ["farm_id", "entity_type", "entity_id"])


def downgrade() -> None:
    op.drop_index("ix_documents_entity", table_name="documents")
    op.drop_table("documents")
