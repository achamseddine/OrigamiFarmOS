"""Where uploaded files live, and how an uploaded photo is referred to
(architecture/ADR-009-ANIMAL-PHOTOS.md).

The farm's records hold an internal reference to an uploaded photo
(`animal-photo:<id>`), never a file path of a device. The API answers it as
the photo's stable address on the farm server,
`/api/v1/animal-photos/<id>/file?size=thumb|full`, which serves the file
only to a signed-in person of the same farm who may see the animals: no
public media URL, no link that works without the sign-in.
"""
from __future__ import annotations

import os
from pathlib import Path

from app.core.config import get_settings

PHOTO_REF = "animal-photo:"
SIZES = ("thumb", "full")


def media_root() -> Path:
    """FARMOS_MEDIA_DIR, else backend/media (read each time: tests point it at a temporary folder)."""
    configured = os.environ.get("FARMOS_MEDIA_DIR")
    return Path(configured) if configured else Path(__file__).resolve().parents[2] / "media"


def photo_path(photo_id: str, size: str = "thumb") -> str:
    """The photo's stable address on the farm server (it needs the sign-in)."""
    if size not in SIZES:
        raise ValueError(f"size must be one of {SIZES}")
    return f"{get_settings().api_v1_prefix}/animal-photos/{photo_id}/file?size={size}"


def photo_link(reference: str | None) -> str | None:
    """An animal's photo field as the API answers it: a stored reference to an
    uploaded photo becomes its thumbnail's address; anything else (the demo
    farm's bundled pictures) is returned as it is."""
    if reference and reference.startswith(PHOTO_REF):
        return photo_path(reference[len(PHOTO_REF):], "thumb")
    return reference
