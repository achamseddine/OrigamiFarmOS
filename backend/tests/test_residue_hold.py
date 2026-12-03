"""A positive residue screen holds the milk (W13, closing the W5 gap where it
only raised an alert).

    Luna's milk screened positive in a sample taken two days ago, entered
    today → her milk recorded since the sample is held for review, out of the
    tank, nothing already sold changed → new milk of hers is refused unless
    withheld, the reason says "until a negative retest" → a negative retest
    ends the window for milk after it; the milk held stays held for a
    reviewer → the tank screened positive: no sale and no collection from the
    tank (no override), the tank says so → a negative tank retest lifts it
    → a wrong positive sample voided with its reason: no window any more
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select

from app.domain import milk_models as mm
from app.domain import models
from tests.conftest import auth_headers
from tests.test_milk_safety import LUNA, _milk, _record, _tank

API = "/api/v1"


def _h(client):
    return auth_headers(client)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _screen(client, sample_type: str, at: datetime, result: str, subject_id: str | None = None):
    body = {"sample_type": sample_type, "sampled_at": at.isoformat(), "lab_name": "LARI Fanar",
            "results": [{"analyte_code": "RESIDUE", "qualitative": result}]}
    if subject_id:
        body["subject_id"] = subject_id
    r = client.post(f"{API}/lab/samples", headers=_h(client), json=body)
    assert r.status_code == 201, r.text
    return r.json()


def test_a_positive_screen_of_her_milk_holds_it_until_a_negative_retest(client, db_session):
    session, _ = db_session
    before = _milk(client, LUNA, _now() - timedelta(days=3)).json()          # before the sample: untouched
    since = _milk(client, LUNA, _now() - timedelta(days=1)).json()           # after the sample, before the result
    assert since["release_status"] == "saleable"
    sold = client.post(f"{API}/production/milk-sales", headers=_h(client), json={"liters": 5, "price_per_liter": 0.5, "buyer_name": "Dairy"})
    assert sold.status_code == 201, sold.text
    sales = session.scalar(select(func.count(mm.MilkSale.id)))
    tank = _tank(client)

    sample = _screen(client, "milk_animal", _now() - timedelta(days=2), "positive", LUNA)
    assert _record(session, before["id"]).release_status == "saleable"
    held = _record(session, since["id"])
    assert (held.release_status, held.withdrawal_check) == ("held", "withdrawal")
    assert "positive residue screen" in held.safety_note
    assert _tank(client) <= round(tank - 10.0, 3)  # her milk since the sample (this one and the demo's) leaves the tank
    assert session.scalar(select(func.count(mm.MilkSale.id))) == sales  # nothing sold is changed

    refused = _milk(client, LUNA, None)
    assert refused.status_code == 422, refused.text
    assert "until a negative retest" in refused.json()["detail"]
    kept_out = _milk(client, LUNA, None, destination="withheld")
    assert kept_out.status_code == 201, kept_out.text

    _screen(client, "milk_animal", _now() - timedelta(hours=1), "negative", LUNA)
    after = _milk(client, LUNA, None)
    assert after.status_code == 201 and after.json()["release_status"] == "saleable"
    assert _record(session, since["id"]).release_status == "held"  # a reviewer decides the held milk

    # A wrong positive, voided with its reason: it no longer judges anything.
    r = client.post(f"{API}/lab/samples/{sample['id']}/void", headers=_h(client), json={"reason": "Mislabelled: it was Bella's sample"})
    assert r.status_code == 200
    assert _milk(client, LUNA, _now() - timedelta(hours=30)).status_code == 201


def test_a_positive_tank_screen_stops_sales_and_collection_until_a_negative_one(client):
    h = _h(client)
    _milk(client, LUNA, _now() - timedelta(hours=5))
    _screen(client, "milk_tank", _now() - timedelta(hours=2), "positive")
    tank = client.get(f"{API}/production/milk-tank", headers=h).json()
    assert tank["residue_hold"] is not None
    sale = client.post(f"{API}/production/milk-sales", headers=h,
                       json={"liters": 2, "price_per_liter": 0.5, "buyer_name": "Dairy", "allow_negative": True})
    assert sale.status_code == 409 and "tank is held" in sale.json()["detail"]
    item = next(i for i in client.get(f"{API}/priorities", headers=h, params={"limit": 500}).json()["priorities"]
                if i["source_type"] == "lab_result" and "the tank" in i["title"])
    assert item["priority"] == "critical" and "not marked as physically closed" in item["description"]

    _screen(client, "milk_tank", _now() - timedelta(minutes=30), "negative")
    assert client.get(f"{API}/production/milk-tank", headers=h).json()["residue_hold"] is None
    ok = client.post(f"{API}/production/milk-sales", headers=h, json={"liters": 2, "price_per_liter": 0.5, "buyer_name": "Dairy"})
    assert ok.status_code == 201, ok.text


def test_a_tank_hold_also_stops_the_collector_at_handover(client, db_session):
    session, _ = db_session
    h = _h(client)
    farm = session.scalar(select(models.Farm).where(models.Farm.id == session.scalar(select(models.User.farm_id).where(models.User.email == "rami@origami.farm"))))
    farm.milk_collector_name, farm.milk_collector_price = "Abu Fadi", 0.45
    session.commit()
    _milk(client, LUNA, _now() - timedelta(hours=40))
    # Sampled yesterday: today's morning collection comes after it.
    _screen(client, "milk_tank", _now() - timedelta(hours=30), "positive")
    r = client.post(f"{API}/production/milk-handovers", headers=h, json={"session": "morning", "calves_l": 0, "collected_l": 3})
    assert r.status_code == 409 and "tank is held" in r.json()["detail"], r.text
