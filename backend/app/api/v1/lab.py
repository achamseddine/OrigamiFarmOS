"""Laboratory and quality results (vision gap W5): samples of a cow's milk,
the tank, water or a feed lot, their results, and the limits they are judged
against."""
from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.api.deps import require_any_permission
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import models
from app.services import lab_service as lab

router = APIRouter(prefix="/lab", tags=["lab"])
_VIEW = require_any_permission(perms.ANIMAL_HEALTH, perms.MILK_PRODUCTION, perms.FEED_NUTRITION, action=perms.VIEW)
_RECORD = require_any_permission(perms.ANIMAL_HEALTH, perms.MILK_PRODUCTION, perms.FEED_NUTRITION, action=perms.CREATE)
_VOID = require_any_permission(perms.ANIMAL_HEALTH, perms.MILK_PRODUCTION, perms.FEED_NUTRITION, action=perms.APPROVE)


class ResultIn(BaseModel):
    analyte_code: str = Field(..., max_length=30)
    value: float | None = None
    qualitative: str | None = Field(None, max_length=20)


class SampleIn(BaseModel):
    sample_type: str
    subject_id: str | None = None
    sampled_at: datetime
    lab_name: str | None = Field(None, max_length=120)
    reference: str | None = Field(None, max_length=120)
    notes: str | None = Field(None, max_length=2000)
    results: list[ResultIn]


class VoidIn(BaseModel):
    reason: str = Field(..., max_length=300)


def _run(fn):
    try:
        return fn()
    except lab.LabError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message) from exc


@router.get("/analytes")
def analytes(user: models.User = Depends(_VIEW)) -> dict:
    """What can be recorded on each kind of sample, and the farm's limits."""
    return {"analytes": {k: {**v, "applies": list(v["applies"])} for k, v in lab.ANALYTES.items()},
            "limits": [{"sample_type": st, "analyte_code": a, "above": l[0], "priority": l[1], "action": l[2]} for (st, a), l in lab.LIMITS.items()]}


@router.post("/samples", status_code=status.HTTP_201_CREATED)
def record(payload: SampleIn, db: Session = Depends(get_db), user: models.User = Depends(_RECORD)) -> dict:
    s = _run(lambda: lab.record(db, user, sample_type=payload.sample_type, subject_id=payload.subject_id, sampled_at=payload.sampled_at,
                                results=[r.model_dump() for r in payload.results], lab_name=payload.lab_name, reference=payload.reference,
                                notes=payload.notes))
    db.commit()
    return lab.sample_dict(s)


@router.get("/samples")
def listing(subject_type: str | None = None, subject_id: str | None = None, limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db),
            user: models.User = Depends(_VIEW)) -> list[dict]:
    return [lab.sample_dict(s) for s in lab.listing(db, user.farm_id, subject_type=subject_type, subject_id=subject_id, limit=limit)]


@router.post("/samples/{sample_id}/void")
def void(sample_id: str, payload: VoidIn, db: Session = Depends(get_db), user: models.User = Depends(_VOID)) -> dict:
    s = _run(lambda: lab.void(db, user, lab.get(db, sample_id, user.farm_id), reason=payload.reason))
    db.commit()
    return lab.sample_dict(s)
