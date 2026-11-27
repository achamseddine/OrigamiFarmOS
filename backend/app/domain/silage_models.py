"""Harvest lots, post-harvest transformations and silage (master prompt
Package 8; database/HARVEST-SILAGE-SCHEMA.md, Pass 6B).

    a crop cycle (crop_plantings) → a harvest (harvest_records)
      → its harvest lot: the farm-produced feed lot it posted, once
      → an ensiling transformation: input lots consumed, one output lot
      → its silage batch: the silo, when it was ensiled, sealed and opened,
        the dry matter, the density, when it is ready
      → observations of the silo: temperature, pH, dry matter, smell …
      → the silage lot, held while it ferments, released when opened
      → feeding events, through the same feed stock ledger

There is no silage stock table: every quantity lives in the feed ledger
(`feed_lots`, `inventory_transactions`). These tables keep only what that
ledger cannot say — which harvest a lot came from, which lots went into
which silo, and what was seen there.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import CheckConstraint, DateTime, Float, ForeignKey, Index, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


TRANSFORMATION_TYPES = ("ensiling",)
TRANSFORMATION_STATUSES = ("completed", "cancelled")
# A silage batch's life (silage_batch.fermentation_status).
FERMENTATION_STATUSES = ("fermenting", "open", "finished")
# What is seen at the silo (§5). Numbers carry their unit; the rest are words.
OBSERVATION_TYPES = ("temperature", "ph", "dry_matter", "density", "smell", "visual", "mould", "other")
NUMERIC_OBSERVATIONS = {"temperature": "°C", "ph": "pH", "dry_matter": "%", "density": "kg/m3"}
DISPOSITIONS = ("ensiling", "feed", "other")


class HarvestLot(Base):
    """What a harvest posted into stock (§2): the farm-produced feed lot and
    the movement that brought it in. A harvest enters stock exactly once."""

    __tablename__ = "harvest_lots"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_harvest_lots_quantity"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    harvest_record_id: Mapped[str] = mapped_column(String(36), ForeignKey("harvest_records.id"), index=True)
    feed_lot_id: Mapped[str] = mapped_column(String(36), ForeignKey("feed_lots.id"), unique=True)
    inventory_item_id: Mapped[str] = mapped_column(String(36), ForeignKey("inventory_items.id"))
    quantity: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(20))
    production_transaction_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("inventory_transactions.id"), nullable=True)
    grade_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    # ensiling | feed | other: what the harvest was taken in for.
    disposition_code: Mapped[str | None] = mapped_column(String(50), nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class PostHarvestTransformation(Base):
    """A crop output turned into another stock line (§3): today, ensiling.
    Its inputs and its output are lots of the feed ledger; the quantities
    here are what was actually put in and taken out, so the loss shows."""

    __tablename__ = "post_harvest_transformations"
    __table_args__ = (UniqueConstraint("farm_id", "code", name="uq_post_harvest_transformations_code"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    transformation_type: Mapped[str] = mapped_column(String(60))
    # The farm's own number for it, e.g. SIL-2026-001 (unique per farm, never reused).
    code: Mapped[str] = mapped_column(String(100))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    status: Mapped[str] = mapped_column(String(30), default="completed")
    output_feed_product_id: Mapped[str] = mapped_column(String(36), ForeignKey("feed_products.id"))
    output_inventory_item_id: Mapped[str] = mapped_column(String(36), ForeignKey("inventory_items.id"))
    output_feed_lot_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("feed_lots.id"), nullable=True)
    input_quantity: Mapped[float] = mapped_column(Float, default=0)
    actual_output_quantity: Mapped[float | None] = mapped_column(Float, nullable=True)
    unit: Mapped[str] = mapped_column(String(20), default="kg")
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)

    inputs: Mapped[list["PostHarvestInput"]] = relationship(back_populates="transformation", cascade="all, delete-orphan")


class PostHarvestInput(Base):
    """A lot that went into a transformation, and the movement that took it out of stock."""

    __tablename__ = "post_harvest_inputs"
    __table_args__ = (CheckConstraint("quantity > 0", name="ck_post_harvest_inputs_quantity"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    transformation_id: Mapped[str] = mapped_column(String(36), ForeignKey("post_harvest_transformations.id"), index=True)
    feed_lot_id: Mapped[str] = mapped_column(String(36), ForeignKey("feed_lots.id"))
    quantity: Mapped[float] = mapped_column(Float)
    unit: Mapped[str] = mapped_column(String(20))
    unit_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    consumption_transaction_id: Mapped[str | None] = mapped_column(String(36), ForeignKey("inventory_transactions.id"), nullable=True)

    transformation: Mapped[PostHarvestTransformation] = relationship(back_populates="inputs")


class SilageBatch(Base):
    """The silo side of an ensiling (§4): where it is, when it was ensiled,
    sealed and opened, its dry matter and density, and when it is ready."""

    __tablename__ = "silage_batches"
    __table_args__ = (
        CheckConstraint("target_dry_matter_pct IS NULL OR (target_dry_matter_pct >= 0 AND target_dry_matter_pct <= 100)", name="ck_silage_target_dm"),
        CheckConstraint("measured_dry_matter_pct IS NULL OR (measured_dry_matter_pct >= 0 AND measured_dry_matter_pct <= 100)", name="ck_silage_measured_dm"),
    )

    transformation_id: Mapped[str] = mapped_column(String(36), ForeignKey("post_harvest_transformations.id"), primary_key=True)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    storage_location_id: Mapped[str] = mapped_column(String(36), ForeignKey("locations.id"))
    ensiled_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    sealed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Not before this: the silage is still fermenting (sealed + the days it needs).
    ready_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    min_fermentation_days: Mapped[int] = mapped_column(Integer, default=21)
    opened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    opened_early_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    target_dry_matter_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    measured_dry_matter_pct: Mapped[float | None] = mapped_column(Float, nullable=True)
    fermentation_status: Mapped[str] = mapped_column(String(30), default="fermenting")
    density_kg_m3: Mapped[float | None] = mapped_column(Float, nullable=True)


class SilageObservation(Base):
    """What was seen at the silo (§5): temperature, pH, dry matter, density,
    smell, what it looks like, mould. A lab analysis is a nutrient profile
    of the silage lot, beside these."""

    __tablename__ = "silage_observations"
    __table_args__ = (Index("ix_silage_observations_batch", "transformation_id", "observed_at"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    transformation_id: Mapped[str] = mapped_column(String(36), ForeignKey("silage_batches.transformation_id"))
    observed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    observation_type: Mapped[str] = mapped_column(String(60))
    value_numeric: Mapped[float | None] = mapped_column(Float, nullable=True)
    value_text: Mapped[str | None] = mapped_column(Text, nullable=True)
    unit: Mapped[str | None] = mapped_column(String(20), nullable=True)
    recorded_by: Mapped[str | None] = mapped_column(String(36), nullable=True)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
