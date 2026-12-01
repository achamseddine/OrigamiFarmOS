"""Request bodies for the corn silage chain (Package 8; HARVEST-SILAGE-SCHEMA.md)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class FeedHarvestIn(BaseModel):
    """`POST /crop-plantings/{id}/feed-harvests` — a harvest taken in as the
    farm's own feed (chopped forage for the silo, for example)."""

    gross_quantity: float = Field(gt=0)
    unit: str = "kg"
    harvested_at: datetime | None = None
    loss_quantity: float = Field(0, ge=0)
    loss_reason: str | None = Field(None, max_length=120)
    moisture_pct: float | None = Field(None, ge=0, le=100)
    # The forage it makes: an existing farm-produced feed, or a new name.
    feed_product_id: str | None = None
    feed_product_name: str | None = Field(None, max_length=200)
    grade: str | None = None
    disposition: str | None = "ensiling"
    # Chopping at harvest is work on the crop cycle; its cost is carried into the lot.
    chop_labour_hours: float | None = Field(None, ge=0)
    chop_cost: float | None = Field(None, ge=0)
    notes: str | None = Field(None, max_length=500)


class EnsileInputIn(BaseModel):
    feed_lot_id: str
    quantity: float = Field(gt=0)
    unit: str | None = None


class EnsileIn(BaseModel):
    """`POST /silage/batches` — lots going into a silo, and the silage that came of them."""

    inputs: list[EnsileInputIn] = Field(min_length=1)
    storage_location_id: str | None = None
    new_silo_name: str | None = Field(None, max_length=200)
    output_feed_product_id: str | None = None
    output_product_name: str | None = Field(None, max_length=200)
    output_quantity: float | None = Field(None, gt=0)
    unit: str = "kg"
    ensiled_at: datetime | None = None
    sealed_at: datetime | None = None
    min_fermentation_days: int = Field(21, ge=0, le=365)
    target_dry_matter_pct: float | None = Field(None, ge=0, le=100)
    measured_dry_matter_pct: float | None = Field(None, ge=0, le=100)
    density_kg_m3: float | None = Field(None, gt=0, le=2000)
    code: str | None = Field(None, max_length=100)
    notes: str | None = Field(None, max_length=500)


class SilageObservationIn(BaseModel):
    """`POST /silage/batches/{id}/observations` — a check at the silo."""

    observation_type: str
    value_numeric: float | None = None
    value_text: str | None = Field(None, max_length=500)
    observed_at: datetime | None = None


class SiloOpenIn(BaseModel):
    """`POST /silage/batches/{id}/open` — before it is ready, the manager says why."""

    opened_at: datetime | None = None
    early_reason: str | None = Field(None, max_length=500)
