"""Crop and greenhouse intelligence (v0.8.32, Track B1). Read-only.

Every figure is the crop cycle's own margin (crop_cycles_service.margin: harvest, losses, sales, inputs out of
stock at their cost, labour, irrigation and its pumping cost, expenses on the cycle) per m² of its area, and its
comparison with the farm's other cycles of the same crop (crop_performance_service.explain: the median of at least
two with a harvest, a gap being more than 15 %). Nothing is compared with an outside agronomic benchmark: there is
none on file, and none is invented.

    under         cycles whose margin per m² is below their comparable cycles, with the gaps that explain it
    efficiency    each harvested cycle's yield, known costs, water and margin per m²
    incomplete    cycles whose costs or area are not all recorded (a missing cost is never zero)
    water chain   more water per m² or per kg than comparable cycles, set beside the same cycle's yield and
                  margin: an association in the records, never a proven cause

Each figure says whether it is verified (every cost and the area recorded, the cycle closed), provisional (a cost
unknown, or the cycle still growing) or unavailable (no area, nothing harvested). Origami never changes an
irrigation or fertiliser programme: a suggestion opens the crop cycle for a person to decide.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import models
from app.intelligence.evidence import Fact, Insight, completeness, uncertainty
from app.repositories.base import now
from app.services import crop_performance_service as perf

UNKNOWN_WORDS = {
    "area_unknown": "the area is not recorded",
    "inputs_without_cost": "some inputs have no cost",
    "labour_not_priced": "some labour is not priced",
    "irrigation_energy_not_known": "the pumping cost of some irrigation is not known",
    "nothing_harvested": "nothing is harvested yet",
}
COST_UNKNOWNS = ("inputs_without_cost", "labour_not_priced", "irrigation_energy_not_known")


def _fmt(v: float | None, unit: str = "") -> str:
    if v is None:
        return "not known"
    return f"{v:g}{(' ' + unit) if unit else ''}"


def quality(fig: dict) -> tuple[str, list[str]]:
    """verified / provisional / unavailable for the cycle's per-m² figures, with the reasons."""
    unknown = fig.get("unknown") or []
    if "area_unknown" in unknown or "nothing_harvested" in unknown:
        return "unavailable", [UNKNOWN_WORDS[u] for u in unknown if u in ("area_unknown", "nothing_harvested")]
    reasons = [UNKNOWN_WORDS[u] for u in unknown if u in COST_UNKNOWNS]
    if fig.get("status") not in ("closed", "harvested", "completed"):
        reasons.append("the cycle is still open: more costs or harvest may come")
    return ("provisional", reasons) if reasons else ("verified", [])


def analysis(db: Session, farm_id: str) -> list[dict]:
    """Each cycle with some activity: its figures, its comparison, its quality. Each cycle's margin is read once."""
    cycles = list(db.scalars(select(models.CropPlanting).where(models.CropPlanting.farm_id == farm_id)
                             .order_by(models.CropPlanting.planted_date)))
    figs = {c.id: perf.figures(db, c) for c in cycles}
    out = []
    for c in cycles:
        f = figs[c.id]
        if not f["harvested"] and not f["costs"]:
            continue
        x = perf.explain(db, c, cached=figs)
        q, reasons = quality(f)
        field = db.get(models.Field, c.field_id)
        out.append({"cycle": c, "fig": f, "explain": x, "quality": q, "quality_reasons": reasons, "field_id": c.field_id,
                    "greenhouse": (field.unit_type or "").lower() in ("greenhouse", "tunnel") if field else False})
    return out


def _label(r: dict) -> str:
    f = r["fig"]
    return f"{f['cycle_code'] or f['crop_cycle_id'][:8]} ({f['crop']}, {f['field']}{', greenhouse' if r['greenhouse'] else ''})"


def _ref(r: dict) -> list[dict]:
    return [{"type": "crop_cycle", "id": r["fig"]["crop_cycle_id"]}]


def under(rows: list[dict]) -> list[dict]:
    return [r for r in rows if r["explain"]["verdict"] == "under" and r["fig"]["margin_per_m2"] is not None]


def water_chain(rows: list[dict]) -> list[dict]:
    """Cycles using more water than comparable ones while yielding less or earning less per m²."""
    out = []
    for r in rows:
        gaps = {g["metric"]: g for g in r["explain"]["gaps"]}
        water = gaps.get("water_m3_per_m2") or gaps.get("water_m3_per_unit")
        low = gaps.get("yield_per_m2") or (r["explain"]["verdict"] == "under")
        if water and low:
            out.append({**r, "water_gap": water, "yield_gap": gaps.get("yield_per_m2")})
    return out


