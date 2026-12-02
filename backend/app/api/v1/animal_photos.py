"""Animal photos (master prompt Package 10; architecture/ADR-009-ANIMAL-PHOTOS.md).

    POST /animals/{id}/photos            a photo (base64 JSON): checked, oriented, stripped, re-encoded, thumbnailed
    GET  /animals/{id}/photos            her photos, primary first, with signed links
    GET  /animal-photos/{id}/file        the file (?size=thumb|full), to a signed-in person of the farm who may see the animals
    POST /animal-photos/{id}/primary     her main photo
    POST /animal-photos/{id}/remove      removed with a reason (kept on file; the link stops working)
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_permission, user_can
from app.core import media
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import models
from app.domain import photo_models as ph
from app.schemas.photos import PhotoRemoveIn, PhotoUploadIn
from app.services import animal_photo_service as photos

router = APIRouter(tags=["animal photos"])

_VIEW = require_permission(perms.ANIMALS, perms.VIEW)


def _take(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> models.User:
    """Photos are taken by whoever looks after the animals (Animals create or edit)."""
    if user_can(db, user, perms.ANIMALS, perms.CREATE) or user_can(db, user, perms.ANIMALS, perms.EDIT):
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Photos of the animals are taken by whoever looks after them.")


def _edit(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> models.User:
    if user_can(db, user, perms.ANIMALS, perms.EDIT) or user_can(db, user, perms.ANIMALS, perms.CREATE):
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission to change the animals' photos.")


@router.post("/animals/{animal_id}/photos", status_code=status.HTTP_201_CREATED)
def upload(animal_id: str, payload: PhotoUploadIn, db: Session = Depends(get_db), user: models.User = Depends(_take)) -> dict:
    animal = photos.get_animal(db, animal_id, user.farm_id)
    photo, duplicate = photos.upload(db, user, animal, **payload.model_dump())
    db.commit()
    return photos.photo_dict(db, photo, duplicate=duplicate)


@router.get("/animals/{animal_id}/photos")
def list_photos(animal_id: str, include_removed: bool = False, db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> list[dict]:
    animal = photos.get_animal(db, animal_id, user.farm_id)
    return [photos.photo_dict(db, p) for p in photos.photos_of(db, animal, include_removed=include_removed)]


@router.get("/animal-photos/{photo_id}/file")
def photo_file(photo_id: str, size: str = Query("thumb"), db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> FileResponse:
    """The file itself, for an image on the tablet or in the browser: only to a
    signed-in person of the photo's farm who may see the animals (ADR-009) —
    never a public media URL. A removed photo is gone (404)."""
    if size not in media.SIZES:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, f"size must be one of {list(media.SIZES)}")
    photo = db.get(ph.AnimalPhoto, photo_id)
    if photo is None or photo.farm_id != user.farm_id or photo.status != "active":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Photo not found")
    path = photos.file_of(photo, size)
    if not path.is_file():
        raise HTTPException(status.HTTP_404_NOT_FOUND, "The photo's file is missing on the farm server.")
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/animal-photos/{photo_id}/primary")
def make_primary(photo_id: str, db: Session = Depends(get_db), user: models.User = Depends(_edit)) -> dict:
    photo = photos.set_primary(db, user, photos.get_photo(db, photo_id, user.farm_id))
    db.commit()
    return photos.photo_dict(db, photo)


@router.post("/animal-photos/{photo_id}/remove")
def remove(photo_id: str, payload: PhotoRemoveIn | None = None, db: Session = Depends(get_db), user: models.User = Depends(_edit)) -> dict:
    photo = photos.remove(db, user, photos.get_photo(db, photo_id, user.farm_id), reason=payload.reason if payload else "")
    db.commit()
    return photos.photo_dict(db, photo)
