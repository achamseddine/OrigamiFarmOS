"""Request bodies for animal photos (Package 10; ADR-009)."""
from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field


class PhotoUploadIn(BaseModel):
    """`POST /animals/{id}/photos` — the picture as base64 (JSON, so it can wait in the tablet's outbox)."""

    data_base64: str
    content_type: str | None = Field(None, max_length=40)
    taken_at: datetime | None = None
    caption: str | None = Field(None, max_length=500)
    # Null: the first photo of the animal becomes its primary.
    make_primary: bool | None = None


class PhotoRemoveIn(BaseModel):
    reason: str | None = Field(None, max_length=500)
