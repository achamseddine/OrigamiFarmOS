"""Equipment preventive maintenance (master prompt Package 9; database/ASSET-MAINTENANCE-SCHEMA.md).

    POST /assets/{id}/meters                    a meter on an asset (engine hours, pump hours, km, kWh)
    POST /meters/{id}/readings                  what it reads (only goes up; rollovers counted on)
    GET  /maintenance/plans  POST               preventive maintenance: every N days, every N of a meter, or both
    GET  /maintenance/due                       what is overdue, due, due soon
    GET  /maintenance/work-orders  POST         preventive or corrective work
    POST /maintenance/work-orders/{id}/start | parts | labour | complete | cancel
    POST /maintenance/work-orders/{id}/assign              the manager gives the work to someone (their task)
    POST /maintenance/work-orders/{id}/parts/{part}/return a part recorded by mistake, back to stock
    GET  /assets/{id}/maintenance               an asset's meters, plans, work, cost and downtime
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_any_permission, user_can
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import models
from app.schemas.maintenance import (AssignIn, LabourIn, MeterIn, PartIn, PartReturnIn, PlanIn, ReadingIn, WorkOrderCancelIn, WorkOrderCompleteIn,
                                     WorkOrderIn, WorkOrderStartIn)
from app.services import asset_service as assets
from app.services import maintenance_service as mnt

router = APIRouter(tags=["maintenance"])

_VIEW = require_any_permission(perms.INVENTORY, perms.FEED_NUTRITION, action=perms.VIEW)


def _work(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> models.User:
    """The work on the farm's equipment: whoever may change its assets (Inventory create or edit, Feed create)."""
    for module, action in ((perms.INVENTORY, perms.CREATE), (perms.INVENTORY, perms.EDIT), (perms.FEED_NUTRITION, perms.CREATE)):
        if user_can(db, user, module, action):
            return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "You do not have permission for this. Ask a farm manager to grant inventory access.")


def _plan(db: Session = Depends(get_db), user: models.User = Depends(get_current_user)) -> models.User:
    """Maintenance plans are the manager's (Inventory or Feed approval)."""
    if user_can(db, user, perms.INVENTORY, perms.APPROVE) or user_can(db, user, perms.FEED_NUTRITION, perms.APPROVE):
        return user
    raise HTTPException(status.HTTP_403_FORBIDDEN, "Maintenance plans are set by the farm manager.")


