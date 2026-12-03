"""Laboratory and quality results (vision gap W5).

Recording: a sample (cow milk, tank milk, water, a feed lot) with its
results; the subject must be the farm's; each analyte must be one that applies
to the sample; a number is not negative; a residue screen is positive or
negative. The same sample entered twice (same subject, time and lab
reference) is one sample. A wrong sample is voided with a reason, never
edited.

Judging: each result against the farm's limits. The limits below are the
usual reference values (EU raw-milk criteria for the tank, the common 200,000
cells/mL screen for a cow, WHO drinking water, the EU maximum for aflatoxin
B1 in dairy feed); the farm's vet confirms or replaces them. A result with no
limit is shown, never judged.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core import permissions as perms
from app.domain import feed_models as fm
from app.domain import lab_models as lb
from app.domain import models
from app.repositories.base import ensure_utc, new_id, now, write_audit_log, write_event

MODULE = perms.ANIMAL_HEALTH
# A result older than this no longer raises an item (a newer sample is due).
RECENT_DAYS = 30

ANALYTES: dict[str, dict] = {
    "SCC": {"name": "Somatic cell count", "unit": "cells/mL", "applies": ("milk_animal", "milk_tank")},
    "FAT": {"name": "Fat", "unit": "%", "applies": ("milk_animal", "milk_tank")},
    "PROTEIN": {"name": "Protein", "unit": "%", "applies": ("milk_animal", "milk_tank")},
    "TBC": {"name": "Total bacteria count", "unit": "cfu/mL", "applies": ("milk_tank",)},
    "RESIDUE": {"name": "Antibiotic residue screen", "unit": None, "applies": ("milk_animal", "milk_tank"), "qualitative": True},
    "COLIFORM": {"name": "Coliform bacteria", "unit": "cfu/100mL", "applies": ("water",)},
    "AFLATOXIN_B1": {"name": "Aflatoxin B1", "unit": "µg/kg", "applies": ("feed_lot",)},
    "MOISTURE": {"name": "Moisture", "unit": "%", "applies": ("feed_lot",)},
}

# (sample_type, analyte) -> (limit above which it is a problem, priority, what to do)
LIMITS: dict[tuple[str, str], tuple[float, str, str]] = {
    ("milk_animal", "SCC"): (200_000, "high", "Possible mastitis: strip test (CMT) each quarter and check her udder; record what you find."),
    ("milk_tank", "SCC"): (400_000, "high", "Above the raw-milk limit: find the cows with high counts (cow tests, strip tests)."),
    ("milk_tank", "TBC"): (100_000, "high", "Above the raw-milk limit: check milking hygiene, the machine's cleaning and the tank's cooling."),
    ("water", "COLIFORM"): (0, "high", "Not safe to drink: check the source and the tanks; record the cleaning."),
    ("feed_lot", "AFLATOXIN_B1"): (5, "critical", "Above the limit for dairy feed: stop feeding this lot to milking animals and quarantine it."),
}
SAMPLE_TYPES = ("milk_animal", "milk_tank", "water", "feed_lot")


class LabError(ValueError):
    def __init__(self, message: str, status_code: int = 422):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


def _subject(db: Session, farm_id: str, sample_type: str, subject_id: str | None) -> tuple[str, str, str]:
    if sample_type == "milk_animal":
        a = db.get(models.Animal, subject_id) if subject_id else None
        if a is None or a.farm_id != farm_id:
            raise LabError("Animal not found", 404)
        return "animal", a.id, a.name
    if sample_type == "feed_lot":
        lot = db.get(fm.FeedLot, subject_id) if subject_id else None
        if lot is None or lot.farm_id != farm_id:
            raise LabError("Feed lot not found", 404)
        return "feed_lot", lot.id, lot.lot_code
    return "farm", farm_id, "the tank" if sample_type == "milk_tank" else "the water"


def record(db: Session, user: models.User, *, sample_type: str, subject_id: str | None, sampled_at: datetime, results: list[dict],
           lab_name: str | None = None, reference: str | None = None, notes: str | None = None) -> lb.LabSample:
    if sample_type not in SAMPLE_TYPES:
        raise LabError(f"sample_type must be one of {list(SAMPLE_TYPES)}")
    sampled_at = ensure_utc(sampled_at)
    if sampled_at > now() + timedelta(minutes=5):
        raise LabError("A sample cannot be taken in the future.")
    if not results:
        raise LabError("Give at least one result.")
    st, sid, label = _subject(db, user.farm_id, sample_type, subject_id)
    reference = (reference or "").strip() or None
    same = db.scalar(select(lb.LabSample).where(lb.LabSample.farm_id == user.farm_id, lb.LabSample.subject_type == st, lb.LabSample.subject_id == sid,
                                                lb.LabSample.sampled_at == sampled_at, lb.LabSample.reference == reference,
                                                lb.LabSample.status == "recorded"))
    if same is not None:
        return same  # the same sample sent again (a retry): one sample
    s = lb.LabSample(id=new_id(), farm_id=user.farm_id, sample_type=sample_type, subject_type=st, subject_id=sid, sampled_at=sampled_at,
                     lab_name=(lab_name or "").strip() or None, reference=reference, notes=(notes or "").strip() or None, recorded_by=user.id,
                     created_at=now())
    seen = set()
    for r in results:
        code = (r.get("analyte_code") or "").upper()
        meta = ANALYTES.get(code)
        if meta is None:
            raise LabError(f"Unknown analyte {code!r}; one of {sorted(ANALYTES)}.")
        if sample_type not in meta["applies"]:
            raise LabError(f"{meta['name']} is not measured on a {sample_type.replace('_', ' ')} sample.")
        if code in seen:
            raise LabError(f"{meta['name']} is given twice.")
        seen.add(code)
        if meta.get("qualitative"):
            q = (r.get("qualitative") or "").lower()
            if q not in ("positive", "negative"):
                raise LabError(f"{meta['name']}: positive or negative.")
            s.results.append(lb.LabResult(id=new_id(), analyte_code=code, qualitative=q))
        else:
            v = r.get("value")
            if v is None or float(v) < 0:
                raise LabError(f"{meta['name']}: give a value of zero or more.")
            s.results.append(lb.LabResult(id=new_id(), analyte_code=code, value=float(v), unit=meta["unit"]))
    db.add(s)
    db.flush()
    flags = [j for j in (judge(sample_type, x) for x in s.results) if j]
    if sample_type == "milk_animal" and any(r.analyte_code == "RESIDUE" and r.qualitative == "positive" for r in s.results):
        # Her milk already recorded since the sample was saleable: held for
        # review (the residue window covers it now), never sold again.
        from app.services import milk_safety_service as milk_safety

        milk_safety.hold_after_new_withdrawal(db, db.get(models.Animal, sid), starts_at=sampled_at, until=now() + timedelta(seconds=1),
                                              source=f"a positive residue screen (lab sample of {sampled_at.date().isoformat()})",
                                              user_id=user.id)
    write_audit_log(db, farm_id=user.farm_id, user_id=user.id, action="lab_sample_recorded", entity_type="lab_sample", entity_id=s.id, module_code=MODULE,
                    summary=f"Lab {sample_type.replace('_', ' ')} for {label}: " + ", ".join(_fmt(x) for x in s.results)[:400])
    write_event(db, farm_id=user.farm_id, entity_type="lab_sample", entity_id=s.id, event_type="lab_sample_recorded",
                payload={"sample_type": sample_type, "subject_type": st, "subject_id": sid, "flags": [f["analyte_code"] for f in flags]}, created_by=user.id)
    return s


def void(db: Session, user: models.User, s: lb.LabSample, *, reason: str) -> lb.LabSample:
    reason = (reason or "").strip()
    if not reason:
        raise LabError("Say why the sample is voided.")
    if s.status == "voided":
        raise LabError("This sample is already voided.", 409)
    s.status, s.void_reason, s.voided_by, s.voided_at = "voided", reason[:300], user.id, now()
    write_audit_log(db, farm_id=s.farm_id, user_id=user.id, action="lab_sample_voided", entity_type="lab_sample", entity_id=s.id, module_code=MODULE,
                    summary=f"Lab sample voided: {reason}"[:500])
    write_event(db, farm_id=s.farm_id, entity_type="lab_sample", entity_id=s.id, event_type="lab_sample_voided", payload={"reason": reason}, created_by=user.id)
    return s


RESIDUE_ACTION = {
    "milk_animal": "Antibiotic residue found: her milk is kept out of the tank and any sale until a negative retest, and her milk "
                   "recorded since the sample is held for review. Milk her into a separate container, find the cause with the vet, retest.",
    "milk_tank": "Antibiotic residue found in the tank: the records hold the tank — no sale or collection until a tank sample tests "
                 "negative. The tank is not marked as physically closed: close it, keep the collector away, record what is done with "
                 "its milk (count the tank), test the cows' milk to find the source, then retest the tank.",
}


def judge(sample_type: str, r: lb.LabResult) -> dict | None:
    """The result against the farm's limit, or None when within it or unjudged."""
    if r.analyte_code == "RESIDUE":
        if r.qualitative == "positive":
            return {"analyte_code": "RESIDUE", "priority": "critical", "limit": "negative", "action": RESIDUE_ACTION[sample_type]}
        return None
    limit = LIMITS.get((sample_type, r.analyte_code))
    if limit is None or r.value is None or r.value <= limit[0]:
        return None
    return {"analyte_code": r.analyte_code, "priority": limit[1], "limit": limit[0], "action": limit[2]}


