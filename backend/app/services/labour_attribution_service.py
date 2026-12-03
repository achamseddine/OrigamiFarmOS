"""Labour cost attribution (vision gap W10): who worked on what, for how long,
and what that time cost — set against the animals, groups, crop cycles, work
orders and activities it was spent on.

Where the hours come from (each work record read as it is, never copied):
- crop operations (`field_operations.performed_by`, `labour_hours`) → that
  crop cycle;
- maintenance labour by a farm employee (`maintenance_labour.user_id`,
  `hours`) → that work order;
- visit rosters (`visit_staff_roster`, start to end) → the visits activity;
- work time entries (`work_time_entries`) → the animal, group, crop cycle,
  work order or activity named — time no other record holds.

Attendance (W9) gives the hours a person was at work that day. Hours at work
on no work record are *unallocated*; more hours on work than at work is
*overallocated* (shown, not hidden). No work record, no allocation: nothing
is spread on a guess.

What an allocated hour costs (the rate in force on the day of the work):
- hourly rate: hours × the rate;
- daily rate: the day's pay ÷ the hours that day (at work, or on work when
  that is more), × the hours on this work;
- monthly rate: the salary ÷ the days of that month is the day's pay, then
  as a daily rate;
- a cost already written on the work record (a crop operation's labour cost,
  a work order's labour cost) is that record's cost and is used as it is;
- no rate, a daily or monthly rate on a day with no hours at work known, or
  an LBP rate with no exchange rate for the day: *unpriced* — counted and
  said, never zero. Amounts are in USD (LBP at the day's rate).
The day's pay not spent on any work record is the *unallocated cost*.

Expenses are not touched. Profitability takes the labour from here once the
farm records attendance in the period; staff wages typed as labour expenses
(no supplier) are then not added again, only shown against it, and a
contractor's labour (an expense with a supplier) still counts.
"""
from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain import crop_models as cpm
from app.domain import maintenance_models as mm
from app.domain import models
from app.domain import personnel_models as pm
from app.domain import visits_models as vm
from app.services import farm_time
from app.services import personnel_service as ps

TARGETS = ("animal", "group", "crop_cycle", "work_order", "activity")
ACTIVITIES = ("dairy", "poultry", "livestock", "crops", "mouneh", "visits", "maintenance", "general")
TASKS = ("milking", "feeding", "cleaning", "health_care", "crop_care", "harvest", "repair", "transport", "other")
SOURCES = ("work_time", "crop_operation", "maintenance_labour", "visit_roster")
EPS = 1e-6
HIGH_COST_RATIO = 1.5
HIGH_COST_MIN_USD = 20.0
RULES = {
    "hourly": "Hours × the hourly rate in force on the day.",
    "daily": "The day's pay ÷ the hours that day (at work, or on work when more) × the hours on this work.",
    "monthly": "The salary ÷ the days of its month is the day's pay; then as a daily rate.",
    "recorded": "A labour cost written on the work record itself is used as it is.",
    "unpriced": "No rate; a daily or monthly rate with no hours at work known that day; LBP without the day's exchange rate.",
    "unallocated": "Hours at work on no work record, and the part of the day's pay they stand for.",
    "profitability": "With attendance recorded in the period, labour comes from here; staff wages typed as labour expenses "
                     "(no supplier) are not added again; a contractor's labour expense still counts.",
}


@dataclass
class Allocation:
    source_type: str
    source_id: str
    user_id: str
    day: date
    hours: float
    target_type: str
    target_id: str
    task: str | None = None
    recorded_cost: float | None = None
    # Filled by pricing.
    cost: float | None = None
    basis: str | None = None
    rate: dict | None = None
    unpriced_reason: str | None = None
    extra: dict = field(default_factory=dict)


class AttributionError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


