"""What a person did about an item of Today's Priorities (the command center).

    an item of the priority feed (a held milk record, a calving due, a plan
    of maintenance overdue, an approval waiting…), identified by the feed's
    own key `source_type:source_id`
    → what the person did: done, snoozed until a time, or dismissed with a
      reason — and a note
    → its outcome, read from the feed itself: resolved when the condition is
      gone, still open when it is not

An action is a decision about an alert, never the farm record itself: the
milk is released, the cow dried off, the work order closed in their own
workflows. The feed is computed from the records; this table only remembers
who looked at what, so an item does not nag after it has been handled, and
comes back if the condition outlives the snooze.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class PriorityAction(Base):
    __tablename__ = "priority_actions"
    __table_args__ = (
        Index("ix_priority_actions_item", "farm_id", "item_key", "acted_at"),
        CheckConstraint("action IN ('done', 'snoozed', 'dismissed')", name="ck_priority_actions_action"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    # The feed's key for the item: `source_type:source_id`.
    item_key: Mapped[str] = mapped_column(String(160))
    module_code: Mapped[str] = mapped_column(String(40))
    entity_type: Mapped[str | None] = mapped_column(String(40), nullable=True)
    entity_id: Mapped[str | None] = mapped_column(String(80), nullable=True)
    title: Mapped[str] = mapped_column(String(300))
    priority: Mapped[str] = mapped_column(String(20))
    action: Mapped[str] = mapped_column(String(20))
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Snoozed and dismissed items stay out of the feed until this time.
    hidden_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    acted_by: Mapped[str] = mapped_column(String(36))
    acted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
