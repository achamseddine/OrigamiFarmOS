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

from sqlalchemy import JSON, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, text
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


# --- Suggestions (v0.8.31) ------------------------------------------------------------------------------------
#
# A suggestion is a proposal the farm's records support, written by deterministic rules (never by the language
# model), for a person to decide on. It is not an operational record and nothing reads it as one: accepting it
# hands the person to the ordinary workflow (a health case, a feeding change, a purchase order…) where the
# change is made, authorised and audited as any other. The two tables below are the only ones the suggestion
# service may write (an ORM guard enforces it); the decisions are its history.

SUGGESTION_STATUSES = ("open", "accepted", "rejected", "expired", "closed")
SUGGESTION_ROLES = ("manager", "vet", "worker", "nutritionist")
SUGGESTION_OUTCOMES = ("improved", "not_improved", "workflow_followed", "workflow_not_followed", "unknown")


class IntelligenceSuggestion(Base):
    __tablename__ = "intelligence_suggestions"
    __table_args__ = (
        CheckConstraint("status IN ('open', 'accepted', 'rejected', 'expired', 'closed')", name="ck_intelligence_suggestions_status"),
        CheckConstraint("responsible_role IN ('manager', 'vet', 'worker', 'nutritionist')", name="ck_intelligence_suggestions_role"),
        CheckConstraint("version >= 1", name="ck_intelligence_suggestions_version"),
        Index("uq_intelligence_suggestions_fingerprint", "farm_id", "fingerprint", unique=True),
        Index("ix_intelligence_suggestions_farm_status", "farm_id", "status", "created_at"),
        # v0.8.32: one open suggestion per kind and subject, held by the database (d6f8a0b2c4e5).
        Index("uq_intelligence_suggestions_one_open", "farm_id", "kind", "subject_type", "subject_id", unique=True,
              sqlite_where=text("status = 'open'"), postgresql_where=text("status = 'open'")),
        Index("ix_intelligence_suggestions_root", "farm_id", "root_key"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    # kind + subject + the window it was read from: the same finding read again is the same suggestion.
    fingerprint: Mapped[str] = mapped_column(String(200))
    kind: Mapped[str] = mapped_column(String(40))
    source_key: Mapped[str] = mapped_column(String(80))
    subject_type: Mapped[str] = mapped_column(String(30))
    subject_id: Mapped[str] = mapped_column(String(36))
    subject_label: Mapped[str | None] = mapped_column(String(200), nullable=True)
    issue: Mapped[str] = mapped_column(Text)
    proposed_action: Mapped[str] = mapped_column(Text)
    evidence: Mapped[list] = mapped_column(JSON, default=list)
    sources: Mapped[list] = mapped_column(JSON, default=list)
    assumptions: Mapped[list] = mapped_column(JSON, default=list)
    uncertainty: Mapped[dict] = mapped_column(JSON, default=dict)
    impact: Mapped[dict] = mapped_column(JSON, default=dict)
    responsible_role: Mapped[str] = mapped_column(String(20), default="manager")
    requires_vet: Mapped[bool] = mapped_column(Boolean, default=False)
    expected_outcome: Mapped[str] = mapped_column(Text)
    follow_up_days: Mapped[int] = mapped_column(Integer, default=7)
    # The ordinary workflow that makes the change: {route, entity_type, entity_id, label, prefill}.
    workflow: Mapped[dict] = mapped_column(JSON, default=dict)
    # What is measured at follow-up: {metric, subject, value at creation, target}.
    baseline: Mapped[dict] = mapped_column(JSON, default=dict)
    status: Mapped[str] = mapped_column(String(20), default="open")
    version: Mapped[int] = mapped_column(Integer, default=1)
    generated_by: Mapped[str] = mapped_column(String(40), default="rules")
    decided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    decision_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    follow_up_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    outcome: Mapped[str | None] = mapped_column(String(30), nullable=True)
    outcome_detail: Mapped[dict] = mapped_column(JSON, default=dict)
    # v0.8.32: the person who looks after the subject, when the records name one; the underlying event the finding
    # comes from (findings with one root are one suggestion), and those connected findings.
    responsible_user_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id", name="fk_intelligence_suggestions_responsible_user"),
                                                            nullable=True)
    root_key: Mapped[str | None] = mapped_column(String(120), nullable=True)
    related: Mapped[list | None] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class IntelligenceSuggestionEvent(Base):
    """One line of a suggestion's history: created, refreshed, modified, accepted, rejected, expired, measured."""

    __tablename__ = "intelligence_suggestion_events"
    __table_args__ = (
        Index("ix_intelligence_suggestion_events_suggestion", "suggestion_id", "created_at"),
        # A decision sent twice (a double tap, an offline replay) is one decision.
        Index("uq_intelligence_suggestion_events_client_ref", "farm_id", "client_ref", unique=True,
              sqlite_where=text("client_ref IS NOT NULL"), postgresql_where=text("client_ref IS NOT NULL")),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    suggestion_id: Mapped[str] = mapped_column(String(36), ForeignKey("intelligence_suggestions.id"))
    event: Mapped[str] = mapped_column(String(20))
    actor_id: Mapped[str | None] = mapped_column(String(36), nullable=True)  # None: the rules (generation, follow-up)
    version: Mapped[int] = mapped_column(Integer)
    note: Mapped[str | None] = mapped_column(Text, nullable=True)
    changes: Mapped[dict] = mapped_column(JSON, default=dict)
    client_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
