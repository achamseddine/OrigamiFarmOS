"""One investigation when several cows' milk falls together (v0.8.31, Track B3). Read-only.

Each cow's own milk investigation (her last 3 whole days against her 14
before) says whose milk fell, whose held and whose records cannot be judged.
This module looks across them, at the same windows:

  * shared feed  — a mix, a feed lot (bought or the lots inside a mix) or a
                   supplier that is new to several of the animals whose milk fell,
                   set against the cows that ate it too and held their milk;
                   lab results over the farm's limits on those lots
  * less feed    — the cows given less than before
  * health       — signs, cases, treatments, lab results around each drop
  * stage        — late lactation or late pregnancy
  * records      — the cows whose milkings were not recorded, left out and named

and gives one explanation: the one the records support best, with what
supports it and what contradicts it, and the others it was weighed against.
It is an association in the records, never a proven cause, and it changes
nothing: what to check is a person's decision, through the app's workflows.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import models
from app.intelligence.evidence import Fact, Insight, uncertainty
from app.repositories.base import now
from app.services import farm_time

MIN_COWS = 2
NOT_CAUSE = "An association in the records, not a proven cause."


@dataclass
class Candidate:
    kind: str                 # shared_feed | fed_less | health | stage
    label: str                # "mix #12", "lot SB-0042", "supplier Bekaa Feeds", "less feed", ...
    dropped_with: list[str]   # names
    held_with: list[str] = field(default_factory=list)
    records: list[dict] = field(default_factory=list)
    lab: list[str] = field(default_factory=list)
    dropped_judged: int = 0   # dropped cows this could be judged for
    held_judged: int = 0

    @property
    def score(self) -> float:
        s = len(self.dropped_with) / max(self.dropped_judged, 1)
        if self.held_judged:
            s -= len(self.held_with) / self.held_judged
        return round(s + (0.1 if self.lab else 0.0), 3)


def _new_feed(db: Session, animal: models.Animal, r: dict) -> dict | None:
    """What was new in her feed around the drop window, against the 14 days
    before: mixes, lots (bought, or inside a mix) and suppliers. None when
    feeding was not recorded in both periods (cannot be judged)."""
    from app.services.feeding_program_service import groups_of_animal
    from app.services.milk_investigation_service import LEAD_DAYS, _feed_window

    tz = farm_time.farm_tz(db, animal.farm_id)
    (r0, r1), (b0, _) = r["windows"]["recent"], r["windows"]["baseline"]
    start_lo, _ = farm_time.day_bounds(tz, date.fromisoformat(r0))
    _, end_hi = farm_time.day_bounds(tz, date.fromisoformat(r1))
    b_lo, _ = farm_time.day_bounds(tz, date.fromisoformat(b0))
    lead_lo = start_lo - timedelta(days=LEAD_DAYS)
    subjects = [("animal", animal.id)] + [("group", g.id) for g in groups_of_animal(db, animal)]
    before, now_ = _feed_window(db, subjects, b_lo, lead_lo), _feed_window(db, subjects, lead_lo, end_hi)
    if not before["events"] or not now_["events"]:
        return None

    def lots_of(w: dict) -> set[str]:
        ids = set(w["lots"])
        if w["mixes"]:
            ids |= {lid for lid in db.scalars(select(fm.FeedBatchComponent.lot_id).where(
                fm.FeedBatchComponent.batch_id.in_(list(w["mixes"])), fm.FeedBatchComponent.lot_id.is_not(None)))}
        return ids

    def suppliers_of(lot_ids: set[str]) -> set[str]:
        if not lot_ids:
            return set()
        return {s for s in db.scalars(select(fm.FeedLot.supplier_id).where(fm.FeedLot.id.in_(list(lot_ids)), fm.FeedLot.supplier_id.is_not(None)))}

    lb_, ln = lots_of(before), lots_of(now_)
    return {"mixes": {k: v for k, v in now_["mixes"].items() if k not in before["mixes"]},
            "lots": ln - lb_, "suppliers": suppliers_of(ln) - suppliers_of(lb_)}


def investigation(db: Session, farm_id: str, investigations: dict[str, dict] | None = None) -> list[Insight]:
    """One investigation per species in which two animals' milk or more fell together; each compared only with
    its own species (a goat that held her milk says nothing about the cows' mix)."""
    from app.intelligence.health import cows_in_milk
    from app.services import milk_investigation_service as mi

    by_species: dict[str, list[models.Animal]] = {}
    for a in cows_in_milk(db, farm_id):
        by_species.setdefault(a.species, []).append(a)
    inv = {a.id: (investigations or {}).get(a.id) or mi.investigate(db, a) for g in by_species.values() for a in g}
    out = []
    for species in sorted(by_species):
        i = _species(db, farm_id, species, by_species[species], inv)
        if i is not None:
            out.append(i)
    return out


def _species(db: Session, farm_id: str, species: str, cows: list[models.Animal], inv: dict[str, dict]) -> Insight | None:
    from app.services import lab_service

    dropped = [a for a in cows if inv[a.id].get("status") == "drop"]
    if len(dropped) < MIN_COWS:
        return None
    held = [a for a in cows if inv[a.id].get("status") == "no_drop"]
    unjudged = [a for a in cows if inv[a.id].get("status") in ("incomplete_records", "insufficient_data")]
    kinds = {a.id: {e["kind"] for e in inv[a.id].get("explanations") or []} for a in dropped}

    # Shared feed: what was new to several of the dropped cows, and to the cows that held.
    feed = {a.id: _new_feed(db, a, inv[a.id]) for a in dropped + held}
    d_judged = [a for a in dropped if feed[a.id] is not None]
    h_judged = [a for a in held if feed[a.id] is not None]
    items: dict[tuple[str, str], Candidate] = {}

    def label(what: str, key: str) -> tuple[str, list[dict]]:
        if what == "mix":
            return feed_label_mix(db, key), [{"type": "feed_batch", "id": key}]
        if what == "lot":
            lot = db.get(fm.FeedLot, key)
            return f"feed lot {lot.lot_code if lot else key}", [{"type": "feed_lot", "id": key}]
        s = db.get(models.Supplier, key)
        return f"supplier {s.name if s else key}", [{"type": "supplier", "id": key}]

    for group in (d_judged, h_judged):
        for a in group:
            nf = feed[a.id]
            for what, keys in (("mix", nf["mixes"]), ("lot", nf["lots"]), ("supplier", nf["suppliers"])):
                for k in keys:
                    c = items.get((what, k))
                    if c is None:
                        text, recs = label(what, k)
                        c = items[(what, k)] = Candidate("shared_feed", text, [], records=recs,
                                                         dropped_judged=len(d_judged), held_judged=len(h_judged))
                    (c.dropped_with if group is d_judged else c.held_with).append(a.name)
    # A mix, the lot in it and that lot's supplier reached the same animals: one chain, one candidate.
    chains: dict[tuple, Candidate] = {}
    for c in items.values():
        if len(c.dropped_with) < MIN_COWS:
            continue
        key = (tuple(sorted(c.dropped_with)), tuple(sorted(c.held_with)))
        if key in chains:
            chains[key].label += f" / {c.label}"
            chains[key].records += c.records
        else:
            chains[key] = c
    cands = list(chains.values())
    lots_in = {r["id"] for c in cands for r in c.records if r["type"] == "feed_lot"}
    findings = lab_service.lot_findings(db, farm_id, sorted(lots_in))
    for c in cands:
        for r in c.records:
            c.lab += findings.get(r["id"], [])

    # What each dropped cow's own investigation found.
    n = len(dropped)
    for kind, text, ks in (("fed_less", "less feed than before", {"fed_less"}), ("health", "a health event around the drop", {"health"}),
                           ("stage", "late lactation or late pregnancy", {"late_lactation", "late_pregnancy"})):
        with_ = [a.name for a in dropped if kinds[a.id] & ks]
        if len(with_) >= MIN_COWS:
            cands.append(Candidate(kind, text, with_, records=[{"type": "animal", "id": a.id} for a in dropped if kinds[a.id] & ks],
                                   dropped_judged=n))

    names = ", ".join(a.name for a in dropped)
    facts = [Fact(f"{n} of the {len(cows)} in milk ({species}) gave 10 % or more less milk over their last 3 whole days than the 14 before: {names}.",
                  n, "cows", [{"type": "animal", "id": a.id} for a in dropped], kind="anomaly")]
    if held:
        facts.append(Fact(f"{len(held)} held their milk: {', '.join(a.name for a in held)}.", len(held), "cows",
                          [{"type": "animal", "id": a.id} for a in held], kind="measure"))
    cands.sort(key=lambda c: (-c.score, -len(c.dropped_with), c.label))
    lead = cands[0] if cands and cands[0].score > 0 else None
    supporting = contradicting = 0
    if lead is not None:
        facts.append(Fact(f"Leading explanation: {lead.label}. {NOT_CAUSE}", None, None, lead.records, kind="explanation"))
        what = "new to" if lead.kind == "shared_feed" else "found for"
        facts.append(Fact(f"Supports it: {lead.label} was {what} {len(lead.dropped_with)} of the {lead.dropped_judged} animals whose milk fell "
                          f"({', '.join(lead.dropped_with)}).", len(lead.dropped_with), "cows", lead.records, kind="supporting"))
        supporting += 1
        for finding in lead.lab:
            facts.append(Fact(f"Supports it: lab result over the farm's limit on {lead.label}: {finding}.", None, None, lead.records, kind="supporting"))
            supporting += 1
        missing = lead.dropped_judged - len(lead.dropped_with)
        if missing:
            facts.append(Fact(f"Contradicts it: {missing} of the animals whose milk fell did not have {lead.label}.", missing, "cows",
                              lead.records, kind="contradicting"))
            contradicting += 1
        if lead.held_with:
            facts.append(Fact(f"Contradicts it: {len(lead.held_with)} animal(s) had {lead.label} too and held their milk "
                              f"({', '.join(lead.held_with)}).", len(lead.held_with), "cows", lead.records, kind="contradicting"))
            contradicting += 1
        if lead.kind == "shared_feed" and lead.held_judged == 0:
            facts.append(Fact("No animal that held her milk had feeding records to compare: the shared feed is not tested against them.",
                              kind="unknown"))
        for c in cands[1:4]:
            facts.append(Fact(f"Also weighed, less supported: {c.label} ({len(c.dropped_with)} of {c.dropped_judged} animals whose milk fell"
                              + (f"; {len(c.held_with)} that held had it too" if c.held_with else "") + ").",
                              None, None, c.records, kind="hypothesis"))
    else:
        facts.append(Fact("Nothing the records hold is shared by most of the animals whose milk fell: no feed, health or stage explanation "
                          "stands out. Water, the milking machine and heat are not recorded in Origami.", kind="unknown"))
    if len(dropped) > len(d_judged):
        facts.append(Fact(f"{len(dropped) - len(d_judged)} of the animals whose milk fell had no feeding records in both periods: their feed "
                          "cannot be compared.", kind="unknown"))
    if unjudged:
        facts.append(Fact(f"{len(unjudged)} animal(s) could not be judged, their milkings not all recorded or too few days: "
                          f"{', '.join(a.name for a in unjudged)}. Missing records are not a drop.", len(unjudged), "cows",
                          [{"type": "animal", "id": a.id} for a in unjudged], kind="missing"))

    actions = []
    if lead is not None and lead.kind == "shared_feed":
        actions.append({"kind": "check_feed", "text": f"Look at {lead.label}: compare it with what was fed before and send a sample for analysis.",
                        **({"entity_type": lead.records[0]["type"], "entity_id": lead.records[0]["id"]} if lead.records else {})})
    if lead is not None and lead.kind == "fed_less":
        actions.append({"kind": "check_feed", "text": "Check the ration and the feeding records: how much each group was given."})
    if lead is not None and lead.kind == "health" or any("health" in kinds[a.id] for a in dropped):
        actions.append({"kind": "vet_review", "text": "Ask the vet to look at the animals with a health event around their drop."})
    actions.append({"kind": "check_shared", "text": "Check what the animals share that is not recorded: water, the milking machine, shade."})
    if unjudged:
        actions.append({"kind": "record", "text": "Complete the missing milk records so these animals can be judged."})

    level = "moderate" if lead is not None and contradicting == 0 and lead.held_judged else "high"
    return Insight(
        key=f"milk.herd.investigation.{species}", domain="milk", subject={"type": "farm", "id": farm_id},
        title=f"Milk fell in {n} animals together: one investigation",
        summary=(f"{supporting} finding(s) support the leading explanation and {contradicting} contradict it; "
                 f"{len(unjudged)} animal(s) could not be judged. {NOT_CAUSE}") if lead is not None else
                (f"No explanation is shared by most of the animals whose milk fell; {len(unjudged)} animal(s) could not be judged. {NOT_CAUSE}"),
        severity="act", facts=facts,
        assumptions=["Each cow is judged on her last 3 whole days against her 14 before; new feed is what she was given from 3 days "
                     "before that window that she was not given in the 14 days before.",
                     "The animals of the same species that held their milk are the comparison: what they had too is weaker as an explanation."],
        uncertainty=uncertainty(level, ["Associations in time read from the records; a cause needs a check on the farm."]
                                + (["Contradicting evidence is present."] if contradicting else [])),
        actions=actions,
        method="each cow's milk investigation, her new mixes, lots and suppliers against the cows that held, lab results on those lots",
        generated_at=now())


def feed_label_mix(db: Session, batch_id: str) -> str:
    b = db.get(fm.FeedBatch, batch_id)
    return f"mix #{b.mix_number}" if b is not None else f"mix {batch_id}"
