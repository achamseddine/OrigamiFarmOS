"""Documents attached to the farm's records (vision gap W7).

Rules:
- a document belongs to one record of the farm (animal, health case, expense,
  purchase order, supplier, lab sample, feed lot, crop cycle, equipment); the
  person needs that record's module to see it, to add to it (create) and to
  remove from it (approve, with a reason);
- a PDF (checked whole, with no scripts or launch actions) or a photo of a
  page (JPEG, PNG or WebP, re-encoded without its camera metadata), at most
  10 MB; anything else is refused;
- the same file sent twice to the same record is one document;
- removed, never deleted: the row and the reason stay, the file is no longer
  served.
"""
from __future__ import annotations

import base64
import binascii
import hashlib
import os
import tempfile
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import user_can
from app.core import media
from app.core import permissions as perms
from app.domain import document_models as dm
from app.domain import models
from app.repositories.base import new_id, now, write_audit_log, write_event

MAX_BYTES = 10 * 1024 * 1024
DOC_TYPES = ("invoice", "receipt", "vet_report", "lab_report", "certificate", "contract", "delivery_note", "photo", "other")
ACTIVE_PDF = (b"/JavaScript", b"/JS", b"/Launch", b"/EmbeddedFile", b"/OpenAction")


class DocumentError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _entities():
    from app.domain import feed_models as fm
    from app.domain import health_models as hm
    from app.domain import lab_models as lb
    from app.domain import platform_models as plm
    from app.domain import procurement_models as prm

    return {
        "animal": (models.Animal, perms.ANIMALS),
        "health_case": (hm.HealthCase, perms.ANIMAL_HEALTH),
        "expense": (models.Expense, perms.FINANCE),
        "purchase_order": (prm.PurchaseOrder, perms.INVENTORY),
        "supplier": (models.Supplier, perms.INVENTORY),
        "lab_sample": (lb.LabSample, perms.ANIMAL_HEALTH),
        "feed_lot": (fm.FeedLot, perms.FEED_NUTRITION),
        "crop_planting": (models.CropPlanting, perms.AGRICULTURE),
        "farm_asset": (plm.FarmAsset, perms.INVENTORY),
    }


def module_of(entity_type: str) -> str:
    e = _entities().get(entity_type)
    if e is None:
        raise DocumentError(f"Documents attach to: {', '.join(sorted(_entities()))}.")
    return e[1]


def check_entity(db: Session, user: models.User, entity_type: str, entity_id: str, action: str) -> str:
    """The record exists on the person's farm and they may act on its module."""
    model, module = _entities().get(entity_type, (None, None))
    if model is None:
        raise DocumentError(f"Documents attach to: {', '.join(sorted(_entities()))}.")
    row = db.get(model, entity_id)
    if row is None or getattr(row, "farm_id", None) != user.farm_id:
        raise DocumentError("Record not found", 404)
    if not user_can(db, user, module, action) and not (module == perms.FINANCE and user_can(db, user, perms.EXPENSES, action)):
        raise DocumentError("You may not do this on that record's documents.", 403)
    return module


