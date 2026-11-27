"""Merge the two package chains' migration heads (final integration acceptance).

Revision ID: e5a7c9b1d3f6
Revises: a2c4e6f8b0d1, d1f3a5c7e9b2
Create Date: 2026-11-27

Packages 1, 2 and 7–10 (… → a2c4e6f8b0d1, animal photos) and Packages 11–13
(… → d1f3a5c7e9b2, feed performance actions) each start from the main
branch's head a3c5e7f9b1d2 and touch different tables. This revision only
joins them so `alembic upgrade head` has one head; it changes no schema.
Whichever chain merges second into the main branch needs it (or re-points
its first migration onto the other chain's last).
"""
from __future__ import annotations

revision = "e5a7c9b1d3f6"
down_revision = ("a2c4e6f8b0d1", "d1f3a5c7e9b2")
branch_labels = None
depends_on = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
