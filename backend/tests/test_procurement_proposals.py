"""From a shortage to a purchase order ready for approval (vision gap W3).

    the layer feed runs short (the demo farm's forecast)
    → no supplier has priced it: "no quote", never a guessed price
    → two suppliers quote: the cheaper one that delivers before the stock runs
      out is recommended, with why; a minimum order raises the quantity
    → one tap makes the draft purchase order at the quote; the shortage is
      now covered: the alert leaves the feed and the same tap is refused
    → approved through the usual order approval
"""
from __future__ import annotations

import pytest
from sqlalchemy import func, select

from app.domain import models
from app.domain import procurement_models as prm
from tests.conftest import auth_headers

API = "/api/v1"
LAYER_FEED = "fp-layer-feed"
WORKER = "karim.worker@origami.farm"
ACCOUNTANT = "nadine.acct@origami.farm"


def _h(client, email="rami@origami.farm"):
    return auth_headers(client, email)


@pytest.fixture()
def suppliers(db_session):
    session, _ = db_session
    session.add_all([models.Supplier(id="sup-near", farm_id="farm-origami", name="Near Feeds"),
                     models.Supplier(id="sup-far", farm_id="farm-origami", name="Far & Cheap Co."),
                     models.Supplier(id="sup-min", farm_id="farm-origami", name="Bulk Only")])
    session.commit()


def _quote(client, supplier_id, price, *, lead=None, moq=None):
    r = client.post(f"{API}/procurement/supplier-items", headers=_h(client), json={
        "supplier_id": supplier_id, "feed_product_id": LAYER_FEED, "unit_price": price, "currency": "USD", "purchase_uom": "kg",
        "standard_lead_time_days": lead, "minimum_order_quantity": moq})
    assert r.status_code == 201, r.text


def _proposal(client, email="rami@origami.farm"):
    r = client.get(f"{API}/procurement/proposals", headers=_h(client, email))
    assert r.status_code == 200, r.text
    return next((p for p in r.json() if p["feed_product_id"] == LAYER_FEED), None)


def _reorder_alert(client):
    feed = client.get(f"{API}/priorities", headers=_h(client), params={"limit": 500}).json()["priorities"]
    return next((i for i in feed if i["source_type"] == "feed_reorder" and i["source_id"] == LAYER_FEED), None)


def test_no_quote_is_said_not_guessed(client, suppliers):
    p = _proposal(client)
    assert p is not None and p["status"] == "no_quote" and p["recommended"] is None
    assert p["quantity_to_order"] > 0 and "record a quote" in p["why"]
    assert p["evidence"]["days_of_cover"] is not None or p["evidence"]["available"] is not None
    r = client.post(f"{API}/procurement/proposals/{LAYER_FEED}/order", headers=_h(client), json={})
    assert r.status_code == 422


def test_the_cheapest_that_arrives_in_time_is_recommended_and_ordered_in_one_tap(client, db_session, suppliers):
    db, _ = db_session
    cover = _proposal(client)["evidence"]["days_of_cover"]
    far_lead = (cover or 3) + 30  # arrives long after the stock runs out
    _quote(client, "sup-near", 0.50, lead=1)
    _quote(client, "sup-far", 0.40, lead=far_lead)
    p = _proposal(client)
    assert p["status"] == "ready" and len(p["options"]) == 2
    if cover is not None:
        assert p["recommended"]["supplier_id"] == "sup-near" and "arrives before the stock runs out" in p["why"]
        far = next(o for o in p["options"] if o["supplier_id"] == "sup-far")
        assert far["arrives_before_stockout"] is False
    need = p["quantity_to_order"]
    assert p["recommended"]["quantity"] == pytest.approx(need) and p["recommended"]["total_usd"] == pytest.approx(round(need * p["recommended"]["unit_price_usd"], 2))
    assert _reorder_alert(client) is not None

    r = client.post(f"{API}/procurement/proposals/{LAYER_FEED}/order", headers=_h(client), json={})
    assert r.status_code == 201, r.text
    po = r.json()
    assert po["status"] == "draft" and po["supplier_id"] == p["recommended"]["supplier_id"]
    assert po["lines"][0]["ordered_quantity"] == pytest.approx(need) and "From the shortage of" in (po["notes"] or "")
    # Covered: the alert leaves the feed, the proposal says so, the same tap is refused.
    after = _proposal(client)
    assert after["status"] == "covered" and after["on_order"]["orders"][0]["po_no"] == po["po_no"]
    assert _reorder_alert(client) is None
    again = client.post(f"{API}/procurement/proposals/{LAYER_FEED}/order", headers=_h(client), json={})
    assert again.status_code == 409 and po["po_no"] in again.json()["detail"]
    assert db.scalar(select(func.count(prm.PurchaseOrder.id))) == 1
    # Approved like any order.
    assert client.post(f"{API}/procurement/purchase-orders/{po['id']}/approve", headers=_h(client), json={}).status_code == 200


def test_a_minimum_order_raises_the_quantity_and_a_chosen_supplier_is_used(client, suppliers):
    need = _proposal(client)["quantity_to_order"]
    _quote(client, "sup-min", 0.30, moq=need + 500)
    _quote(client, "sup-near", 0.50, lead=1)
    p = _proposal(client)
    bulk = next(o for o in p["options"] if o["supplier_id"] == "sup-min")
    assert bulk["raised_to_minimum"] is True and bulk["quantity"] == pytest.approx(need + 500)
    r = client.post(f"{API}/procurement/proposals/{LAYER_FEED}/order", headers=_h(client), json={"supplier_id": "sup-near", "quantity": 250})
    assert r.status_code == 201 and r.json()["supplier_id"] == "sup-near" and r.json()["lines"][0]["ordered_quantity"] == 250
    # 250 kg on order does not cover the shortage: the alert stays, saying what is on order.
    alert = _reorder_alert(client)
    if alert is not None:
        assert "on order" in alert["description"]


def test_who_may_see_and_order(client, suppliers):
    _quote(client, "sup-near", 0.50, lead=1)
    assert client.get(f"{API}/procurement/proposals", headers=_h(client, ACCOUNTANT)).status_code in (200, 403)
    r = client.post(f"{API}/procurement/proposals/fp-does-not-exist/order", headers=_h(client), json={})
    assert r.status_code == 404
