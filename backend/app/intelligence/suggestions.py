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
KINDS = ("milk_drop_check", "complete_milk_records", "vet_review", "herd_shared_cause",
         # v0.8.32
         "lot_exposure_check", "crop_cycle_review", "complete_crop_records", "purchase_review", "supplier_saving",
         "consumption_check", "cost_line_check", "complete_cost_records")
# When several drafts share a root (one lot, one item, one crop cycle), the first kind in this order carries the
# investigation and the others become its related findings: one suggestion per underlying event. A vet's suggestion
# is never folded into another (only the vet decides on it); it carries the root so the two are linked.
PRIMARY = ("lot_exposure_check", "herd_shared_cause", "milk_drop_check", "complete_milk_records", "consumption_check", "purchase_review",
           "supplier_saving", "crop_cycle_review", "complete_crop_records", "cost_line_check", "complete_cost_records")
EXPOSURE_DAYS = 30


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
    root_key: str | None = None          # the underlying event: feed_lot:<id>, inventory_item:<id>, crop_cycle:<id>, …
    responsible: dict | None = None      # the person whose work responsibility covers the subject, if the records say
    related: list[dict] = field(default_factory=list)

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
    """Every suggestion the farm's records support now, one per underlying event. Reads only."""
    from app.intelligence import supply

    rows = supply.rows(db, farm_id)
    lots = _exposed(db, farm_id)
    out = _livestock(db, farm_id, lots) + _lots(db, farm_id, lots) + _crops(db, farm_id) + _supply(db, farm_id, rows) + _money(db, farm_id)
    return combine(out)


def combine(items: list[Draft]) -> list[Draft]:
    """One suggestion per root: the first kind in PRIMARY carries it, the others are listed as related findings."""
    by_root: dict[str, list[Draft]] = {}
    for d in items:
        if d.root_key and not d.requires_vet:
            by_root.setdefault(d.root_key, []).append(d)
    folded = set()
    for root, group in by_root.items():
        if len(group) < 2:
            continue
        group.sort(key=lambda d: PRIMARY.index(d.kind) if d.kind in PRIMARY else len(PRIMARY))
        lead = group[0]
        for d in group[1:]:
            folded.add(id(d))
            lead.related.append({"kind": d.kind, "subject_type": d.subject_type, "subject_id": d.subject_id, "subject_label": d.subject_label,
                                 "issue": d.issue, "proposed_action": d.proposed_action, "workflow": d.workflow})
            seen = {(r.get("type"), r.get("id") or r.get("path")) for r in lead.sources}
            lead.sources += [r for r in d.sources if (r.get("type"), r.get("id") or r.get("path")) not in seen]
        lead.assumptions = [*lead.assumptions, "Related findings share the same underlying record; they are listed together, "
                                               "not as a proven chain of cause and effect."]
    for d in items:  # a vet suggestion keeps its own decision; it names the investigation it belongs to
        if d.requires_vet and d.root_key and len(by_root.get(d.root_key, [])) > 0:
            lead = by_root[d.root_key][0]
            d.related.append({"kind": lead.kind, "subject_type": lead.subject_type, "subject_id": lead.subject_id,
                              "subject_label": lead.subject_label, "issue": lead.issue})
    return [d for d in items if id(d) not in folded]


def _exposed(db: Session, farm_id: str) -> dict[str, dict]:
    """Flagged lots (over a lab limit, quarantined, blocked, recalled) and the animals fed them or their mixes."""
    from app.intelligence import chains

    out = {}
    for lot, why, _lab in chains.flagged_lots(db, farm_id):
        x = chains.exposure(db, lot)
        out[lot.id] = {"lot": lot, "why": why, **x, "animal_ids": {a.id for a in x["animals"]}}
    return out


def _lot_root(lots: dict[str, dict], animal_id: str) -> str | None:
    for lot_id, x in lots.items():
        if animal_id in x["animal_ids"]:
            return f"feed_lot:{lot_id}"
    return None


