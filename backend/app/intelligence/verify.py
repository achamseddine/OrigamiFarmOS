"""Every fact's records, checked against the farm before anyone sees the fact.

A fact cites the records it was read from ({"type": "animal", "id": …},
{"type": "milk_records", "animal_id": …}, …). Before an insight is shown
or given to the model, each cited record is looked up in this farm's
database (read-only). A fact whose record cannot be found, or belongs to
another farm, is withheld and the insight says so; it is never shown as
evidence.

    verified  "recounted" a cited aggregate was worked out again here, by a
                         plain query of its own, and matched (v0.8.31): the
                         litres of the milk records of those days. A figure
                         that does not match its recount is withheld.
              "records"  every cited record exists in the farm
              "derived"  computed from records already checked elsewhere
                         (a backtest, the milk investigation's path)
              "none"     cites nothing (a count of what is missing, a rule)
"""
from __future__ import annotations

from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import health_models as hm
from app.domain import lab_models as lb
from app.domain import models
from app.intelligence.evidence import Insight

DERIVED = {"backtest", "milk_investigation"}
FARM_QUERIES = {"sales", "feeding_events", "milk_records", "inventory_ledger", "profit_loss"}  # a query over the farm's records, with optional subject ids
BY_ID = {"animal": models.Animal, "health_case": hm.HealthCase, "feed_product": fm.FeedProduct, "feed_batch": fm.FeedBatch,
         "feed_performance_alert": fm.FeedPerformanceAlert, "observation": models.Observation, "lab_sample": lb.LabSample,
         "feed_lot": fm.FeedLot, "supplier": models.Supplier, "crop_cycle": models.CropPlanting, "inventory_item": models.InventoryItem}
SUBJECT_KEYS = {"animal_id": models.Animal, "feed_product_id": fm.FeedProduct}


class _Lookup:
    def __init__(self, db: Session, farm_id: str):
        self.db, self.farm_id, self.cache = db, farm_id, {}

    def exists(self, model, rid: str) -> bool:
        key = (model.__name__, rid)
        if key not in self.cache:
            self.cache[key] = self.db.scalar(select(model.id).where(model.id == rid, model.farm_id == self.farm_id)) is not None
        return self.cache[key]


def problems(look: _Lookup, ref: dict) -> list[str]:
    t = ref.get("type")
    if t in DERIVED:
        return []
    if t in BY_ID:
        rid = ref.get("id")
        return [] if rid and look.exists(BY_ID[t], rid) else [f"{t} {rid or '?'} not found in this farm"]
    if t in FARM_QUERIES:
        out = []
        if ref.get("farm_id") not in (None, look.farm_id):
            out.append(f"{t} of another farm")
        for k, model in SUBJECT_KEYS.items():
            if ref.get(k) and not look.exists(model, ref[k]):
                out.append(f"{t}: {k.removesuffix('_id')} {ref[k]} not found in this farm")
        return out
    return [f"unknown record type {t!r}"]


RECOUNT_TOLERANCE_L = 0.06  # the fact states litres to 0.1


def recount_problems(db: Session, farm_id: str, ref: dict) -> tuple[list[str], bool]:
    """(problems, recounted): an aggregate's own figure checked by a query independent of the service that made it."""
    rc = ref.get("recount")
    if not rc:
        return [], False
    if ref.get("type") == "milk_records" and "liters" in rc and ref.get("from") and ref.get("to"):
        from app.services import farm_time

        tz = farm_time.farm_tz(db, farm_id)
        lo, _ = farm_time.day_bounds(tz, date.fromisoformat(ref["from"]))
        _, hi = farm_time.day_bounds(tz, date.fromisoformat(ref["to"]))
        q = (select(func.coalesce(func.sum(models.MilkRecord.liters), 0.0)).join(models.Animal, models.Animal.id == models.MilkRecord.animal_id)
             .where(models.Animal.farm_id == farm_id, models.MilkRecord.recorded_at >= lo, models.MilkRecord.recorded_at < hi))
        if ref.get("species"):
            q = q.where(models.Animal.species == ref["species"])
        if ref.get("animal_id"):
            q = q.where(models.MilkRecord.animal_id == ref["animal_id"])
        actual = float(db.scalar(q) or 0.0)
        if abs(actual - float(rc["liters"])) > RECOUNT_TOLERANCE_L:
            return [f"milk records {ref['from']} to {ref['to']}: {rc['liters']} L stated, {actual:.1f} L on record"], True
        return [], True
    return [f"no recount for {ref.get('type')} {sorted(rc)}"], False


def verify(db: Session, farm_id: str, insights: list[Insight]) -> list[Insight]:
    """Mark each fact's citations; withhold the facts whose records are not in the farm."""
    look = _Lookup(db, farm_id)
    for ins in insights:
        kept, withheld = [], []
        for f in ins.facts:
            refs = f.records or []
            issues = [p for r in refs for p in problems(look, r)]
            recounted = False
            for r in refs:
                more, done = recount_problems(db, farm_id, r)
                issues += more
                recounted = recounted or done
            if issues:
                withheld.append("; ".join(issues))
                continue
            f.verified = ("recounted" if recounted else "derived" if refs and all(r.get("type") in DERIVED for r in refs) else "records") \
                if refs else "none"
            kept.append(f)
        if withheld:
            ins.facts = kept
            note = f"{len(withheld)} fact(s) withheld: their records could not be found in this farm."
            ins.uncertainty = {**(ins.uncertainty or {"level": "moderate", "reasons": []}),
                               "reasons": [*(ins.uncertainty or {}).get("reasons", []), note]}
            ins.withheld_facts = withheld
    return insights
