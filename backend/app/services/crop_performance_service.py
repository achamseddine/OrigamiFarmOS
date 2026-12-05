"""How did this crop cycle do against the farm's other cycles of the same
crop, and why? (vision gap W6)

    each cycle's own figures, read from its margin (harvest, losses, sales,
      inputs, labour, irrigation, expenses) and its area
    → per m²: yield and margin; per kg harvested: inputs, labour hours,
      water; the share lost; the price its produce sold at
    → against the median of the same crop's other cycles (at least two): each
      figure that is worse by more than 15 %, with how much of the margin it
      explains, the largest first
    → what cannot be compared (no area, unpriced inputs, too few cycles) is
      said, never filled in

Read-only: computed from the records each time.
"""
from __future__ import annotations

from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import models
from app.services import crop_cycles_service as cycles

AREA_M2 = {"m2": 1.0, "m²": 1.0, "sqm": 1.0, "ha": 10_000.0, "dunum": 1_000.0, "donum": 1_000.0, "acre": 4_046.86}
WORSE_PCT = 15.0
MIN_PEERS = 2

# metric -> (label, higher is better?)
METRICS = {
    "yield_per_m2": ("Yield per m²", True),
    "loss_pct": ("Share of the harvest lost", False),
    "price_per_unit": ("Price the produce sold at", True),
    "input_cost_per_unit": ("Inputs per unit harvested", False),
    "labour_hours_per_unit": ("Labour hours per unit harvested", False),
    "water_m3_per_unit": ("Water per unit harvested", False),
    "cost_per_m2": ("Known costs per m²", False),
    "water_m3_per_m2": ("Water per m²", False),
    "margin_per_m2": ("Margin per m²", True),
}


def _area_m2(db: Session, cycle: models.CropPlanting) -> float | None:
    """The cycle's planted area (in its unit, else its field's), else the field's area."""
    field = db.get(models.Field, cycle.field_id)
    unit = (cycle.area_unit or (field.area_unit if field else None) or "").lower()
    if cycle.planted_area and unit in AREA_M2:
        return cycle.planted_area * AREA_M2[unit]
    if field and field.area_value and (field.area_unit or "").lower() in AREA_M2:
        return field.area_value * AREA_M2[field.area_unit.lower()]
    return None


def figures(db: Session, cycle: models.CropPlanting) -> dict:
    m = cycles.margin(db, cycle)
    h = m["harvest"]
    area = _area_m2(db, cycle)
    harvested = h["harvested"] or 0.0
    sold = h["sold"] or 0.0

    def per(x, d):
        return round(x / d, 4) if d and x is not None else None

    water = m["water_m3"] or None  # no irrigation recorded is not "no water": it is not known

    out = {"crop_cycle_id": cycle.id, "cycle_code": m["cycle_code"], "crop": m["crop"], "field": m["field"], "status": m["status"],
           "planted_at": m["planted_at"], "area_m2": round(area, 1) if area else None, "harvested": harvested, "unit": h["unit"],
           "revenue": m["revenue"], "costs": m["costs"]["total_known"], "margin": m["margin"], "unknown": list(m["unknown"]),
           "yield_per_m2": per(harvested, area), "margin_per_m2": per(m["margin"], area),
           "cost_per_m2": per(m["costs"]["total_known"], area), "water_m3_per_m2": per(water, area),
           "water_m3": water, "labour_hours": m["labour_hours"], "cost_lines": m["costs"],
           "loss_pct": round(h["lost"] / harvested * 100, 1) if harvested else None,
           "price_per_unit": per(m["revenue"], sold),
           "input_cost_per_unit": per(m["costs"]["inputs"], harvested) if "inputs_without_cost" not in m["unknown"] else None,
           "labour_hours_per_unit": per(m["labour_hours"], harvested),
           "water_m3_per_unit": per(water, harvested)}
    if area is None:
        out["unknown"].append("area_unknown")
    if not harvested:
        out["unknown"].append("nothing_harvested")
    return out


