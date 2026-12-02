"""Laboratory and quality: a sample, where it came from, and what the lab found
(vision gap W5).

    a sample of a cow's milk, of the tank, of water or of a feed lot, taken
      on a day, sent to a lab under its reference
    → its results, one per analyte: somatic cells, fat, protein, bacteria,
      antibiotic residue (a number with its unit, or positive / negative)
    → judged against the farm's limits when read: a high cell count is a
      cow to check, a positive residue is milk that must not be sold

A sample is never edited: a wrong one is voided with a reason and entered
again, so the history of what the lab said stays whole.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LabSample(Base):
    __tablename__ = "lab_samples"
    __table_args__ = (
        Index("ix_lab_samples_subject", "farm_id", "subject_type", "subject_id", "sampled_at"),
        CheckConstraint("sample_type IN ('milk_animal', 'milk_tank', 'water', 'feed_lot')", name="ck_lab_samples_type"),
        CheckConstraint("status IN ('recorded', 'voided')", name="ck_lab_samples_status"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    sample_type: Mapped[str] = mapped_column(String(20))
    # animal | farm (the tank, the water) | feed_lot
    subject_type: Mapped[str] = mapped_column(String(20))
    subject_id: Mapped[str] = mapped_column(String(36))
    sampled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    lab_name: Mapped[str | None] = mapped_column(String(120), nullable=True)
    reference: Mapped[str | None] = mapped_column(String(120), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[str] = mapped_column(String(20), default="recorded")
    void_reason: Mapped[str | None] = mapped_column(String(300), nullable=True)
    voided_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    voided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    recorded_by: Mapped[str] = mapped_column(String(36))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    results: Mapped[list["LabResult"]] = relationship(back_populates="sample", cascade="all, delete-orphan", order_by="LabResult.analyte_code")


class LabResult(Base):
    __tablename__ = "lab_results"
    __table_args__ = (Index("ix_lab_results_sample", "sample_id"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    sample_id: Mapped[str] = mapped_column(String(36), ForeignKey("lab_samples.id"))
    analyte_code: Mapped[str] = mapped_column(String(30))
    value: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(30), nullable=True)
    # positive | negative, for a residue screen
    qualitative: Mapped[str | None] = mapped_column(String(20), nullable=True)

    sample: Mapped[LabSample] = relationship(back_populates="results")