def _livestock(db: Session, farm_id: str, lots: dict[str, dict]) -> list[Draft]:
    from app.intelligence import owners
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
                baseline={"metric": "animal_litres_per_day", "animal_ids": [a.id], "value": r["recent_avg_l"], "target": target},
                root_key=_lot_root(lots, a.id), responsible=owners.of_animal(db, a)))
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
                baseline={"metric": "complete_records", "animal_ids": [a.id], "value": False, "target": True},
                responsible=owners.of_animal(db, a, ("milking",))))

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
            baseline={"metric": "health_case_opened", "animal_ids": [a.id], "value": None, "target": True},
            root_key=_lot_root(lots, a.id)))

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
            extra={"species": species}, root_key=f"feed_lot:{lot['id']}" if lot is not None else None))
    return out


def _lots(db: Session, farm_id: str, lots: dict[str, dict]) -> list[Draft]:
    """A flagged lot that was fed: check what remains and who ate it. Origami quarantines or withdraws nothing."""
    out = []
    for lot_id, x in lots.items():
        lot = x["lot"]
        if not (x["animals"] or x["groups"]):
            continue
        names = [a.name for a in x["animals"][:10]] + [f"group {g.name}" for g in x["groups"][:5]]
        mixes = ", ".join(f"#{b.mix_number}" for b in x["batches"][:8])
        out.append(Draft(
            kind="lot_exposure_check", source_key=f"chain.lot.{lot_id}", subject_type="feed_lot", subject_id=lot_id, subject_label=f"lot {lot.lot_code}",
            window=lot.received_at.date().isoformat() if lot.received_at else "",
            issue=f"Lot {lot.lot_code} ({'; '.join(x['why'])}) was fed" + (f" through mix(es) {mixes}" if mixes else "") + f" to {', '.join(names)}.",
            proposed_action=f"Check what remains of lot {lot.lot_code} and its mixes and decide on them in Feed; watch the milk and health of the "
                            "animals named. Origami quarantines, withdraws or changes nothing.",
            evidence=[{"statement": f"{lot.lot_code}: {w}", "kind": "finding", "category": "fact", "quality": "verified"} for w in x["why"]]
            + [{"statement": f"Fed to {', '.join(names)}" + (f", first on {x['first_fed'].date().isoformat()}" if x["first_fed"] else "") + ".",
                "kind": "trace", "category": "fact", "quality": "verified"}],
            sources=[{"type": "feed_lot", "id": lot_id}] + [{"type": "feed_batch", "id": b.id} for b in x["batches"][:8]]
            + [{"type": "animal", "id": a.id} for a in x["animals"][:10]],
            assumptions=["An animal ate the lot when a recorded feeding names the lot, a mix made from it or the mix's output lot."],
            uncertainty={"level": "moderate", "reasons": ["Links in the records, not a proven cause.", "Feedings not recorded cannot be followed."]},
            impact={"animals": len(x["animals"]), "groups": len(x["groups"])}, responsible_role="manager",
            expected_outcome=f"Lot {lot.lot_code} and its mixes no longer fed, or released after a retest within the limits.",
            follow_up_days=7,
            workflow={"route": f"/feed/lots/{lot_id}", "label": "Open the lot", "entity_type": "feed_lot", "entity_id": lot_id},
            baseline={"metric": "lot_not_fed", "lot_id": lot_id, "batch_ids": [b.id for b in x["batches"]], "value": x["events"], "target": 0},
            root_key=f"feed_lot:{lot_id}"))
    return out


