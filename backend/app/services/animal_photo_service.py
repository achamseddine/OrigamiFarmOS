"""Animal photos (master prompt Package 10; architecture/ADR-009-ANIMAL-PHOTOS.md).

The tablet or the browser sends the picture as base64 JSON (so a photo taken
offline waits in the outbox like any other record). The server does not
trust it: it must open as a JPEG, PNG or WebP of at most 40 megapixels; it
is turned the right way up from its EXIF orientation, every bit of metadata
(the GPS of the barn included) is dropped, and it is re-encoded as a JPEG of
at most 1,600 px with a 320 px thumbnail. The files are named by their
SHA-256 under the farm's media folder; the database keeps the record. A
photo is never overwritten; removing it keeps the record with the reason.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import io
import os
import tempfile
from datetime import datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import media
from app.core.record_time import CLOCK_TOLERANCE
from app.domain import models
from app.domain import photo_models as ph
from app.repositories.base import ensure_utc, new_id, now, write_audit_log, write_event
from app.services.feed_inventory_service import FeedError

MAX_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 40_000_000
FULL_PX = 1600
THUMB_PX = 320
FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
MODULE = "animals"


class PhotoError(FeedError):
    pass


def get_animal(db: Session, animal_id: str, farm_id: str) -> models.Animal:
    a = db.get(models.Animal, animal_id)
    if a is None or a.farm_id != farm_id:
        raise PhotoError("Animal not found", 404)
    return a


def get_photo(db: Session, photo_id: str, farm_id: str) -> ph.AnimalPhoto:
    p = db.get(ph.AnimalPhoto, photo_id)
    if p is None or p.farm_id != farm_id:
        raise PhotoError("Photo not found", 404)
    return p


def decode(data_base64: str) -> bytes:
    """The picture as sent, base64 (a data: URL prefix is allowed)."""
    data = (data_base64 or "").strip()
    if data.startswith("data:") and "," in data:
        data = data.split(",", 1)[1]
    # 8 MB decoded is about 10.7 MB of base64: refuse a larger body before decoding it.
    if len(data) > (MAX_BYTES * 4) // 3 + 8:
        raise PhotoError("The photo is larger than 8 MB; take it again at a smaller size.", 413)
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise PhotoError("The photo did not arrive whole (not base64).", 422) from exc
    if not raw:
        raise PhotoError("The photo is empty.", 422)
    if len(raw) > MAX_BYTES:
        raise PhotoError("The photo is larger than 8 MB; take it again at a smaller size.", 413)
    return raw


def process(raw: bytes) -> dict:
    """Checks the picture and makes the stored photo and its thumbnail."""
    from PIL import Image, ImageOps, UnidentifiedImageError

    try:
        with Image.open(io.BytesIO(raw)) as probe:
            fmt = probe.format
            width, height = probe.size
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise PhotoError("That file is not a photo that can be opened (JPEG, PNG or WebP).", 422) from exc
    if fmt not in FORMATS:
        raise PhotoError("Send a JPEG, PNG or WebP photo.", 422)
    if width * height > MAX_PIXELS:
        raise PhotoError(f"The picture is {width} × {height} pixels; at most {MAX_PIXELS // 1_000_000} megapixels.", 422)
    try:
        with Image.open(io.BytesIO(raw)) as img:
            img.load()
            upright = ImageOps.exif_transpose(img)
            if upright.mode in ("RGBA", "LA", "P"):
                # Transparency on white, not black.
                rgba = upright.convert("RGBA")
                base = Image.new("RGB", rgba.size, (255, 255, 255))
                base.paste(rgba, mask=rgba.split()[3])
                upright = base
            else:
                upright = upright.convert("RGB")
    except (OSError, Image.DecompressionBombError, ValueError) as exc:
        raise PhotoError("That photo could not be read whole.", 422) from exc

    def encode(size: int, quality: int) -> tuple[bytes, tuple[int, int]]:
        copy = upright.copy()
        copy.thumbnail((size, size))
        buf = io.BytesIO()
        # No exif= argument: nothing of the original metadata is written.
        copy.save(buf, "JPEG", quality=quality, optimize=True)
        return buf.getvalue(), copy.size

    full, full_size = encode(FULL_PX, 85)
    thumb, thumb_size = encode(THUMB_PX, 80)
    return {"full": full, "full_size": full_size, "thumb": thumb, "thumb_size": thumb_size, "original_type": FORMATS[fmt]}


def _store(farm_id: str, data: bytes) -> tuple[str, str]:
    """Writes a file named by its SHA-256 under the farm's folder (atomically); returns (key, sha256)."""
    digest = hashlib.sha256(data).hexdigest()
    folder = media.media_root() / farm_id
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{digest}.jpg"
    if not target.exists():
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".part")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)
    return f"{farm_id}/{digest}.jpg", digest