def lot_findings(db: Session, farm_id: str, lot_ids: list[str]) -> dict[str, list[str]]:
    """Each feed lot's results over the farm's limits: the latest recorded
    result per analyte (a retest within the limit clears it). Lots with
    nothing over a limit are left out."""
    if not lot_ids:
        return {}
    latest: dict[tuple[str, str], tuple[lb.LabSample, lb.LabResult]] = {}
    for s in db.scalars(select(lb.LabSample).where(lb.LabSample.farm_id == farm_id, lb.LabSample.subject_type == "feed_lot",
                                                   lb.LabSample.subject_id.in_(lot_ids), lb.LabSample.status == "recorded")
                        .order_by(lb.LabSample.sampled_at)):
        for r in s.results:
            latest[(s.subject_id, r.analyte_code)] = (s, r)
    out: dict[str, list[str]] = {}
    for (lot_id, _code), (s, r) in latest.items():
        if judge(s.sample_type, r) is not None:
            out.setdefault(lot_id, []).append(f"{_fmt(r)} (lab sample of {ensure_utc(s.sampled_at).date().isoformat()})")
    return out


def _fmt(r: lb.LabResult) -> str:
    name = ANALYTES[r.analyte_code]["name"]
    if r.qualitative:
        return f"{name} {r.qualitative}"
    return f"{name} {r.value:,.6g} {r.unit or ''}".strip()


