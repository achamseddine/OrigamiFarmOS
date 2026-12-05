"""Suggestions across the farm: who is responsible, one investigation per underlying event (v0.8.32).

Revision ID: d6f8a0b2c4e5
Revises: c4e6f8a0b2d3
Create Date: 2026-12-05

Schema (intelligence_suggestions only; no farm record is touched)
- responsible_user_id: the person who looks after the subject (a worker's responsibility for the field or the
  animal), when the records name one; responsible_role stays the role that decides.
- root_key: the underlying event a suggestion comes from ("feed_lot:<id>", "inventory_item:<id>",
  "crop_cycle:<id>"). Findings with the same root are one suggestion: the others are kept on it as `related`.
- related: those connected findings, each with its kind, issue and evidence.
- uq_intelligence_suggestions_one_open: at most one OPEN suggestion per farm, kind and subject — enforced by the
  database, not only by the refresh code (two refreshes at the same moment, or a finding read from two windows).

Data: before the index is created, any second open suggestion for the same farm, kind and subject is marked
expired (the newest stays open) and the change is written to its history. Downgrade drops the index and columns.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

import sqlalchemy as sa
from alembic import op

revision = "d6f8a0b2c4e5"
down_revision = "c4e6f8a0b2d3"
branch_labels = None
depends_on = None


def _expire_duplicate_open() -> None:
    bind = op.get_bind()
    rows = bind.execute(sa.text(
        "SELECT id, farm_id, kind, subject_type, subject_id, version FROM intelligence_suggestions "
        "WHERE status = 'open' ORDER BY farm_id, kind, subject_type, subject_id, created_at DESC")).fetchall()
    seen, t = set(), datetime.now(timezone.utc)
    for r in rows:
        key = (r.farm_id, r.kind, r.subject_type, r.subject_id)
        if key not in seen:
            seen.add(key)
            continue
        bind.execute(sa.text("UPDATE intelligence_suggestions SET status = 'expired', version = :v, updated_at = :t WHERE id = :id"),
                     {"v": r.version + 1, "t": t, "id": r.id})
        bind.execute(sa.text(
            "INSERT INTO intelligence_suggestion_events (id, farm_id, suggestion_id, event, actor_id, version, note, changes, client_ref, created_at) "
            "VALUES (:id, :farm, :sid, 'expired', NULL, :v, :note, :changes, NULL, :t)"),
            {"id": str(uuid.uuid4()), "farm": r.farm_id, "sid": r.id, "v": r.version + 1,
             "note": "A newer open suggestion for the same subject exists (migration d6f8a0b2c4e5).", "changes": "{}", "t": t})


def upgrade() -> None:
    with op.batch_alter_table("intelligence_suggestions") as b:
        b.add_column(sa.Column("responsible_user_id", sa.String(36), sa.ForeignKey("users.id", name="fk_intelligence_suggestions_responsible_user"),
                               nullable=True))
        b.add_column(sa.Column("root_key", sa.String(120), nullable=True))
        b.add_column(sa.Column("related", sa.JSON(), nullable=True))
    _expire_duplicate_open()
    op.create_index("uq_intelligence_suggestions_one_open", "intelligence_suggestions", ["farm_id", "kind", "subject_type", "subject_id"],
                    unique=True, sqlite_where=sa.text("status = 'open'"), postgresql_where=sa.text("status = 'open'"))
    op.create_index("ix_intelligence_suggestions_root", "intelligence_suggestions", ["farm_id", "root_key"])


def downgrade() -> None:
    op.drop_index("ix_intelligence_suggestions_root", table_name="intelligence_suggestions")
    op.drop_index("uq_intelligence_suggestions_one_open", table_name="intelligence_suggestions")
    with op.batch_alter_table("intelligence_suggestions") as b:
        b.drop_column("related")
        b.drop_column("root_key")
        b.drop_column("responsible_user_id")