# ------------------------------------------------------------ the records
def allocations(db: Session, farm_id: str, start: date, end: date, *, user_id: str | None = None) -> list[Allocation]:
    """Every work record with a person and hours on a farm day in [start, end]."""
    tz = farm_time.farm_tz(db, farm_id)
    lo, _ = farm_time.day_bounds(tz, start)
    _, hi = farm_time.day_bounds(tz, end)
    out: list[Allocation] = []
    q = select(cpm.FieldOperation).where(cpm.FieldOperation.farm_id == farm_id, cpm.FieldOperation.status == "completed",
                                         cpm.FieldOperation.performed_by.is_not(None), cpm.FieldOperation.labour_hours > 0,
                                         cpm.FieldOperation.completed_at >= lo, cpm.FieldOperation.completed_at < hi)
    for op in db.scalars(q):
        out.append(Allocation("crop_operation", op.id, op.performed_by, farm_time.local_day(tz, op.completed_at), op.labour_hours,
                              "crop_cycle", op.crop_planting_id, task=op.operation_type, recorded_cost=op.labour_cost))
    q = (select(mm.MaintenanceLabour, mm.MaintenanceWorkOrder).join(mm.MaintenanceWorkOrder)
         .where(mm.MaintenanceWorkOrder.farm_id == farm_id, mm.MaintenanceWorkOrder.status != "cancelled",
                mm.MaintenanceLabour.user_id.is_not(None), mm.MaintenanceLabour.hours > 0,
                mm.MaintenanceLabour.recorded_at >= lo, mm.MaintenanceLabour.recorded_at < hi))
    for lab, wo in db.execute(q):
        out.append(Allocation("maintenance_labour", lab.id, lab.user_id, farm_time.local_day(tz, lab.recorded_at), lab.hours,
                              "work_order", wo.id, task="repair", recorded_cost=lab.cost_amount))
    q = (select(vm.VisitStaffRoster, vm.VisitSession).join(vm.VisitSession, vm.VisitSession.id == vm.VisitStaffRoster.session_id)
         .where(vm.VisitStaffRoster.farm_id == farm_id, vm.VisitStaffRoster.deleted_at.is_(None),
                vm.VisitSession.date >= start, vm.VisitSession.date <= end))
    for roster, session in db.execute(q):
        span = (datetime.combine(session.date, roster.end_time) - datetime.combine(session.date, roster.start_time)).total_seconds() / 3600
        if span > 0:
            out.append(Allocation("visit_roster", roster.id, roster.worker_id, session.date, round(span, 2), "activity", "visits"))
    q = select(pm.WorkTimeEntry).where(pm.WorkTimeEntry.farm_id == farm_id, pm.WorkTimeEntry.state == "active",
                                       pm.WorkTimeEntry.work_date >= start, pm.WorkTimeEntry.work_date <= end)
    for e in db.scalars(q):
        out.append(Allocation("work_time", e.id, e.user_id, e.work_date, e.hours, e.target_type, e.target_id, task=e.task))
    if user_id:
        out = [a for a in out if a.user_id == user_id]
    out.sort(key=lambda a: (a.day, a.user_id, a.source_type))
    return out


def _attendance(db: Session, farm_id: str, start: date, end: date) -> dict[tuple[str, date], pm.Attendance]:
    return {(a.user_id, a.work_date): a for a in ps.attendance_list(db, farm_id, start, end)}


def _usd(db: Session, farm_id: str, amount: float, currency: str, day: date) -> float | None:
    if currency == "USD":
        return amount
    from app.services import finance_service as finance  # local: finance imports many services

    r = finance.rate_on(db, farm_id, currency, day)
    return amount / r.rate_per_usd if r is not None and r.rate_per_usd > 0 else None