def _comparable(db: Session, farm_id: str, crop_id: str) -> list[models.CropPlanting]:
    return list(db.scalars(select(models.CropPlanting).where(models.CropPlanting.farm_id == farm_id, models.CropPlanting.crop_id == crop_id)
                           .order_by(models.CropPlanting.planted_date)))


def compare(db: Session, farm_id: str, crop_id: str) -> list[dict]:
    """The same crop's cycles side by side."""
    return [figures(db, c) for c in _comparable(db, farm_id, crop_id)]


def explain(db: Session, cycle: models.CropPlanting, *, cached: dict[str, dict] | None = None) -> dict:
    """[cached]: figures already read, by cycle id (the farm-wide analysis reads each cycle once)."""
    fig = (lambda c: cached[c.id] if cached is not None and c.id in cached else figures(db, c))  # noqa: E731
    mine = fig(cycle)
    peers = [fig(c) for c in _comparable(db, cycle.farm_id, cycle.crop_id) if c.id != cycle.id]
    peers = [p for p in peers if p["harvested"]]
    out = {"cycle": mine, "peers": len(peers), "benchmark": {}, "gaps": [], "strengths": [], "unknowns": [], "verdict": None,
           "note": "Compared with the median of this farm's other cycles of the same crop; read from the records, not a forecast."}
    if len(peers) < MIN_PEERS:
        out["unknowns"].append(f"Only {len(peers)} other cycle(s) of {mine['crop']} with a harvest: at least {MIN_PEERS} are needed to compare.")
        out["verdict"] = "no_comparison"
        return out
    for code in METRICS:
        values = [p[code] for p in peers if p[code] is not None]
        out["benchmark"][code] = round(median(values), 4) if len(values) >= MIN_PEERS else None
    for reason, text in (("area_unknown", "The area of this cycle is not recorded: yield and margin per m² cannot be compared."),
                         ("inputs_without_cost", "Some inputs have no cost: the inputs per unit cannot be compared."),
                         ("labour_not_priced", "Some labour is not priced: the margin is incomplete."),
                         ("nothing_harvested", "Nothing harvested yet: only the costs can be read.")):
        if reason in mine["unknown"]:
            out["unknowns"].append(text)
    harvested = mine["harvested"] or 0.0
    area = mine["area_m2"] or 0.0
    for code, (label, higher_better) in METRICS.items():
        mv, bv = mine[code], out["benchmark"].get(code)
        if mv is None or bv is None or bv == 0:
            continue
        diff_pct = (mv - bv) / abs(bv) * 100
        worse = diff_pct < -WORSE_PCT if higher_better else diff_pct > WORSE_PCT
        better = diff_pct > WORSE_PCT if higher_better else diff_pct < -WORSE_PCT
        # What the gap cost, in money, where it can be said.
        cost = None
        if code == "yield_per_m2" and area and mine["price_per_unit"]:
            cost = (bv - mv) * area * mine["price_per_unit"]
        elif code == "price_per_unit" and harvested:
            cost = (bv - mv) * harvested * (1 - (mine["loss_pct"] or 0) / 100)
        elif code == "input_cost_per_unit" and harvested:
            cost = (mv - bv) * harvested
        elif code == "cost_per_m2" and area:
            cost = (mv - bv) * area
        elif code == "loss_pct" and harvested and mine["price_per_unit"]:
            cost = (mv - bv) / 100 * harvested * mine["price_per_unit"]
        row = {"metric": code, "label": label, "value": mv, "benchmark": bv, "difference_pct": round(diff_pct, 1),
               "margin_effect": round(cost, 2) if cost is not None else None}
        if worse and code != "margin_per_m2":
            out["gaps"].append(row)
        elif better and code != "margin_per_m2":
            out["strengths"].append(row)
    out["gaps"].sort(key=lambda g: -(g["margin_effect"] or 0))
    mpm, bm = mine["margin_per_m2"], out["benchmark"].get("margin_per_m2")
    if mpm is not None and bm is not None:
        out["verdict"] = "under" if mpm < bm - abs(bm) * WORSE_PCT / 100 else ("over" if mpm > bm + abs(bm) * WORSE_PCT / 100 else "in_line")
    else:
        out["verdict"] = "under" if out["gaps"] else "in_line"
    return out
