"""Documents attached to the farm's records (vision gap W7): an invoice on its
expense, the vet's report on a health case, a certificate on an animal. Sent
as base64 JSON so a tablet can queue it offline like any other record."""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import models
from app.services import document_service as docs

router = APIRouter(prefix="/documents", tags=["documents"])


class DocumentIn(BaseModel):
    entity_type: str = Field(..., max_length=40)
    entity_id: str = Field(..., max_length=36)
    doc_type: str = Field(..., max_length=30)
    title: str = Field(..., max_length=200)
    data_base64: str


class RemoveIn(BaseModel):
    reason: str = Field(..., max_length=300)


def _run(fn):
    try:
        return fn()
    except docs.DocumentError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.post("", status_code=status.HTTP_201_CREATED)
def add(payload: DocumentIn, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> dict:
    d = _run(lambda: docs.add(db, user, entity_type=payload.entity_type, entity_id=payload.entity_id, doc_type=payload.doc_type,
                              title=payload.title, data_base64=payload.data_base64))
    db.commit()
    return docs.document_dict(d)


@router.get("")
def listing(entity_type: str, entity_id: str, include_removed: bool = Query(False), db: Session = Depends(get_db),
            user: models.User = Depends(get_current_user)) -> list[dict]:
    return [docs.document_dict(d) for d in _run(lambda: docs.listing(db, user, entity_type, entity_id, include_removed=include_removed))]


@router.get("/{document_id}/file")
def file(document_id: str, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> FileResponse:
    """The file, to a signed-in person who may see its record; a removed one is gone."""
    d = _run(lambda: docs.get(db, document_id, user.farm_id))
    _run(lambda: docs.check_entity(db, user, d.entity_type, d.entity_id, perms.VIEW))
    if d.status != "active":
        raise HTTPException(status_code=410, detail="This document was removed.")
    path = docs.file_of(d)
    if not path.is_file():
        raise HTTPException(status_code=404, detail="The file is missing on the server; add the document again.")
    ext = "pdf" if d.content_type == "application/pdf" else "jpg"
    return FileResponse(path, media_type=d.content_type, filename=f"{d.title[:60]}.{ext}", headers={"Cache-Control": "private, max-age=3600"})


@router.post("/{document_id}/remove")
def remove(document_id: str, payload: RemoveIn, db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> dict:
    d = _run(lambda: docs.remove(db, user, docs.get(db, document_id, user.farm_id), reason=payload.reason))
    db.commit()
    return docs.document_dict(d)