# ------------------------------------------------------------ pricing
def price(db: Session, farm_id: str, start: date, end: date, allocs: list[Allocation]) -> dict:
    """Prices each allocation in place; returns the person-days."""
    att = _attendance(db, farm_id, start, end)
    rate_cache: dict[str, list[pm.PayRate]] = {}
    by_day: dict[tuple[str, date], list[Allocation]] = defaultdict(list)
    for a in allocs:
        by_day[(a.user_id, a.day)].append(a)
    keys = set(by_day) | {k for k, r in att.items() if r.status == "present"}
    days: dict[tuple[str, date], dict] = {}
    for key in sorted(keys, key=lambda k: (k[1], k[0])):
        uid, day = key
        rec = att.get(key)
        work = by_day.get(key, [])
        on_work = sum(a.hours for a in work)
        present = rec is not None and rec.status == "present"
        at_work = rec.hours if present else None
        rate = ps._rate_on(rate_cache.setdefault(uid, ps.rates(db, farm_id, uid)), day)
        rate_info = {"id": rate.id, "basis": rate.basis, "amount": rate.amount, "currency": rate.currency} if rate else None
        day_pay = None  # the day's pay in USD (None: not known)
        reason_day = None
        if rate is None:
            reason_day = "no_rate"
        else:
            if rate.basis == "hourly":
                base = rate.amount * at_work if at_work is not None else None
            elif rate.basis == "daily":
                base = rate.amount if present else None
            else:
                base = rate.amount / ps._days_in_month(day) if present else None
            day_pay = _usd(db, farm_id, base, rate.currency, day) if base is not None else None
            if base is not None and day_pay is None:
                reason_day = "no_exchange_rate"
        denominator = max(at_work or 0.0, on_work)
        allocated_cost = 0.0
        unpriced_hours = 0.0
        for a in work:
            a.rate = rate_info
            if a.recorded_cost is not None:
                a.cost, a.basis = round(a.recorded_cost, 2), "recorded"
            elif rate is None:
                a.unpriced_reason = "no_rate"
            elif rate.basis == "hourly":
                usd = _usd(db, farm_id, rate.amount * a.hours, rate.currency, day)
                if usd is None:
                    a.unpriced_reason = "no_exchange_rate"
                else:
                    a.cost, a.basis = round(usd, 2), "hourly"
            elif at_work is None or day_pay is None:
                a.unpriced_reason = reason_day or ("no_attendance_hours" if present else "no_attendance")
            else:
                a.cost, a.basis = round(day_pay * a.hours / denominator, 2), rate.basis
            if a.cost is None:
                unpriced_hours += a.hours
            else:
                allocated_cost += a.cost
        unallocated_h = round(at_work - on_work, 2) if at_work is not None and at_work > on_work + EPS else 0.0
        unallocated_cost = None
        if day_pay is not None and at_work:
            if rate.basis == "hourly":
                unallocated_cost = round(day_pay * unallocated_h / at_work, 2)
            else:
                unallocated_cost = round(day_pay * unallocated_h / denominator, 2) if denominator > EPS else round(day_pay, 2)
        days[key] = {"user_id": uid, "day": day.isoformat(), "attendance": rec.status if rec else None, "hours_at_work": at_work,
                     "hours_on_work": round(on_work, 2), "hours_unallocated": unallocated_h,
                     "hours_overallocated": round(on_work - at_work, 2) if at_work is not None and on_work > at_work + EPS else 0.0,
                     "work_without_attendance": bool(work) and not present, "day_pay": round(day_pay, 2) if day_pay is not None else None,
                     "allocated_cost": round(allocated_cost, 2), "unallocated_cost": unallocated_cost,
                     "unpriced_hours": round(unpriced_hours, 2), "rate": rate_info}
    return days


# ------------------------------------------------------------ labels
def _labels(db: Session, farm_id: str, allocs: list[Allocation]) -> dict[tuple[str, str], str]:
    out: dict[tuple[str, str], str] = {}
    for a in allocs:
        key = (a.target_type, a.target_id)
        if key in out:
            continue
        label = a.target_id
        if a.target_type == "animal":
            x = db.get(models.Animal, a.target_id)
            label = (x.name or x.tag) if x else label
        elif a.target_type == "group":
            x = db.get(models.Flock, a.target_id)
            label = x.name if x else label
        elif a.target_type == "crop_cycle":
            x = db.get(models.CropPlanting, a.target_id)
            if x is not None:
                crop = db.get(models.Crop, x.crop_id)
                fld = db.get(models.Field, x.field_id)
                label = x.cycle_code or " · ".join(n for n in ((crop.name if crop else None), (fld.name if fld else None)) if n) or label
        elif a.target_type == "work_order":
            x = db.get(mm.MaintenanceWorkOrder, a.target_id)
            label = x.work_order_no if x else label
        elif a.target_type == "activity":
            label = a.target_id.capitalize()
        out[key] = label
    return out


def cost_centre(db: Session, target_type: str, target_id: str) -> str:
    """The farm activity an allocation's cost belongs to."""
    from app.services import finance_service as finance

    if target_type == "activity":
        return target_id
    if target_type == "crop_cycle":
        return "crops"
    if target_type == "work_order":
        return "maintenance"
    species = None
    if target_type == "group":
        g = db.get(models.Flock, target_id)
        species = g.species if g else None
    elif target_type == "animal":
        a = db.get(models.Animal, target_id)
        species = a.species if a else None
    return finance.ACTIVITY_OF_SPECIES.get(species, "livestock") if species else "livestock"


# ------------------------------------------------------------ the report
def _priced(db: Session, farm_id: str, start: date, end: date) -> tuple[list[Allocation], dict]:
    allocs = allocations(db, farm_id, start, end)
    days = price(db, farm_id, start, end, allocs)
    return allocs, days


def _check_period(start: date, end: date) -> None:
    if end < start:
        raise AttributionError("The period ends before it starts.")
    if (end - start).days >= ps.MAX_PERIOD_DAYS:
        raise AttributionError(f"A period is at most {ps.MAX_PERIOD_DAYS} days.")


def _target_totals(db: Session, allocs: list[Allocation]) -> dict[tuple[str, str], dict]:
    totals: dict[tuple[str, str], dict] = {}
    for a in allocs:
        t = totals.setdefault((a.target_type, a.target_id), {"hours": 0.0, "cost": 0.0, "unpriced_hours": 0.0, "people": set()})
        t["hours"] += a.hours
        t["people"].add(a.user_id)
        if a.cost is None:
            t["unpriced_hours"] += a.hours
        else:
            t["cost"] += a.cost
    return totals