def get(db: Session, sample_id: str, farm_id: str) -> lb.LabSample:
    s = db.get(lb.LabSample, sample_id)
    if s is None or s.farm_id != farm_id:
        raise LabError("Lab sample not found", 404)
    return s


def listing(db: Session, farm_id: str, *, subject_type: str | None = None, subject_id: str | None = None, limit: int = 100) -> list[lb.LabSample]:
    q = select(lb.LabSample).where(lb.LabSample.farm_id == farm_id)
    if subject_type:
        q = q.where(lb.LabSample.subject_type == subject_type)
    if subject_id:
        q = q.where(lb.LabSample.subject_id == subject_id)
    return list(db.scalars(q.order_by(lb.LabSample.sampled_at.desc()).limit(limit)))


def sample_dict(s: lb.LabSample) -> dict:
    return {"id": s.id, "sample_type": s.sample_type, "subject_type": s.subject_type, "subject_id": s.subject_id,
            "sampled_at": ensure_utc(s.sampled_at).isoformat(), "lab_name": s.lab_name, "reference": s.reference, "notes": s.notes, "status": s.status,
            "void_reason": s.void_reason, "recorded_by": s.recorded_by,
            "results": [{"analyte_code": r.analyte_code, "name": ANALYTES[r.analyte_code]["name"], "value": r.value, "unit": r.unit,
                         "qualitative": r.qualitative, "flag": judge(s.sample_type, r)} for r in s.results]}


