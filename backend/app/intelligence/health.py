"""Health and reproduction early warnings (v0.8.31, Track B2). Read-only.

For each cow in milk, what her records of the last week say, sorted into four
kinds that are never mixed up:

    observation          what a person recorded seeing (lameness, off feed…),
                         or a diagnosis recorded as only suspected
    anomaly              a figure outside her own recent range: her milk down
                         against her 14 days before, a lab result over its limit
    possible_explanation records that could account for it (heat, late
                         lactation, a feed change, a health event) — ranked by
                         the milk investigation, never a diagnosis
    confirmed_finding    a diagnosis a person recorded as confirmed in a health
                         case (the vet's, not Origami's)

plus her withdrawal, lactation and pregnancy as context. A warning is raised
when an anomaly comes with an observation, a lab result or a finding, or when
signs were observed on two days or more. It names who decides (the vet) and
proposes no diagnosis, medicine or dose.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import health_models as hm
from app.domain import models
from app.domain import reproduction_models as rm
from app.intelligence.evidence import Fact, Insight, uncertainty
from app.repositories.base import ensure_utc, now
from app.services import farm_time

WINDOW_DAYS = 7
KINDS = ("observation", "anomaly", "possible_explanation", "confirmed_finding")
NOT_SIGNS = ("weight", "body_condition_score", "milk_yield")
EXPLAINS = {"health", "heat", "late_lactation", "late_pregnancy", "feed_change", "fed_less", "herd"}
CATEGORY_NOTE = ("Kinds kept apart: an observation is what a person recorded; an anomaly is a figure outside her own recent range; "
                 "a possible explanation is a record that could account for it, not a diagnosis; a confirmed finding is a diagnosis "
                 "a person recorded as confirmed in a health case.")


def cows_in_milk(db: Session, farm_id: str) -> list[models.Animal]:
    ids = set(db.scalars(select(rm.LactationEpisode.animal_id).where(rm.LactationEpisode.farm_id == farm_id,
                                                                     rm.LactationEpisode.status == "active")))
    out = [a for a in (db.get(models.Animal, i) for i in ids) if a is not None and a.lifecycle_status == "active"]
    return sorted(out, key=lambda a: a.name or a.id)


def cow_warning(db: Session, animal: models.Animal, investigation: dict | None = None) -> Insight | None:
    """Her early warning, or None when her records give no reason for one."""
    from app.domain import lab_models as lb
    from app.services import lab_service
    from app.services import milk_investigation_service as mi
    from app.services import reproduction_service as rs

    tz = farm_time.farm_tz(db, animal.farm_id)
    today = farm_time.today(db, animal.farm_id)
    lo, _ = farm_time.day_bounds(tz, today - timedelta(days=WINDOW_DAYS))
    _, hi = farm_time.day_bounds(tz, today)
    rec = {"type": "animal", "id": animal.id}
    facts: list[Fact] = []

    def day(at) -> str:
        return farm_time.local_day(tz, at).isoformat()

    # Observations a person recorded.
    signs = [o for o in db.scalars(select(models.Observation).where(
        models.Observation.entity_type == "animal", models.Observation.entity_id == animal.id,
        models.Observation.observed_at >= lo, models.Observation.observed_at < hi).order_by(models.Observation.observed_at))
        if o.observation_type not in NOT_SIGNS]
    for o in signs:
        what = o.observation_type.replace("_", " ") + (f" ({o.severity})" if o.severity else "") + (f": {o.value_text}" if o.value_text else "")
        facts.append(Fact(f"Observed {day(o.observed_at)}: {what}.", None, None, [{"type": "observation", "id": o.id}], kind="observation"))
    sign_days = {day(o.observed_at) for o in signs}

    # Health cases: confirmed findings, and diagnoses recorded as suspected only.
    confirmed = 0
    cases = list(db.scalars(select(hm.HealthCase).where(hm.HealthCase.animal_id == animal.id, hm.HealthCase.farm_id == animal.farm_id,
                                                        (hm.HealthCase.closed_at.is_(None)) | (hm.HealthCase.closed_at >= lo))))
    for c in cases:
        for d in c.diagnoses:
            if d.status != "active":
                continue
            label = d.diagnosis_text or d.diagnosis_code.replace("_", " ")
            if (d.certainty_code or "").lower() == "confirmed":
                confirmed += 1
                facts.append(Fact(f"Confirmed finding in health case {c.case_code} ({day(d.diagnosed_at)}): {label}.", None, None,
                                  [{"type": "health_case", "id": c.id}], kind="confirmed_finding"))
            else:
                facts.append(Fact(f"Recorded as {d.certainty_code or 'suspected'}, not confirmed, in health case {c.case_code}: {label}.", None, None,
                                  [{"type": "health_case", "id": c.id}], kind="observation"))

    # Anomalies: her milk against her own baseline, lab results over their limit.
    r = investigation if investigation is not None else mi.investigate(db, animal)
    anomalies = 0
    if r.get("status") == "drop":
        anomalies += 1
        facts.append(Fact(f"Milk down {abs(r['change_pct']):.1f} %: {r['recent_avg_l']} L a day over her last 3 whole days against "
                          f"{r['baseline_avg_l']} L over the 14 before.", r["change_pct"], "%",
                          [rec, {"type": "milk_investigation", "path": f"/animals/{animal.id}/milk-investigation"}], kind="anomaly"))
    elif r.get("status") == "incomplete_records":
        facts.append(Fact("Her milkings were not all recorded: her milk cannot be judged (missing records are not a drop).", None, None,
                          [rec], kind="completeness", quality="unavailable", quality_reasons=["Milkings not recorded."]))
    for smp in db.scalars(select(lb.LabSample).where(lb.LabSample.farm_id == animal.farm_id, lb.LabSample.subject_type == "animal",
                                                     lb.LabSample.subject_id == animal.id, lb.LabSample.status == "recorded",
                                                     lb.LabSample.sampled_at >= lo - timedelta(days=7), lb.LabSample.sampled_at < hi)):
        for res in smp.results:
            if lab_service.judge(smp.sample_type, res):
                anomalies += 1
                found = res.qualitative or f"{res.value:,.6g} {res.unit or ''}".strip()
                facts.append(Fact(f"Lab {day(smp.sampled_at)}: {lab_service.ANALYTES[res.analyte_code]['name'].lower()} {found}, over the farm's limit.",
                                  res.value, res.unit, [{"type": "lab_sample", "id": smp.id}], kind="anomaly"))

    # Possible explanations the milk investigation found in her records (ranked there; never a diagnosis).
    for e in r.get("explanations") or []:
        if e["kind"] in EXPLAINS:
            facts.append(Fact(f"Possible explanation (not a diagnosis): {e['title'].lower()} — {'; '.join(e['evidence'][:2])}.", None, None,
                              [rec], kind="possible_explanation"))

    # Context: a withdrawal in force, her lactation and pregnancy.
    t_now = now()
    for t in db.scalars(select(models.Treatment).where(models.Treatment.entity_type == "animal", models.Treatment.entity_id == animal.id,
                                                       models.Treatment.withdrawal_until.is_not(None))):
        if ensure_utc(t.withdrawal_until) > t_now:
            facts.append(Fact(f"Under a milk withdrawal until {day(t.withdrawal_until)} (treatment record): her milk is held.", None, None,
                              [rec], kind="record"))
    s = rs.summary(db, animal)
    dim = (s.get("lactation") or {}).get("days_in_milk")
    preg = (s.get("pregnancy") or {}).get("days_pregnant")
    if dim is not None or preg is not None:
        parts = ([f"{dim} days in milk"] if dim is not None else []) + ([f"{preg} days pregnant"] if preg is not None else [])
        facts.append(Fact(f"Reproduction: {', '.join(parts)}.", dim, "days", [rec], kind="record"))

    observations = sum(f.kind == "observation" for f in facts)
    raise_it = (anomalies and (observations or confirmed)) or len(sign_days) >= 2 or anomalies >= 2
    if not raise_it:
        return None
    severity = "act" if anomalies and (observations or confirmed) else "watch"
    return Insight(
        key=f"health.early.{animal.id}", domain="health", subject={"type": "animal", "id": animal.id},
        title=f"{animal.name}: early warning",
        summary=f"{anomalies} anomaly(ies) and {observations} observation(s) in the last {WINDOW_DAYS} days. Not a diagnosis: the vet decides.",
        severity=severity, facts=facts,
        assumptions=[CATEGORY_NOTE, "Origami does not diagnose, prescribe or give doses: it shows the records and who decides."],
        uncertainty=uncertainty("moderate" if severity == "act" else "high",
                                ["Read from her records of the last week; what was not recorded is not known."]),
        actions=[{"kind": "vet_review", "text": "Ask the vet to examine her and record what they find in a health case.",
                  "entity_type": "animal", "entity_id": animal.id}],
        method="her observations, health cases, lab results and milk against her own 14 days before; the milk investigation's possible explanations",
        generated_at=now())


def early_warnings(db: Session, farm_id: str, investigations: dict[str, dict] | None = None) -> list[Insight]:
    out = []
    for a in cows_in_milk(db, farm_id):
        w = cow_warning(db, a, (investigations or {}).get(a.id))
        if w is not None:
            out.append(w)
    out.sort(key=lambda i: (i.severity != "act", i.title))
    return out
