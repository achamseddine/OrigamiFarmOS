"""Least-cost drafts against today's stock (vision gap W2).

    the cheapest formula is no use if the barn cannot make it
    → every run reports each ingredient's available kg (on hand less unusable
      lots, reservations and open exceptions — the inventory's one derivation)
    → every draft says whether today's stock covers it, what is short and how
      many batches the stock makes
    → with stock_mode=limit no ingredient goes beyond what is available: the
      draft is a mix the farm can make now, or the run says why not
"""
from __future__ import annotations

import pytest

from app.domain import feed_models as fm
from app.services import feed_inventory_service as inv
from tests.test_least_cost_formulation import _ready, _run
from tests.test_nutrition_assessment import BASE, farm_mix  # noqa: F401


def _stock(db, farm_mix, kg: dict[str, float]):
    for name, qty in kg.items():
        product = db.get(fm.FeedProduct, farm_mix["ids"][name])
        inv.receive(db, product, quantity=qty, unit="kg", reference="test stock", notes=None, user_id="user-rami")
    db.commit()


def _draft(run, key="A"):
    return next(d for d in run["drafts"] if d["key"] == key)


def test_every_draft_says_whether_today_s_stock_makes_it(client, db_session, farm_mix):
    db, _ = db_session
    rs = _ready(client, farm_mix)
    run = _run(client, farm_mix, rs["id"]).json()
    assert run["status"] == "drafts" and run["stock_mode"] == "report"
    assert {s["name"]: s["available_kg"] for s in run["stock"]}["Soybean meal"] == 0
    a = _draft(run)
    assert a["stock_check"]["covered"] is False and a["stock_check"]["batches_from_stock"] == 0
    assert {s["name"] for s in a["stock_check"]["short"]} == {c["name"] for c in a["components"]}

    _stock(db, farm_mix, {name: 5000 for name, _ in BASE})
    run = _run(client, farm_mix, rs["id"]).json()
    a = _draft(run)
    assert a["stock_check"]["covered"] is True and a["stock_check"]["short"] == []
    assert a["stock_check"]["batches_from_stock"] >= 1


def test_limited_to_stock_the_draft_is_a_mix_the_barn_can_make_now(client, db_session, farm_mix):
    db, _ = db_session
    rs = _ready(client, farm_mix)
    free = _draft(_run(client, farm_mix, rs["id"]).json())
    soy_free = next(c["quantity_kg"] for c in free["components"] if c["name"] == "Soybean meal")
    cap = round(soy_free * 0.8, 1)
    _stock(db, farm_mix, {**{name: 5000 for name, _ in BASE}, "Soybean meal": cap})
    run = _run(client, farm_mix, rs["id"], stock_mode="limit").json()
    if run["status"] == "drafts":
        a = _draft(run)
        soy = next((c["quantity_kg"] for c in a["components"] if c["name"] == "Soybean meal"), 0.0)
        assert soy <= cap + 0.05
        assert a["stock_check"]["covered"] is True
        assert {n["status"] for n in a["nutrients"]} == {"met"}
        assert a["cost"] >= free["cost"] - 0.01  # less of the cheap protein can only cost more
    else:  # the requirements cannot be met on this little soy: said, not hidden
        assert run["status"] == "infeasible" and run["infeasible"]


def test_too_little_stock_for_the_batch_is_said_plainly(client, db_session, farm_mix):
    db, _ = db_session
    rs = _ready(client, farm_mix)
    _stock(db, farm_mix, {name: 100 for name, _ in BASE})  # 600 kg for a 1,210 kg batch
    run = _run(client, farm_mix, rs["id"], stock_mode="limit").json()
    assert run["status"] == "infeasible"
    assert "600 kg of these ingredients are available for a 1210 kg batch" in run["infeasible"][0]["detail"]


def test_a_minimum_above_the_stock_is_refused(client, db_session, farm_mix):
    db, _ = db_session
    rs = _ready(client, farm_mix)
    _stock(db, farm_mix, {name: 5000 for name, _ in BASE if name != "Corn grain"})
    candidates = [{"feed_product_id": farm_mix["ids"][n]} for n, _ in BASE]
    candidates[0] = {"feed_product_id": farm_mix["ids"]["Corn grain"], "min_pct": 10}
    r = _run(client, farm_mix, rs["id"], candidates=candidates, stock_mode="limit")
    assert r.status_code == 422 and "Corn grain (0 kg)" in r.json()["detail"]
    assert _run(client, farm_mix, rs["id"], stock_mode="everything").status_code == 422


@pytest.mark.parametrize("mode", ["report", "limit"])
def test_the_mode_is_kept_with_the_run(client, db_session, farm_mix, mode):
    db, _ = db_session
    rs = _ready(client, farm_mix)
    _stock(db, farm_mix, {name: 5000 for name, _ in BASE})
    run = _run(client, farm_mix, rs["id"], stock_mode=mode).json()
    assert run["stock_mode"] == mode and run["stock_at"]