def report(db: Session, farm_id: str, start: date, end: date, *, with_money: bool) -> dict:
    _check_period(start, end)
    allocs, days = _priced(db, farm_id, start, end)
    names = dict(db.execute(select(models.User.id, models.User.name).where(models.User.farm_id == farm_id)).all())
    labels = _labels(db, farm_id, allocs)
    totals = _target_totals(db, allocs)
    # The same length of time just before: the baseline for "unusually high".
    span = (end - start).days + 1
    b_start, b_end = start - timedelta(days=span), start - timedelta(days=1)
    b_allocs, _b_days = _priced(db, farm_id, b_start, b_end)
    baseline = _target_totals(db, b_allocs)

    targets = []
    for (tt, tid), t in sorted(totals.items(), key=lambda kv: -kv[1]["cost"]):
        row = {"target_type": tt, "target_id": tid, "label": labels.get((tt, tid), tid), "cost_centre": cost_centre(db, tt, tid),
               "hours": round(t["hours"], 2), "people": len(t["people"]), "unpriced_hours": round(t["unpriced_hours"], 2)}
        if with_money:
            row["cost"] = round(t["cost"], 2)
            row["complete"] = t["unpriced_hours"] < EPS
        targets.append(row)

    flags = []
    for d in days.values():
        who = names.get(d["user_id"], d["user_id"])
        if d["hours_overallocated"] > EPS:
            flags.append({"kind": "overallocated", "user_id": d["user_id"], "day": d["day"],
                          "message": f"{who}: {d['hours_on_work']:g} h on work but {d['hours_at_work']:g} h at work on {d['day']}.",
                          "action": "Correct the work time or the attendance for that day."})
        if d["work_without_attendance"]:
            flags.append({"kind": "work_without_attendance", "user_id": d["user_id"], "day": d["day"],
                          "message": f"{who}: {d['hours_on_work']:g} h of work recorded on {d['day']} with no attendance.",
                          "action": "Record that day's attendance (present, with hours)."})
    if with_money:
        for (tt, tid), t in totals.items():
            b = baseline.get((tt, tid))
            if b is None or b["cost"] < EPS or t["unpriced_hours"] > EPS or b["unpriced_hours"] > EPS:
                continue
            if t["cost"] >= HIGH_COST_RATIO * b["cost"] and t["cost"] - b["cost"] >= HIGH_COST_MIN_USD:
                more_hours = t["hours"] > b["hours"] * 1.2
                flags.append({
                    "kind": "high_cost", "target_type": tt, "target_id": tid,
                    "message": f"Labour on {labels.get((tt, tid), tid)}: {t['cost']:,.2f} USD against {b['cost']:,.2f} USD the "
                               f"{span} days before ({t['hours']:g} h against {b['hours']:g} h).",
                    "evidence": {"cost": round(t["cost"], 2), "baseline_cost": round(b["cost"], 2), "hours": round(t["hours"], 2),
                                 "baseline_hours": round(b["hours"], 2), "people": len(t["people"]), "baseline_people": len(b["people"]),
                                 "baseline": {"start": b_start.isoformat(), "end": b_end.isoformat()}},
                    "action": ("More hours went into it: check whether the work changed or time was booked here by mistake."
                               if more_hours else "About the same hours at a higher cost: check who did the work and at which rate."),
                })

    people = defaultdict(lambda: {"hours_at_work": 0.0, "hours_on_work": 0.0, "hours_unallocated": 0.0, "hours_overallocated": 0.0,
                                  "allocated_cost": 0.0, "unallocated_cost": 0.0, "unpriced_hours": 0.0, "days_unknown_cost": 0})
    for d in days.values():
        p = people[d["user_id"]]
        p["hours_at_work"] += d["hours_at_work"] or 0
        for k in ("hours_on_work", "hours_unallocated", "hours_overallocated", "allocated_cost", "unpriced_hours"):
            p[k] += d[k]
        if d["unallocated_cost"] is None:
            p["days_unknown_cost"] += d["hours_unallocated"] > EPS or d["attendance"] == "present" and d["hours_at_work"] is None
        else:
            p["unallocated_cost"] += d["unallocated_cost"]
    person_rows = []
    for uid, p in sorted(people.items(), key=lambda kv: names.get(kv[0], kv[0])):
        row = {"user_id": uid, "name": names.get(uid, uid), **{k: round(v, 2) for k, v in p.items() if k not in ("allocated_cost", "unallocated_cost")}}
        if with_money:
            row["allocated_cost"], row["unallocated_cost"] = round(p["allocated_cost"], 2), round(p["unallocated_cost"], 2)
        person_rows.append(row)

    lines = []
    for a in allocs:
        line = {"source_type": a.source_type, "source_id": a.source_id, "user_id": a.user_id, "name": names.get(a.user_id, a.user_id),
                "day": a.day.isoformat(), "hours": a.hours, "target_type": a.target_type, "target_id": a.target_id,
                "target_label": labels.get((a.target_type, a.target_id), a.target_id), "task": a.task,
                "unpriced_reason": a.unpriced_reason}
        if with_money:
            line.update({"cost": a.cost, "basis": a.basis, "rate": a.rate})
        lines.append(line)

    out = {"start": start.isoformat(), "end": end.isoformat(), "with_money": with_money, "targets": targets, "people": person_rows,
           "lines": lines, "flags": flags, "rules": RULES,
           "totals": {"hours_at_work": round(sum(p["hours_at_work"] for p in people.values()), 2),
                      "hours_on_work": round(sum(a.hours for a in allocs), 2),
                      "hours_unallocated": round(sum(p["hours_unallocated"] for p in people.values()), 2),
                      "hours_overallocated": round(sum(p["hours_overallocated"] for p in people.values()), 2),
                      "unpriced_hours": round(sum(a.hours for a in allocs if a.cost is None), 2)}}
    if with_money:
        out["totals"].update({"allocated_cost": round(sum(a.cost or 0 for a in allocs), 2),
                              "unallocated_cost": round(sum(p["unallocated_cost"] for p in people.values()), 2)})
        by_centre: dict[str, float] = defaultdict(float)
        for a in allocs:
            if a.cost is not None:
                by_centre[cost_centre(db, a.target_type, a.target_id)] += a.cost
        out["cost_centres"] = {k: round(v, 2) for k, v in sorted(by_centre.items())}
        per_litre = dairy_per_litre(db, farm_id, allocs, start, end)
        if per_litre:
            before = dairy_per_litre(db, farm_id, b_allocs, b_start, b_end)
            per_litre["baseline_per_litre"] = before["per_litre"] if before and before["complete"] else None
            out["dairy_per_litre"] = per_litre
    return out