def _crops(db: Session, farm_id: str) -> list[Draft]:
    from app.intelligence import crops, owners

    out = []
    rows = crops.analysis(db, farm_id)
    water = {r["cycle"].id: r for r in crops.water_chain(rows)}
    for r in crops.under(rows):
        c, f, x = r["cycle"], r["fig"], r["explain"]
        effect = round(sum(g["margin_effect"] or 0 for g in x["gaps"]), 2)
        evidence = [{"statement": f"Margin {f['margin_per_m2']:g} USD/m² against a median of {x['benchmark'].get('margin_per_m2')} USD/m² for "
                                  f"{x['peers']} comparable cycle(s) of {f['crop']} on this farm.", "kind": "comparison", "category": "fact",
                     "quality": r["quality"]}]
        evidence += [{"statement": f"{g['label']}: {g['value']:g} against {g['benchmark']:g} ({g['difference_pct']:+g} %)"
                                   + (f", about {g['margin_effect']:g} USD of margin" if g["margin_effect"] else "") + ".",
                      "kind": "comparison", "category": "fact", "quality": r["quality"]} for g in x["gaps"][:4]]
        if c.id in water:
            w = water[c.id]["water_gap"]
            evidence.append({"statement": f"{w['label']}: {w['value']:g} against {w['benchmark']:g} ({w['difference_pct']:+g} %), beside the lower "
                                          "yield or margin: an association, not a proven cause.", "kind": "possible_explanation",
                             "category": "hypothesis", "quality": r["quality"]})
        out.append(Draft(
            kind="crop_cycle_review", source_key="crops.cycles.under", subject_type="crop_cycle", subject_id=c.id,
            subject_label=crops._label(r), window=f["cycle_code"] or c.id,
            issue=f"{crops._label(r)} earns {f['margin_per_m2']:g} USD/m², below the {x['benchmark'].get('margin_per_m2')} USD/m² median of "
                  f"{x['peers']} comparable cycle(s) on this farm.",
            proposed_action="Review the cycle's records and the gaps named with the person responsible for the field. Any change to irrigation "
                            "or fertiliser is decided and recorded in the crop's own programme: Origami changes none.",
            evidence=evidence, sources=crops._ref(r),
            assumptions=["Comparable means the same crop on this farm; season, variety and growing unit are not adjusted for.",
                         "No outside agronomic benchmark is used."],
            uncertainty={"level": "moderate" if r["quality"] == "verified" else "high", "reasons": r["quality_reasons"] or ["From the cycle's records."]},
            impact={"margin_usd": effect} if effect else {}, responsible_role="manager",
            expected_outcome="The cause recorded on the cycle, or its figures corrected; the cycle no longer below comparable cycles if a record was wrong.",
            follow_up_days=14,
            workflow={"route": f"/crops/cycles/{c.id}", "label": "Open the crop cycle", "entity_type": "crop_planting", "entity_id": c.id},
            baseline={"metric": "crop_margin_per_m2", "crop_cycle_id": c.id, "value": f["margin_per_m2"],
                      "target": x["benchmark"].get("margin_per_m2")},
            root_key=f"crop_cycle:{c.id}", responsible=owners.of_field(db, farm_id, c.field_id)))
    for r in crops.incomplete(rows):
        c, f = r["cycle"], r["fig"]
        missing = [crops.UNKNOWN_WORDS[u] for u in f["unknown"] if u in crops.UNKNOWN_WORDS and u != "nothing_harvested"]
        out.append(Draft(
            kind="complete_crop_records", source_key="crops.records.incomplete", subject_type="crop_cycle", subject_id=c.id,
            subject_label=crops._label(r), window=f["cycle_code"] or c.id,
            issue=f"{crops._label(r)}: {'; '.join(missing)}. Its margin is incomplete: a missing cost is not zero.",
            proposed_action="Record the missing area, input costs, labour or pumping cost on the cycle.",
            evidence=[{"statement": m, "kind": "missing", "category": "fact", "quality": None} for m in missing],
            sources=crops._ref(r), assumptions=["A cycle without its harvest, sale or cost lines cannot be compared; nothing is estimated in their place."],
            uncertainty={"level": "low", "reasons": ["Read from the cycle's records."]}, impact={},
            responsible_role="worker",
            expected_outcome="Every cost and the area of the cycle recorded, so its margin per m² can be verified.", follow_up_days=7,
            workflow={"route": f"/crops/cycles/{c.id}", "label": "Open the crop cycle", "entity_type": "crop_planting", "entity_id": c.id},
            baseline={"metric": "crop_records_complete", "crop_cycle_id": c.id, "value": f["unknown"], "target": []},
            root_key=f"crop_cycle:{c.id}", responsible=owners.of_field(db, farm_id, c.field_id)))
    return out


