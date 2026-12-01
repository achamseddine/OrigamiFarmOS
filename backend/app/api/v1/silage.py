"""The corn silage chain (master prompt Package 8; database/HARVEST-SILAGE-SCHEMA.md).

    POST /crop-plantings/{id}/feed-harvests   a harvest taken in as the farm's own feed (one harvest lot)
    GET  /silage/forage-lots                  farm-produced lots that can go into a silo
    GET  /silage/silos                        the farm's silos
    GET  /silage/batches                      ensilings, newest first
    POST /silage/batches                      an ensiling: lots in, the silage lot held while it ferments
    GET  /silage/batches/{id}                 its silo, dates, checks, mass balance
    POST /silage/batches/{id}/observations    a check at the silo (temperature, pH, dry matter, smell …)
    POST /silage/batches/{id}/open            the silo opened: the silage released for feeding
    GET  /silage/batches/{id}/trace           back to the fields, forward to the animals fed
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import require_any_permission, user_can
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import models
from app.schemas.silage import EnsileIn, FeedHarvestIn, SilageObservationIn, SiloOpenIn
from app.services import crop_cycles_service as cycles
from app.services import silage_service as silage

router = APIRouter(tags=["silage"])

# The harvest is field work that posts feed stock.
_HARVEST = require_any_permission(perms.AGRICULTURE, perms.PRODUCE_HARVEST, perms.FEED_NUTRITION, action=perms.CREATE)
# The silo is the feed team's; a check at it may also be made by the field team.
_SILO = require_any_permission(perms.FEED_NUTRITION, action=perms.CREATE)
_CHECK = require_any_permission(perms.FEED_NUTRITION, perms.AGRICULTURE, action=perms.CREATE)
_VIEW = require_any_permission(perms.FEED_NUTRITION, perms.AGRICULTURE, action=perms.VIEW)


@router.post("/crop-plantings/{planting_id}/feed-harvests", status_code=status.HTTP_201_CREATED)
def feed_harvest(planting_id: str, payload: FeedHarvestIn, db: Session = Depends(get_db), user: models.User = Depends(_HARVEST)) -> dict:
    """A harvest taken in as the farm's own feed: its harvest record, and one
    farm-produced feed lot carrying the cycle's known costs. Never also in
    the produce stock."""
    cycle = cycles.get_cycle(db, planting_id, user.farm_id)
    out = silage.harvest_to_feed(db, user, cycle, **payload.model_dump())
    db.commit()
    return out


@router.get("/silage/forage-lots")
def forage_lots(db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> list[dict]:
    return silage.forage_lots(db, user.farm_id)


@router.get("/silage/silos")
def silos(db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> list[dict]:
    return silage.silos(db, user.farm_id)


@router.get("/silage/batches")
def list_batches(db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> list[dict]:
    return silage.list_batches(db, user.farm_id)


@router.post("/silage/batches", status_code=status.HTTP_201_CREATED)
def ensile(payload: EnsileIn, db: Session = Depends(get_db), user: models.User = Depends(_SILO)) -> dict:
    """An ensiling: each lot leaves stock by its own movement (too little in
    one refuses it all), the silage comes in at the cost of what went in and
    is held while it ferments."""
    data = payload.model_dump()
    t = silage.ensile(db, user, inputs=data.pop("inputs"), **data)
    db.commit()
    t, b = silage.get_batch(db, t.id, user.farm_id)
    return silage.batch_dict(db, t, b)


@router.get("/silage/batches/{batch_id}")
def get_batch(batch_id: str, db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> dict:
    t, b = silage.get_batch(db, batch_id, user.farm_id)
    return silage.batch_dict(db, t, b)


@router.post("/silage/batches/{batch_id}/observations", status_code=status.HTTP_201_CREATED)
def observe(batch_id: str, payload: SilageObservationIn, db: Session = Depends(get_db), user: models.User = Depends(_CHECK)) -> dict:
    t, b = silage.get_batch(db, batch_id, user.farm_id)
    obs, alerts = silage.observe(db, user, t, b, **payload.model_dump())
    db.commit()
    return {**silage.observation_dict(obs), "alerts": alerts}


@router.post("/silage/batches/{batch_id}/open")
def open_silo(batch_id: str, payload: SiloOpenIn | None = None, db: Session = Depends(get_db), user: models.User = Depends(_SILO)) -> dict:
    """The silo opened: its silage is released for feeding. Before it has
    fermented its days, only Feed approval opens it, saying why."""
    t, b = silage.get_batch(db, batch_id, user.farm_id)
    silage.open_silo(db, user, t, b, opened_at=payload.opened_at if payload else None, early_reason=payload.early_reason if payload else None,
                     can_open_early=user_can(db, user, perms.FEED_NUTRITION, perms.APPROVE))
    db.commit()
    return silage.batch_dict(db, t, b)


@router.get("/silage/batches/{batch_id}/trace")
def trace(batch_id: str, db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> dict:
    t, _b = silage.get_batch(db, batch_id, user.farm_id)
    return silage.trace(db, t)