def _litres(db: Session, farm_id: str, start: date, end: date) -> float:
    """Milk recorded on the farm's days start..end (every litre milked)."""
    tz = farm_time.farm_tz(db, farm_id)
    lo, _ = farm_time.day_bounds(tz, start)
    _, hi = farm_time.day_bounds(tz, end)
    return float(db.scalar(select(func.sum(models.MilkRecord.liters)).join(models.Animal, models.Animal.id == models.MilkRecord.animal_id)
                           .where(models.Animal.farm_id == farm_id, models.MilkRecord.recorded_at >= lo,
                                  models.MilkRecord.recorded_at < hi)) or 0)


def dairy_per_litre(db: Session, farm_id: str, allocs: list[Allocation], start: date, end: date) -> dict | None:
    """Dairy labour (work on dairy cows and groups and the dairy activity,
    priced) per litre milked in the same days. Partial while any dairy hour
    is unpriced; none without dairy work or milk."""
    dairy = [a for a in allocs if cost_centre(db, a.target_type, a.target_id) == "dairy"]
    if not dairy:
        return None
    cost = sum(a.cost or 0 for a in dairy)
    unpriced = sum(a.hours for a in dairy if a.cost is None)
    litres = _litres(db, farm_id, start, end)
    return {"hours": round(sum(a.hours for a in dairy), 2), "cost": round(cost, 2), "unpriced_hours": round(unpriced, 2),
            "litres": round(litres, 1), "per_litre": round(cost / litres, 4) if litres > 0 and cost > 0 else None,
            "complete": unpriced < EPS}


# ------------------------------------------------------------ for profitability
def attributed(db: Session, farm_id: str, start: date, end: date) -> dict:
    """Priced allocations for costing elsewhere, and whether the farm records
    attendance in the period (then labour comes from here)."""
    allocs, days = _priced(db, farm_id, start, end)
    basis = "attributed" if any(d["attendance"] for d in days.values()) else "expenses"
    return {"basis": basis, "allocations": allocs, "days": days}


def is_staff_wage(e: models.Expense) -> bool:
    """A labour expense with no supplier: the farm's own people's pay — under
    the attributed basis it is not added again (a contractor's labour is)."""
    return e.category == "labor" and not e.supplier_id and not e.supplier_label