def _decode(data_base64: str) -> bytes:
    data = (data_base64 or "").strip()
    if data.startswith("data:") and "," in data:
        data = data.split(",", 1)[1]
    if len(data) > (MAX_BYTES * 4) // 3 + 8:
        raise DocumentError("The file is larger than 10 MB.", 413)
    try:
        raw = base64.b64decode(data, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise DocumentError("The file did not arrive whole (not base64).") from exc
    if not raw:
        raise DocumentError("The file is empty.")
    if len(raw) > MAX_BYTES:
        raise DocumentError("The file is larger than 10 MB.", 413)
    return raw


def _prepare(raw: bytes) -> tuple[bytes, str, str]:
    """(bytes to keep, content type, extension)."""
    if raw.startswith(b"%PDF-"):
        if b"%%EOF" not in raw[-2048:]:
            raise DocumentError("The PDF is not complete.")
        if any(tag in raw for tag in ACTIVE_PDF):
            raise DocumentError("This PDF carries scripts, launch actions or embedded files; save it as a plain PDF or photograph the pages.")
        return raw, "application/pdf", "pdf"
    from app.services import animal_photo_service as photos

    try:
        img = photos.process(raw)
    except photos.PhotoError as exc:
        raise DocumentError("Send a PDF or a photo of the page (JPEG, PNG or WebP).") from exc
    return img["full"], "image/jpeg", "jpg"


def _store(farm_id: str, data: bytes, ext: str) -> tuple[str, str]:
    digest = hashlib.sha256(data).hexdigest()
    folder = media.media_root() / farm_id / "documents"
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{digest}.{ext}"
    if not target.exists():
        fd, tmp = tempfile.mkstemp(dir=folder, suffix=".part")
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        os.replace(tmp, target)
    return f"{farm_id}/documents/{digest}.{ext}", digest


def add(db: Session, user: models.User, *, entity_type: str, entity_id: str, doc_type: str, title: str, data_base64: str) -> dm.Document:
    module = check_entity(db, user, entity_type, entity_id, perms.CREATE)
    if doc_type not in DOC_TYPES:
        raise DocumentError(f"doc_type must be one of {list(DOC_TYPES)}")
    title = (title or "").strip()
    if not title:
        raise DocumentError("Give the document a title.")
    data, content_type, ext = _prepare(_decode(data_base64))
    key, digest = _store(user.farm_id, data, ext)
    same = db.scalar(select(dm.Document).where(dm.Document.farm_id == user.farm_id, dm.Document.entity_type == entity_type,
                                               dm.Document.entity_id == entity_id, dm.Document.sha256 == digest, dm.Document.status == "active"))
    if same is not None:
        return same
    d = dm.Document(id=new_id(), farm_id=user.farm_id, entity_type=entity_type, entity_id=entity_id, doc_type=doc_type, title=title[:200],
                    content_type=content_type, size_bytes=len(data), sha256=digest, storage_key=key, uploaded_by=user.id, created_at=now())
    db.add(d)
    db.flush()
    write_audit_log(db, farm_id=user.farm_id, user_id=user.id, action="document_added", entity_type=entity_type, entity_id=entity_id, module_code=module,
                    summary=f"Document added: {d.title} ({doc_type})"[:500], metadata={"document_id": d.id, "sha256": digest})
    write_event(db, farm_id=user.farm_id, entity_type="document", entity_id=d.id, event_type="document_added",
                payload={"entity_type": entity_type, "entity_id": entity_id, "doc_type": doc_type}, created_by=user.id)
    return d


def get(db: Session, document_id: str, farm_id: str) -> dm.Document:
    d = db.get(dm.Document, document_id)
    if d is None or d.farm_id != farm_id:
        raise DocumentError("Document not found", 404)
    return d


def remove(db: Session, user: models.User, d: dm.Document, *, reason: str) -> dm.Document:
    module = check_entity(db, user, d.entity_type, d.entity_id, perms.APPROVE)
    reason = (reason or "").strip()
    if not reason:
        raise DocumentError("Say why the document is removed.")
    if d.status == "removed":
        raise DocumentError("This document is already removed.", 409)
    d.status, d.removed_reason, d.removed_by, d.removed_at = "removed", reason[:300], user.id, now()
    write_audit_log(db, farm_id=d.farm_id, user_id=user.id, action="document_removed", entity_type=d.entity_type, entity_id=d.entity_id,
                    module_code=module, summary=f"Document removed: {d.title} — {reason}"[:500], metadata={"document_id": d.id})
    write_event(db, farm_id=d.farm_id, entity_type="document", entity_id=d.id, event_type="document_removed", payload={"reason": reason}, created_by=user.id)
    return d


def listing(db: Session, user: models.User, entity_type: str, entity_id: str, *, include_removed: bool = False) -> list[dm.Document]:
    check_entity(db, user, entity_type, entity_id, perms.VIEW)
    q = select(dm.Document).where(dm.Document.farm_id == user.farm_id, dm.Document.entity_type == entity_type, dm.Document.entity_id == entity_id)
    if not include_removed:
        q = q.where(dm.Document.status == "active")
    return list(db.scalars(q.order_by(dm.Document.created_at.desc())))


def file_of(d: dm.Document) -> Path:
    return media.media_root() / d.storage_key


def document_dict(d: dm.Document) -> dict:
    return {"id": d.id, "entity_type": d.entity_type, "entity_id": d.entity_id, "doc_type": d.doc_type, "title": d.title,
            "content_type": d.content_type, "size_bytes": d.size_bytes, "status": d.status, "removed_reason": d.removed_reason,
            "uploaded_by": d.uploaded_by, "created_at": d.created_at.isoformat() if d.created_at else None,
            "file_url": f"/documents/{d.id}/file" if d.status == "active" else None}