def signals(db: Session, farm_id: str) -> list:
    """The latest recorded result of each subject and analyte, when over its limit."""
    from app.services.signals_service import Signal

    since = now() - timedelta(days=RECENT_DAYS)
    latest: dict[tuple[str, str, str], tuple[lb.LabSample, lb.LabResult]] = {}
    for s in db.scalars(select(lb.LabSample).where(lb.LabSample.farm_id == farm_id, lb.LabSample.status == "recorded", lb.LabSample.sampled_at >= since)
                        .order_by(lb.LabSample.sampled_at)):
        for r in s.results:
            latest[(s.sample_type, s.subject_id, r.analyte_code)] = (s, r)
    out = []
    for (sample_type, subject_id, code), (s, r) in latest.items():
        flag = judge(sample_type, r)
        if flag is None:
            continue
        if s.subject_type == "animal":
            a = db.get(models.Animal, subject_id)
            who, entity_type, entity_id, module = (a.name if a else subject_id), "animal", subject_id, perms.ANIMAL_HEALTH
        elif s.subject_type == "feed_lot":
            lot = db.get(fm.FeedLot, subject_id)
            who, entity_type, entity_id, module = (f"lot {lot.lot_code}" if lot else subject_id), "feed_lot", subject_id, perms.FEED_NUTRITION
        else:
            who, entity_type, entity_id, module = ("the tank" if sample_type == "milk_tank" else "the water"), "lab_sample", s.id, perms.MILK_PRODUCTION
        if code == "RESIDUE" and s.subject_type == "animal":
            module = perms.MILK_PRODUCTION
        out.append(Signal(
            source_type="lab_result", source_id=f"{s.id}:{code}", module_code=module, notification_type="lab_result_over_limit",
            title=f"{ANALYTES[code]['name']} — {who}: {_fmt(r).replace(ANALYTES[code]['name'] + ' ', '')}"[:300],
            description=f"Sampled {ensure_utc(s.sampled_at).date().isoformat()}"
                        + (f" ({s.lab_name}" + (f", {s.reference})" if s.reference else ")") if s.lab_name else "")
                        + (f"; limit {flag['limit']:,.6g}" if isinstance(flag["limit"], (int, float)) else "") + f". {flag['action']}",
            priority=flag["priority"], entity_type=entity_type, entity_id=entity_id,
            metadata={"sample_id": s.id, "analyte_code": code, "value": r.value, "qualitative": r.qualitative, "limit": flag["limit"]}))
    return out


def tank_residue_hold(db: Session, farm_id: str, at: datetime | None = None) -> lb.LabSample | None:
    """The tank sample that holds the tank at [at]: the latest tank residue
    screen taken by then, when it is positive. A later negative tank screen
    ends the hold; nothing else does (a wrong sample is voided)."""
    at = ensure_utc(at) if at is not None else now()
    row = db.execute(select(lb.LabSample, lb.LabResult.qualitative).join(lb.LabResult, lb.LabResult.sample_id == lb.LabSample.id)
                     .where(lb.LabSample.farm_id == farm_id, lb.LabSample.sample_type == "milk_tank", lb.LabSample.status == "recorded",
                            lb.LabResult.analyte_code == "RESIDUE", lb.LabSample.sampled_at <= at)
                     .order_by(lb.LabSample.sampled_at.desc()).limit(1)).first()
    return row[0] if row is not None and row[1] == "positive" else None