# ------------------------------------------------------------ entries
def _target_exists(db: Session, farm_id: str, target_type: str, target_id: str) -> None:
    if target_type not in TARGETS:
        raise AttributionError(f"target_type must be one of {list(TARGETS)}")
    if target_type == "activity":
        if target_id not in ACTIVITIES:
            raise AttributionError(f"activity must be one of {list(ACTIVITIES)}")
        return
    model = {"animal": models.Animal, "group": models.Flock, "crop_cycle": models.CropPlanting, "work_order": mm.MaintenanceWorkOrder}[target_type]
    row = db.get(model, target_id)
    if row is None or row.farm_id != farm_id:
        raise AttributionError(f"{target_type.replace('_', ' ').capitalize()} not found", 404)
    if target_type == "work_order" and row.status == "cancelled":
        raise AttributionError(f"{row.work_order_no} is cancelled.", 409)


def record_entry(db: Session, by: models.User, *, user_id: str, work_date: date, hours: float, target_type: str, target_id: str,
                 task: str | None = None, notes: str | None = None, client_ref: str | None = None) -> tuple[pm.WorkTimeEntry, bool]:
    """(the entry, whether it is new). The same entry sent again — its
    client_ref, or the same person, day, work and hours — is one entry."""
    from app.repositories.base import new_id, now, write_audit_log, write_event

    farm_id = by.farm_id
    if client_ref:
        same = db.scalar(select(pm.WorkTimeEntry).where(pm.WorkTimeEntry.farm_id == farm_id, pm.WorkTimeEntry.client_ref == client_ref))
        if same is not None:
            return same, False
    emp = ps._employee(db, farm_id, user_id)
    if work_date > farm_time.today(db, farm_id):
        raise AttributionError("Work time is recorded for today or a day before, not ahead.")
    if hours is None or hours <= 0 or hours > 24:
        raise AttributionError("Hours are more than 0 and at most 24.")
    if task is not None and task not in TASKS:
        raise AttributionError(f"task must be one of {list(TASKS)}")
    _target_exists(db, farm_id, target_type, target_id)
    hours = round(float(hours), 2)
    earlier = db.scalar(select(pm.WorkTimeEntry).where(
        pm.WorkTimeEntry.farm_id == farm_id, pm.WorkTimeEntry.user_id == emp.id, pm.WorkTimeEntry.work_date == work_date,
        pm.WorkTimeEntry.state == "active", pm.WorkTimeEntry.target_type == target_type, pm.WorkTimeEntry.target_id == target_id))
    if earlier is not None:
        if abs(earlier.hours - hours) < EPS and (earlier.task or None) == (task or None):
            return earlier, False
        raise AttributionError(f"{emp.name} already has {earlier.hours:g} h on this work on {work_date.isoformat()}: "
                               "correct that entry (void it with the reason) and record again.", 409)
    # The same hours already on a crop operation or a work order's labour: not twice.
    if target_type in ("crop_cycle", "work_order"):
        other = [a for a in allocations(db, farm_id, work_date, work_date, user_id=emp.id)
                 if a.source_type != "work_time" and (a.target_type, a.target_id) == (target_type, target_id)]
        if other:
            what = "a crop operation" if other[0].source_type == "crop_operation" else "the work order's labour"
            raise AttributionError(f"{emp.name}'s {sum(a.hours for a in other):g} h on this work that day are already recorded on {what}: "
                                   "correct that record instead of adding the time again.", 409)
    entry = pm.WorkTimeEntry(id=new_id(), farm_id=farm_id, user_id=emp.id, work_date=work_date, hours=hours, target_type=target_type,
                             target_id=target_id, task=task, notes=(notes or "").strip()[:300] or None, client_ref=client_ref,
                             state="active", recorded_by=by.id, recorded_at=now())
    db.add(entry)
    db.flush()
    label = _labels(db, farm_id, [Allocation("work_time", entry.id, emp.id, work_date, hours, target_type, target_id)])[(target_type, target_id)]
    write_audit_log(db, farm_id=farm_id, user_id=by.id, action="work_time_recorded", entity_type="work_time_entry", entity_id=entry.id,
                    module_code=ps.MODULE, summary=f"{emp.name}: {hours:g} h on {label} ({work_date.isoformat()})"[:500],
                    changes={"state": {"from": None, "to": "active"}})
    write_event(db, farm_id=farm_id, entity_type="work_time_entry", entity_id=entry.id, event_type="work_time_recorded",
                payload={"user_id": emp.id, "work_date": work_date.isoformat(), "hours": hours, "target_type": target_type,
                         "target_id": target_id, "task": task}, created_by=by.id)
    return entry, True


def get_entry(db: Session, farm_id: str, entry_id: str) -> pm.WorkTimeEntry:
    e = db.get(pm.WorkTimeEntry, entry_id)
    if e is None or e.farm_id != farm_id:
        raise AttributionError("Work time entry not found", 404)
    return e


