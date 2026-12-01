"""Animal photos (master prompt Package 10; architecture/ADR-009-ANIMAL-PHOTOS.md).

Revision ID: a2c4e6f8b0d1
Revises: f1b3d5a7c9e2
Create Date: 2026-11-27

Schema
- animal_photos: one row per photo of an animal — the checked, re-encoded
  file and its thumbnail (keys under FARMOS_MEDIA_DIR, SHA-256s, sizes),
  what was uploaded (its hash, type and size), who took it and when, its
  caption, whether it is the animal's primary photo, and whether it was
  removed (when, by whom, why).

Data: nothing is rewritten. `animals.photo_path` keeps what it holds (the
demo farm's bundled pictures); an uploaded primary photo is referenced
there as `animal-photo:<id>`. Downgrade drops the table (files on disk are
left for the operator).
"""
from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "a2c4e6f8b0d1"
down_revision = "f1b3d5a7c9e2"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "animal_photos",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("farm_id", sa.String(36), sa.ForeignKey("farms.id"), nullable=False),
        sa.Column("animal_id", sa.String(36), sa.ForeignKey("animals.id"), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.Column("is_primary", sa.Boolean(), nullable=False),
        sa.Column("content_type", sa.String(40), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("byte_size", sa.Integer(), nullable=False),
        sa.Column("sha256", sa.String(64), nullable=False),
        sa.Column("storage_key", sa.String(300), nullable=False),
        sa.Column("thumb_key", sa.String(300), nullable=False),
        sa.Column("thumb_width", sa.Integer(), nullable=False),
        sa.Column("thumb_height", sa.Integer(), nullable=False),
        sa.Column("original_sha256", sa.String(64), nullable=False),
        sa.Column("original_content_type", sa.String(40), nullable=False),
        sa.Column("original_byte_size", sa.Integer(), nullable=False),
        sa.Column("taken_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("caption", sa.Text(), nullable=True),
        sa.Column("uploaded_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("uploaded_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("removed_by", sa.String(36), sa.ForeignKey("users.id"), nullable=True),
        sa.Column("remove_reason", sa.Text(), nullable=True),
    )
    op.create_index("ix_animal_photos_animal", "animal_photos", ["animal_id", "status"])
    op.create_index("ix_animal_photos_original_sha256", "animal_photos", ["original_sha256"])


def downgrade() -> None:
    op.drop_index("ix_animal_photos_original_sha256", table_name="animal_photos")
    op.drop_index("ix_animal_photos_animal", table_name="animal_photos")
    op.drop_table("animal_photos")
