"""Who looks after a subject, from the farm's work responsibilities (Settings > Employees > Responsibilities).

A suggestion names the role that decides (the manager, the vet) and, when the records say who looks after its
subject, that person too. Nobody is guessed: no active responsibility, no name. Read-only.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import models


def _first(db: Session, farm_id: str, scope_type: str, scope_id: str, duties: tuple[str, ...]) -> dict | None:
    rows = db.scalars(select(models.WorkResponsibility).where(
        models.WorkResponsibility.farm_id == farm_id, models.WorkResponsibility.scope_type == scope_type,
        models.WorkResponsibility.scope_id == scope_id, models.WorkResponsibility.status == "active")
        .order_by(models.WorkResponsibility.valid_from))
    for r in rows:
        if set(r.duties or []) & set(duties):
            u = db.get(models.User, r.user_id)
            if u is not None and u.farm_id == farm_id and u.active:
                return {"user_id": u.id, "name": u.name, "duties": sorted(set(r.duties or []) & set(duties))}
    return None


def of_field(db: Session, farm_id: str, field_id: str | None) -> dict | None:
    """The person whose responsibility covers the field (crop care or harvest)."""
    return _first(db, farm_id, "field", field_id, ("crop_care", "harvest")) if field_id else None


def of_animal(db: Session, animal: models.Animal, duties: tuple[str, ...] = ("milking", "health_care", "observation")) -> dict | None:
    """The person looking after the animal itself, else every animal of her species."""
    return _first(db, animal.farm_id, "animal", animal.id, duties) or _first(db, animal.farm_id, "species", animal.species, duties)