def _supply(db: Session, farm_id: str, rows: list[dict]) -> list[Draft]:
    from app.intelligence import supply

    out = []
    for r in rows:
        if r["status"] not in ("short", "low") or not r["workflow"]:
            continue
        b = r["recommended"]
        cost = (b or {}).get("total_usd")
        cover = f"{r['days_of_cover']:g} day(s) of cover" if r["days_of_cover"] is not None else "use not known"
        sid = r["item_id"] or r.get("product_id")
        out.append(Draft(
            kind="purchase_review", source_key="supply.shortages", subject_type="inventory_item", subject_id=sid, subject_label=r["name"],
            window=now_day(),
            issue=f"{r['name']}: {r['available']:g} {r['unit']} available, {cover}" + (f" ({'; '.join(r['reasons'])})" if r["reasons"] else "") + ".",
            proposed_action=(f"Review buying {b['quantity']:g} {b['unit']} from {b['supplier_name']}" + (f" (about {cost:,.2f} USD)" if cost is not None else "")
                             if b else f"Get a quote for {r['need']:g} {r['unit']}" if r["need"] else "Review the item's stock and use")
                            + " in the usual purchase workflow. Accepting orders nothing, moves no stock and pays nothing.",
            evidence=[{"statement": f"{r['name']}: {cover}" + (f", {r['on_order']:g} {r['unit']} already ordered" if r["on_order"] else "") + ".",
                       "kind": "stock", "category": "fact", "quality": "verified" if r["daily_use"] else "provisional"}]
            + ([{"statement": r["why"], "kind": "comparison", "category": "fact", "quality": "provisional"}] if r.get("why") else []),
            sources=r["records"], assumptions=["Use continues at the recent pace or the feeding programs' demand."],
            uncertainty={"level": "low" if r["daily_use"] else "moderate", "reasons": ["Quotes change; the quantity follows the current use."]},
            impact={"expected_cost_usd": cost, "days_of_cover": r["days_of_cover"], "lead_time_days": r["lead_time_days"]}, responsible_role="manager",
            expected_outcome=f"{r['name']} covered for its lead time: enough available or on order.", follow_up_days=max(int(r["lead_time_days"] or 7), 3),
            workflow=r["workflow"], baseline={"metric": "item_covered", "item_kind": r["kind"], "item_id": r["item_id"], "product_id": r.get("product_id"),
                                              "value": r["days_of_cover"], "target": "covered"},
            root_key=f"inventory_item:{sid}"))
    for r in supply.savings(db, farm_id, rows):
        sv = r["saving"]
        out.append(Draft(
            kind="supplier_saving", source_key="supply.savings", subject_type="inventory_item", subject_id=r["item_id"], subject_label=r["name"],
            window=str(sv["transaction_id"]),
            issue=f"{r['name']}: last paid {sv['last_paid']:g} USD/{sv['unit']}; {sv['supplier_name']} quotes {sv['cheapest']:g} ({sv['pct']:g} % less).",
            proposed_action=f"Check {sv['supplier_name']}'s quality record and terms, then decide the next purchase in the usual workflow.",
            evidence=[{"statement": f"Last receipt at {sv['last_paid']:g} USD/{sv['unit']} against a current quote of {sv['cheapest']:g}.",
                       "kind": "comparison", "category": "fact", "quality": "provisional"}],
            sources=r["records"], assumptions=["A quote is not a delivered price; quality, terms and transport are not compared."],
            uncertainty={"level": "moderate", "reasons": ["Quotes change."]},
            impact={"monthly_saving_usd": sv["monthly_saving_usd"]}, responsible_role="manager",
            expected_outcome=f"The next receipt of {r['name']} at or near {sv['cheapest']:g} USD/{sv['unit']}, or the reason for the dearer supplier recorded.",
            follow_up_days=30, workflow=r["workflow"] or {"route": "/procurement", "label": "Open buying", "entity_type": "inventory_item", "entity_id": r["item_id"]},
            baseline={"metric": "unit_cost_paid", "item_id": r["item_id"], "value": sv["last_paid"], "target": sv["cheapest"],
                      "since_transaction": sv["transaction_id"]},
            root_key=f"inventory_item:{r['item_id']}"))
    for r in supply.anomalies(db, farm_id, rows):
        out.append(Draft(
            kind="consumption_check", source_key="supply.anomalies", subject_type="inventory_item", subject_id=r["item_id"], subject_label=r["name"],
            window=now_day(),
            issue=f"{r['name']}: {r['recent_daily']:g} {r['unit']} a day over the last 7 days against {r['usual_daily']:g} before ({r['ratio']:g} times).",
            proposed_action="Check the recent issues for a recording or count error, waste or a leak before buying for it.",
            evidence=[{"statement": f"Recent daily use {r['recent_daily']:g} against {r['usual_daily']:g} {r['unit']}.", "kind": "anomaly", "category": "fact",
                       "quality": "verified"}],
            sources=[{"type": "inventory_item", "id": r["item_id"]}], assumptions=["A change in use, not its cause."],
            uncertainty={"level": "moderate", "reasons": ["It may be real demand, a one-off or a recording error."]}, impact={},
            responsible_role="manager", expected_outcome=f"{r['name']}'s daily use explained, or back under 1.5 times its usual {r['usual_daily']:g} {r['unit']}.",
            follow_up_days=7, workflow=r["workflow"] or {"route": "/inventory", "label": "Open stock", "entity_type": "inventory_item", "entity_id": r["item_id"]},
            baseline={"metric": "daily_use", "item_id": r["item_id"], "value": r["recent_daily"], "target": round(r["usual_daily"] * 1.5, 3),
                      "usual": r["usual_daily"]},
            root_key=f"inventory_item:{r['item_id']}"))
    return out