def file_of(photo: ph.AnimalPhoto, size: str) -> Path:
    return media.media_root() / (photo.thumb_key if size == "thumb" else photo.storage_key)


def _active(db: Session, animal_id: str) -> list[ph.AnimalPhoto]:
    return list(db.scalars(select(ph.AnimalPhoto).where(ph.AnimalPhoto.animal_id == animal_id, ph.AnimalPhoto.status == "active")
                           .order_by(ph.AnimalPhoto.taken_at.desc(), ph.AnimalPhoto.uploaded_at.desc())))


def _make_primary(db: Session, animal: models.Animal, photo: ph.AnimalPhoto) -> None:
    for other in _active(db, animal.id):
        other.is_primary = other.id == photo.id
    photo.is_primary = True
    animal.photo_path = f"{media.PHOTO_REF}{photo.id}"


def upload(db: Session, user: models.User, animal: models.Animal, *, data_base64: str, content_type: str | None = None,
           taken_at: datetime | None = None, caption: str | None = None, make_primary: bool | None = None) -> tuple[ph.AnimalPhoto, bool]:
    """A photo of [animal]; (photo, duplicate). The same bytes sent again for
    the same animal are the same photo (returned, not stored twice)."""
    raw = decode(data_base64)
    original_sha = hashlib.sha256(raw).hexdigest()
    existing = db.scalar(select(ph.AnimalPhoto).where(ph.AnimalPhoto.animal_id == animal.id, ph.AnimalPhoto.original_sha256 == original_sha,
                                                      ph.AnimalPhoto.status == "active"))
    if existing is not None:
        return existing, True
    when = ensure_utc(taken_at) if taken_at else now()
    if when > now() + CLOCK_TOLERANCE:
        raise PhotoError("A photo cannot be dated in the future.", 422)
    out = process(raw)
    key, sha = _store(animal.farm_id, out["full"])
    thumb_key, _thumb_sha = _store(animal.farm_id, out["thumb"])
    photo = ph.AnimalPhoto(id=new_id(), farm_id=animal.farm_id, animal_id=animal.id, status="active", is_primary=False, content_type="image/jpeg",
                           width=out["full_size"][0], height=out["full_size"][1], byte_size=len(out["full"]), sha256=sha, storage_key=key,
                           thumb_key=thumb_key, thumb_width=out["thumb_size"][0], thumb_height=out["thumb_size"][1], original_sha256=original_sha,
                           original_content_type=out["original_type"], original_byte_size=len(raw), taken_at=min(when, now()),
                           caption=(caption or "").strip()[:500] or None, uploaded_by=user.id, uploaded_at=now())
    db.add(photo)
    db.flush()
    has_primary = any(p.is_primary for p in _active(db, animal.id) if p.id != photo.id)
    if make_primary or (make_primary is None and not has_primary):
        _make_primary(db, animal, photo)
    write_event(db, farm_id=animal.farm_id, entity_type="animal", entity_id=animal.id, event_type="animal_photo_added",
                payload={"photo_id": photo.id, "primary": photo.is_primary, "width": photo.width, "height": photo.height}, created_by=user.id)
    write_audit_log(db, farm_id=animal.farm_id, user_id=user.id, action="animal_photo_added", entity_type="animal_photo", entity_id=photo.id,
                    module_code=MODULE, summary=f"Photo of {animal.name} added"[:500])
    return photo, False


