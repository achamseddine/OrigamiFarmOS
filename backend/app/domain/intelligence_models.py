"""Origami Intelligence: every question asked and what answered it (ADR-011).

    a question (with the screen it came from) → the evidence gathered for it
    (the insights, their facts and records, as they were at that time) →
    the evidence answer, shown at once → the model's narrative, when a model
    is configured and its text passed the checks (every number found in the
    evidence, no dose or prescription) → or the reason it was not used

The row is the audit trail of the assistant. It is never a farm record and
nothing reads it as one.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import JSON, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base

STATUSES = ("explaining", "answered", "evidence_only", "fallback", "refused")


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AiInteraction(Base):
    __tablename__ = "ai_interactions"
    __table_args__ = (
        CheckConstraint("status IN ('explaining', 'answered', 'evidence_only', 'fallback', 'refused')", name="ck_ai_interactions_status"),
        Index("ix_ai_interactions_farm_created", "farm_id", "created_at"),
        Index("uq_ai_interactions_client_ref", "farm_id", "user_id", "client_ref", unique=True,
              sqlite_where=text("client_ref IS NOT NULL"), postgresql_where=text("client_ref IS NOT NULL")),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    user_id: Mapped[str] = mapped_column(String(36), ForeignKey("users.id"))
    question: Mapped[str] = mapped_column(Text)
    language: Mapped[str] = mapped_column(String(5), default="en")
    context_type: Mapped[str | None] = mapped_column(String(20), nullable=True)
    context_id: Mapped[str | None] = mapped_column(String(36), nullable=True)
    intents: Mapped[list] = mapped_column(JSON, default=list)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    evidence_answer: Mapped[str] = mapped_column(Text)
    answer: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="evidence_only")
    provider: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model: Mapped[str | None] = mapped_column(String(80), nullable=True)
    validation: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str | None] = mapped_column(Text, nullable=True)
    latency_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    prompt_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    completion_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    client_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    answered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
