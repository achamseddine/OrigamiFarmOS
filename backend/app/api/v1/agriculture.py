"""Agriculture: fields, crop types, plantings and daily harvest
(tech spec §14–§17).

The agriculture employee's whole day lives here: define the field, record
what was planted in it, and every evening record what came out of it. The
harvest endpoint is the one that matters most — it is what turns a field
into real numbers (yield, waste, sellable stock) rather than an estimate.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_permission
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import models
from app.repositories.base import diff_changes, new_id, now, snapshot, write_audit_log, write_event
from app.schemas.agriculture import (
    CropCreate,
    CropOut,
    CropPlantingCreate,
    CropPlantingOut,
    CropPlantingUpdate,
    CycleCloseIn,
    DailyHarvestCreate,
    DailyHarvestOut,
    FieldCreate,
    FieldOperationIn,
    FieldUpdate,
    IrrigationIn,
    OperationReverseIn,
    ProduceSaleIn,
)
from app.api.deps import require_any_permission
from app.domain import crop_models as cm
from app.services import crop_cycles_service as cycles
from app.schemas.production import FieldOut

router = APIRouter(tags=["agriculture"])

_AUDITED_FIELD_COLUMNS = [
    "name", "field_code", "area_value", "area_unit", "location_label",
    "soil_type", "irrigation_method", "status", "crop_type", "stage",
    "est_yield_kg", "notes",
]


# ---------------------------------------------------------------------------
# Fields (tech spec §15)
# ---------------------------------------------------------------------------
def _field_or_404(db: Session, field_id: str, farm_id: str) -> models.Field:
    field = db.get(models.Field, field_id)
    if field is None or field.farm_id != farm_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Field not found")
    return field


@router.post("/fields", response_model=FieldOut, status_code=status.HTTP_201_CREATED)
def create_field(
    payload: FieldCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission(perms.AGRICULTURE, perms.CREATE)),
) -> models.Field:
    clash = db.scalar(select(models.Field).where(models.Field.farm_id == current_user.farm_id,
                                                 func.lower(models.Field.name) == payload.name.strip().lower()))
    if clash is not None:
        raise HTTPException(status.HTTP_409_CONFLICT, f"A field named {clash.name} already exists.")
    field = models.Field(id=new_id(), farm_id=current_user.farm_id, **payload.model_dump())
    db.add(field)
    write_event(
        db, farm_id=current_user.farm_id, entity_type="field", entity_id=field.id,
        event_type="field_created", payload={"name": field.name, "area_value": field.area_value},
        created_by=current_user.id,
    )
    write_audit_log(
        db, farm_id=current_user.farm_id, user_id=current_user.id, action="field_created",
        entity_type="field", entity_id=field.id, module_code=perms.AGRICULTURE,
        summary=f"{current_user.name} created field {field.name}",
    )
    db.commit()
    db.refresh(field)
    return field


@router.patch("/fields/{field_id}", response_model=FieldOut)
def update_field(
    field_id: str,
    payload: FieldUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission(perms.AGRICULTURE, perms.EDIT)),
) -> models.Field:
    field = _field_or_404(db, field_id, current_user.farm_id)
    before = snapshot(field, _AUDITED_FIELD_COLUMNS)
    for name, value in payload.model_dump(exclude_unset=True).items():
        setattr(field, name, value)
    write_audit_log(
        db, farm_id=current_user.farm_id, user_id=current_user.id, action="field_updated",
        entity_type="field", entity_id=field.id, module_code=perms.AGRICULTURE,
        summary=f"{current_user.name} updated field {field.name}",
        changes=diff_changes(before, field, _AUDITED_FIELD_COLUMNS),
    )
    db.commit()
    db.refresh(field)
    return field


# ---------------------------------------------------------------------------
# Crop types (tech spec §16 — never hard-coded)
# ---------------------------------------------------------------------------
@router.get("/crops", response_model=list[CropOut])
def list_crops(
    include_inactive: bool = False,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> list[models.Crop]:
    stmt = select(models.Crop).where(models.Crop.farm_id == current_user.farm_id)
    if not include_inactive:
        stmt = stmt.where(models.Crop.active.is_(True))
    return list(db.scalars(stmt.order_by(models.Crop.name)))


@router.post("/crops", response_model=CropOut, status_code=status.HTTP_201_CREATED)
def create_crop(
    payload: CropCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission(perms.AGRICULTURE, perms.CREATE)),
) -> models.Crop:
    existing = db.scalars(
        select(models.Crop).where(models.Crop.farm_id == current_user.farm_id, models.Crop.name == payload.name)
    ).one_or_none()
    if existing is not None:
        # Re-activate rather than duplicate: a farm that stopped growing
        # basil and starts again should get its old crop back.
        if not existing.active:
            existing.active = True
            db.commit()
            db.refresh(existing)
            return existing
        raise HTTPException(status.HTTP_409_CONFLICT, f"'{payload.name}' is already in this farm's crop list.")

    crop = models.Crop(id=new_id(), farm_id=current_user.farm_id, **payload.model_dump())
    db.add(crop)
    write_audit_log(
        db, farm_id=current_user.farm_id, user_id=current_user.id, action="crop_created",
        entity_type="crop", entity_id=crop.id, module_code=perms.AGRICULTURE,
        summary=f"{current_user.name} added crop type {crop.name}",
    )
    db.commit()
    db.refresh(crop)
    return crop


@router.delete("/crops/{crop_id}", status_code=status.HTTP_204_NO_CONTENT)
def archive_crop(
    crop_id: str,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission(perms.AGRICULTURE, perms.DELETE)),
) -> None:
    crop = db.get(models.Crop, crop_id)
    if crop is None or crop.farm_id != current_user.farm_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Crop not found")
    crop.active = False  # past plantings still reference it
    write_audit_log(
        db, farm_id=current_user.farm_id, user_id=current_user.id, action="crop_archived",
        entity_type="crop", entity_id=crop.id, module_code=perms.AGRICULTURE,
        summary=f"{current_user.name} archived crop type {crop.name}",
    )
    db.commit()


# ---------------------------------------------------------------------------
# Plantings (tech spec §16)
# ---------------------------------------------------------------------------
@router.get("/crop-plantings", response_model=list[CropPlantingOut])
def list_plantings(
    field_id: str | None = None,
    active_only: bool = True,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> list[models.CropPlanting]:
    stmt = select(models.CropPlanting).where(models.CropPlanting.farm_id == current_user.farm_id)
    if field_id:
        stmt = stmt.where(models.CropPlanting.field_id == field_id)
    if active_only:
        stmt = stmt.where(models.CropPlanting.status == "active")
    return list(db.scalars(stmt.order_by(models.CropPlanting.planted_date.desc())))


@router.post("/crop-plantings", response_model=CropPlantingOut, status_code=status.HTTP_201_CREATED)
def create_planting(
    payload: CropPlantingCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission(perms.AGRICULTURE, perms.CREATE)),
) -> models.CropPlanting:
    field = _field_or_404(db, payload.field_id, current_user.farm_id)
    crop = db.get(models.Crop, payload.crop_id)
    if crop is None or crop.farm_id != current_user.farm_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Crop not found")

    data = payload.model_dump()
    planting = models.CropPlanting(
        id=new_id(), farm_id=current_user.farm_id, created_by=current_user.id, **data
    )
    # The crop cycle's farm-wide code (Package 7).
    planting.cycle_code = cycles.next_cycle_code(db, current_user.farm_id, crop, planting.planted_date)
    if planting.expected_harvest_date is None and planting.planted_date and crop.default_cycle_days:
        from datetime import timedelta

        planting.expected_harvest_date = planting.planted_date + timedelta(days=crop.default_cycle_days)
    db.add(planting)

    # Keep the field's own summary columns in step, so the Produce screen's
    # field cards read correctly without joining every planting.
    field.crop_type = crop.name
    field.stage = planting.stage
    field.expected_harvest_date = planting.expected_harvest_date
    if planting.expected_yield_kg:
        field.est_yield_kg = planting.expected_yield_kg

    write_event(
        db, farm_id=current_user.farm_id, entity_type="field", entity_id=field.id,
        event_type="crop_planted", payload={"crop": crop.name, "planting_id": planting.id},
        created_by=current_user.id,
    )
    write_audit_log(
        db, farm_id=current_user.farm_id, user_id=current_user.id, action="planting_created",
        entity_type="crop_planting", entity_id=planting.id, module_code=perms.AGRICULTURE,
        summary=f"{current_user.name} planted {crop.name} in {field.name}",
    )
    db.commit()
    db.refresh(planting)
    return planting


@router.patch("/crop-plantings/{planting_id}", response_model=CropPlantingOut)
def update_planting(
    planting_id: str,
    payload: CropPlantingUpdate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission(perms.AGRICULTURE, perms.EDIT)),
) -> models.CropPlanting:
    planting = db.get(models.CropPlanting, planting_id)
    if planting is None or planting.farm_id != current_user.farm_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Planting not found")
    tracked = ["variety", "planted_area", "expected_yield_kg", "stage", "status", "notes"]
    before = snapshot(planting, tracked)
    for name, value in payload.model_dump(exclude_unset=True).items():
        setattr(planting, name, value)

    field = db.get(models.Field, planting.field_id)
    if field is not None and payload.stage is not None:
        field.stage = payload.stage

    write_audit_log(
        db, farm_id=current_user.farm_id, user_id=current_user.id, action="planting_updated",
        entity_type="crop_planting", entity_id=planting.id, module_code=perms.AGRICULTURE,
        summary=f"{current_user.name} updated a planting in {field.name if field else planting.field_id}",
        changes=diff_changes(before, planting, tracked),
    )
    db.commit()
    db.refresh(planting)
    return planting


# ---------------------------------------------------------------------------
# Daily harvest (tech spec §17)
# ---------------------------------------------------------------------------
@router.post("/harvest", response_model=DailyHarvestOut, status_code=status.HTTP_201_CREATED)
def record_daily_harvest(
    payload: DailyHarvestCreate,
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission(perms.PRODUCE_HARVEST, perms.CREATE)),
) -> dict:
    """Records the day's pick and moves the sellable part into real
    inventory, so "168 kg ready for sale" on the Produce screen is stock
    that exists rather than a number someone typed.
    """
    field = _field_or_404(db, payload.field_id, current_user.farm_id)

    product_name = payload.product_name
    planting = None
    if payload.planting_id:
        planting = db.get(models.CropPlanting, payload.planting_id)
        if planting is None or planting.farm_id != current_user.farm_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Planting not found")
        if planting.closed_at is not None:
            raise HTTPException(status.HTTP_409_CONFLICT, f"Crop cycle {planting.cycle_code or planting.id} is closed: nothing more is harvested from it.")
    if not product_name and payload.crop_id:
        crop = db.get(models.Crop, payload.crop_id)
        product_name = crop.name if crop else None
    if not product_name and planting is not None:
        crop = db.get(models.Crop, planting.crop_id)
        product_name = crop.name if crop else None
    if not product_name:
        product_name = field.crop_type
    if not product_name:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            "Tell us what was harvested — pass a product_name, crop_id or planting_id.",
        )

    waste = payload.waste_quantity
    sellable = payload.sellable_quantity
    if sellable is None:
        sellable = payload.total_quantity - waste
    if sellable < 0:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Waste cannot exceed the total harvested.")
    if round(sellable + waste, 6) > round(payload.total_quantity, 6):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            f"Sellable ({sellable}) plus waste ({waste}) is more than the {payload.total_quantity} harvested.",
        )

    recorded_at = payload.recorded_at or now()
    from app.core import duplicates

    lo, hi = duplicates.near(recorded_at)
    earlier = db.scalar(select(models.HarvestRecord).where(
        models.HarvestRecord.field_id == field.id, models.HarvestRecord.product_name == product_name,
        models.HarvestRecord.quantity == payload.total_quantity, models.HarvestRecord.recorded_at >= lo, models.HarvestRecord.recorded_at <= hi,
    ))
    match = duplicates.guard(earlier, f"{payload.total_quantity:g} {payload.unit} of {product_name} from {field.name} was already recorded within half an hour.",
                             confirm=payload.confirm_duplicate)
    record = models.HarvestRecord(
        id=new_id(),
        field_id=field.id,
        product_name=product_name,
        quantity=payload.total_quantity,
        unit=payload.unit,
        waste_qty=waste,
        destination=payload.destination,
        recorded_at=recorded_at,
    )
    db.add(record)
    duplicates.log_confirmed(db, farm_id=field.farm_id, entity_type="field", entity_id=field.id, match_id=match.id if match else None,
                             what=f"harvest:{record.id}", user_id=current_user.id)

    # The sellable part becomes stock. One inventory item per produce
    # product, created on first harvest so a farm never has to pre-register
    # its own crops as inventory by hand.
    item = None
    qty_after = None
    if sellable > 0:
        item = db.scalars(
            select(models.InventoryItem).where(
                models.InventoryItem.farm_id == current_user.farm_id,
                models.InventoryItem.name == product_name,
                models.InventoryItem.category == "produce",
            )
        ).one_or_none()
        if item is None:
            item = models.InventoryItem(
                id=new_id(), farm_id=current_user.farm_id, name=product_name,
                category="produce", unit=payload.unit, current_qty=0, reorder_level=0,
            )
            db.add(item)
            db.flush()
        item.current_qty += sellable
        qty_after = item.current_qty
        db.add(
            models.InventoryTransaction(
                id=new_id(), item_id=item.id, direction="in", quantity=sellable,
                reason="harvest", linked_entity_type="harvest_record", linked_entity_id=record.id,
                created_at=recorded_at,
            )
        )

    if planting is not None:
        planting.stage = "harvested"
        # The harvest belongs to its crop cycle (Package 7), with why some was lost.
        record.crop_planting_id = planting.id
    record.loss_reason = (payload.loss_reason or "").strip() or None

    write_event(
        db, farm_id=current_user.farm_id, entity_type="field", entity_id=field.id,
        event_type="harvest_recorded",
        payload={"product_name": product_name, "total": payload.total_quantity, "sellable": sellable, "waste": waste},
        created_by=current_user.id,
    )
    write_audit_log(
        db, farm_id=current_user.farm_id, user_id=current_user.id, action="harvest_recorded",
        entity_type="harvest_record", entity_id=record.id, module_code=perms.PRODUCE_HARVEST,
        summary=(
            f"{current_user.name} recorded {payload.total_quantity:g} {payload.unit} of "
            f"{product_name} from {field.name}"
        ),
        metadata={"sellable": sellable, "waste": waste, "field_id": field.id},
    )
    db.commit()
    db.refresh(record)
    return {
        "id": record.id,
        "field_id": record.field_id,
        "product_name": record.product_name,
        "total_quantity": record.quantity,
        "sellable_quantity": sellable,
        "waste_quantity": waste,
        "unit": record.unit,
        "recorded_at": record.recorded_at,
        "inventory_item_id": item.id if item else None,
        "inventory_qty_after": qty_after,
    }


# ---------------------------------------------------------------------------
# A crop cycle's work, water, sales and margin (Package 7; CROPS-SCHEMA §4–§8)
# ---------------------------------------------------------------------------
_CYCLE_WORK = require_any_permission(perms.AGRICULTURE, perms.PRODUCE_HARVEST, action=perms.CREATE)
_CYCLE_VIEW = require_any_permission(perms.AGRICULTURE, perms.PRODUCE_HARVEST, action=perms.VIEW)
_CYCLE_SELL = require_any_permission(perms.SALES, perms.FINANCE, action=perms.CREATE)
_CYCLE_MONEY = require_any_permission(perms.FINANCE, perms.SALES, perms.REPORTS)


@router.get("/crop-inputs")
def list_crop_inputs(db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_VIEW)) -> list[dict]:
    """Seeds, fertiliser, plant treatments and supplies in stock: what a crop cycle can use."""
    return cycles.crop_inputs(db, user.farm_id)


@router.post("/crop-plantings/{planting_id}/operations", status_code=status.HTTP_201_CREATED)
def record_operation(planting_id: str, payload: FieldOperationIn, db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_WORK)) -> dict:
    """Work done on a crop cycle: its labour, and each input out of stock at its cost."""
    cycle = cycles.get_cycle(db, planting_id, user.farm_id)
    op = cycles.record_operation(db, user, cycle, operation_type=payload.operation_type, completed_at=payload.completed_at,
                                 labour_hours=payload.labour_hours, labour_cost=payload.labour_cost,
                                 inputs=[i.model_dump() for i in payload.inputs], notes=payload.notes)
    db.commit()
    return cycles.operation_dict(op)


@router.get("/crop-plantings/{planting_id}/operations")
def list_operations(planting_id: str, db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_VIEW)) -> list[dict]:
    cycle = cycles.get_cycle(db, planting_id, user.farm_id)
    return [cycles.operation_dict(op) for op in db.scalars(select(cm.FieldOperation).where(cm.FieldOperation.crop_planting_id == cycle.id)
                                                           .order_by(cm.FieldOperation.completed_at.desc()))]


@router.post("/crop-plantings/{planting_id}/operations/{operation_id}/reverse")
def reverse_operation(planting_id: str, operation_id: str, payload: OperationReverseIn, db: Session = Depends(get_db),
                      user: models.User = Depends(require_any_permission(perms.AGRICULTURE, action=perms.APPROVE))) -> dict:
    """Work recorded by mistake: its inputs go back into stock; it stays on file, reversed."""
    cycle = cycles.get_cycle(db, planting_id, user.farm_id)
    op = db.get(cm.FieldOperation, operation_id)
    if op is None or op.crop_planting_id != cycle.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Work not found")
    cycles.reverse_operation(db, user, op, reason=payload.reason)
    db.commit()
    return cycles.operation_dict(op)


@router.post("/crop-plantings/{planting_id}/irrigation", status_code=status.HTTP_201_CREATED)
def record_irrigation(planting_id: str, payload: IrrigationIn, db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_WORK)) -> dict:
    cycle = cycles.get_cycle(db, planting_id, user.farm_id)
    ev = cycles.record_irrigation(db, user, cycle, started_at=payload.started_at, ended_at=payload.ended_at, water_quantity=payload.water_quantity,
                                  unit=payload.unit, source_code=payload.source_code, energy_cost=payload.energy_cost)
    db.commit()
    return cycles.irrigation_dict(ev)


@router.get("/crop-plantings/{planting_id}/irrigation")
def list_irrigation(planting_id: str, db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_VIEW)) -> list[dict]:
    cycle = cycles.get_cycle(db, planting_id, user.farm_id)
    return [cycles.irrigation_dict(e) for e in db.scalars(select(cm.IrrigationEvent).where(cm.IrrigationEvent.crop_planting_id == cycle.id)
                                                          .order_by(cm.IrrigationEvent.started_at.desc()))]


@router.post("/crop-plantings/{planting_id}/sales", status_code=status.HTTP_201_CREATED)
def sell_produce(planting_id: str, payload: ProduceSaleIn, db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_SELL)) -> dict:
    """This cycle's produce sold: a sale of the farm, out of its stock."""
    cycle = cycles.get_cycle(db, planting_id, user.farm_id)
    sale = cycles.sell_produce(db, user, cycle, quantity=payload.quantity, unit_price=payload.unit_price, currency=payload.currency,
                               exchange_rate=payload.exchange_rate, sold_at=payload.sold_at, buyer_name=payload.buyer_name,
                               payment_status=payload.payment_status, reference=payload.reference, confirm_duplicate=payload.confirm_duplicate)
    db.commit()
    return {"sale_id": sale.id, "amount": sale.amount, "quantity": sale.quantity, "unit": sale.unit, "crop_planting_id": cycle.id}


