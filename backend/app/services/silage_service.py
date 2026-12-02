"""The corn silage chain (master prompt Package 8; database/HARVEST-SILAGE-SCHEMA.md,
Pass 6B; database/PASS6-INTEGRITY.md).

    a crop cycle → its harvest for feed, chopped → a harvest lot: a
    farm-produced feed lot, posted once, carrying the cycle's known costs
      → ensiled: input lots consumed, the silage lot received and held
      → checks at the silo → opened: the lot released → fed through the
        feed ledger like any other feed → traced back to the field

One physical-quantity ledger (the feed lots and their movements): this
module adds what that ledger cannot say — which harvest a lot came from,
which lots went into which silo, what was seen there — and reads the mass
balance back from the ledger (what went in, what came out, the loss in the
silo, what was fed, the shrink found at counts).
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.record_time import CLOCK_TOLERANCE
from app.domain import feed_models as fm
from app.domain import models
from app.domain import silage_models as sm
from app.feeding import uom
from app.repositories.base import ensure_utc, new_id, now, write_audit_log, write_event
from app.services import crop_cycles_service as cycles
from app.services import feed_inventory_service as inv
from app.services.feed_inventory_service import FeedError

EPS = 1e-6
MODULE = "feed_nutrition"
# A well-fermented corn silage is at or below this pH (alerts only; nothing is blocked on it).
PH_ALERT = 4.5
TEMPERATURE_ALERT_C = 40.0


class SilageError(FeedError):
    pass


def _when(at: datetime | None, what: str) -> datetime:
    """A time the field team gives (queued offline it keeps its own); not the future."""
    if at is None:
        return now()
    at = ensure_utc(at)
    if at > now() + CLOCK_TOLERANCE:
        raise SilageError(f"{what} cannot be in the future.", 422)
    return min(at, now())


def _farm_product(db: Session, farm_id: str, name: str, *, what: str, create) -> fm.FeedProduct:
    """The farm-produced feed called [name], made when there is none. Two
    people naming the same new feed at the same moment share one: the second
    insert is refused by the database (one code per farm) inside a savepoint,
    and the product the first made is used."""
    def existing() -> fm.FeedProduct | None:
        return db.scalar(select(fm.FeedProduct).where(fm.FeedProduct.farm_id == farm_id, fm.FeedProduct.status == "active",
                                                      func.lower(fm.FeedProduct.name) == name.strip().lower()))

    found = existing()
    if found is None:
        try:
            with db.begin_nested():
                found = create()
        except IntegrityError:
            found = existing()
            if found is None:
                raise SilageError(f"Another {what} named {name.strip()} was being added at the same moment; try again.", 409) from None
    if found.source_type != "farm_produced":
        raise SilageError(f"{found.name} is a bought-in feed; give the farm's {what} another name.", 409)
    return found


# ------------------------------------------------------------ harvest lots
def _receipt_movement(db: Session, lot: fm.FeedLot) -> models.InventoryTransaction | None:
    """The movement that brought a lot in (its production output)."""
    db.flush()
    return db.scalar(select(models.InventoryTransaction).where(models.InventoryTransaction.linked_entity_type == "feed_lot",
                                                               models.InventoryTransaction.linked_entity_id == lot.id,
                                                               models.InventoryTransaction.direction == "in"))


def _forage_product(db: Session, farm_id: str, *, feed_product_id: str | None, name: str | None, unit: str, user_id: str) -> fm.FeedProduct:
    if feed_product_id:
        product = inv.get_product(db, feed_product_id, farm_id)
        if product.source_type != "farm_produced":
            raise SilageError(f"{product.name} is a bought-in feed; a harvest makes a farm-produced feed. Choose or name the forage.", 422)
        return product
    if not (name or "").strip():
        raise SilageError("Choose the forage this harvest makes, or name it (for example Chopped corn).", 422)
    return _farm_product(db, farm_id, name, what="forage", create=lambda: inv.create_product(
        db, farm_id, code=None, name=name.strip(), unit=unit, source_type="farm_produced", is_ingredient=True, is_feedable=False,
        category="forage", created_by=user_id))


def _carried_before(db: Session, cycle: models.CropPlanting) -> float:
    """What earlier harvest lots of this cycle already carried of its costs."""
    rows = db.execute(select(sm.HarvestLot.quantity, fm.FeedLot.unit_cost).join(fm.FeedLot, fm.FeedLot.id == sm.HarvestLot.feed_lot_id)
                      .join(models.HarvestRecord, models.HarvestRecord.id == sm.HarvestLot.harvest_record_id)
                      .where(models.HarvestRecord.crop_planting_id == cycle.id)).all()
    return sum(q * c for q, c in rows if c is not None)


def harvest_to_feed(db: Session, user: models.User, cycle: models.CropPlanting, *, gross_quantity: float, unit: str = "kg",
                    harvested_at: datetime | None = None, loss_quantity: float = 0, loss_reason: str | None = None, moisture_pct: float | None = None,
                    feed_product_id: str | None = None, feed_product_name: str | None = None, grade: str | None = None,
                    disposition: str | None = "ensiling", chop_labour_hours: float | None = None, chop_cost: float | None = None,
                    notes: str | None = None) -> dict:
    """A harvest taken in as the farm's own feed (§1, §2): the harvest record
    of the cycle, and the farm-produced feed lot it posts — once, through
    the feed ledger; never also into the produce stock. The lot carries the
    cycle's known costs not yet carried by an earlier harvest of it (field
    → feed cost); when a cost of the cycle is not known, the lot has no
    price and the answer says why. Chopping at harvest is work on the cycle
    (its cost is carried)."""
    cycles._open(cycle)  # noqa: SLF001 - the cycle's own rule: a closed cycle takes no more harvest
    if gross_quantity is None or gross_quantity <= 0:
        raise SilageError("Give how much was harvested.", 422)
    if loss_quantity < 0 or loss_quantity >= gross_quantity:
        raise SilageError("What was lost cannot be negative or all of the harvest.", 422)
    if moisture_pct is not None and not 0 <= moisture_pct <= 100:
        raise SilageError("Moisture is a percentage between 0 and 100.", 422)
    if disposition is not None and disposition not in sm.DISPOSITIONS:
        raise SilageError(f"disposition must be one of {list(sm.DISPOSITIONS)}", 422)
    if grade is not None and grade not in ("good", "fair", "poor"):
        raise SilageError("grade must be good, fair or poor.", 422)
    when = _when(harvested_at, "A harvest")
    unit = uom.normalise(unit or "kg")
    crop = db.get(models.Crop, cycle.crop_id)
    product = _forage_product(db, cycle.farm_id, feed_product_id=feed_product_id, name=feed_product_name, unit=unit, user_id=user.id)
    if chop_cost is not None or chop_labour_hours is not None:
        cycles.record_operation(db, user, cycle, operation_type="chop", completed_at=when, labour_hours=chop_labour_hours, labour_cost=chop_cost,
                                notes="Chopped at harvest")
    record = models.HarvestRecord(id=new_id(), field_id=cycle.field_id, product_name=product.name, quantity=gross_quantity, unit=unit,
                                  waste_qty=loss_quantity, destination="feed", recorded_at=when, crop_planting_id=cycle.id,
                                  loss_reason=(loss_reason or "").strip()[:120] or None)
    db.add(record)
    db.flush()
    accepted = gross_quantity - loss_quantity
    margin = cycles.margin(db, cycle)
    unknown = list(margin["unknown"])
    carried = None
    if not unknown:
        carried = round(max(margin["costs"]["total_known"] - _carried_before(db, cycle), 0.0), 2)
    accepted_base = uom.convert(accepted, unit, product.unit)
    n = db.scalar(select(func.count(sm.HarvestLot.id)).join(models.HarvestRecord, models.HarvestRecord.id == sm.HarvestLot.harvest_record_id)
                  .where(models.HarvestRecord.crop_planting_id == cycle.id)) or 0
    lot = inv.receive(db, product, quantity=accepted, unit=unit, unit_cost=(carried / accepted_base) if carried is not None else None,
                      source_type="farm_produced", lot_code=f"{cycle.cycle_code or 'HARV'}-H{n + 1}", reference=f"harvest {record.id}",
                      received_at=when, moisture_pct=moisture_pct, quality_grade=grade,
                      notes=(notes or "").strip() or (f"Harvested from {crop.name if crop else 'the crop'} cycle {cycle.cycle_code}" if cycle.cycle_code else None),
                      user_id=user.id)
    tx = _receipt_movement(db, lot)
    if carried is None:
        # inv.receive falls back to the stock line's last price: a harvest whose
        # costs are not all known has no price, on the lot and on its movement.
        lot.unit_cost = None
        if tx is not None:
            tx.unit_cost = None
    hl = sm.HarvestLot(id=new_id(), farm_id=cycle.farm_id, harvest_record_id=record.id, feed_lot_id=lot.id, inventory_item_id=product.inventory_item_id,
                       quantity=accepted_base, unit=product.unit, production_transaction_id=tx.id if tx else None, grade_code=grade,
                       disposition_code=disposition, created_by=user.id, created_at=now())
    db.add(hl)
    cycle.stage = "harvested"
    db.flush()
    write_event(db, farm_id=cycle.farm_id, entity_type="crop_cycle", entity_id=cycle.id, event_type="harvest_recorded",
                payload={"harvest_record_id": record.id, "gross_quantity": gross_quantity, "loss_quantity": loss_quantity, "unit": unit, "destination": "feed"},
                created_by=user.id)
    write_event(db, farm_id=cycle.farm_id, entity_type="harvest_lot", entity_id=hl.id, event_type="harvest_lot_created",
                payload={"feed_lot_id": lot.id, "feed_product_id": product.id, "quantity": accepted_base, "unit": product.unit, "carried_cost": carried},
                created_by=user.id)
    write_audit_log(db, farm_id=cycle.farm_id, user_id=user.id, action="feed_harvest_recorded", entity_type="harvest_record", entity_id=record.id,
                    module_code="agriculture", summary=f"{gross_quantity:g} {unit} harvested for feed from {cycle.cycle_code or cycle.id}: "
                                                       f"{accepted:g} {unit} into {product.name} lot {lot.lot_code}"[:500])
    return {"harvest_record_id": record.id, "harvest_lot": harvest_lot_dict(hl), "feed_lot": lot_dict(lot), "feed_product_id": product.id,
            "carried_cost": carried, "cost_unknown": unknown}


# ------------------------------------------------------------ ensiling
def _silo(db: Session, farm_id: str, *, storage_location_id: str | None, new_silo_name: str | None) -> models.Location:
    if storage_location_id:
        loc = db.get(models.Location, storage_location_id)
        if loc is None or loc.farm_id != farm_id:
            raise SilageError("Silo not found", 404)
        return loc
    name = (new_silo_name or "").strip()
    if not name:
        raise SilageError("Choose the silo, or name a new one.", 422)
    existing = db.scalar(select(models.Location).where(models.Location.farm_id == farm_id, models.Location.type == "silo",
                                                       func.lower(models.Location.name) == name.lower()))
    if existing is not None:
        return existing
    loc = models.Location(id=new_id(), farm_id=farm_id, name=name[:200], type="silo")
    db.add(loc)
    db.flush()
    return loc


def _silage_product(db: Session, farm_id: str, *, feed_product_id: str | None, name: str | None, unit: str, user_id: str) -> fm.FeedProduct:
    if feed_product_id:
        product = inv.get_product(db, feed_product_id, farm_id)
        if product.source_type != "farm_produced":
            raise SilageError(f"{product.name} is a bought-in feed; the silage made here is the farm's own. Choose or name it.", 422)
        return product
    if not (name or "").strip():
        raise SilageError("Choose the silage this makes, or name it (for example Corn silage).", 422)
    return _farm_product(db, farm_id, name, what="silage", create=lambda: inv.create_product(
        db, farm_id, code=None, name=name.strip(), unit=unit, source_type="farm_produced", is_ingredient=False, is_feedable=True,
        ration_type="silage", category="silage", created_by=user_id))


def _next_code(db: Session, farm_id: str, year: int) -> str:
    n = (db.scalar(select(func.count(sm.PostHarvestTransformation.id)).where(sm.PostHarvestTransformation.farm_id == farm_id,
                                                                            sm.PostHarvestTransformation.transformation_type == "ensiling")) or 0) + 1
    while db.scalar(select(sm.PostHarvestTransformation.id).where(sm.PostHarvestTransformation.farm_id == farm_id,
                                                                  sm.PostHarvestTransformation.code == f"SIL-{year}-{n:03d}")):
        n += 1
    return f"SIL-{year}-{n:03d}"


def ensile(db: Session, user: models.User, *, inputs: list[dict], storage_location_id: str | None = None, new_silo_name: str | None = None,
           output_feed_product_id: str | None = None, output_product_name: str | None = None, output_quantity: float | None = None,
           unit: str = "kg", ensiled_at: datetime | None = None, sealed_at: datetime | None = None, min_fermentation_days: int = 21,
           target_dry_matter_pct: float | None = None, measured_dry_matter_pct: float | None = None, density_kg_m3: float | None = None,
           code: str | None = None, notes: str | None = None) -> sm.PostHarvestTransformation:
    """An ensiling (§3, §4): each input lot leaves stock by its own movement
    (all or nothing: a lot that holds too little refuses the whole
    ensiling), the silage lot comes in for what was actually put in the silo
    — never more than went in — at the cost of what went in, and is held
    (quarantined) while it ferments. Its code is the farm's, e.g.
    SIL-2026-001, never reused."""
    farm_id = user.farm_id
    if not inputs:
        raise SilageError("An ensiling needs at least one lot going in.", 422)
    if len({i["feed_lot_id"] for i in inputs}) != len(inputs):
        raise SilageError("Each lot once: add the quantities of the same lot together.", 422)
    if min_fermentation_days is None or not 0 <= min_fermentation_days <= 365:
        raise SilageError("The days it ferments are between 0 and 365.", 422)
    for v, what in ((target_dry_matter_pct, "Target dry matter"), (measured_dry_matter_pct, "Measured dry matter")):
        if v is not None and not 0 <= v <= 100:
            raise SilageError(f"{what} is a percentage between 0 and 100.", 422)
    if density_kg_m3 is not None and not 0 < density_kg_m3 <= 2000:
        raise SilageError("Density is in kg per m³ (for example 650).", 422)
    start = _when(ensiled_at, "An ensiling")
    sealed = _when(sealed_at, "The sealing") if sealed_at else start
    if sealed < start:
        raise SilageError("The silo is sealed after it is filled.", 422)
    unit = uom.normalise(unit or "kg")
    silo = _silo(db, farm_id, storage_location_id=storage_location_id, new_silo_name=new_silo_name)
    output = _silage_product(db, farm_id, feed_product_id=output_feed_product_id, name=output_product_name, unit=unit, user_id=user.id)
    lots: list[tuple[fm.FeedLot, fm.FeedProduct, float, str]] = []
    total_in = 0.0
    for raw in inputs:
        lot = inv.get_lot(db, raw["feed_lot_id"], farm_id)
        product = db.get(fm.FeedProduct, lot.feed_product_id)
        if product.id == output.id:
            raise SilageError(f"{product.name} cannot go into its own silage.", 422)
        qty = float(raw.get("quantity") or 0)
        if qty <= 0:
            raise SilageError(f"Give how much of lot {lot.lot_code} went in.", 422)
        qty_unit = uom.normalise(raw.get("unit") or product.unit)
        try:
            in_out_unit = uom.convert(qty, qty_unit, unit)
        except Exception as exc:  # noqa: BLE001 - a unit pair that cannot convert
            raise SilageError(f"{qty_unit} cannot be added to {unit}.", 422) from exc
        lots.append((lot, product, qty, qty_unit))
        total_in += in_out_unit
    out_qty = float(output_quantity) if output_quantity is not None else total_in
    if out_qty <= 0:
        raise SilageError("Give how much silage went in the silo.", 422)
    if out_qty > total_in + EPS:
        raise SilageError(f"{out_qty:g} {unit} of silage is more than went in ({total_in:g} {unit}).", 422)

    t = sm.PostHarvestTransformation(id=new_id(), farm_id=farm_id, transformation_type="ensiling", code="", started_at=start, completed_at=sealed,
                                     status="completed", output_feed_product_id=output.id, output_inventory_item_id=output.inventory_item_id,
                                     input_quantity=round(total_in, 6), actual_output_quantity=out_qty, unit=unit, notes=(notes or "").strip() or None,
                                     created_by=user.id, created_at=now())
    wanted = (code or "").strip()
    for attempt in range(5):
        t.code = wanted or _next_code(db, farm_id, start.year)
        try:
            with db.begin_nested():
                db.add(t)
                db.flush()
            break
        except IntegrityError:
            if wanted:
                raise SilageError(f"{wanted} is already the code of an ensiling.", 409) from None
            if attempt == 4:
                raise SilageError("Another ensiling took that code at the same moment; try again.", 409) from None
    write_event(db, farm_id=farm_id, entity_type="post_harvest_transformation", entity_id=t.id, event_type="post_harvest_transformation_started",
                payload={"code": t.code, "transformation_type": "ensiling"}, created_by=user.id)

    cost_in = 0.0
    cost_known = True
    for lot, product, qty, qty_unit in lots:
        # The lot named is the whole answer: too little in it refuses the ensiling (nothing is recorded).
        draws = inv.consume(db, product, qty, qty_unit, reason="transformation", linked_entity_type="post_harvest_transformation",
                            linked_entity_id=t.id, lot_id=lot.id, user_id=user.id, occurred_at=start)
        for d in draws:
            tx = db.scalar(select(models.InventoryTransaction).where(models.InventoryTransaction.linked_entity_type == "post_harvest_transformation",
                                                                     models.InventoryTransaction.linked_entity_id == t.id,
                                                                     models.InventoryTransaction.lot_id == lot.id)
                           .order_by(models.InventoryTransaction.created_at.desc()))
            t.inputs.append(sm.PostHarvestInput(id=new_id(), feed_lot_id=lot.id, quantity=d.quantity, unit=d.unit, unit_cost=d.unit_cost,
                                                consumption_transaction_id=tx.id if tx else None))
            if d.unit_cost is None:
                cost_known = False
            else:
                cost_in += d.quantity * d.unit_cost
    out_base = uom.convert(out_qty, unit, output.unit)
    out_lot = inv.receive(db, output, quantity=out_qty, unit=unit, unit_cost=(cost_in / out_base) if cost_known else None, source_type="farm_produced",
                          lot_code=t.code, reference=f"ensiling {t.code}", received_at=sealed,
                          moisture_pct=round(100 - measured_dry_matter_pct, 2) if measured_dry_matter_pct is not None else None,
                          notes=f"Ensiled in {silo.name}", user_id=user.id)
    if not cost_known:
        out_lot.unit_cost = None
        tx = _receipt_movement(db, out_lot)
        if tx is not None:
            tx.unit_cost = None
    t.output_feed_lot_id = out_lot.id
    ready = sealed + timedelta(days=min_fermentation_days)
    batch = sm.SilageBatch(transformation_id=t.id, farm_id=farm_id, storage_location_id=silo.id, ensiled_at=start, sealed_at=sealed, ready_at=ready,
                           min_fermentation_days=min_fermentation_days, target_dry_matter_pct=target_dry_matter_pct,
                           measured_dry_matter_pct=measured_dry_matter_pct, fermentation_status="fermenting", density_kg_m3=density_kg_m3)
    db.add(batch)
    db.flush()
    # Held while it ferments: on hand, not available (released when the silo is opened).
    inv.set_lot_status(db, out_lot, "quarantined", reason=f"Fermenting in {silo.name} until {ready:%Y-%m-%d}", user_id=user.id)
    write_event(db, farm_id=farm_id, entity_type="silage_batch", entity_id=t.id, event_type="silage_ensiled",
                payload={"code": t.code, "silo": silo.name, "inputs": [{"feed_lot_id": i.feed_lot_id, "quantity": i.quantity, "unit": i.unit} for i in t.inputs],
                         "output_quantity": out_qty, "unit": unit, "ready_at": ready.isoformat()}, created_by=user.id)
    write_event(db, farm_id=farm_id, entity_type="silage_batch", entity_id=t.id, event_type="silage_batch_completed",
                payload={"output_feed_lot_id": out_lot.id, "process_loss": round(total_in - out_qty, 3), "unit": unit}, created_by=user.id)
    write_audit_log(db, farm_id=farm_id, user_id=user.id, action="silage_ensiled", entity_type="silage_batch", entity_id=t.id, module_code=MODULE,
                    summary=f"{t.code}: {total_in:g} {unit} in, {out_qty:g} {unit} of {output.name} in {silo.name}, ready {ready:%Y-%m-%d}"[:500])
    return t


def get_batch(db: Session, batch_id: str, farm_id: str) -> tuple[sm.PostHarvestTransformation, sm.SilageBatch]:
    t = db.get(sm.PostHarvestTransformation, batch_id)
    b = db.get(sm.SilageBatch, batch_id)
    if t is None or b is None or t.farm_id != farm_id:
        raise SilageError("Silage batch not found", 404)
    return t, b


# ----------------------------------------------------------- the silo
def observe(db: Session, user: models.User, t: sm.PostHarvestTransformation, b: sm.SilageBatch, *, observation_type: str,
            value_numeric: float | None = None, value_text: str | None = None, observed_at: datetime | None = None) -> tuple[sm.SilageObservation, list[str]]:
    """A check at the silo (§5). Numbers are checked for sense; a pH above
    4.5 once it should have fermented, a hot face or mould is an alert (the
    silage is not blocked on it: a manager decides, and can hold the lot)."""
    if observation_type not in sm.OBSERVATION_TYPES:
        raise SilageError(f"observation_type must be one of {list(sm.OBSERVATION_TYPES)}", 422)
    unit = sm.NUMERIC_OBSERVATIONS.get(observation_type)
    if unit is not None:
        if value_numeric is None:
            raise SilageError(f"Give the {observation_type.replace('_', ' ')} measured.", 422)
        bounds = {"temperature": (-20, 90), "ph": (0, 14), "dry_matter": (0, 100), "density": (1, 2000)}[observation_type]
        if not bounds[0] <= value_numeric <= bounds[1]:
            raise SilageError(f"{value_numeric:g} is not a possible {observation_type.replace('_', ' ')} ({bounds[0]:g} to {bounds[1]:g}).", 422)
    elif not (value_text or "").strip():
        raise SilageError(f"Say what the {observation_type} is.", 422)
    obs = sm.SilageObservation(id=new_id(), transformation_id=t.id, observed_at=_when(observed_at, "A check"), observation_type=observation_type,
                               value_numeric=value_numeric if unit is not None else None, value_text=(value_text or "").strip()[:500] or None, unit=unit,
                               recorded_by=user.id, recorded_at=now())
    db.add(obs)
    if observation_type == "dry_matter":
        b.measured_dry_matter_pct = value_numeric
    if observation_type == "density":
        b.density_kg_m3 = value_numeric
    db.flush()
    write_event(db, farm_id=t.farm_id, entity_type="silage_batch", entity_id=t.id, event_type="silage_observation_recorded",
                payload={"observation_type": observation_type, "value_numeric": obs.value_numeric, "value_text": obs.value_text, "unit": unit},
                created_by=user.id)
    return obs, alerts(db, t, b)


def alerts(db: Session, t: sm.PostHarvestTransformation, b: sm.SilageBatch) -> list[str]:
    """What the latest checks say needs a look: ph_high, hot, mould, smell."""
    latest = _latest(db, t.id)
    out = []
    ph = latest.get("ph")
    if ph is not None and ph.value_numeric is not None and ph.value_numeric > PH_ALERT:
        out.append("ph_high")
    temp = latest.get("temperature")
    if temp is not None and temp.value_numeric is not None and temp.value_numeric > TEMPERATURE_ALERT_C:
        out.append("hot")
    mould = latest.get("mould")
    if mould is not None and (mould.value_text or "").lower() not in ("none", "no", "") :
        out.append("mould")
    smell = latest.get("smell")
    if smell is not None and (smell.value_text or "").lower() in ("poor", "bad", "rancid", "butyric", "vinegar"):
        out.append("smell")
    return out


def _latest(db: Session, transformation_id: str) -> dict[str, sm.SilageObservation]:
    latest: dict[str, sm.SilageObservation] = {}
    for o in db.scalars(select(sm.SilageObservation).where(sm.SilageObservation.transformation_id == transformation_id)
                        .order_by(sm.SilageObservation.observed_at, sm.SilageObservation.recorded_at)):
        latest[o.observation_type] = o
    return latest


def open_silo(db: Session, user: models.User, t: sm.PostHarvestTransformation, b: sm.SilageBatch, *, opened_at: datetime | None = None,
              early_reason: str | None = None, can_open_early: bool = False) -> sm.SilageBatch:
    """The silo opened (§4): the silage lot is released for feeding.
    Before it has fermented its days, only someone with Feed approval opens
    it, and says why (kept on the batch). A lot held for another reason
    (blocked, recalled) is not released by opening the silo."""
    if b.opened_at is not None or b.fermentation_status != "fermenting":
        raise SilageError(f"{t.code} is already open.", 409)
    when = _when(opened_at, "The opening")
    if b.ready_at is not None and when + timedelta(seconds=1) < ensure_utc(b.ready_at):
        if not can_open_early:
            raise SilageError(f"{t.code} is still fermenting until {ensure_utc(b.ready_at):%Y-%m-%d}; the farm manager can open it earlier.", 409)
        if not (early_reason or "").strip():
            raise SilageError(f"{t.code} is still fermenting until {ensure_utc(b.ready_at):%Y-%m-%d}: say why it is opened now.", 409)
        b.opened_early_reason = early_reason.strip()[:500]
    lot = db.get(fm.FeedLot, t.output_feed_lot_id) if t.output_feed_lot_id else None
    if lot is not None and lot.status not in ("quarantined", "active", "depleted"):
        raise SilageError(f"Lot {lot.lot_code} is {lot.status}: release it from the lot (Feed → lots) before feeding it.", 409)
    b.opened_at = when
    b.fermentation_status = "open"
    if lot is not None and lot.status == "quarantined":
        inv.set_lot_status(db, lot, "active", reason=f"{t.code} opened", user_id=user.id)
    write_event(db, farm_id=t.farm_id, entity_type="silage_batch", entity_id=t.id, event_type="silage_opened",
                payload={"code": t.code, "opened_at": when.isoformat(), "early_reason": b.opened_early_reason}, created_by=user.id)
    if lot is not None:
        write_event(db, farm_id=t.farm_id, entity_type="feed_lot", entity_id=lot.id, event_type="farm_produced_feed_lot_released",
                    payload={"lot_code": lot.lot_code, "silage_batch_id": t.id}, created_by=user.id)
    write_audit_log(db, farm_id=t.farm_id, user_id=user.id, action="silage_opened", entity_type="silage_batch", entity_id=t.id, module_code=MODULE,
                    summary=(f"{t.code} opened" + (f" before it was ready: {b.opened_early_reason}" if b.opened_early_reason else ""))[:500])
    return b


# --------------------------------------------------------- reading back
def mass_balance(db: Session, t: sm.PostHarvestTransformation) -> dict:
    """Read from the ledger: what went in, what was put in the silo, the loss
    in the silo, what was fed since, what counts found missing (or extra),
    and what is on hand."""
    lot = db.get(fm.FeedLot, t.output_feed_lot_id) if t.output_feed_lot_id else None
    fed = adjusted = 0.0
    if lot is not None:
        for tx in db.scalars(select(models.InventoryTransaction).where(models.InventoryTransaction.lot_id == lot.id)):
            signed = tx.quantity if tx.direction == "in" else -tx.quantity
            if tx.linked_entity_type == "feed_lot" and tx.linked_entity_id == lot.id and tx.direction == "in":
                continue  # the receipt of the ensiled quantity itself
            if tx.reason == "feeding":
                fed -= signed
            else:
                adjusted += signed
    process_loss = round(t.input_quantity - (t.actual_output_quantity or 0), 3)
    return {"inputs": round(t.input_quantity, 3), "ensiled": round(t.actual_output_quantity or 0, 3), "process_loss": process_loss,
            "process_loss_pct": round(100 * process_loss / t.input_quantity, 2) if t.input_quantity > EPS else None,
            "fed": round(fed, 3), "adjusted": round(adjusted, 3), "on_hand": round(lot.quantity_on_hand, 3) if lot else 0.0, "unit": t.unit}


def batch_dict(db: Session, t: sm.PostHarvestTransformation, b: sm.SilageBatch) -> dict:
    silo = db.get(models.Location, b.storage_location_id)
    lot = db.get(fm.FeedLot, t.output_feed_lot_id) if t.output_feed_lot_id else None
    if lot is not None:
        inv.refresh_lot_status(lot)
    latest = _latest(db, t.id)
    days_to_ready = None
    if b.ready_at is not None and b.opened_at is None:
        days_to_ready = max(0, (ensure_utc(b.ready_at).date() - now().date()).days)
    output = db.get(fm.FeedProduct, t.output_feed_product_id)
    return {
        "id": t.id, "code": t.code, "transformation_type": t.transformation_type, "status": t.status,
        "silo": {"id": silo.id, "name": silo.name} if silo else None,
        "ensiled_at": ensure_utc(b.ensiled_at).isoformat(), "sealed_at": ensure_utc(b.sealed_at).isoformat() if b.sealed_at else None,
        "ready_at": ensure_utc(b.ready_at).isoformat() if b.ready_at else None, "days_to_ready": days_to_ready,
        "min_fermentation_days": b.min_fermentation_days, "opened_at": ensure_utc(b.opened_at).isoformat() if b.opened_at else None,
        "opened_early_reason": b.opened_early_reason, "fermentation_status": b.fermentation_status,
        "target_dry_matter_pct": b.target_dry_matter_pct, "measured_dry_matter_pct": b.measured_dry_matter_pct, "density_kg_m3": b.density_kg_m3,
        "output_product_id": t.output_feed_product_id, "output_product": output.name if output else None,
        "output_lot": lot_dict(lot) if lot else None,
        "inputs": [_input_dict(db, i) for i in t.inputs],
        "mass_balance": mass_balance(db, t),
        "latest": {k: observation_dict(o) for k, o in latest.items()},
        "alerts": alerts(db, t, b), "notes": t.notes,
    }


def _input_dict(db: Session, i: sm.PostHarvestInput) -> dict:
    lot = db.get(fm.FeedLot, i.feed_lot_id)
    product = db.get(fm.FeedProduct, lot.feed_product_id) if lot else None
    origin = harvest_origin(db, i.feed_lot_id)
    return {"feed_lot_id": i.feed_lot_id, "lot_code": lot.lot_code if lot else None, "feed_product": product.name if product else None,
            "quantity": i.quantity, "unit": i.unit, "unit_cost": i.unit_cost, "harvest": origin}


def harvest_origin(db: Session, feed_lot_id: str) -> dict | None:
    """The harvest, crop cycle and field a farm-produced lot came from."""
    hl = db.scalar(select(sm.HarvestLot).where(sm.HarvestLot.feed_lot_id == feed_lot_id))
    if hl is None:
        return None
    record = db.get(models.HarvestRecord, hl.harvest_record_id)
    cycle = db.get(models.CropPlanting, record.crop_planting_id) if record and record.crop_planting_id else None
    field = db.get(models.Field, record.field_id) if record else None
    crop = db.get(models.Crop, cycle.crop_id) if cycle else None
    return {"harvest_record_id": hl.harvest_record_id, "harvested_at": ensure_utc(record.recorded_at).isoformat() if record else None,
            "crop_cycle_id": cycle.id if cycle else None, "crop_cycle_code": cycle.cycle_code if cycle else None,
            "crop": crop.name if crop else None, "field_id": field.id if field else None, "field": field.name if field else None,
            "quantity": hl.quantity, "unit": hl.unit}


def trace(db: Session, t: sm.PostHarvestTransformation) -> dict:
    """§7: which fields, crop cycles and harvest lots went into this silage,
    and which animals or groups were later fed its lot."""
    fields: dict[str, dict] = {}
    for i in t.inputs:
        o = harvest_origin(db, i.feed_lot_id)
        if o is None:
            continue
        key = o["crop_cycle_id"] or o["harvest_record_id"]
        entry = fields.setdefault(key, {**o, "quantity": 0.0})
        entry["quantity"] = round(entry["quantity"] + i.quantity, 3)
    lot = db.get(fm.FeedLot, t.output_feed_lot_id) if t.output_feed_lot_id else None
    forward = inv.lot_trace(db, lot) if lot is not None else {"exposed_subjects": [], "feeding_events": []}
    fed_to = [{"subject_type": e["subject_type"], "subject_id": e["subject_id"], "name": e.get("name"), "quantity": round(e["quantity"], 3),
               "events": e["events"], "first": ensure_utc(e["first"]).isoformat() if e.get("first") else None,
               "last": ensure_utc(e["last"]).isoformat() if e.get("last") else None} for e in forward["exposed_subjects"]]
    return {"code": t.code, "fields": list(fields.values()), "inputs": [_input_dict(db, i) for i in t.inputs],
            "output_lot": lot_dict(lot) if lot else None, "fed_to": fed_to}


def list_batches(db: Session, farm_id: str) -> list[dict]:
    rows = db.execute(select(sm.PostHarvestTransformation, sm.SilageBatch).join(sm.SilageBatch, sm.SilageBatch.transformation_id == sm.PostHarvestTransformation.id)
                      .where(sm.PostHarvestTransformation.farm_id == farm_id).order_by(sm.SilageBatch.ensiled_at.desc())).all()
    return [batch_dict(db, t, b) for t, b in rows]


def forage_lots(db: Session, farm_id: str) -> list[dict]:
    """Farm-produced lots with stock that can go into a silo: what a harvest
    for feed brought in, and other farm-produced ingredients."""
    out = []
    for lot in db.scalars(select(fm.FeedLot).where(fm.FeedLot.farm_id == farm_id, fm.FeedLot.quantity_on_hand > EPS).order_by(fm.FeedLot.received_at)):
        product = db.get(fm.FeedProduct, lot.feed_product_id)
        if product is None or not inv.lot_usable(lot):
            continue
        if product.ration_type == "silage":
            continue
        out.append({**lot_dict(lot), "feed_product": product.name, "harvest": harvest_origin(db, lot.id)})
    return out


def silos(db: Session, farm_id: str) -> list[dict]:
    return [{"id": l.id, "name": l.name} for l in db.scalars(select(models.Location).where(models.Location.farm_id == farm_id, models.Location.type == "silo")
                                                             .order_by(models.Location.name))]


def lot_dict(lot: fm.FeedLot) -> dict:
    return {"id": lot.id, "feed_product_id": lot.feed_product_id, "lot_code": lot.lot_code, "source_type": lot.source_type, "status": lot.status,
            "received_quantity": lot.received_quantity, "accepted_quantity": lot.accepted_quantity, "quantity_on_hand": round(lot.quantity_on_hand, 6),
            "unit": lot.unit, "unit_cost": lot.unit_cost, "moisture_pct": lot.moisture_pct, "quality_grade": lot.quality_grade, "reference": lot.reference,
            "received_at": ensure_utc(lot.received_at).isoformat()}


def harvest_lot_dict(hl: sm.HarvestLot) -> dict:
    return {"id": hl.id, "harvest_record_id": hl.harvest_record_id, "feed_lot_id": hl.feed_lot_id, "quantity": hl.quantity, "unit": hl.unit,
            "grade_code": hl.grade_code, "disposition_code": hl.disposition_code}


def observation_dict(o: sm.SilageObservation) -> dict:
    return {"id": o.id, "observation_type": o.observation_type, "observed_at": ensure_utc(o.observed_at).isoformat(), "value_numeric": o.value_numeric,
            "value_text": o.value_text, "unit": o.unit}
