"""Equipment preventive maintenance (master prompt Package 9;
database/ASSET-MAINTENANCE-SCHEMA.md, Pass 6C §3–§7; behavioural model §15:
Trigger → Work Order → Assignment → Work → Verification → Completion → Next Due).

    meters and readings (they only go up; a rollover is counted on)
      → plans: every N days, every N of a meter, or whichever comes first
      → what is due: overdue / due / soon / ok, read from the plan and the
        latest reading; the managers hear of a plan the first time it is due
      → work orders: preventive (from a plan) or corrective; the asset out of
        service while it is worked on when asked; parts out of the stock by
        the inventory ledger (row-locked and re-read, never more than there
        is); labour of an employee or an outside mechanic
      → completed: downtime, resolution, the plan's next due from the date
        and the meter at completion, the asset back in service

Costs are what was recorded: a part with no price or labour not priced is
named as unpriced, never counted as free.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core import permissions as perms
from app.core.record_time import CLOCK_TOLERANCE
from app.domain import maintenance_models as mm
from app.domain import models
from app.domain import platform_models as plm
from app.feeding import uom
from app.repositories.base import ensure_utc, new_id, now, write_audit_log, write_event
from app.services import asset_service as assets
from app.services import crop_cycles_service as cycles
from app.services import routing_service as routing
from app.services.feed_inventory_service import FeedError

EPS = 1e-9
MODULE = perms.INVENTORY
# Due soon on a meter: within this share of the interval.
METER_WARN_SHARE = 0.10
STATUS_ORDER = {"overdue": 0, "due": 1, "soon": 2, "ok": 3}


class MaintenanceError(FeedError):
    pass


def _when(at: datetime | None, what: str) -> datetime:
    if at is None:
        return now()
    at = ensure_utc(at)
    if at > now() + CLOCK_TOLERANCE:
        raise MaintenanceError(f"{what} cannot be in the future.", 422)
    return min(at, now())


def is_spare_part(db: Session, item: models.InventoryItem) -> bool:
    """Parts, oil, filters, fuel: the farm's general stock — not feed, not
    medicine, not produce (the same rule as a crop's inputs)."""
    return cycles.is_crop_input(db, item)


def spare_parts(db: Session, farm_id: str) -> list[dict]:
    """The general stock a work order can use, for the forms."""
    rows = db.scalars(select(models.InventoryItem).where(models.InventoryItem.farm_id == farm_id).order_by(models.InventoryItem.name))
    return [{"id": i.id, "name": i.name, "category": i.category, "unit": i.unit, "current_qty": i.current_qty, "unit_cost": i.unit_cost}
            for i in rows if is_spare_part(db, i)]


# ------------------------------------------------------------- meters
def get_meter(db: Session, meter_id: str, farm_id: str) -> mm.AssetMeter:
    m = db.get(mm.AssetMeter, meter_id)
    if m is None or m.farm_id != farm_id:
        raise MaintenanceError("Meter not found", 404)
    return m


def add_meter(db: Session, user: models.User, asset: plm.FarmAsset, *, meter_type: str, unit: str, rollover_value: float | None = None) -> mm.AssetMeter:
    if meter_type not in mm.METER_TYPES:
        raise MaintenanceError(f"meter_type must be one of {list(mm.METER_TYPES)}", 422)
    if not (unit or "").strip():
        raise MaintenanceError("Give the meter's unit (h, km, kWh).", 422)
    if rollover_value is not None and rollover_value <= 0:
        raise MaintenanceError("A meter rolls over at a value above zero.", 422)
    m = mm.AssetMeter(id=new_id(), farm_id=asset.farm_id, asset_id=asset.id, meter_type=meter_type, unit=unit.strip()[:20], rollover_value=rollover_value,
                      active=True, created_at=now())
    db.add(m)
    db.flush()
    write_event(db, farm_id=asset.farm_id, entity_type="farm_asset", entity_id=asset.id, event_type="asset_meter_added",
                payload={"meter_id": m.id, "meter_type": meter_type, "unit": m.unit}, created_by=user.id)
    return m


def latest_reading(db: Session, meter_id: str) -> mm.AssetMeterReading | None:
    return db.scalar(select(mm.AssetMeterReading).where(mm.AssetMeterReading.asset_meter_id == meter_id)
                     .order_by(mm.AssetMeterReading.measured_at.desc(), mm.AssetMeterReading.recorded_at.desc()))


def record_reading(db: Session, user: models.User, meter: mm.AssetMeter, *, reading_value: float, measured_at: datetime | None = None,
                   rolled_over: bool = False) -> tuple[mm.AssetMeterReading, list[dict]]:
    """A meter read (§3). It must fit the readings around it in time — not
    lower than one before it, not higher than one after it (a reading taken
    offline and synced late is placed at its own time). After a rollover the
    meter counts on from its rollover value. Plans on this meter that become
    due tell the managers, once."""
    if reading_value is None or reading_value < 0:
        raise MaintenanceError("A meter reading is a number of zero or more.", 422)
    when = _when(measured_at, "A meter reading")
    before = db.scalar(select(mm.AssetMeterReading).where(mm.AssetMeterReading.asset_meter_id == meter.id, mm.AssetMeterReading.measured_at <= when)
                       .order_by(mm.AssetMeterReading.measured_at.desc(), mm.AssetMeterReading.recorded_at.desc()))
    after = db.scalar(select(mm.AssetMeterReading).where(mm.AssetMeterReading.asset_meter_id == meter.id, mm.AssetMeterReading.measured_at > when)
                      .order_by(mm.AssetMeterReading.measured_at, mm.AssetMeterReading.recorded_at))
    offset = (before.cumulative_value - before.reading_value) if before is not None else 0.0
    if rolled_over:
        if meter.rollover_value is None:
            raise MaintenanceError("This meter does not roll over; give the reading it shows.", 422)
        offset += meter.rollover_value
    cumulative = offset + reading_value
    if before is not None and cumulative + EPS < before.cumulative_value:
        raise MaintenanceError(f"{reading_value:g} {meter.unit} is lower than the reading of {ensure_utc(before.measured_at):%Y-%m-%d} "
                               f"({before.reading_value:g} {meter.unit}): a meter only goes up (say if it rolled over).", 422)
    if after is not None and cumulative > after.cumulative_value + EPS:
        raise MaintenanceError(f"{reading_value:g} {meter.unit} is higher than the later reading of {ensure_utc(after.measured_at):%Y-%m-%d} "
                               f"({after.reading_value:g} {meter.unit}).", 422)
    plans = list(db.scalars(select(mm.MaintenancePlan).where(mm.MaintenancePlan.meter_id == meter.id, mm.MaintenancePlan.active.is_(True))))
    before_status = {p.id: plan_status(db, p)["status"] for p in plans}
    r = mm.AssetMeterReading(id=new_id(), asset_meter_id=meter.id, reading_value=reading_value, cumulative_value=cumulative, measured_at=when,
                             recorded_by=user.id, recorded_at=now())
    db.add(r)
    db.flush()
    write_event(db, farm_id=meter.farm_id, entity_type="farm_asset", entity_id=meter.asset_id, event_type="meter_reading_recorded",
                payload={"meter_id": meter.id, "reading": reading_value, "cumulative": cumulative, "measured_at": when.isoformat()}, created_by=user.id)
    statuses = []
    for p in plans:
        st = plan_status(db, p)
        if st["status"] in ("due", "overdue") and before_status[p.id] not in ("due", "overdue"):
            _notify_due(db, p, st)
        statuses.append(st)
    return r, statuses


# -------------------------------------------------------------- plans
def get_plan(db: Session, plan_id: str, farm_id: str) -> mm.MaintenancePlan:
    p = db.get(mm.MaintenancePlan, plan_id)
    if p is None or p.farm_id != farm_id:
        raise MaintenanceError("Maintenance plan not found", 404)
    return p


def create_plan(db: Session, user: models.User, asset: plm.FarmAsset, *, title: str, plan_type: str, interval_days: int | None = None,
                meter_id: str | None = None, interval_meter_quantity: float | None = None, last_done_at: datetime | None = None,
                warn_days: int = 7, instructions: str | None = None) -> mm.MaintenancePlan:
    """Calendar, meter or combined preventive maintenance (§4). The first
    due is the interval from when it was last done (or now), and from the
    meter's latest reading."""
    if plan_type not in mm.PLAN_TYPES:
        raise MaintenanceError(f"plan_type must be one of {list(mm.PLAN_TYPES)}", 422)
    if not (title or "").strip():
        raise MaintenanceError("Say what the maintenance is (for example Oil and filter change).", 422)
    uses_days = plan_type in ("calendar", "combined")
    uses_meter = plan_type in ("meter", "combined")
    if uses_days and not interval_days:
        raise MaintenanceError("Give how many days apart it is done.", 422)
    if uses_meter and (not meter_id or not interval_meter_quantity):
        raise MaintenanceError("Give the meter and how much of it between two services.", 422)
    if interval_days is not None and interval_days <= 0 or interval_meter_quantity is not None and interval_meter_quantity <= 0:
        raise MaintenanceError("Intervals are above zero.", 422)
    if not 0 <= warn_days <= 365:
        raise MaintenanceError("Warn between 0 and 365 days before.", 422)
    meter = None
    if uses_meter:
        meter = get_meter(db, meter_id, asset.farm_id)
        if meter.asset_id != asset.id:
            raise MaintenanceError("That meter is on another asset.", 422)
    done = _when(last_done_at, "When it was last done") if last_done_at else None
    base = done or now()
    latest = latest_reading(db, meter.id) if meter else None
    p = mm.MaintenancePlan(id=new_id(), farm_id=asset.farm_id, asset_id=asset.id, title=title.strip()[:200], plan_type=plan_type,
                           interval_days=interval_days if uses_days else None, meter_id=meter.id if meter else None,
                           interval_meter_quantity=interval_meter_quantity if uses_meter else None,
                           next_due_date=base + timedelta(days=interval_days) if uses_days else None,
                           next_due_meter=((latest.cumulative_value if latest else 0.0) + interval_meter_quantity) if uses_meter else None,
                           last_done_at=done, warn_days=warn_days, instructions=(instructions or "").strip() or None, active=True,
                           created_by=user.id, created_at=now())
    db.add(p)
    db.flush()
    write_event(db, farm_id=asset.farm_id, entity_type="maintenance_plan", entity_id=p.id, event_type="maintenance_plan_created",
                payload={"asset_id": asset.id, "title": p.title, "plan_type": plan_type, "interval_days": p.interval_days,
                         "interval_meter_quantity": p.interval_meter_quantity}, created_by=user.id)
    write_audit_log(db, farm_id=asset.farm_id, user_id=user.id, action="maintenance_plan_created", entity_type="maintenance_plan", entity_id=p.id,
                    module_code=MODULE, summary=f"{p.title} for {asset.name}"[:500])
    st = plan_status(db, p)
    if st["status"] in ("due", "overdue"):
        _notify_due(db, p, st)
    return p


def plan_status(db: Session, p: mm.MaintenancePlan) -> dict:
    """overdue | due | soon | ok, from the next due date and the meter's latest reading."""
    statuses = []
    days_left = days_over = None
    meter_left = meter_over = None
    latest_value = None
    if p.next_due_date is not None:
        due_day = ensure_utc(p.next_due_date).date()
        today = now().date()
        delta = (due_day - today).days
        if delta < 0:
            statuses.append("overdue")
            days_over = -delta
        elif delta == 0:
            statuses.append("due")
        elif delta <= p.warn_days:
            statuses.append("soon")
        else:
            statuses.append("ok")
        if delta >= 0:
            days_left = delta
    if p.meter_id and p.next_due_meter is not None:
        latest = latest_reading(db, p.meter_id)
        latest_value = latest.cumulative_value if latest else 0.0
        diff = p.next_due_meter - latest_value
        warn = (p.interval_meter_quantity or 0) * METER_WARN_SHARE
        if diff <= -warn and warn > 0:
            statuses.append("overdue")
        elif diff <= EPS:
            statuses.append("due")
        elif diff <= warn:
            statuses.append("soon")
        else:
            statuses.append("ok")
        if diff > 0:
            meter_left = round(diff, 3)
        else:
            meter_over = round(-diff, 3)
    status = min(statuses or ["ok"], key=lambda s: STATUS_ORDER[s])
    asset = db.get(plm.FarmAsset, p.asset_id)
    meter = db.get(mm.AssetMeter, p.meter_id) if p.meter_id else None
    return {"plan_id": p.id, "asset_id": p.asset_id, "asset": asset.name if asset else None, "title": p.title, "plan_type": p.plan_type,
            "status": status, "next_due_date": ensure_utc(p.next_due_date).isoformat() if p.next_due_date else None, "days_left": days_left,
            "days_over": days_over, "next_due_meter": p.next_due_meter, "meter_reading": latest_value, "meter_left": meter_left, "meter_over": meter_over,
            "meter_unit": meter.unit if meter else None, "interval_days": p.interval_days, "interval_meter_quantity": p.interval_meter_quantity,
            "last_done_at": ensure_utc(p.last_done_at).isoformat() if p.last_done_at else None, "instructions": p.instructions,
            "open_work_order_id": _open_work_order_id(db, p.id)}


def _open_work_order_id(db: Session, plan_id: str) -> str | None:
    return db.scalar(select(mm.MaintenanceWorkOrder.id).where(mm.MaintenanceWorkOrder.maintenance_plan_id == plan_id,
                                                              mm.MaintenanceWorkOrder.status.in_(("open", "in_progress"))))


def due(db: Session, farm_id: str) -> list[dict]:
    """Every active plan of an asset in use, most urgent first."""
    rows = db.execute(select(mm.MaintenancePlan).join(plm.FarmAsset, plm.FarmAsset.id == mm.MaintenancePlan.asset_id)
                      .where(mm.MaintenancePlan.farm_id == farm_id, mm.MaintenancePlan.active.is_(True), plm.FarmAsset.status != "retired")).scalars().all()
    out = [plan_status(db, p) for p in rows]
    return sorted(out, key=lambda s: (STATUS_ORDER[s["status"]], s["days_left"] if s["days_left"] is not None else 10**6, s["title"]))


def _notify_due(db: Session, p: mm.MaintenancePlan, st: dict) -> int:
    """The managers (route maintenance_due) hear of a plan the first time it
    is due for this service — once per plan and next-due, never twice."""
    asset = db.get(plm.FarmAsset, p.asset_id)
    key = f"{p.next_due_date.isoformat() if p.next_due_date else ''}|{p.next_due_meter if p.next_due_meter is not None else ''}"
    sent = 0
    for u in routing.recipients(db, p.farm_id, "maintenance_due"):
        source_id = f"{p.id}|{key}|{u.id}"[:100]
        if db.scalar(select(models.Notification.id).where(models.Notification.farm_id == p.farm_id, models.Notification.source_type == "maintenance_plan",
                                                          models.Notification.source_id == source_id)):
            continue
        what = (f"{st['meter_over']:g} {st['meter_unit']} over" if st.get("meter_over") else
                f"{st['days_over']} days overdue" if st.get("days_over") else "due now")
        db.add(models.Notification(id=new_id(), farm_id=p.farm_id, user_id=u.id, module_code=MODULE, notification_type="maintenance_due",
                                   title=f"{p.title}: {asset.name if asset else ''} — {what}"[:300],
                                   description=(p.instructions or "Open a work order for it.")[:1000], priority="high" if st["status"] == "overdue" else "medium",
                                   entity_type="maintenance_plan", entity_id=p.id, source_type="maintenance_plan", source_id=source_id, created_at=now()))
        sent += 1
    write_event(db, farm_id=p.farm_id, entity_type="maintenance_plan", entity_id=p.id, event_type="maintenance_due",
                payload={"status": st["status"], "next_due_date": st["next_due_date"], "next_due_meter": st["next_due_meter"]}, created_by="system")
    return sent


def scan_due(db: Session, farm_id: str) -> dict:
    """The daily scan (scheduler): calendar plans become due with time, not readings."""
    notified = 0
    rows = due(db, farm_id)
    for st in rows:
        if st["status"] in ("due", "overdue"):
            notified += _notify_due(db, db.get(mm.MaintenancePlan, st["plan_id"]), st)
    return {"plans": len(rows), "due": sum(1 for s in rows if s["status"] in ("due", "overdue")), "notified": notified}


# --------------------------------------------------------- work orders
def get_work_order(db: Session, wo_id: str, farm_id: str, *, lock: bool = False) -> mm.MaintenanceWorkOrder:
    stmt = select(mm.MaintenanceWorkOrder).where(mm.MaintenanceWorkOrder.id == wo_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    wo = db.scalar(stmt)
    if wo is None or wo.farm_id != farm_id:
        raise MaintenanceError("Work order not found", 404)
    return wo


def _next_no(db: Session, farm_id: str) -> str:
    n = (db.scalar(select(func.count(mm.MaintenanceWorkOrder.id)).where(mm.MaintenanceWorkOrder.farm_id == farm_id)) or 0) + 1
    while db.scalar(select(mm.MaintenanceWorkOrder.id).where(mm.MaintenanceWorkOrder.farm_id == farm_id, mm.MaintenanceWorkOrder.work_order_no == f"WO-{n:06d}")):
        n += 1
    return f"WO-{n:06d}"


def open_work_order(db: Session, user: models.User, asset: plm.FarmAsset, *, work_type: str, maintenance_plan_id: str | None = None,
                    priority: str = "medium", problem_description: str | None = None, scheduled_at: datetime | None = None,
                    assigned_to: str | None = None, take_out_of_service: bool = False) -> mm.MaintenanceWorkOrder:
    if asset.status == "retired":
        raise MaintenanceError(f"{asset.name} is retired.", 409)
    if work_type not in mm.WORK_TYPES:
        raise MaintenanceError(f"work_type must be one of {list(mm.WORK_TYPES)}", 422)
    if priority not in mm.PRIORITIES:
        raise MaintenanceError(f"priority must be one of {list(mm.PRIORITIES)}", 422)
    plan = None
    if maintenance_plan_id:
        plan = get_plan(db, maintenance_plan_id, asset.farm_id)
        if plan.asset_id != asset.id:
            raise MaintenanceError("That plan is for another asset.", 422)
        existing = _open_work_order_id(db, plan.id)
        if existing:
            raise MaintenanceError("This plan already has an open work order.", 409)
    if assigned_to:
        u = db.get(models.User, assigned_to)
        if u is None or u.farm_id != asset.farm_id:
            raise MaintenanceError("Employee not found", 404)
    wo = mm.MaintenanceWorkOrder(id=new_id(), farm_id=asset.farm_id, asset_id=asset.id, work_order_no="", maintenance_plan_id=plan.id if plan else None,
                                 work_type=work_type, priority=priority, status="open", requested_at=now(),
                                 scheduled_at=ensure_utc(scheduled_at) if scheduled_at else None, requested_by=user.id, assigned_to=assigned_to,
                                 problem_description=(problem_description or "").strip() or (plan.title if plan else None),
                                 took_out_of_service=False)
    # The assignee is set (and their task made) by assign(), below.
    wo.assigned_to = None
    for attempt in range(5):
        wo.work_order_no = _next_no(db, asset.farm_id)
        try:
            with db.begin_nested():
                db.add(wo)
                db.flush()
            break
        except IntegrityError:
            if attempt == 4:
                raise MaintenanceError("Another work order took that number at the same moment; try again.", 409) from None
    if take_out_of_service and asset.status == "active":
        assets.update_asset(db, asset, {"status": "out_of_service"}, user_id=user.id)
        wo.took_out_of_service = True
    if assigned_to:
        assign(db, user, wo, user_id=assigned_to)
    write_event(db, farm_id=asset.farm_id, entity_type="maintenance_work_order", entity_id=wo.id, event_type="work_order_created",
                payload={"work_order_no": wo.work_order_no, "asset_id": asset.id, "work_type": work_type, "priority": priority,
                         "maintenance_plan_id": wo.maintenance_plan_id, "out_of_service": wo.took_out_of_service}, created_by=user.id)
    write_audit_log(db, farm_id=asset.farm_id, user_id=user.id, action="work_order_created", entity_type="maintenance_work_order", entity_id=wo.id,
                    module_code=MODULE, summary=f"{wo.work_order_no} {work_type} on {asset.name}"[:500])
    return wo


def _workable(wo: mm.MaintenanceWorkOrder) -> None:
    if wo.status not in ("open", "in_progress"):
        raise MaintenanceError(f"{wo.work_order_no} is {wo.status}: nothing more is recorded on it.", 409)


def start(db: Session, user: models.User, wo: mm.MaintenanceWorkOrder, *, started_at: datetime | None = None) -> mm.MaintenanceWorkOrder:
    if wo.status != "open":
        raise MaintenanceError(f"{wo.work_order_no} is {wo.status}.", 409)
    wo.status = "in_progress"
    wo.started_at = _when(started_at, "The start")
    write_event(db, farm_id=wo.farm_id, entity_type="maintenance_work_order", entity_id=wo.id, event_type="maintenance_started",
                payload={"work_order_no": wo.work_order_no}, created_by=user.id)
    return wo


def add_part(db: Session, user: models.User, wo: mm.MaintenanceWorkOrder, *, inventory_item_id: str, quantity: float, unit: str | None = None) -> mm.MaintenancePart:
    """A part the work used (§6): out of the stock by its own movement, at
    the item's cost. The stock line is locked and read afresh, so two people
    cannot both take the last filter."""
    _workable(wo)
    if quantity is None or quantity <= 0:
        raise MaintenanceError("Give how many were used.", 422)
    item = db.scalar(select(models.InventoryItem).where(models.InventoryItem.id == inventory_item_id)
                     .with_for_update().execution_options(populate_existing=True))
    if item is None or item.farm_id != wo.farm_id:
        raise MaintenanceError("Stock item not found", 404)
    if not is_spare_part(db, item):
        raise MaintenanceError(f"{item.name} is {item.category or 'not general stock'}: a machine uses parts, oil, filters and fuel.", 422)
    try:
        qty = uom.convert(quantity, unit or item.unit, item.unit)
    except Exception as exc:  # noqa: BLE001 - a unit pair that cannot convert
        raise MaintenanceError(f"{unit} is not a unit {item.name} is counted in ({item.unit}).", 422) from exc
    if qty > (item.current_qty or 0) + EPS:
        raise MaintenanceError(f"Not enough {item.name}: {item.current_qty:g} {item.unit} in stock, {qty:g} {item.unit} used. Record the delivery first.", 409)
    tx = models.InventoryTransaction(id=new_id(), item_id=item.id, direction="out", quantity=qty, unit_cost=item.unit_cost, reason="maintenance",
                                     linked_entity_type="maintenance_work_order", linked_entity_id=wo.id, created_at=now())
    db.add(tx)
    item.current_qty = (item.current_qty or 0) - qty
    part = mm.MaintenancePart(id=new_id(), work_order_id=wo.id, inventory_item_id=item.id, actual_quantity=qty, unit=item.unit, unit_cost=item.unit_cost,
                              cost=round(qty * item.unit_cost, 4) if item.unit_cost is not None else None, consumption_transaction_id=tx.id)
    wo.parts.append(part)
    db.flush()
    write_event(db, farm_id=wo.farm_id, entity_type="maintenance_work_order", entity_id=wo.id, event_type="maintenance_part_used",
                payload={"inventory_item_id": item.id, "quantity": qty, "unit": item.unit}, created_by=user.id)
    return part


def add_labour(db: Session, user: models.User, wo: mm.MaintenanceWorkOrder, *, user_id: str | None = None, external_provider: str | None = None,
               hours: float | None = None, cost_amount: float | None = None, notes: str | None = None, payment: str = "pending") -> mm.MaintenanceLabour:
    """Who worked on it. An outside mechanic's charge is also the farm's
    expense (Sales & Finance, *Repairs*), owed or paid, posted once and
    linked to this row; the farm's own employees' time is costed on the work
    order only (their pay is recorded where it is paid)."""
    _workable(wo)
    if payment not in ("pending", "paid"):
        raise MaintenanceError("payment is pending (owed) or paid.", 422)
    if not user_id and not (external_provider or "").strip():
        raise MaintenanceError("Say who did the work: an employee or an outside mechanic.", 422)
    if user_id:
        u = db.get(models.User, user_id)
        if u is None or u.farm_id != wo.farm_id:
            raise MaintenanceError("Employee not found", 404)
    if hours is not None and hours < 0 or cost_amount is not None and cost_amount < 0:
        raise MaintenanceError("Hours and cost cannot be negative.", 422)
    row = mm.MaintenanceLabour(id=new_id(), work_order_id=wo.id, user_id=user_id, external_provider=(external_provider or "").strip()[:180] or None,
                               hours=hours, cost_amount=cost_amount, notes=(notes or "").strip() or None, recorded_by=user.id, recorded_at=now())
    wo.labour.append(row)
    db.flush()
    if row.external_provider and cost_amount:
        from app.services import finance_service as finance  # local: finance imports many services

        asset = db.get(plm.FarmAsset, wo.asset_id)
        expense = finance.record_expense(db, user, category="repairs", description=f"{wo.work_order_no} {asset.name if asset else ''}: {row.external_provider}",
                                         amount=cost_amount, currency="USD", exchange_rate=None, incurred_at=None, supplier_id=None,
                                         supplier_name=row.external_provider, payment_status=payment, due_date=None, reference=wo.work_order_no,
                                         notes=f"Maintenance work order {wo.work_order_no}", activity=None, confirm_duplicate=True)
        expense.linked_entity_type, expense.linked_entity_id = "maintenance_labour", row.id
        row.expense_id = expense.id
        db.flush()
    write_event(db, farm_id=wo.farm_id, entity_type="maintenance_work_order", entity_id=wo.id, event_type="maintenance_labour_recorded",
                payload={"labour_id": row.id, "user_id": user_id, "external_provider": row.external_provider, "hours": hours, "cost": cost_amount,
                         "expense_id": row.expense_id}, created_by=user.id)
    return row


def return_part(db: Session, user: models.User, wo: mm.MaintenanceWorkOrder, part: mm.MaintenancePart, *, reason: str) -> mm.MaintenancePart:
    """A part recorded by mistake (the wrong filter, one too many): it goes
    back into the stock by its own movement and the row stays, returned,
    with the reason — the part is never consumed twice nor deleted."""
    if part.work_order_id != wo.id:
        raise MaintenanceError("That part is on another work order.", 404)
    # Locked and read afresh: a copy held from before (two tablets returning
    # the same filter at once) must not send it back twice.
    part = db.scalar(select(mm.MaintenancePart).where(mm.MaintenancePart.id == part.id)
                     .with_for_update().execution_options(populate_existing=True))
    if part.status == "returned":
        raise MaintenanceError("This part is already back in stock.", 409)
    if not (reason or "").strip():
        raise MaintenanceError("Say why the part goes back to stock.", 422)
    item = db.scalar(select(models.InventoryItem).where(models.InventoryItem.id == part.inventory_item_id)
                     .with_for_update().execution_options(populate_existing=True))
    tx = models.InventoryTransaction(id=new_id(), item_id=item.id, direction="in", quantity=part.actual_quantity, unit_cost=part.unit_cost,
                                     reason="maintenance_return", linked_entity_type="maintenance_work_order", linked_entity_id=wo.id, created_at=now())
    db.add(tx)
    db.flush()  # the movement exists before the part points at it (PostgreSQL checks the key)
    item.current_qty = (item.current_qty or 0) + part.actual_quantity
    part.status = "returned"
    part.returned_at = now()
    part.return_reason = reason.strip()[:500]
    part.return_transaction_id = tx.id
    db.flush()
    write_event(db, farm_id=wo.farm_id, entity_type="maintenance_work_order", entity_id=wo.id, event_type="maintenance_part_returned",
                payload={"part_id": part.id, "inventory_item_id": item.id, "quantity": part.actual_quantity, "reason": part.return_reason}, created_by=user.id)
    write_audit_log(db, farm_id=wo.farm_id, user_id=user.id, action="maintenance_part_returned", entity_type="maintenance_work_order", entity_id=wo.id,
                    module_code=MODULE, summary=f"{wo.work_order_no}: {part.actual_quantity:g} {part.unit} of {item.name} back to stock — {part.return_reason}"[:500])
    return part


TASK_SOURCE = "maintenance_work_order"


def _task_of(db: Session, wo: mm.MaintenanceWorkOrder) -> models.Task | None:
    return db.scalar(select(models.Task).where(models.Task.farm_id == wo.farm_id, models.Task.source_type == TASK_SOURCE,
                                               models.Task.source_id == wo.id))


def assign(db: Session, user: models.User, wo: mm.MaintenanceWorkOrder, *, user_id: str) -> mm.MaintenanceWorkOrder:
    """The manager gives the work to someone: their task (Tasks), due when
    the work is scheduled. Reassigning moves the same task."""
    _workable(wo)
    assignee = db.get(models.User, user_id)
    if assignee is None or assignee.farm_id != wo.farm_id or not assignee.active:
        raise MaintenanceError("Employee not found", 404)
    wo.assigned_to = assignee.id
    asset = db.get(plm.FarmAsset, wo.asset_id)
    task = _task_of(db, wo)
    title = f"{wo.work_order_no}: {asset.name if asset else ''} — {wo.problem_description or wo.work_type}"[:300]
    if task is None:
        task = models.Task(id=new_id(), farm_id=wo.farm_id, title=title, description=f"Maintenance work order {wo.work_order_no}.", assigned_to=assignee.id,
                           due_at=wo.scheduled_at or now() + timedelta(days=2), priority="high" if wo.priority in ("high", "urgent") else "medium",
                           status="open", source_type=TASK_SOURCE, source_id=wo.id)
        db.add(task)
    else:
        task.assigned_to, task.title = assignee.id, title
    db.flush()
    write_event(db, farm_id=wo.farm_id, entity_type="maintenance_work_order", entity_id=wo.id, event_type="work_order_assigned",
                payload={"work_order_no": wo.work_order_no, "assigned_to": assignee.id, "task_id": task.id}, created_by=user.id)
    write_audit_log(db, farm_id=wo.farm_id, user_id=user.id, action="work_order_assigned", entity_type="maintenance_work_order", entity_id=wo.id,
                    module_code=MODULE, summary=f"{wo.work_order_no} assigned to {assignee.name}"[:500])
    return wo


def _close_task(db: Session, wo: mm.MaintenanceWorkOrder, status: str) -> None:
    task = _task_of(db, wo)
    if task is not None and task.status not in ("done", "completed", "cancelled"):
        task.status = status


def _back_in_service(db: Session, user: models.User, wo: mm.MaintenanceWorkOrder) -> None:
    """The asset returns to service when this work took it out and no other open work still holds it."""
    if not wo.took_out_of_service:
        return
    others = db.scalar(select(func.count(mm.MaintenanceWorkOrder.id)).where(mm.MaintenanceWorkOrder.asset_id == wo.asset_id, mm.MaintenanceWorkOrder.id != wo.id,
                                                                           mm.MaintenanceWorkOrder.took_out_of_service.is_(True),
                                                                           mm.MaintenanceWorkOrder.status.in_(("open", "in_progress"))))
    asset = db.get(plm.FarmAsset, wo.asset_id)
    if not others and asset is not None and asset.status == "out_of_service":
        assets.update_asset(db, asset, {"status": "active"}, user_id=user.id)


def complete(db: Session, user: models.User, wo: mm.MaintenanceWorkOrder, *, resolution_notes: str | None = None, downtime_minutes: int | None = None,
             meter_reading: float | None = None, completed_at: datetime | None = None) -> mm.MaintenanceWorkOrder:
    """Done: the downtime and what was done; the plan's next due from the
    date and from the meter at completion (a reading taken now); the asset
    back in service."""
    _workable(wo)
    if downtime_minutes is not None and downtime_minutes < 0:
        raise MaintenanceError("Downtime cannot be negative.", 422)
    when = _when(completed_at, "The completion")
    plan = db.get(mm.MaintenancePlan, wo.maintenance_plan_id) if wo.maintenance_plan_id else None
    cumulative = None
    if meter_reading is not None:
        meter = db.get(mm.AssetMeter, plan.meter_id) if plan and plan.meter_id else db.scalar(
            select(mm.AssetMeter).where(mm.AssetMeter.asset_id == wo.asset_id, mm.AssetMeter.active.is_(True)).order_by(mm.AssetMeter.created_at))
        if meter is None:
            raise MaintenanceError("This asset has no meter to read.", 422)
        reading, _ = record_reading(db, user, meter, reading_value=meter_reading, measured_at=when)
        cumulative = reading.cumulative_value
        wo.meter_reading_at_completion = meter_reading
    wo.status = "completed"
    wo.completed_at = when
    wo.started_at = wo.started_at or when
    wo.downtime_minutes = downtime_minutes
    wo.resolution_notes = (resolution_notes or "").strip() or None
    if plan is not None:
        plan.last_done_at = when
        if plan.interval_days:
            plan.next_due_date = when + timedelta(days=plan.interval_days)
        if plan.meter_id and plan.interval_meter_quantity:
            at = cumulative if cumulative is not None else (latest_reading(db, plan.meter_id).cumulative_value if latest_reading(db, plan.meter_id) else 0.0)
            plan.next_due_meter = at + plan.interval_meter_quantity
    _back_in_service(db, user, wo)
    _close_task(db, wo, "done")
    costs = work_order_costs(wo)
    write_event(db, farm_id=wo.farm_id, entity_type="maintenance_work_order", entity_id=wo.id, event_type="maintenance_completed",
                payload={"work_order_no": wo.work_order_no, "downtime_minutes": downtime_minutes, "costs": costs,
                         "next_due_date": plan.next_due_date.isoformat() if plan and plan.next_due_date else None,
                         "next_due_meter": plan.next_due_meter if plan else None}, created_by=user.id)
    write_audit_log(db, farm_id=wo.farm_id, user_id=user.id, action="work_order_completed", entity_type="maintenance_work_order", entity_id=wo.id,
                    module_code=MODULE, summary=f"{wo.work_order_no} completed: USD {costs['total']:.2f}, {downtime_minutes or 0} min down"[:500])
    return wo


def cancel(db: Session, user: models.User, wo: mm.MaintenanceWorkOrder, *, reason: str) -> mm.MaintenanceWorkOrder:
    """Not done after all: it stays on file with the reason; parts it used stay used."""
    _workable(wo)
    if not (reason or "").strip():
        raise MaintenanceError("Say why the work order is cancelled.", 422)
    wo.status = "cancelled"
    wo.cancel_reason = reason.strip()[:500]
    _back_in_service(db, user, wo)
    _close_task(db, wo, "cancelled")
    write_event(db, farm_id=wo.farm_id, entity_type="maintenance_work_order", entity_id=wo.id, event_type="work_order_cancelled",
                payload={"work_order_no": wo.work_order_no, "reason": wo.cancel_reason}, created_by=user.id)
    write_audit_log(db, farm_id=wo.farm_id, user_id=user.id, action="work_order_cancelled", entity_type="maintenance_work_order", entity_id=wo.id,
                    module_code=MODULE, summary=f"{wo.work_order_no} cancelled: {wo.cancel_reason}"[:500])
    return wo


def work_order_costs(wo: mm.MaintenanceWorkOrder) -> dict:
    used = [p for p in wo.parts if p.status != "returned"]
    parts = sum(p.cost for p in used if p.cost is not None)
    labour = sum(l.cost_amount for l in wo.labour if l.cost_amount is not None)
    unpriced = (["parts_without_cost"] if any(p.cost is None for p in used) else []) + \
               (["labour_not_priced"] if any(l.cost_amount is None and (l.hours or 0) > 0 for l in wo.labour) else [])
    return {"parts": round(parts, 2), "labour": round(labour, 2), "total": round(parts + labour, 2), "unpriced": unpriced}


def work_order_dict(db: Session, wo: mm.MaintenanceWorkOrder) -> dict:
    """The work order, with its staff hours priced at each person's rate that
    day beside the labour cost recorded on it (W10 labour attribution)."""
    from app.services import labour_attribution_service as la  # local: it reads work orders

    out = _work_order_dict(db, wo)
    t = la.target_labour(db, wo.farm_id, "work_order", wo.id)
    out["labour_attribution"] = {"hours": t["hours"], "priced_at_rates": t["computed_cost"], "unpriced_hours": t["unpriced_hours"]}
    return out


def _work_order_dict(db: Session, wo: mm.MaintenanceWorkOrder) -> dict:
    asset = db.get(plm.FarmAsset, wo.asset_id)

    def name(item_id: str) -> str | None:
        item = db.get(models.InventoryItem, item_id)
        return item.name if item else None

    def person(user_id: str | None) -> str | None:
        u = db.get(models.User, user_id) if user_id else None
        return u.name if u else None

    return {"id": wo.id, "work_order_no": wo.work_order_no, "asset_id": wo.asset_id, "asset": asset.name if asset else None,
            "maintenance_plan_id": wo.maintenance_plan_id, "work_type": wo.work_type, "priority": wo.priority, "status": wo.status,
            "requested_at": ensure_utc(wo.requested_at).isoformat(), "scheduled_at": ensure_utc(wo.scheduled_at).isoformat() if wo.scheduled_at else None,
            "started_at": ensure_utc(wo.started_at).isoformat() if wo.started_at else None,
            "completed_at": ensure_utc(wo.completed_at).isoformat() if wo.completed_at else None, "assigned_to": wo.assigned_to,
            "assigned_to_name": person(wo.assigned_to), "problem_description": wo.problem_description, "resolution_notes": wo.resolution_notes,
            "downtime_minutes": wo.downtime_minutes, "took_out_of_service": wo.took_out_of_service, "cancel_reason": wo.cancel_reason,
            "meter_reading_at_completion": wo.meter_reading_at_completion,
            "parts": [{"id": p.id, "inventory_item_id": p.inventory_item_id, "name": name(p.inventory_item_id), "quantity": p.actual_quantity, "unit": p.unit,
                       "unit_cost": p.unit_cost, "cost": p.cost, "status": p.status, "return_reason": p.return_reason} for p in wo.parts],
            "labour": [{"id": l.id, "user_id": l.user_id, "name": person(l.user_id) or l.external_provider, "external_provider": l.external_provider,
                        "hours": l.hours, "cost_amount": l.cost_amount, "expense_id": l.expense_id} for l in wo.labour],
            "costs": work_order_costs(wo)}


def list_work_orders(db: Session, farm_id: str, *, asset_id: str | None = None, open_only: bool = False, limit: int = 100) -> list[dict]:
    stmt = select(mm.MaintenanceWorkOrder).where(mm.MaintenanceWorkOrder.farm_id == farm_id)
    if asset_id:
        stmt = stmt.where(mm.MaintenanceWorkOrder.asset_id == asset_id)
    if open_only:
        stmt = stmt.where(mm.MaintenanceWorkOrder.status.in_(("open", "in_progress")))
    return [work_order_dict(db, wo) for wo in db.scalars(stmt.order_by(mm.MaintenanceWorkOrder.requested_at.desc()).limit(limit))]


def asset_maintenance(db: Session, asset: plm.FarmAsset) -> dict:
    """An asset's maintenance on file: its meters, plans, work orders, and what they cost and kept it down."""
    wos = list(db.scalars(select(mm.MaintenanceWorkOrder).where(mm.MaintenanceWorkOrder.asset_id == asset.id)
                          .order_by(mm.MaintenanceWorkOrder.requested_at.desc())))
    done = [w for w in wos if w.status == "completed"]
    meters = []
    for m in db.scalars(select(mm.AssetMeter).where(mm.AssetMeter.asset_id == asset.id).order_by(mm.AssetMeter.created_at)):
        latest = latest_reading(db, m.id)
        meters.append({"id": m.id, "meter_type": m.meter_type, "unit": m.unit, "rollover_value": m.rollover_value, "active": m.active,
                       "latest": latest.cumulative_value if latest else None, "latest_reading": latest.reading_value if latest else None,
                       "latest_at": ensure_utc(latest.measured_at).isoformat() if latest else None})
    plans = [plan_status(db, p) for p in db.scalars(select(mm.MaintenancePlan).where(mm.MaintenancePlan.asset_id == asset.id, mm.MaintenancePlan.active.is_(True)))]
    return {"asset": assets.asset_dict(db, asset), "meters": meters, "plans": plans, "work_orders": [work_order_dict(db, w) for w in wos],
            "totals": {"work_orders": len(done), "cost": round(sum(work_order_costs(w)["total"] for w in done), 2),
                       "downtime_minutes": sum(w.downtime_minutes or 0 for w in done)}}


def reading_dict(r: mm.AssetMeterReading) -> dict:
    return {"id": r.id, "asset_meter_id": r.asset_meter_id, "reading_value": r.reading_value, "cumulative_value": r.cumulative_value,
            "measured_at": ensure_utc(r.measured_at).isoformat()}


def meter_dict(m: mm.AssetMeter) -> dict:
    return {"id": m.id, "asset_id": m.asset_id, "meter_type": m.meter_type, "unit": m.unit, "rollover_value": m.rollover_value, "active": m.active}


def plan_dict(db: Session, p: mm.MaintenancePlan) -> dict:
    return {"id": p.id, **plan_status(db, p)}