def _money(db: Session, farm_id: str) -> list[Draft]:
    from app.intelligence import money

    pl = money.books(db, farm_id)
    months = pl["months"]
    if not months:
        return []
    out = []
    last = months[-1]
    for a in money.anomalies(months):
        out.append(Draft(
            kind="cost_line_check", source_key="finance.anomalies", subject_type="cost_line", subject_id=a["line"],
            subject_label=money.line_label(a["line"]), window=a["month"],
            issue=f"{money.line_label(a['line']).capitalize()} in {a['month']}: {a['amount']:,.2f} USD against an average of {a['usual']:,.2f}.",
            proposed_action="Open the month's entries for this line and check for a duplicate, a one-off or a wrong category.",
            evidence=[{"statement": f"{a['amount']:,.2f} USD against {a['usual']:,.2f} over the three months before.", "kind": "anomaly",
                       "category": "fact", "quality": "verified"}],
            sources=[{"type": "profit_loss", "farm_id": farm_id, "month": a["month"]}], assumptions=["A change in a cost, not its cause."],
            uncertainty={"level": "moderate", "reasons": ["It may be a real change, a one-off or a recording error."]},
            impact={"above_usual_usd": round(a["amount"] - a["usual"], 2)}, responsible_role="manager",
            expected_outcome=f"The entries explained or corrected; next month's {money.line_label(a['line'])} back near {a['usual']:,.2f} USD.",
            follow_up_days=35, workflow={"route": "/finance", "label": "Open Finance", "entity_type": "expense", "entity_id": None,
                                         "prefill": {"month": a["month"], "line": a["line"]}},
            baseline={"metric": "cost_line", "line": a["line"], "month": a["month"], "value": a["amount"], "target": round(a["usual"] * 1.2, 2)}))
    miss = money.missing_costs(db, farm_id, last["month"], last)
    if miss:
        out.append(Draft(
            kind="complete_cost_records", source_key="finance.margins", subject_type="farm", subject_id=farm_id, subject_label="the farm's books",
            window=last["month"],
            issue=f"Net profit for {last['month']} cannot be verified: " + "; ".join(m["what"] for m in miss) + ".",
            proposed_action="Record the missing costs (or their prices) so the month's net profit can be verified. Origami posts no payroll "
                            "and creates no expense.",
            evidence=[{"statement": m["what"] + (f" (about {m['amount']:,.2f} USD)" if m["amount"] else " (amount unknown)"), "kind": "missing",
                       "category": "fact", "quality": None} for m in miss],
            sources=[{"type": "profit_loss", "farm_id": farm_id, "month": last["month"]}],
            assumptions=["A cost not recorded is unknown, not zero: net profit is not stated until it is recorded or marked as none."],
            uncertainty={"level": "low", "reasons": ["Read from the books."]}, impact={}, responsible_role="manager",
            expected_outcome="No cost known to be missing for the month.", follow_up_days=14,
            workflow={"route": "/finance", "label": "Open Finance", "entity_type": "expense", "entity_id": None},
            baseline={"metric": "costs_complete", "month": last["month"], "value": [m["what"] for m in miss], "target": []}))
    return out


def now_day() -> str:
    from app.repositories.base import now

    return now().date().isoformat()
