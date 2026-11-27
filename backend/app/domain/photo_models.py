"""Animal photos (master prompt Package 10; architecture/ADR-009-ANIMAL-PHOTOS.md).

A photo is a record of its own: which animal, who took it and when, the
checked and re-encoded file and its thumbnail (named by their SHA-256), and
its status. It is never overwritten; removing it keeps the record with the
reason. One active photo of an animal is its primary.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class AnimalPhoto(Base):
    __tablename__ = "animal_photos"
    __table_args__ = (Index("ix_animal_photos_animal", "animal_id", "status"),)

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=_uuid)
    farm_id: Mapped[str] = mapped_column(String(36), ForeignKey("farms.id"))
    animal_id: Mapped[str] = mapped_column(String(36), ForeignKey("animals.id"))
    # active | removed
    status: Mapped[str] = mapped_column(String(20), default="active")
    is_primary: Mapped[bool] = mapped_column(Boolean, default=False)
    # The stored photo: re-encoded JPEG, metadata (GPS included) dropped.
    content_type: Mapped[str] = mapped_column(String(40), default="image/jpeg")
    width: Mapped[int] = mapped_column(Integer)
    height: Mapped[int] = mapped_column(Integer)
    byte_size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    storage_key: Mapped[str] = mapped_column(String(300))
    thumb_key: Mapped[str] = mapped_column(String(300))
    thumb_width: Mapped[int] = mapped_column(Integer)
    thumb_height: Mapped[int] = mapped_column(Integer)
    # What was sent, before it was checked and re-encoded (a second upload of the same bytes is the same photo).
    original_sha256: Mapped[str] = mapped_column(String(64), index=True)
    original_content_type: Mapped[str] = mapped_column(String(40))
    original_byte_size: Mapped[int] = mapped_column(Integer)
    taken_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    caption: Mapped[str | None] = mapped_column(Text, nullable=True)
    uploaded_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_by: Mapped[str | None] = mapped_column(String(36), ForeignKey("users.id"), nullable=True)
    remove_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
