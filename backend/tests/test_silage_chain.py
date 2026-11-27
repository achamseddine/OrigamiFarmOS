"""The corn silage chain (master prompt Package 8; database/HARVEST-SILAGE-SCHEMA.md,
Pass 6B; database/PASS6-INTEGRITY.md "Silage example").

    an 8-dunum corn field → its crop cycle (seed, fertiliser, water, chopping)
    → the harvest, chopped → its harvest lot: a farm-produced feed lot, once
    → ensiled in a bunker with an inoculant → the silage lot, held while it ferments
    → checks at the silo (temperature, pH, dry matter, smell) → the silo opened
    → fed to the dairy herd through the feed ledger → traced back to the field

No separate silage ledger: every quantity is a feed lot and its movements;
the loss in the silo and the shrink found at a count stay visible.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.domain import feed_models as fm
from app.domain import models
from app.repositories.base import new_id
from app.services import feed_inventory_service as inv
from tests.conftest import auth_headers

API = "/api/v1"
WORKER = "karim.worker@origami.farm"
HERD = "grp-dairy-herd"


def _h(client, email="rami@origami.farm", **extra):
    return {**auth_headers(client, email), **extra}


def _ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).replace(microsecond=0).isoformat()


@pytest.fixture()
def corn(client, db_session):
    """An 8-dunum corn field grown for silage, worked and watered (Package 7)."""
    session, _ = db_session
    field = client.post(f"{API}/fields", headers=_h(client), json={"name": "Corn field 8 dunum", "unit_type": "open_field", "area_value": 8,
                                                                  "area_unit": "dunum"}).json()
    crop = client.post(f"{API}/crops", headers=_h(client), json={"name": "Silage corn", "category": "forage", "default_cycle_days": 110}).json()
    r = client.post(f"{API}/crop-plantings", headers=_h(client), json={"field_id": field["id"], "crop_id": crop["id"], "planted_area": 8,
                                                                       "area_unit": "dunum", "production_purpose": "feed"})
    assert r.status_code == 201, r.text
    cycle = r.json()
    seed = models.InventoryItem(id=new_id(), farm_id="farm-origami", name="Corn seed SC-704", category="seeds", unit="bag", current_qty=10, unit_cost=50.0)
    urea = models.InventoryItem(id=new_id(), farm_id="farm-origami", name="Urea 46%", category="fertilizer", unit="kg", current_qty=1000, unit_cost=0.8)
    session.add_all([seed, urea])
    # The inoculant is bought feed stock (an additive), received as a lot.
    inoculant = inv.create_product(session, "farm-origami", code="INOC", name="Silage inoculant", ration_type=None, category="additive",
                                   is_ingredient=True, unit="kg", created_by="user-rami")
    inoc_lot = inv.receive(session, inoculant, quantity=5, unit_cost=30.0, supplier_label="AgriLab", lot_code="INOC-1", user_id="user-rami")
    session.commit()
    cid = cycle["id"]
    for body in ({"operation_type": "plant", "labour_hours": 10, "labour_cost": 100, "inputs": [{"inventory_item_id": seed.id, "quantity": 4}]},
                 {"operation_type": "fertilize", "labour_hours": 4, "labour_cost": 40, "inputs": [{"inventory_item_id": urea.id, "quantity": 400}]}):
        r = client.post(f"{API}/crop-plantings/{cid}/operations", headers=_h(client), json=body)
        assert r.status_code == 201, r.text
    r = client.post(f"{API}/crop-plantings/{cid}/irrigation", headers=_h(client), json={"started_at": _ago(40), "water_quantity": 300, "unit": "m3",
                                                                                         "source_code": "well", "energy_cost": 60})
    assert r.status_code == 201, r.text
    return {"field": field, "crop": crop, "cycle": cycle, "inoculant": inoculant.id, "inoc_lot": inoc_lot.id}


def _harvest(client, g, *, gross=40000, loss=400, chop_cost=None, **extra):
    body = {"harvested_at": _ago(31), "gross_quantity": gross, "unit": "kg", "loss_quantity": loss, "loss_reason": "left in the field",
            "moisture_pct": 67, "feed_product_name": "Chopped corn (fresh)", "disposition": "ensiling", **extra}
    if chop_cost is not None:
        body.update({"chop_labour_hours": 6, "chop_cost": chop_cost})
    return client.post(f"{API}/crop-plantings/{g['cycle']['id']}/feed-harvests", headers=_h(client), json=body)


def _ensile(client, inputs, *, output=38000, days_ago=30, email="rami@origami.farm", **extra):
    body = {"inputs": inputs, "new_silo_name": "Bunker 1", "output_product_name": "Corn silage (farm)", "output_quantity": output,
            "ensiled_at": _ago(days_ago), "sealed_at": _ago(days_ago), "min_fermentation_days": 21, "measured_dry_matter_pct": 33,
            "density_kg_m3": 650, **extra}
    return client.post(f"{API}/silage/batches", headers=_h(client, email), json=body)


class TestTheSilageChain:
    def test_corn_field_to_the_dairy_herd_through_one_ledger(self, client, db_session, corn):
        session, _ = db_session
        g = corn
        # 1. The harvest, chopped: one harvest lot, a farm-produced feed lot — and no produce stock.
        r = _harvest(client, g, chop_cost=None)
        assert r.status_code == 201, r.text
        h = r.json()
        assert h["harvest_lot"]["quantity"] == 39600 and h["harvest_lot"]["disposition_code"] == "ensiling"
        forage_lot = h["feed_lot"]
        assert forage_lot["source_type"] == "farm_produced" and forage_lot["quantity_on_hand"] == 39600
        # The field's known costs (seed 200, urea 320, labour 140, pumping 60 = 720) are carried into the lot.
        assert h["carried_cost"] == 720.0 and forage_lot["unit_cost"] == pytest.approx(720 / 39600, rel=1e-6)
        assert session.scalar(select(models.InventoryItem).where(models.InventoryItem.name == "Silage corn",
                                                                 models.InventoryItem.category == "produce")) is None
        record = session.get(models.HarvestRecord, h["harvest_record_id"])
        assert (record.quantity, record.waste_qty, record.destination, record.crop_planting_id) == (40000, 400, "feed", g["cycle"]["id"])
        # The cycle's margin says where its harvest went: into the feed stock, at the field's cost.
        m = client.get(f"{API}/crop-plantings/{g['cycle']['id']}/margin", headers=_h(client)).json()
        assert m["to_feed_stock"] == {"quantity": 39600, "unit": "kg", "lots": 1, "carried_cost": 720.0, "carried_cost_complete": True}
        assert m["production_purpose"] == "feed" and m["revenue"] == 0

        # 2. Ensiled with the inoculant into Bunker 1: the inputs leave stock, the silage lot is held.
        r = _ensile(client, [{"feed_lot_id": forage_lot["id"], "quantity": 39600}, {"feed_lot_id": g["inoc_lot"], "quantity": 2}])
        assert r.status_code == 201, r.text
        b = r.json()
        assert b["code"].startswith("SIL-") and b["silo"]["name"] == "Bunker 1"
        assert b["mass_balance"]["inputs"] == 39602 and b["mass_balance"]["ensiled"] == 38000 and b["mass_balance"]["process_loss"] == 1602
        out = b["output_lot"]
        assert out["status"] == "quarantined" and out["quantity_on_hand"] == 38000 and out["lot_code"] == b["code"]
        # Its cost is what went in: 720 of forage + 60 of inoculant over 38,000 kg.
        assert out["unit_cost"] == pytest.approx(780 / 38000, rel=1e-6)
        session.expire_all()
        assert session.get(fm.FeedLot, forage_lot["id"]).quantity_on_hand == 0
        assert session.get(fm.FeedLot, g["inoc_lot"]).quantity_on_hand == 3
        # Held while it ferments: it cannot be fed.
        silage = session.get(fm.FeedProduct, b["output_product_id"])
        with pytest.raises(inv.FeedError):
            inv.consume(session, silage, 100, "kg", reason="feeding", linked_entity_type="test", linked_entity_id="t", lot_id=out["id"], user_id="user-rami")
        session.rollback()

        # 3. Checks at the silo.
        for obs in ({"observation_type": "temperature", "value_numeric": 24}, {"observation_type": "ph", "value_numeric": 3.9},
                    {"observation_type": "dry_matter", "value_numeric": 33.5}, {"observation_type": "smell", "value_text": "good"}):
            r = client.post(f"{API}/silage/batches/{b['id']}/observations", headers=_h(client), json=obs)
            assert r.status_code == 201, r.text
        assert r.json()["alerts"] == []

        # 4. Opened after its 21 days: released, fed to the dairy herd through the feed ledger.
        r = client.post(f"{API}/silage/batches/{b['id']}/open", headers=_h(client), json={})
        assert r.status_code == 200, r.text
        assert r.json()["fermentation_status"] == "open" and r.json()["output_lot"]["status"] == "active"
        r = client.post(f"{API}/feeding-events", headers=_h(client), json={
            "subject_type": "group", "subject_id": HERD, "event_type": "delivered", "occurred_at": _ago(0.01),
            "components": [{"feed_product_id": b["output_product_id"], "quantity_offered": 500, "lot_id": out["id"]}]})
        assert r.status_code == 201, r.text
        # 5. A count finds 200 kg less than the ledger: the shrink is an adjustment, visible.
        r = client.post(f"{API}/feed-inventory/counts", headers=_h(client), json={
            "feed_product_id": b["output_product_id"], "counted_quantity": 37300, "notes": "silo face shrink"})
        assert r.status_code in (200, 201), r.text

        r = client.get(f"{API}/silage/batches/{b['id']}", headers=_h(client))
        assert r.status_code == 200, r.text
        s = r.json()
        assert s["mass_balance"] == {"inputs": 39602.0, "ensiled": 38000.0, "process_loss": 1602.0, "process_loss_pct": 4.05, "fed": 500.0,
                                     "adjusted": -200.0, "on_hand": 37300.0, "unit": "kg"}
        assert s["latest"]["ph"]["value_numeric"] == 3.9 and s["measured_dry_matter_pct"] == 33.5

        # 6. Traced both ways: back to the field and its cycle, forward to the herd.
        t = client.get(f"{API}/silage/batches/{b['id']}/trace", headers=_h(client)).json()
        assert [(x["crop_cycle_code"], x["field"]) for x in t["fields"]] == [(g["cycle"]["cycle_code"], "Corn field 8 dunum")]
        assert any(e["subject_id"] == HERD and e["quantity"] == 500 for e in t["fed_to"])

    def test_the_harvest_enters_stock_once_and_a_retry_is_one_harvest(self, client, db_session, corn):
        session, _ = db_session
        key = {"Idempotency-Key": "feed-harvest-retry-1"}
        first = client.post(f"{API}/crop-plantings/{corn['cycle']['id']}/feed-harvests", headers=_h(client, **key), json={
            "harvested_at": _ago(2), "gross_quantity": 1000, "unit": "kg", "feed_product_name": "Chopped corn (fresh)"})
        again = client.post(f"{API}/crop-plantings/{corn['cycle']['id']}/feed-harvests", headers=_h(client, **key), json={
            "harvested_at": _ago(2), "gross_quantity": 1000, "unit": "kg", "feed_product_name": "Chopped corn (fresh)"})
        assert first.status_code == 201 and again.status_code == 201 and again.json()["harvest_lot"]["id"] == first.json()["harvest_lot"]["id"]
        lots = session.scalars(select(fm.FeedLot).where(fm.FeedLot.source_type == "farm_produced", fm.FeedLot.reference.like("harvest %"))).all()
        assert len(lots) == 1 and lots[0].accepted_quantity == 1000

    def test_chopping_is_a_cost_of_the_cycle_carried_into_the_harvest(self, client, corn):
        h = _harvest(client, corn, chop_cost=90).json()
        assert h["carried_cost"] == 810.0  # 720 of the field + 90 for chopping
        work = client.get(f"{API}/crop-plantings/{corn['cycle']['id']}/operations", headers=_h(client)).json()
        assert any(op["operation_type"] == "chop" and op["labour_cost"] == 90 for op in work)

    def test_a_second_cut_carries_only_the_costs_since_the_first(self, client, corn):
        first = _harvest(client, corn, gross=20000, loss=0).json()
        assert first["carried_cost"] == 720.0
        client.post(f"{API}/crop-plantings/{corn['cycle']['id']}/operations", headers=_h(client), json={"operation_type": "weed", "labour_hours": 2,
                                                                                                         "labour_cost": 20})
        second = _harvest(client, corn, gross=10000, loss=0).json()
        assert second["carried_cost"] == 20.0 and second["feed_lot"]["unit_cost"] == pytest.approx(0.002)

    def test_an_unknown_cost_leaves_the_lot_without_a_price_and_says_why(self, client, db_session, corn):
        session, _ = db_session
        bare = models.InventoryItem(id=new_id(), farm_id="farm-origami", name="Herbicide", category="other", unit="L", current_qty=10, unit_cost=None)
        session.add(bare)
        session.commit()
        client.post(f"{API}/crop-plantings/{corn['cycle']['id']}/operations", headers=_h(client), json={
            "operation_type": "spray", "inputs": [{"inventory_item_id": bare.id, "quantity": 2}]})
        h = _harvest(client, corn).json()
        assert h["feed_lot"]["unit_cost"] is None and h["carried_cost"] is None
        assert "inputs_without_cost" in h["cost_unknown"]
        # Its production movement says the same: no price, not a price from elsewhere.
        session.expire_all()
        tx = session.scalar(select(models.InventoryTransaction).where(models.InventoryTransaction.linked_entity_id == h["feed_lot"]["id"],
                                                                      models.InventoryTransaction.direction == "in"))
        assert tx is not None and tx.unit_cost is None


class TestRefusals:
    def test_more_than_the_lot_holds_is_refused_and_nothing_moves(self, client, db_session, corn):
        session, _ = db_session
        lot = _harvest(client, corn).json()["feed_lot"]
        r = _ensile(client, [{"feed_lot_id": lot["id"], "quantity": 50000}])
        assert r.status_code == 409 or r.status_code == 422, r.text
        session.expire_all()
        assert session.get(fm.FeedLot, lot["id"]).quantity_on_hand == 39600
        assert session.scalar(select(fm.FeedLot).where(fm.FeedLot.lot_code.like("SIL-%"))) is None

    def test_more_silage_than_went_in_is_refused(self, client, corn):
        lot = _harvest(client, corn).json()["feed_lot"]
        r = _ensile(client, [{"feed_lot_id": lot["id"], "quantity": 39600}], output=40000)
        assert r.status_code == 422, r.text
        assert "more than went in" in r.json()["detail"]

    def test_opened_before_it_is_ready_only_by_a_manager_who_says_why(self, client, corn):
        lot = _harvest(client, corn).json()["feed_lot"]
        b = _ensile(client, [{"feed_lot_id": lot["id"], "quantity": 39600}], days_ago=3).json()
        assert b["fermentation_status"] == "fermenting" and b["days_to_ready"] == 18
        worker = client.post(f"{API}/silage/batches/{b['id']}/open", headers=_h(client, WORKER), json={})
        assert worker.status_code in (403, 409), worker.text
        early = client.post(f"{API}/silage/batches/{b['id']}/open", headers=_h(client), json={})
        assert early.status_code == 409 and "fermenting" in early.json()["detail"]
        ok = client.post(f"{API}/silage/batches/{b['id']}/open", headers=_h(client), json={"early_reason": "the old silage ran out"})
        assert ok.status_code == 200 and ok.json()["opened_early_reason"] == "the old silage ran out"
        again = client.post(f"{API}/silage/batches/{b['id']}/open", headers=_h(client), json={})
        assert again.status_code == 409

    def test_a_bad_check_is_an_alert_and_a_wrong_value_is_refused(self, client, corn):
        lot = _harvest(client, corn).json()["feed_lot"]
        b = _ensile(client, [{"feed_lot_id": lot["id"], "quantity": 39600}]).json()
        r = client.post(f"{API}/silage/batches/{b['id']}/observations", headers=_h(client), json={"observation_type": "ph", "value_numeric": 5.2})
        assert r.status_code == 201 and r.json()["alerts"] == ["ph_high"]
        r = client.post(f"{API}/silage/batches/{b['id']}/observations", headers=_h(client), json={"observation_type": "mould", "value_text": "heavy"})
        assert r.json()["alerts"] == ["ph_high", "mould"]
        assert client.post(f"{API}/silage/batches/{b['id']}/observations", headers=_h(client), json={"observation_type": "ph",
                                                                                                         "value_numeric": 19}).status_code == 422
        assert client.post(f"{API}/silage/batches/{b['id']}/observations", headers=_h(client), json={"observation_type": "smell"}).status_code == 422


class TestWhoAndWhichFarm:
    def test_another_farm_sees_nothing_and_roles_are_checked(self, client, db_session, corn):
        session, _ = db_session
        from app.core.security import hash_password

        lot = _harvest(client, corn).json()["feed_lot"]
        b = _ensile(client, [{"feed_lot_id": lot["id"], "quantity": 39600}]).json()
        session.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
        session.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                                role="manager", language="en"))
        session.commit()
        other = _h(client, "m@other.farm")
        assert client.get(f"{API}/silage/batches/{b['id']}", headers=other).status_code == 404
        assert client.post(f"{API}/silage/batches/{b['id']}/observations", headers=other, json={"observation_type": "ph", "value_numeric": 4}).status_code == 404
        assert _ensile(client, [{"feed_lot_id": lot["id"], "quantity": 1}], email="m@other.farm").status_code == 404
        assert client.get(f"{API}/silage/batches", headers=other).json() == []
        # Nadine (accounts) neither ensiles nor checks the silo.
        assert _ensile(client, [{"feed_lot_id": lot["id"], "quantity": 1}], email="nadine.acct@origami.farm").status_code == 403