def void_entry(db: Session, by: models.User, e: pm.WorkTimeEntry, *, reason: str) -> pm.WorkTimeEntry:
    from app.repositories.base import now, write_audit_log, write_event

    reason = (reason or "").strip()
    if not reason:
        raise AttributionError("Say why the work time is corrected.")
    if e.state == "voided":
        raise AttributionError("This work time is already voided.", 409)
    e.state, e.void_reason, e.voided_by, e.voided_at = "voided", reason[:300], by.id, now()
    write_audit_log(db, farm_id=e.farm_id, user_id=by.id, action="work_time_voided", entity_type="work_time_entry", entity_id=e.id,
                    module_code=ps.MODULE, summary=f"{e.hours:g} h on {e.target_type} {e.work_date.isoformat()} voided: {reason}"[:500],
                    changes={"state": {"from": "active", "to": "voided"}}, metadata={"reason": reason})
    write_event(db, farm_id=e.farm_id, entity_type="work_time_entry", entity_id=e.id, event_type="work_time_voided",
                payload={"reason": reason}, created_by=by.id)
    return e


def entry_dict(e: pm.WorkTimeEntry, label: str | None = None) -> dict:
    return {"id": e.id, "user_id": e.user_id, "work_date": e.work_date.isoformat(), "hours": e.hours, "target_type": e.target_type,
            "target_id": e.target_id, "target_label": label or e.target_id, "task": e.task, "notes": e.notes, "state": e.state,
            "void_reason": e.void_reason, "client_ref": e.client_ref}


def day_sheet(db: Session, farm_id: str, day: date, *, user_id: str | None = None) -> list[dict]:
    """Per person that day: hours at work, each piece of work (entries and
    the work records that hold hours), allocated and unallocated."""
    allocs = allocations(db, farm_id, day, day, user_id=user_id)
    days = price(db, farm_id, day, day, allocs)
    labels = _labels(db, farm_id, allocs)
    users = {u.id: u for u in db.scalars(select(models.User).where(models.User.farm_id == farm_id, models.User.active.is_(True)))}
    if user_id:
        users = {k: v for k, v in users.items() if k == user_id}
    out = []
    for uid, u in sorted(users.items(), key=lambda kv: kv[1].name):
        d = days.get((uid, day))
        work = [a for a in allocs if a.user_id == uid]
        out.append({"user_id": uid, "name": u.name, "attendance": d["attendance"] if d else None,
                    "hours_at_work": d["hours_at_work"] if d else None, "hours_on_work": d["hours_on_work"] if d else 0.0,
                    "hours_unallocated": d["hours_unallocated"] if d else 0.0, "hours_overallocated": d["hours_overallocated"] if d else 0.0,
                    "work": [{"source_type": a.source_type, "source_id": a.source_id, "hours": a.hours, "target_type": a.target_type,
                              "target_id": a.target_id, "target_label": labels.get((a.target_type, a.target_id), a.target_id),
                              "task": a.task} for a in work]})
    return out


def targets(db: Session, farm_id: str) -> dict:
    """What work time can be put against, for a tablet's chips."""
    groups = [{"id": g.id, "label": g.name, "species": g.species}
              for g in db.scalars(select(models.Flock).where(models.Flock.farm_id == farm_id).order_by(models.Flock.name))
              if g.status not in ("closed", "archived", "sold", "ended")]
    cycles = []
    for c in db.scalars(select(models.CropPlanting).where(models.CropPlanting.farm_id == farm_id, models.CropPlanting.status == "active")):
        cycles.append({"id": c.id, "label": _labels(db, farm_id, [Allocation("x", "x", "x", date.today(), 1, "crop_cycle", c.id)])[("crop_cycle", c.id)]})
    orders = [{"id": w.id, "label": w.work_order_no}
              for w in db.scalars(select(mm.MaintenanceWorkOrder).where(mm.MaintenanceWorkOrder.farm_id == farm_id,
                                                                        mm.MaintenanceWorkOrder.status.in_(("open", "in_progress")))
                                  .order_by(mm.MaintenanceWorkOrder.work_order_no))]
    return {"groups": groups, "crop_cycles": sorted(cycles, key=lambda x: x["label"]), "work_orders": orders,
            "activities": list(ACTIVITIES), "tasks": list(TASKS)}