@router.post("/assets/{asset_id}/meters", status_code=status.HTTP_201_CREATED)
def add_meter(asset_id: str, payload: MeterIn, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    meter = mnt.add_meter(db, user, assets.get_asset(db, asset_id, user.farm_id), **payload.model_dump())
    db.commit()
    return mnt.meter_dict(meter)


@router.post("/meters/{meter_id}/readings", status_code=status.HTTP_201_CREATED)
def add_reading(meter_id: str, payload: ReadingIn, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    """A meter read; plans on the meter that became due tell the managers once."""
    meter = mnt.get_meter(db, meter_id, user.farm_id)
    reading, plans = mnt.record_reading(db, user, meter, **payload.model_dump())
    db.commit()
    return {**mnt.reading_dict(reading), "plans": plans}


@router.get("/maintenance/plans")
def list_plans(asset_id: str | None = None, db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> list[dict]:
    return [p for p in mnt.due(db, user.farm_id) if asset_id is None or p["asset_id"] == asset_id]


@router.post("/maintenance/plans", status_code=status.HTTP_201_CREATED)
def create_plan(payload: PlanIn, db: Session = Depends(get_db), user: models.User = Depends(_plan)) -> dict:
    data = payload.model_dump()
    asset = assets.get_asset(db, data.pop("asset_id"), user.farm_id)
    plan = mnt.create_plan(db, user, asset, **data)
    db.commit()
    return mnt.plan_dict(db, plan)


@router.get("/maintenance/parts")
def spare_parts(db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> list[dict]:
    """Parts, oil, filters and fuel in stock: what a work order can use."""
    return mnt.spare_parts(db, user.farm_id)


@router.get("/maintenance/due")
def due(db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> list[dict]:
    """Every plan of the farm's equipment, most urgent first: overdue, due, due soon, then the rest."""
    return mnt.due(db, user.farm_id)


@router.get("/maintenance/work-orders")
def list_work_orders(asset_id: str | None = None, open_only: bool = False, limit: int = Query(100, ge=1, le=500), db: Session = Depends(get_db),
                     user: models.User = Depends(_VIEW)) -> list[dict]:
    return mnt.list_work_orders(db, user.farm_id, asset_id=asset_id, open_only=open_only, limit=limit)


def _is_manager(db: Session, user: models.User) -> bool:
    return user_can(db, user, perms.INVENTORY, perms.APPROVE) or user_can(db, user, perms.FEED_NUTRITION, perms.APPROVE)


@router.post("/maintenance/work-orders", status_code=status.HTTP_201_CREATED)
def open_work_order(payload: WorkOrderIn, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    data = payload.model_dump()
    if data.get("assigned_to") and not _is_manager(db, user):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Work is given to someone by the farm manager.")
    asset = assets.get_asset(db, data.pop("asset_id"), user.farm_id)
    wo = mnt.open_work_order(db, user, asset, **data)
    db.commit()
    return mnt.work_order_dict(db, wo)


@router.get("/maintenance/work-orders/{wo_id}")
def get_work_order(wo_id: str, db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> dict:
    return mnt.work_order_dict(db, mnt.get_work_order(db, wo_id, user.farm_id))


@router.post("/maintenance/work-orders/{wo_id}/start")
def start(wo_id: str, payload: WorkOrderStartIn | None = None, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    wo = mnt.start(db, user, mnt.get_work_order(db, wo_id, user.farm_id, lock=True), started_at=payload.started_at if payload else None)
    db.commit()
    return mnt.work_order_dict(db, wo)


@router.post("/maintenance/work-orders/{wo_id}/parts", status_code=status.HTTP_201_CREATED)
def add_part(wo_id: str, payload: PartIn, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    """A part, oil or filter the work used: out of the stock by its own movement."""
    wo = mnt.get_work_order(db, wo_id, user.farm_id, lock=True)
    mnt.add_part(db, user, wo, **payload.model_dump())
    db.commit()
    return mnt.work_order_dict(db, wo)


@router.post("/maintenance/work-orders/{wo_id}/labour", status_code=status.HTTP_201_CREATED)
def add_labour(wo_id: str, payload: LabourIn, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    wo = mnt.get_work_order(db, wo_id, user.farm_id, lock=True)
    mnt.add_labour(db, user, wo, **payload.model_dump())
    db.commit()
    return mnt.work_order_dict(db, wo)


@router.post("/maintenance/work-orders/{wo_id}/assign")
def assign(wo_id: str, payload: AssignIn, db: Session = Depends(get_db), user: models.User = Depends(_plan)) -> dict:
    """The manager gives the work to someone: it becomes their task."""
    wo = mnt.get_work_order(db, wo_id, user.farm_id, lock=True)
    mnt.assign(db, user, wo, user_id=payload.user_id)
    db.commit()
    return mnt.work_order_dict(db, wo)


@router.post("/maintenance/work-orders/{wo_id}/parts/{part_id}/return")
def return_part(wo_id: str, part_id: str, payload: PartReturnIn | None = None, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    """A part recorded by mistake goes back to stock by its own movement; the row stays, returned."""
    from app.domain import maintenance_models as mm

    wo = mnt.get_work_order(db, wo_id, user.farm_id, lock=True)
    part = db.get(mm.MaintenancePart, part_id)
    if part is None or part.work_order_id != wo.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Part not found")
    mnt.return_part(db, user, wo, part, reason=payload.reason if payload else "")
    db.commit()
    return mnt.work_order_dict(db, wo)


@router.post("/maintenance/work-orders/{wo_id}/complete")
def complete(wo_id: str, payload: WorkOrderCompleteIn | None = None, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    """Done: downtime and resolution kept; the plan's next due set; the asset back in service."""
    wo = mnt.get_work_order(db, wo_id, user.farm_id, lock=True)
    mnt.complete(db, user, wo, **(payload.model_dump() if payload else {}))
    db.commit()
    return mnt.work_order_dict(db, wo)


@router.post("/maintenance/work-orders/{wo_id}/cancel")
def cancel(wo_id: str, payload: WorkOrderCancelIn | None = None, db: Session = Depends(get_db), user: models.User = Depends(_work)) -> dict:
    wo = mnt.get_work_order(db, wo_id, user.farm_id, lock=True)
    mnt.cancel(db, user, wo, reason=payload.reason if payload else "")
    db.commit()
    return mnt.work_order_dict(db, wo)


@router.get("/assets/{asset_id}/maintenance")
def asset_maintenance(asset_id: str, db: Session = Depends(get_db), user: models.User = Depends(_VIEW)) -> dict:
    return mnt.asset_maintenance(db, assets.get_asset(db, asset_id, user.farm_id))
