"""Every fact's records, checked against the farm before anyone sees the fact.

A fact cites the records it was read from ({"type": "animal", "id": …},
{"type": "milk_records", "animal_id": …}, …). Before an insight is shown
or given to the model, each cited record is looked up in this farm's
database (read-only). A fact whose record cannot be found, or belongs to
another farm, is withheld and the insight says so; it is never shown as
evidence.

    verified  "records"  every cited record exists in the farm
              "derived"  computed from records already checked elsewhere
                         (a backtest, the milk investigation's path)
              "none"     cites nothing (a count of what is missing, a rule)
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import health_models as hm
from app.domain import models
from app.intelligence.evidence import Insight

DERIVED = {"backtest", "milk_investigation"}
FARM_QUERIES = {"sales", "feeding_events", "milk_records", "inventory_ledger"}  # a query over the farm's records, with optional subject ids
BY_ID = {"animal": models.Animal, "health_case": hm.HealthCase, "feed_product": fm.FeedProduct, "feed_batch": fm.FeedBatch,
         "feed_performance_alert": fm.FeedPerformanceAlert}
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


def verify(db: Session, farm_id: str, insights: list[Insight]) -> list[Insight]:
    """Mark each fact's citations; withhold the facts whose records are not in the farm."""
    look = _Lookup(db, farm_id)
    for ins in insights:
        kept, withheld = [], []
        for f in ins.facts:
            refs = f.records or []
            issues = [p for r in refs for p in problems(look, r)]
            if issues:
                withheld.append("; ".join(issues))
                continue
            f.verified = ("derived" if refs and all(r.get("type") in DERIVED for r in refs) else "records") if refs else "none"
            kept.append(f)
        if withheld:
            ins.facts = kept
            note = f"{len(withheld)} fact(s) withheld: their records could not be found in this farm."
            ins.uncertainty = {**(ins.uncertainty or {"level": "moderate", "reasons": []}),
                               "reasons": [*(ins.uncertainty or {}).get("reasons", []), note]}
            ins.withheld_facts = withheld
    return insights
