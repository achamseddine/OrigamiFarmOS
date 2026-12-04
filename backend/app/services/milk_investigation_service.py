"""Why did her milk drop? (vision gap W4)

    a cow's milk over her last 3 whole farm days against the 14 before
    → when it fell, the records that could explain it, each with its evidence
      and a confidence: milkings not recorded (not a real drop), a health sign
      or case or treatment, a change of feed (product, lot, mix) or less of it,
      heat or service, late lactation or pregnancy, and whether her group fell
      too (a shared cause: water, feed bunk, machine, weather)
    → what the records cannot say (no feeding records, no peers) is listed as
      unknown, never as normal
    → when missing milkings alone explain the fall (litres per milking held
      up), the status is "incomplete_records", not a drop
    → practical next checks; never a diagnosis, a prescription or a dose

Read-only: computed from the canonical records each time, stored nowhere.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import health_models as hm
from app.domain import models
from app.domain import reproduction_models as rm
from app.feeding import uom
from app.repositories.base import ensure_utc
from app.services import farm_time

RECENT_DAYS = 3
BASELINE_DAYS = 14
DROP_PCT = 10.0
MIN_RECENT_DAYS = 2
MIN_BASELINE_DAYS = 5
# Health and feed changes this long before the recent window still count.
LEAD_DAYS = 3
NOTE = "Possible explanations read from the farm's records, ranked by how well the records support them. Not a diagnosis."


def _daily(db: Session, animal_id: str, tz, lo: datetime, hi: datetime) -> dict[date, dict]:
    days: dict[date, dict] = defaultdict(lambda: {"liters": 0.0, "sessions": set()})
    for r in db.scalars(select(models.MilkRecord).where(models.MilkRecord.animal_id == animal_id, models.MilkRecord.recorded_at >= lo,
                                                        models.MilkRecord.recorded_at < hi)):
        d = farm_time.local_day(tz, r.recorded_at)
        days[d]["liters"] += r.liters
        days[d]["sessions"].add(r.session)
    return days


def _window(days: dict[date, dict], first: date, last: date) -> list[tuple[date, float, int]]:
    out, d = [], first
    while d <= last:
        if d in days:
            out.append((d, days[d]["liters"], len(days[d]["sessions"])))
        d += timedelta(days=1)
    return out


def _change(db: Session, animal_id: str, tz, recent: tuple[date, date], base: tuple[date, date]) -> dict | None:
    lo, _ = farm_time.day_bounds(tz, base[0])
    _, hi = farm_time.day_bounds(tz, recent[1])
    days = _daily(db, animal_id, tz, lo, hi)
    r, b = _window(days, *recent), _window(days, *base)
    if len(r) < MIN_RECENT_DAYS or len(b) < MIN_BASELINE_DAYS:
        return None
    r_avg = sum(x[1] for x in r) / len(r)
    b_avg = sum(x[1] for x in b) / len(b)
    if b_avg <= 0:
        return None
    return {"recent": r, "baseline": b, "recent_avg": r_avg, "baseline_avg": b_avg, "change_pct": (r_avg - b_avg) / b_avg * 100}


def _feed_window(db: Session, subjects: list[tuple[str, str]], lo: datetime, hi: datetime) -> dict:
    """What she ate in a window: products, lots, mixes, kg per head."""
    products, lots, mixes, kg, events = {}, {}, {}, 0.0, 0
    for st, sid in subjects:
        for e in db.scalars(select(fm.FeedingEvent).where(fm.FeedingEvent.subject_type == st, fm.FeedingEvent.subject_id == sid,
                                                          fm.FeedingEvent.occurred_at >= lo, fm.FeedingEvent.occurred_at < hi)):
            if getattr(e, "status", "recorded") in ("void", "voided", "reversed"):
                continue
            events += 1
            heads = max(e.head_count or 1, 1) if st == "group" else 1
            for c in e.components:
                p = db.get(fm.FeedProduct, c.feed_product_id)
                products[c.feed_product_id] = p.name if p else c.feed_product_id
                if c.lot_id:
                    lot = db.get(fm.FeedLot, c.lot_id)
                    lots[c.lot_id] = lot.lot_code if lot else c.lot_id
                if c.batch_id:
                    b = db.get(fm.FeedBatch, c.batch_id)
                    mixes[c.batch_id] = f"mix #{b.mix_number}" if b else c.batch_id
                q = c.quantity_consumed if c.quantity_consumed is not None else c.quantity_offered
                try:
                    kg += uom.convert(q, c.unit, "kg") / heads
                except Exception:  # noqa: BLE001 - a unit that is not a mass is left out of the kg
                    pass
    return {"products": products, "lots": lots, "mixes": mixes, "kg_per_head": kg, "events": events}


def investigate(db: Session, animal: models.Animal) -> dict:
    tz = farm_time.farm_tz(db, animal.farm_id)
    end = farm_time.today(db, animal.farm_id) - timedelta(days=1)  # whole days only
    recent = (end - timedelta(days=RECENT_DAYS - 1), end)
    base = (recent[0] - timedelta(days=BASELINE_DAYS), recent[0] - timedelta(days=1))
    out: dict = {"animal_id": animal.id, "animal_name": animal.name, "note": NOTE,
                 "windows": {"recent": [recent[0].isoformat(), recent[1].isoformat()], "baseline": [base[0].isoformat(), base[1].isoformat()]},
                 "explanations": [], "unknowns": [], "actions": []}
    ch = _change(db, animal.id, tz, recent, base)
    if ch is None:
        out.update(status="insufficient_data", change_pct=None, recent_avg_l=None, baseline_avg_l=None)
        out["unknowns"].append(f"Fewer than {MIN_RECENT_DAYS} recent or {MIN_BASELINE_DAYS} earlier days of milk records: no drop can be judged.")
        out["actions"].append({"kind": "record", "text": "Record her milk at every milking for a few days."})
        return out
    out.update(change_pct=round(ch["change_pct"], 1), recent_avg_l=round(ch["recent_avg"], 2), baseline_avg_l=round(ch["baseline_avg"], 2),
               daily=[{"day": d.isoformat(), "liters": round(l, 2), "sessions": s} for d, l, s in ch["baseline"] + ch["recent"]])
    out["status"] = "drop" if ch["change_pct"] <= -DROP_PCT else "no_drop"
    if out["status"] != "drop":
        return out
    ex = out["explanations"]
    start_lo, _ = farm_time.day_bounds(tz, recent[0])
    _, end_hi = farm_time.day_bounds(tz, recent[1])
    lead_lo = start_lo - timedelta(days=LEAD_DAYS)

    # 1. Milkings not recorded: the litres per milking held up, the milkings did not.
    typical = median([s for _, _, s in ch["baseline"]])
    short_days = [d for d, _, s in ch["recent"] if s < typical]
    per_r = sum(l for _, l, _ in ch["recent"]) / max(sum(s for _, _, s in ch["recent"]), 1)
    per_b = sum(l for _, l, _ in ch["baseline"]) / max(sum(s for _, _, s in ch["baseline"]), 1)
    if short_days:
        per_change = (per_r - per_b) / per_b * 100 if per_b else None
        real = per_change is not None and per_change <= -DROP_PCT / 2
        ex.append({"kind": "recording", "title": "Milkings not recorded",
                   "evidence": [f"{len(short_days)} recent day(s) with fewer milkings than her usual {typical:g}: " + ", ".join(d.isoformat() for d in short_days),
                                f"Per milking: {per_r:.1f} L now against {per_b:.1f} L before."],
                   "confidence": 0.4 if real else 0.85,
                   "meaning": "Part of the drop may be missing records." if real else "Probably not a real drop: the missing milkings explain it."})

    # 2. Health: signs, cases, treatments since a few days before the drop.
    signs = list(db.scalars(select(models.Observation).where(models.Observation.entity_type == "animal", models.Observation.entity_id == animal.id,
                                                             models.Observation.observed_at >= lead_lo, models.Observation.observed_at < end_hi)))
    signs = [o for o in signs if o.observation_type not in ("weight", "body_condition_score", "milk_yield")]
    cases = list(db.scalars(select(hm.HealthCase).where(hm.HealthCase.animal_id == animal.id, hm.HealthCase.opened_at >= lead_lo,
                                                        hm.HealthCase.opened_at < end_hi)))
    treatments = list(db.scalars(select(models.Treatment).where(models.Treatment.entity_type == "animal", models.Treatment.entity_id == animal.id,
                                                                models.Treatment.start_at >= lead_lo, models.Treatment.start_at < end_hi)))
    from app.domain import lab_models as lb
    from app.services import lab_service

    high_scc = []
    for smp in db.scalars(select(lb.LabSample).where(lb.LabSample.farm_id == animal.farm_id, lb.LabSample.subject_type == "animal",
                                                     lb.LabSample.subject_id == animal.id, lb.LabSample.status == "recorded",
                                                     lb.LabSample.sampled_at >= lead_lo - timedelta(days=7), lb.LabSample.sampled_at < end_hi)):
        for res in smp.results:
            if lab_service.judge(smp.sample_type, res):
                found = res.qualitative or f"{res.value:,.6g} {res.unit or ''}".strip()
                high_scc.append(f"lab: {lab_service.ANALYTES[res.analyte_code]['name'].lower()} {found} on {farm_time.local_day(tz, smp.sampled_at).isoformat()}")
    if signs or cases or treatments or high_scc:
        ev = [f"{o.observation_type.replace('_', ' ')} on {farm_time.local_day(tz, o.observed_at).isoformat()}" for o in signs] + high_scc
        ev += [f"health case {c.case_code} ({c.primary_problem_code or 'open'}) opened {farm_time.local_day(tz, c.opened_at).isoformat()}" for c in cases]
        ev += [f"treatment {t.medication} from {farm_time.local_day(tz, t.start_at).isoformat()}" for t in treatments]
        ex.append({"kind": "health", "title": "A health event around the drop", "evidence": ev,
                   "confidence": 0.75 if (cases or treatments or high_scc) else 0.6,
                   "meaning": "Illness, pain or treatment commonly lowers milk; the drop follows it."})

    # 3. Feed: what she (and her groups) were fed, before against now.
    from app.services.feeding_program_service import groups_of_animal

    subjects = [("animal", animal.id)] + [("group", g.id) for g in groups_of_animal(db, animal)]
    b_lo, _ = farm_time.day_bounds(tz, base[0])
    before = _feed_window(db, subjects, b_lo, lead_lo)
    now_ = _feed_window(db, subjects, lead_lo, end_hi)
    if not before["events"] and not now_["events"]:
        out["unknowns"].append("No feeding records for her or her group in these weeks: feed cannot be judged.")
    elif not before["events"] or not now_["events"]:
        out["unknowns"].append("Feeding was recorded in only one of the two periods: a feed change cannot be judged.")
    else:
        new_lots = {k: v for k, v in now_["lots"].items() if k not in before["lots"]}
        new_mixes = {k: v for k, v in now_["mixes"].items() if k not in before["mixes"]}
        new_products = {k: v for k, v in now_["products"].items() if k not in before["products"]}
        days_b = max((lead_lo - b_lo).days, 1)
        days_n = max((end_hi - lead_lo).days, 1)
        per_day_b, per_day_n = before["kg_per_head"] / days_b, now_["kg_per_head"] / days_n
        if new_products or new_lots or new_mixes:
            ev = []
            if new_products:
                ev.append("new feed: " + ", ".join(new_products.values()))
            if new_mixes:
                ev.append("new mix: " + ", ".join(new_mixes.values()))
            if new_lots:
                ev.append("new lot: " + ", ".join(new_lots.values()))
            ex.append({"kind": "feed_change", "title": "Her feed changed before the drop", "evidence": ev, "confidence": 0.6,
                       "meaning": "A new feed, lot or mix can lower intake or nutrition; compare it with what she had before.",
                       "entities": [{"entity_type": "feed_lot", "entity_id": k} for k in new_lots] + [{"entity_type": "feed_batch", "entity_id": k} for k in new_mixes]})
        if per_day_b > 0 and per_day_n < per_day_b * 0.9:
            ex.append({"kind": "fed_less", "title": "She was given less feed",
                       "evidence": [f"about {per_day_n:.1f} kg a day now against {per_day_b:.1f} kg before (per head, as recorded)"],
                       "confidence": 0.65, "meaning": "Less feed, less milk; check the ration and the feeding records."})

    # 4. Reproduction: heat or service, the stage of lactation and pregnancy.
    from app.services import reproduction_service as rs

    heat = list(db.scalars(select(rm.BreedingEvent).where(rm.BreedingEvent.female_animal_id == animal.id, rm.BreedingEvent.status == "recorded",
                                                          rm.BreedingEvent.occurred_at >= lead_lo, rm.BreedingEvent.occurred_at < end_hi)))
    if heat:
        ex.append({"kind": "heat", "title": "In heat or served",
                   "evidence": [f"{b.event_type.replace('_', ' ').lower()} on {farm_time.local_day(tz, b.occurred_at).isoformat()}" for b in heat],
                   "confidence": 0.5, "meaning": "A dip of a day or two around heat is usual; it should come back."})
    s = rs.summary(db, animal)
    dim = (s.get("lactation") or {}).get("days_in_milk")
    days_pregnant = (s.get("pregnancy") or {}).get("days_pregnant")
    if dim is not None and dim > 200 and ch["change_pct"] > -20:
        ex.append({"kind": "late_lactation", "title": "Late in her lactation", "evidence": [f"{dim} days in milk"], "confidence": 0.4,
                   "meaning": "Milk falls slowly late in lactation; a fall this fast is more than that alone."})
    if days_pregnant is not None and days_pregnant > 180:
        ex.append({"kind": "late_pregnancy", "title": "Late in pregnancy", "evidence": [f"{days_pregnant} days pregnant"], "confidence": 0.4,
                   "meaning": "Milk falls towards dry-off."})
    if dim is None:
        out["unknowns"].append("No lactation on record: her stage of lactation is unknown.")

    # 5. Her group: did the others fall too?
    from app.services.feeding_program_service import animals_in_group

    peers: dict[str, models.Animal] = {}
    for g in groups_of_animal(db, animal):
        for p in animals_in_group(db, g):
            if p.id != animal.id:
                peers[p.id] = p
    changes = [c["change_pct"] for c in (_change(db, p.id, tz, recent, base) for p in peers.values()) if c is not None]
    if len(changes) >= 2:
        fell = [c for c in changes if c <= -DROP_PCT]
        if len(fell) * 2 >= len(changes):
            ex.append({"kind": "herd", "title": "Her group's milk fell too",
                       "evidence": [f"{len(fell)} of {len(changes)} herd mates down {DROP_PCT:g} % or more"], "confidence": 0.7,
                       "meaning": "A shared cause is likelier: feed, water, the milking machine, heat stress."})
            for e in ex:
                if e["kind"] in ("health",):
                    e["confidence"] = round(e["confidence"] - 0.15, 2)
        else:
            out["only_her"] = True
    else:
        out["unknowns"].append("Too few herd mates with milk records to tell her own drop from the group's.")

    ex.sort(key=lambda e: -e["confidence"])
    kinds = {e["kind"] for e in ex}
    acts = out["actions"]
    if "recording" in kinds:
        acts.append({"kind": "record", "text": "Complete the missing milk records for the days named."})
    if "health" in kinds or not kinds:
        acts.append({"kind": "check_health", "text": "Check her today: temperature, udder (strip test), feet, appetite; record what you find and open a health case if something is wrong.",
                     "entity_type": "animal", "entity_id": animal.id})
    if kinds & {"feed_change", "fed_less"}:
        acts.append({"kind": "check_feed", "text": "Compare the new feed, lot or mix with the previous one (analysis, look, smell) and check how much she was given."})
    if "herd" in kinds:
        acts.append({"kind": "check_shared", "text": "Check what the group shares: water supply, feed bunk, milking machine, shade."})
    if not kinds:
        acts.append({"kind": "observe", "text": "Nothing in the records explains the drop: observe her and record what you see."})
    # Missing milkings that fully explain the fall (her litres per milking held up) are a records problem, not a drop:
    # said as such, so a missing evening is never reported as half her milk lost.
    rec = next((e for e in ex if e["kind"] == "recording"), None)
    if rec is not None and rec["confidence"] >= 0.8:
        out["status"] = "incomplete_records"
    return out


def milk_drop_signals(db: Session, farm_id: str) -> list:
    """One item per cow in milk whose milk fell, with the best explanation; or whose milkings were not recorded."""
    from app.core import permissions as perms
    from app.services.signals_service import Signal

    out = []
    animal_ids = db.scalars(select(rm.LactationEpisode.animal_id).where(rm.LactationEpisode.farm_id == farm_id, rm.LactationEpisode.status == "active"))
    for aid in set(animal_ids):
        a = db.get(models.Animal, aid)
        if a is None or a.lifecycle_status != "active":
            continue
        r = investigate(db, a)
        if r.get("status") == "incomplete_records":
            rec = next(e for e in r["explanations"] if e["kind"] == "recording")
            out.append(Signal(
                source_type="milk_drop", source_id=a.id, module_code=perms.MILK_PRODUCTION, notification_type="milk_drop",
                title=f"{a.name}: milkings not recorded",
                description=f"{rec['evidence'][0]}. {rec['evidence'][1]} Not a milk drop: complete her records.",
                priority="medium", entity_type="animal", entity_id=a.id,
                metadata={"change_pct": None, "status": "incomplete_records", "explanations": ["recording"],
                          "investigation": f"/animals/{a.id}/milk-investigation", "impact": None}))
            continue
        if r.get("status") != "drop":
            continue
        top = r["explanations"][0] if r["explanations"] else None
        impact = _impact(db, farm_id, r)
        money = (f" About {impact['litres_per_day']:g} L a day less"
                 + (f", {impact['value_per_day']:.2f} {impact['currency']} a day at the last milk price." if impact.get("value_per_day") is not None else ".")
                 if impact else "")
        out.append(Signal(
            source_type="milk_drop", source_id=a.id, module_code=perms.MILK_PRODUCTION, notification_type="milk_drop",
            title=f"{a.name}'s milk down {abs(r['change_pct']):.0f} %",
            description=(f"{r['recent_avg_l']} L/day against {r['baseline_avg_l']} L. "
                         + (f"Likeliest: {top['title'].lower()} ({', '.join(top['evidence'][:2])})." if top else "Nothing in the records explains it yet.")
                         + money),
            priority="high" if r["change_pct"] <= -20 else "medium", entity_type="animal", entity_id=a.id,
            metadata={"change_pct": r["change_pct"], "explanations": [e["kind"] for e in r["explanations"]], "investigation": f"/animals/{a.id}/milk-investigation",
                      "impact": impact}))
    return out


def _impact(db: Session, farm_id: str, r: dict) -> dict | None:
    """What the drop costs a day: the litres lost, valued at the farm's last
    recorded milk sale price (none recorded: the litres only)."""
    from app.domain import milk_models as mm

    lost = round((r["baseline_avg_l"] or 0) - (r["recent_avg_l"] or 0), 1)
    if lost <= 0:
        return None
    last = db.scalar(select(mm.MilkSale).where(mm.MilkSale.farm_id == farm_id, mm.MilkSale.status == "recorded")
                     .order_by(mm.MilkSale.sold_at.desc()).limit(1))
    if last is None or not last.price_per_liter:
        return {"litres_per_day": lost, "value_per_day": None, "currency": None, "price_basis": None}
    return {"litres_per_day": lost, "value_per_day": round(lost * last.price_per_liter, 2), "currency": last.currency,
            "price_per_liter": last.price_per_liter, "price_basis": f"last milk sale, {ensure_utc(last.sold_at).date().isoformat()}"}
