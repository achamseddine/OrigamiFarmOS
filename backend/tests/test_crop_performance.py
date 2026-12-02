"""How did this crop cycle do, and why? (vision gap W6)

    three cherry-tomato cycles in Greenhouse 3 (380 m² planted each): two
      ordinary, the third with half the harvest, a quarter of it lost and
      dearer inputs
    → the third is "under": yield per m², losses and inputs per kg each worse
      than the median of the others by more than 15 %, each with what it cost
      the margin, the largest first
    → a cycle with too few others to compare, or no area, says so
"""
from __future__ import annotations

import pytest

from app.domain import models
from app.repositories.base import new_id
from tests.conftest import auth_headers

API = "/api/v1"


def _h(client):
    return auth_headers(client)


@pytest.fixture()
def tomatoes(client, db_session):
    session, _ = db_session
    field = client.post(f"{API}/fields", headers=_h(client), json={"name": "Greenhouse 3", "unit_type": "greenhouse", "area_value": 400, "area_unit": "m2"}).json()
    crop = client.post(f"{API}/crops", headers=_h(client), json={"name": "Cherry tomato", "category": "vegetable", "default_cycle_days": 90}).json()
    fert = models.InventoryItem(id=new_id(), farm_id="farm-origami", name="NPK 20-20-20", category="fertilizer", unit="kg", current_qty=500, unit_cost=1.5)
    session.add(fert)
    session.commit()
    return {"field": field, "crop": crop, "fert": fert.id}


def _cycle(client, t, *, harvest, waste, sold, price, fert_kg, hours=40):
    c = client.post(f"{API}/crop-plantings", headers=_h(client), json={"field_id": t["field"]["id"], "crop_id": t["crop"]["id"], "variety": "Sakura",
                                                                       "planted_area": 380, "production_purpose": "sale"}).json()
    r = client.post(f"{API}/crop-plantings/{c['id']}/operations", headers=_h(client), json={
        "operation_type": "fertilize", "labour_hours": hours, "labour_cost": hours * 3, "inputs": [{"inventory_item_id": t["fert"], "quantity": fert_kg}]})
    assert r.status_code == 201, r.text
    r = client.post(f"{API}/harvest", headers=_h(client), json={"field_id": t["field"]["id"], "planting_id": c["id"], "total_quantity": harvest,
                                                                 "waste_quantity": waste, "loss_reason": "split fruit", "unit": "kg", "confirm_duplicate": True})
    assert r.status_code == 201, r.text
    r = client.post(f"{API}/crop-plantings/{c['id']}/sales", headers=_h(client), json={"quantity": sold, "unit_price": price, "confirm_duplicate": True})
    assert r.status_code == 201, r.text
    return c


def test_the_weak_cycle_is_explained_against_the_others(client, tomatoes):
    _cycle(client, tomatoes, harvest=1200, waste=60, sold=1100, price=1.0, fert_kg=40)
    _cycle(client, tomatoes, harvest=1100, waste=50, sold=1000, price=1.0, fert_kg=40)
    weak = _cycle(client, tomatoes, harvest=600, waste=150, sold=440, price=1.0, fert_kg=60)
    r = client.get(f"{API}/crop-plantings/{weak['id']}/performance", headers=_h(client))
    assert r.status_code == 200, r.text
    p = r.json()
    assert p["peers"] == 2 and p["verdict"] == "under"
    gaps = {g["metric"]: g for g in p["gaps"]}
    assert {"yield_per_m2", "loss_pct", "input_cost_per_unit"} <= set(gaps)
    assert gaps["yield_per_m2"]["difference_pct"] < -40 and gaps["yield_per_m2"]["margin_effect"] > 0
    assert gaps["loss_pct"]["value"] == 25.0
    effects = [g["margin_effect"] for g in p["gaps"] if g["margin_effect"] is not None]
    assert effects == sorted(effects, reverse=True)
    assert p["gaps"][0]["metric"] == "yield_per_m2"  # half the harvest costs the most
    assert p["cycle"]["area_m2"] == 380.0
    # Side by side.
    rows = client.get(f"{API}/crops/{tomatoes['crop']['id']}/cycles-compared", headers=_h(client)).json()
    assert len(rows) == 3 and all(r["yield_per_m2"] is not None for r in rows)


def test_too_few_cycles_to_compare_is_said(client, tomatoes):
    only = _cycle(client, tomatoes, harvest=1000, waste=50, sold=900, price=1.0, fert_kg=40)
    p = client.get(f"{API}/crop-plantings/{only['id']}/performance", headers=_h(client)).json()
    assert p["verdict"] == "no_comparison" and p["gaps"] == [] and "at least 2" in p["unknowns"][0]