@router.get("/crop-plantings/{planting_id}/margin")
def cycle_margin(planting_id: str, db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_MONEY)) -> dict:
    """What this crop cycle's produce sold for against what it cost (inputs,
    labour, irrigation energy, expenses linked to it); unknown costs named."""
    return cycles.margin(db, cycles.get_cycle(db, planting_id, user.farm_id))


@router.get("/crop-plantings/{planting_id}/performance")
def cycle_performance(planting_id: str, db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_MONEY)) -> dict:
    """This cycle against the median of the farm's other cycles of the same
    crop: each figure worse by more than 15 % with what it cost, the largest
    first; what cannot be compared is said."""
    from app.services import crop_performance_service as perf

    return perf.explain(db, cycles.get_cycle(db, planting_id, user.farm_id))


@router.get("/crops/{crop_id}/cycles-compared")
def cycles_compared(crop_id: str, db: Session = Depends(get_db), user: models.User = Depends(_CYCLE_MONEY)) -> list[dict]:
    """The crop's cycles side by side: yield and margin per m², losses, price, inputs, labour, water."""
    from app.services import crop_performance_service as perf

    crop = db.get(models.Crop, crop_id)
    if crop is None or getattr(crop, "farm_id", user.farm_id) != user.farm_id:
        raise HTTPException(status_code=404, detail="Crop not found")
    return perf.compare(db, user.farm_id, crop_id)


@router.post("/crop-plantings/{planting_id}/close")
def close_cycle(planting_id: str, payload: CycleCloseIn | None = None, db: Session = Depends(get_db),
                user: models.User = Depends(require_permission(perms.AGRICULTURE, perms.EDIT))) -> dict:
    cycle = cycles.get_cycle(db, planting_id, user.farm_id)
    cycles.close_cycle(db, user, cycle, notes=payload.notes if payload else None)
    db.commit()
    return cycles.margin(db, cycle)