def suggestions(db: Session, farm_id: str, user_id: str) -> list[dict]:
    """What this person is likely to have worked on: their responsibilities
    as targets — a group or animal as it is, a species as its activity, a
    field as its active crop cycles — with the duties that are tasks."""
    from app.services import finance_service as finance
    from app.services import responsibility_service as rs
    out: dict[tuple[str, str], dict] = {}

    def add(tt: str, tid: str, tasks: list[str]) -> None:
        row = out.setdefault((tt, tid), {"target_type": tt, "target_id": tid, "tasks": []})
        row["tasks"] += [t for t in tasks if t not in row["tasks"]]

    for r in rs.of_user(db, user_id):
        if r.farm_id != farm_id:
            continue
        tasks = [d for d in (r.duties or []) if d in TASKS]
        if r.scope_type in ("group", "animal"):
            add(r.scope_type, r.scope_id, tasks)
        elif r.scope_type == "species":
            add("activity", finance.ACTIVITY_OF_SPECIES.get(r.scope_id, "livestock"), tasks)
        elif r.scope_type == "field":
            for c in db.scalars(select(models.CropPlanting).where(models.CropPlanting.farm_id == farm_id,
                                                                  models.CropPlanting.field_id == r.scope_id,
                                                                  models.CropPlanting.status == "active")):
                add("crop_cycle", c.id, tasks)
    labels = _labels(db, farm_id, [Allocation("x", "x", user_id, date.today(), 1, tt, tid) for tt, tid in out])
    return [{**row, "label": labels.get(key, key[1])} for key, row in out.items()]


# ------------------------------------------------------------ signals
def signals(db: Session, farm_id: str) -> list:
    """Yesterday's overallocated days and work without attendance, and labour
    on a piece of work well above the week before — only on a farm that
    records work time."""
    from app.services.signals_service import Signal

    today = farm_time.today(db, farm_id)
    since = today - timedelta(days=ps.IN_USE_DAYS)
    in_use = db.scalar(select(pm.WorkTimeEntry.id).where(pm.WorkTimeEntry.farm_id == farm_id, pm.WorkTimeEntry.work_date >= since).limit(1))
    if in_use is None:
        return []
    yesterday = today - timedelta(days=1)
    out = []
    rep = report(db, farm_id, today - timedelta(days=7), yesterday, with_money=True)
    for f in rep["flags"]:
        if f["kind"] in ("overallocated", "work_without_attendance") and f["day"] == yesterday.isoformat():
            out.append(Signal(source_type="labour_allocation", source_id=f"{f['kind']}:{f['user_id']}:{f['day']}", module_code=ps.MODULE,
                              notification_type="labour_allocation", title=f["message"], description=f["action"], priority="medium",
                              entity_type="user", entity_id=f["user_id"], metadata={"kind": f["kind"], "day": f["day"]}))
        elif f["kind"] == "high_cost":
            out.append(Signal(source_type="labour_cost", source_id=f"high:{f['target_type']}:{f['target_id']}:{yesterday.isoformat()}",
                              module_code=ps.MODULE, notification_type="labour_cost", title=f["message"], description=f["action"],
                              priority="medium", entity_type=f["target_type"], entity_id=f["target_id"], metadata=f["evidence"]))
    return out



def target_labour(db: Session, farm_id: str, target_type: str, target_id: str) -> dict:
    """All labour on one crop cycle or work order, each day priced with the
    person's whole day (so a daily rate is shared over that day's work)."""
    tz = farm_time.farm_tz(db, farm_id)
    days: set[date] = set()
    if target_type == "crop_cycle":
        for at in db.scalars(select(cpm.FieldOperation.completed_at).where(cpm.FieldOperation.crop_planting_id == target_id,
                                                                            cpm.FieldOperation.status == "completed")):
            days.add(farm_time.local_day(tz, at))
    elif target_type == "work_order":
        for at in db.scalars(select(mm.MaintenanceLabour.recorded_at).where(mm.MaintenanceLabour.work_order_id == target_id)):
            days.add(farm_time.local_day(tz, at))
    days |= set(db.scalars(select(pm.WorkTimeEntry.work_date).where(pm.WorkTimeEntry.farm_id == farm_id, pm.WorkTimeEntry.state == "active",
                                                                    pm.WorkTimeEntry.target_type == target_type,
                                                                    pm.WorkTimeEntry.target_id == target_id)))
    lines: list[Allocation] = []
    for d in sorted(days):
        allocs = allocations(db, farm_id, d, d)
        price(db, farm_id, d, d, allocs)
        lines += [a for a in allocs if (a.target_type, a.target_id) == (target_type, target_id)]
    return {"hours": round(sum(a.hours for a in lines), 2), "cost": round(sum(a.cost or 0 for a in lines), 2),
            "unpriced_hours": round(sum(a.hours for a in lines if a.cost is None), 2),
            "computed_cost": round(sum(a.cost for a in lines if a.cost is not None and a.basis != "recorded"), 2),
            "lines": lines}