def incomplete(rows: list[dict]) -> list[dict]:
    return [r for r in rows if any(u in (r["fig"]["unknown"] or []) for u in ("area_unknown", *COST_UNKNOWNS))]


def insights(db: Session, farm_id: str) -> list[Insight]:
    rows = analysis(db, farm_id)
    t = now()
    out: list[Insight] = []
    harvested = [r for r in rows if r["fig"]["harvested"]]
    compared = [r for r in harvested if r["explain"]["verdict"] != "no_comparison"]
    comp = completeness(len(harvested), len(compared), [f"{_label(r)}: fewer than 2 comparable cycles with a harvest"
                                                       for r in harvested if r["explain"]["verdict"] == "no_comparison"],
                        "harvested cycles with comparable cycles")

    low = under(rows)
    if low:
        facts = []
        for r in low:
            f, x = r["fig"], r["explain"]
            facts.append(Fact(f"{_label(r)}: margin {_fmt(f['margin_per_m2'])} USD/m² against a median of "
                              f"{_fmt(x['benchmark'].get('margin_per_m2'))} USD/m² for {x['peers']} comparable cycle(s).",
                              f["margin_per_m2"], "USD/m²", _ref(r), "comparison", quality=r["quality"], quality_reasons=r["quality_reasons"]))
            for g in x["gaps"][:2]:
                effect = f", about {g['margin_effect']:g} USD of margin" if g["margin_effect"] else ""
                facts.append(Fact(f"{f['cycle_code']}: {g['label'].lower()} {g['value']:g} against {g['benchmark']:g} "
                                  f"({g['difference_pct']:+g} %){effect}.", g["value"], None, _ref(r), "comparison",
                                  quality=r["quality"], quality_reasons=r["quality_reasons"]))
        out.append(Insight(
            key="crops.cycles.under", domain="crops", title=f"{len(low)} crop cycle(s) below comparable cycles",
            summary="Each cycle is compared with the median of this farm's other cycles of the same crop; a gap is more than 15 %. "
                    "Compared within the farm, not against an outside benchmark.",
            severity="watch", facts=facts,
            assumptions=["Comparable means the same crop on this farm; season, variety and growing unit can differ and are not adjusted for.",
                         "A cost that is not recorded is not counted: a margin with unknown costs is shown as provisional."],
            completeness=comp,
            uncertainty=uncertainty("moderate" if all(r["quality"] == "verified" for r in low) else "high",
                                    ["Few cycles to compare with." if any(r["explain"]["peers"] < 4 for r in low) else
                                     "Compared with at least 4 cycles.",
                                     *(["Some margins are provisional."] if any(r["quality"] != "verified" for r in low) else [])]),
            actions=[{"kind": "review_crop", "text": f"Review {r['fig']['cycle_code']} with the person who looks after {r['fig']['field']}.",
                      "entity_type": "crop_planting", "entity_id": r["fig"]["crop_cycle_id"]} for r in low[:5]],
            method="crop cycle margin per m² against the median of the same crop's other cycles (crop_performance_service)",
            generated_at=t))

    if harvested:
        facts = []
        for r in harvested[-12:]:
            f = r["fig"]
            facts.append(Fact(f"{_label(r)}: yield {_fmt(f['yield_per_m2'], f['unit'] + '/m²')}, known costs {_fmt(f['cost_per_m2'], 'USD/m²')}, "
                              f"water {_fmt(f['water_m3_per_m2'], 'm³/m²') if f['water_m3_per_m2'] is not None else 'not recorded'}, margin {_fmt(f['margin_per_m2'], 'USD/m²')}.",
                              f["margin_per_m2"], "USD/m²", _ref(r), "measure", quality=r["quality"], quality_reasons=r["quality_reasons"]))
        out.append(Insight(
            key="crops.cycles.efficiency", domain="crops", title="Crop cycles: yield, cost and water per m²",
            summary=f"{len(harvested)} cycle(s) with a harvest, each read from its own records: inputs out of stock at their cost, "
                    "labour, irrigation and expenses on the cycle.",
            severity="info", facts=facts,
            assumptions=["Per m² uses the cycle's planted area, else its field's area."], completeness=comp,
            uncertainty=uncertainty("low" if all(r["quality"] == "verified" for r in harvested) else "moderate",
                                    ["Read from the crop records." if all(r["quality"] == "verified" for r in harvested)
                                     else "Some cycles have unknown costs or are still open."]),
            method="crop_cycles_service.margin per cycle, divided by its area", generated_at=t))
    elif rows:
        out.append(Insight(
            key="crops.cycles.efficiency", domain="crops", title="No crop cycle has a harvest to judge yet",
            summary=f"{len(rows)} cycle(s) have costs recorded and nothing harvested: yield and margin cannot be worked out yet.",
            severity="info", facts=[Fact(f"{_label(r)}: known costs {r['fig']['costs']:g} USD, nothing harvested.", r["fig"]["costs"], "USD",
                                         _ref(r), "measure", quality="unavailable", quality_reasons=["nothing is harvested yet"]) for r in rows[:8]],
            uncertainty=uncertainty("low", ["Read from the crop records."]), method="crop_cycles_service.margin", generated_at=t))

    gaps = incomplete(rows)
    if gaps:
        out.append(Insight(
            key="crops.records.incomplete", domain="crops", title=f"{len(gaps)} crop cycle(s) with costs or area missing",
            summary="A cost that is not recorded is not counted as zero: these cycles' margins stay incomplete until it is.",
            severity="watch",
            facts=[Fact(f"{_label(r)}: " + "; ".join(UNKNOWN_WORDS[u] for u in r["fig"]["unknown"] if u in UNKNOWN_WORDS) + ".", None, None, _ref(r),
                        "missing", quality="provisional", quality_reasons=[UNKNOWN_WORDS[u] for u in r["fig"]["unknown"] if u in UNKNOWN_WORDS])
                   for r in gaps[:10]],
            uncertainty=uncertainty("low", ["Counted from the crop records."]),
            actions=[{"kind": "complete_records", "text": f"Complete the records of {r['fig']['cycle_code']}.", "entity_type": "crop_planting",
                      "entity_id": r["fig"]["crop_cycle_id"]} for r in gaps[:5]],
            method="crop_cycles_service.margin: what it names unknown", generated_at=t))

    chain = water_chain(rows)
    if chain:
        facts = []
        for r in chain:
            w, y, f = r["water_gap"], r["yield_gap"], r["fig"]
            facts.append(Fact(f"{_label(r)}: {w['label'].lower()} {w['value']:g} against {w['benchmark']:g} for comparable cycles ({w['difference_pct']:+g} %).",
                              w["value"], None, _ref(r), "comparison", quality=r["quality"], quality_reasons=r["quality_reasons"]))
            if y:
                facts.append(Fact(f"{f['cycle_code']}: yield {y['value']:g} per m² against {y['benchmark']:g} ({y['difference_pct']:+g} %).",
                                  y["value"], None, _ref(r), "comparison", quality=r["quality"], quality_reasons=r["quality_reasons"]))
            facts.append(Fact(f"{f['cycle_code']}: pumping cost {f['cost_lines']['irrigation_energy']:g} USD; margin {_fmt(f['margin_per_m2'], 'USD/m²')}.",
                              f["cost_lines"]["irrigation_energy"], "USD", _ref(r), "measure", quality=r["quality"], quality_reasons=r["quality_reasons"]))
            facts.append(Fact(f"{f['cycle_code']}: more water and a lower yield or margin in the same cycle — an association in its records; "
                              "the water may not be the cause (weather, variety, disease and timing are not in this comparison).",
                              None, None, _ref(r), "possible_explanation"))
        out.append(Insight(
            key="crops.chain.water", domain="crops", title=f"{len(chain)} crop cycle(s): more water, lower yield or margin",
            summary="Water and its pumping cost set beside the yield and the margin of the same cycle: an association in the records, "
                    "not a proven cause.",
            severity="watch", facts=facts,
            assumptions=["Water is what the irrigation records say was given; rain is not recorded."],
            completeness=comp, uncertainty=uncertainty("high", ["An association across few cycles; other causes are not ruled out."]),
            actions=[{"kind": "review_irrigation", "text": f"Check the irrigation records of {r['fig']['cycle_code']} against its plan. "
                                                         "Origami does not change the irrigation programme.",
                      "entity_type": "crop_planting", "entity_id": r["fig"]["crop_cycle_id"]} for r in chain[:5]],
            method="crop comparison: water per m² or per unit worse by more than 15 %, with yield or margin worse in the same cycle",
            generated_at=t))
    return out
