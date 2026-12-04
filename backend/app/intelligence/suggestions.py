"""Reusable suggestions (v0.8.31, Track B1): drafts read from the records. Read-only.

A suggestion is one issue on one subject, with what to do about it, who
decides, what should follow and when to look again:

    farm, subject           the animal, or the farm and species for a herd finding
    issue, evidence,        what the records show, each statement with the
    sources                 records it rests on
    proposed_action         a check or a workflow to open, never a record change
    assumptions,
    uncertainty, impact     how far it can be relied on; what it costs if real
    responsible_role,       the manager, the worker, the vet (requires_vet: only
    requires_vet            the vet accepts or rejects it)
    expected_outcome,       what should be true at follow-up, measured from the
    follow_up_days,         records then (the baseline says what and against what)
    baseline
    workflow                the ordinary authenticated screen that makes the
                            change, if the person decides to: Origami only opens it

The drafts are made here by fixed rules from the deterministic insights (no
language model takes part); storing them, deciding on them and measuring
them is suggestion_service, restricted to the suggestion tables.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.domain import models
from app.intelligence import health as health_intel
from app.intelligence import herd as herd_intel

RECOVERY_SHARE = 0.95  # back to within 5 % of her own baseline counts as recovered
KINDS = ("milk_drop_check", "complete_milk_records", "vet_review", "herd_shared_cause")


@dataclass
class Draft:
    kind: str
    source_key: str
    subject_type: str
    subject_id: str
    subject_label: str
    window: str                      # the window the finding was read from: part of its fingerprint
    issue: str
    proposed_action: str
    evidence: list[dict]
    sources: list[dict]
    assumptions: list[str]
    uncertainty: dict
    impact: dict
    responsible_role: str
    expected_outcome: str
    follow_up_days: int
    workflow: dict
    baseline: dict
    requires_vet: bool = False
    extra: dict = field(default_factory=dict)

    @property
    def fingerprint(self) -> str:
        return f"{self.kind}:{self.subject_type}:{self.subject_id}:{self.window}"


def _facts(insight) -> tuple[list[dict], list[dict]]:
    evidence, sources, seen = [], [], set()
    for f in insight.facts:
        evidence.append({"statement": f.statement, "kind": f.kind, "category": f.category, "quality": f.quality})
        for r in f.records or []:
            key = (r.get("type"), r.get("id") or r.get("path"))
            if key not in seen:
                seen.add(key)
                sources.append(r)
    return evidence, sources


def drafts(db: Session, farm_id: str) -> list[Draft]:
    """Every suggestion the farm's records support now. Reads only."""
    from app.services import milk_investigation_service as mi
    from app.services.milk_investigation_service import _impact

    out: list[Draft] = []
    animals = health_intel.cows_in_milk(db, farm_id)
    inv = {a.id: mi.investigate(db, a) for a in animals}

    for a in animals:
        r = inv[a.id]
        window = r["windows"]["recent"][0]
        if r.get("status") == "drop":
            top = r["explanations"][0] if r["explanations"] else None
            target = round(r["baseline_avg_l"] * RECOVERY_SHARE, 2)
            out.append(Draft(
                kind="milk_drop_check", source_key=f"milk_drop:{a.id}", subject_type="animal", subject_id=a.id, subject_label=a.name,
                window=window,
                issue=f"{a.name}'s milk is down {abs(r['change_pct']):.1f} %: {r['recent_avg_l']} L a day over her last 3 whole days "
                      f"against {r['baseline_avg_l']} L over the 14 before.",
                proposed_action=" ".join(x["text"] for x in r["actions"][:3]),
                evidence=[{"statement": f"{e['title']}: {'; '.join(e['evidence'][:3])}", "kind": "possible_explanation",
                           "category": "hypothesis", "confidence": e["confidence"]} for e in r["explanations"][:4]],
                sources=[{"type": "animal", "id": a.id}, {"type": "milk_investigation", "path": f"/animals/{a.id}/milk-investigation"}],
                assumptions=["A drop is 10 % or more of her own 14-day average; the explanations are associations in her records, not a diagnosis."],
                uncertainty={"level": "moderate" if top and top["confidence"] >= 0.6 else "high",
                             "reasons": [f"Likeliest from the records: {top['title'].lower()}." if top else "Nothing in the records explains it yet."]},
                impact=_impact(db, farm_id, r) or {},
                responsible_role="manager",
                expected_outcome=f"Her milk back to at least {target:g} L a day (within 5 % of her {r['baseline_avg_l']} L), "
                                 "or the cause found and recorded.",
                follow_up_days=7,
                workflow={"route": f"/animals/{a.id}/milk-investigation", "label": "Open her milk investigation", "entity_type": "animal",
                          "entity_id": a.id},
                baseline={"metric": "animal_litres_per_day", "animal_ids": [a.id], "value": r["recent_avg_l"], "target": target}))
        elif r.get("status") == "incomplete_records":
            rec = next(e for e in r["explanations"] if e["kind"] == "recording")
            out.append(Draft(
                kind="complete_milk_records", source_key=f"milk_records:{a.id}", subject_type="animal", subject_id=a.id, subject_label=a.name,
                window=window,
                issue=f"{a.name}'s milkings were not all recorded: {rec['evidence'][0]}.",
                proposed_action="Record the missing milkings for the days named, or record why she was not milked.",
                evidence=[{"statement": s, "kind": "missing", "category": "fact", "quality": None} for s in rec["evidence"]],
                sources=[{"type": "animal", "id": a.id}, {"type": "milk_records", "farm_id": farm_id, "animal_id": a.id}],
                assumptions=["Missing records are not a drop: her litres per milking held up."],
                uncertainty={"level": "low", "reasons": ["Counted from her milk records and her usual milkings."]},
                impact={}, responsible_role="worker",
                expected_outcome="Every milking of the days named recorded, so her milk can be judged.",
                follow_up_days=3,
                workflow={"route": "/production/milk", "label": "Record milk", "entity_type": "animal", "entity_id": a.id,
                          "prefill": {"animal_id": a.id}},
                baseline={"metric": "complete_records", "animal_ids": [a.id], "value": False, "target": True}))

    for w in health_intel.early_warnings(db, farm_id, inv):
        if w.severity != "act":
            continue
        a = db.get(models.Animal, w.subject["id"])
        evidence, sources = _facts(w)
        out.append(Draft(
            kind="vet_review", source_key=w.key, subject_type="animal", subject_id=a.id, subject_label=a.name,
            window=inv[a.id]["windows"]["recent"][0],
            issue=f"{a.name}: {w.summary}",
            proposed_action="The vet examines her and records what they find in a health case. Origami gives no diagnosis, medicine or dose.",
            evidence=evidence, sources=sources, assumptions=w.assumptions, uncertainty=w.uncertainty or {}, impact={},
            responsible_role="vet", requires_vet=True,
            expected_outcome="A vet's examination recorded in a health case for her.",
            follow_up_days=3,
            workflow={"route": "/health/cases/new", "label": "Open a health case", "entity_type": "animal", "entity_id": a.id,
                      "prefill": {"animal_id": a.id, "source_type": "intelligence_suggestion"}},
            baseline={"metric": "health_case_opened", "animal_ids": [a.id], "value": None, "target": True}))

    for h in herd_intel.investigation(db, farm_id, inv):
        lead = next((f for f in h.facts if f.kind == "explanation"), None)
        if lead is None:
            continue
        dropped = [r["id"] for f in h.facts if f.kind == "anomaly" for r in f.records if r["type"] == "animal"]
        evidence, sources = _facts(h)
        species = h.key.rsplit(".", 1)[-1]
        lot = next((r for r in lead.records if r["type"] == "feed_lot"), None)
        recent = [inv[i]["recent_avg_l"] for i in dropped if inv[i].get("recent_avg_l") is not None]
        base = [inv[i]["baseline_avg_l"] for i in dropped if inv[i].get("baseline_avg_l") is not None]
        target = round(sum(base) * RECOVERY_SHARE, 2)
        check = next((x["text"] for x in h.actions if x["kind"] in ("check_feed", "check_shared")), h.actions[0]["text"])
        out.append(Draft(
            kind="herd_shared_cause", source_key=h.key, subject_type="farm", subject_id=farm_id, subject_label=f"{species} in milk",
            window=min((inv[i]["windows"]["recent"][0] for i in dropped), default=""),
            issue=f"{h.title}. {lead.statement}",
            proposed_action=check + " Nothing is withdrawn, quarantined or changed by Origami: if the check finds a problem, use the "
                                    "feed and lab workflows.",
            evidence=evidence, sources=sources, assumptions=h.assumptions, uncertainty=h.uncertainty or {},
            impact={"litres_per_day": round(sum(base) - sum(recent), 1)} if base and recent else {},
            responsible_role="manager",
            expected_outcome=f"The milk of the animals that fell back to at least {target:g} L a day together, or the shared cause ruled out.",
            follow_up_days=7,
            workflow=({"route": "/lab/samples/new", "label": "Record a lab sample of the lot", "entity_type": "feed_lot", "entity_id": lot["id"],
                       "prefill": {"subject_type": "feed_lot", "subject_id": lot["id"]}} if lot is not None else
                      {"route": "/feed", "label": "Open feed", "entity_type": "farm", "entity_id": farm_id}),
            baseline={"metric": "animal_litres_per_day", "animal_ids": dropped, "value": round(sum(recent), 2), "target": target},
            extra={"species": species}))
    return out