def set_primary(db: Session, user: models.User, photo: ph.AnimalPhoto) -> ph.AnimalPhoto:
    if photo.status != "active":
        raise PhotoError("This photo was removed.", 409)
    animal = db.get(models.Animal, photo.animal_id)
    _make_primary(db, animal, photo)
    write_event(db, farm_id=photo.farm_id, entity_type="animal", entity_id=animal.id, event_type="animal_photo_primary",
                payload={"photo_id": photo.id}, created_by=user.id)
    return photo


def remove(db: Session, user: models.User, photo: ph.AnimalPhoto, *, reason: str) -> ph.AnimalPhoto:
    """Not deleted: marked removed with the reason; its link stops working.
    When it was the primary, the newest other photo becomes it."""
    if photo.status != "active":
        raise PhotoError("This photo is already removed.", 409)
    if not (reason or "").strip():
        raise PhotoError("Say why the photo is removed.", 422)
    animal = db.get(models.Animal, photo.animal_id)
    photo.status = "removed"
    photo.removed_at = now()
    photo.removed_by = user.id
    photo.remove_reason = reason.strip()[:500]
    was_primary = photo.is_primary
    photo.is_primary = False
    db.flush()
    if was_primary:
        rest = _active(db, animal.id)
        if rest:
            _make_primary(db, animal, rest[0])
        elif animal.photo_path == f"{media.PHOTO_REF}{photo.id}":
            animal.photo_path = None
    write_event(db, farm_id=photo.farm_id, entity_type="animal", entity_id=animal.id, event_type="animal_photo_removed",
                payload={"photo_id": photo.id, "reason": photo.remove_reason}, created_by=user.id)
    write_audit_log(db, farm_id=photo.farm_id, user_id=user.id, action="animal_photo_removed", entity_type="animal_photo", entity_id=photo.id,
                    module_code=MODULE, summary=f"Photo of {animal.name} removed: {photo.remove_reason}"[:500])
    return photo


def photos_of(db: Session, animal: models.Animal, *, include_removed: bool = False) -> list[ph.AnimalPhoto]:
    stmt = select(ph.AnimalPhoto).where(ph.AnimalPhoto.animal_id == animal.id)
    if not include_removed:
        stmt = stmt.where(ph.AnimalPhoto.status == "active")
    return list(db.scalars(stmt.order_by(ph.AnimalPhoto.is_primary.desc(), ph.AnimalPhoto.taken_at.desc(), ph.AnimalPhoto.uploaded_at.desc())))


def photo_dict(db: Session, p: ph.AnimalPhoto, *, duplicate: bool | None = None) -> dict:
    who = db.get(models.User, p.uploaded_by) if p.uploaded_by else None
    out = {"id": p.id, "animal_id": p.animal_id, "status": p.status, "is_primary": p.is_primary, "width": p.width, "height": p.height,
           "thumb_width": p.thumb_width, "thumb_height": p.thumb_height, "byte_size": p.byte_size, "caption": p.caption,
           "taken_at": ensure_utc(p.taken_at).isoformat(), "uploaded_at": ensure_utc(p.uploaded_at).isoformat(),
           "uploaded_by": p.uploaded_by, "uploaded_by_name": who.name if who else None,
           "removed_at": ensure_utc(p.removed_at).isoformat() if p.removed_at else None, "remove_reason": p.remove_reason,
           "url": media.photo_path(p.id, "full") if p.status == "active" else None,
           "thumb_url": media.photo_path(p.id, "thumb") if p.status == "active" else None}
    if duplicate is not None:
        out["duplicate"] = duplicate
    return out
