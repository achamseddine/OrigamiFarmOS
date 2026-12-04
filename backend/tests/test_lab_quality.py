"""Laboratory and quality (vision gap W5).

    Luna's milk tested at 450,000 cells/mL → an item to check her udder, and
      evidence in her milk-drop investigation
    → the tank's bacteria over the raw-milk limit → an item for the milk
    → a positive residue screen → a critical item: the milk stays out of the
      tank and any sale
    → within limits → nothing; a voided sample (with its reason) → nothing,
      and still in the history
    and the rules: the analyte must apply to the sample, values are not
    negative, the same sample sent twice is one, another farm sees nothing
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from tests.conftest import auth_headers
from tests.test_milk_investigation import _fresh, _milk

API = "/api/v1"
LUNA = "cow-214"
MATES = ("cow-744", "cow-clover")  # Luna's herd mates in the demo seed
WORKER = "karim.worker@origami.farm"


def _now():
    return datetime.now(timezone.utc)


def _sample(client, email="rami@origami.farm", **body):
    payload = {"sampled_at": (_now() - timedelta(days=1)).isoformat(), "lab_name": "LARI Fanar", **body}
    return client.post(f"{API}/lab/samples", headers=auth_headers(client, email), json=payload)


def _items(client):
    return client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]


def test_a_cow_s_high_cell_count_is_an_item_and_evidence_for_her_milk_drop(client, db_session):
    db, _ = db_session
    r = _sample(client, sample_type="milk_animal", subject_id=LUNA, reference="LARI-2026-1182",
                results=[{"analyte_code": "SCC", "value": 450000}, {"analyte_code": "FAT", "value": 3.6}])
    assert r.status_code == 201, r.text
    s = r.json()
    scc = next(x for x in s["results"] if x["analyte_code"] == "SCC")
    assert scc["flag"]["priority"] == "high" and scc["flag"]["limit"] == 200000
    assert next(x for x in s["results"] if x["analyte_code"] == "FAT")["flag"] is None  # no limit: shown, not judged
    item = next(i for i in _items(client) if i["source_type"] == "lab_result" and i["entity_id"] == LUNA)
    assert "450,000 cells/mL" in item["title"] and "strip test" in item["description"] and item["module_code"] == "animal_health"
    # Her milk fell: the lab result is part of the evidence.
    _fresh(db, LUNA)
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(4, 18)})
    _milk(db, LUNA, {d: (8.0, 8.0) for d in range(1, 4)})
    # Her herd mates steady over the same farm days. The demo seed dates their milk on UTC days, and Bella's seeded
    # decline crosses the 10 % line once the farm's day (Beirut) is ahead of UTC's: a "her group fell too" that
    # lowered this health evidence by 0.15 only late in the UTC evening.
    for mate in MATES:
        _fresh(db, mate)
        _milk(db, mate, {d: (11.0, 11.0) for d in range(1, 18)})
    inv = client.get(f"{API}/animals/{LUNA}/milk-investigation", headers=auth_headers(client)).json()
    health = next(e for e in inv["explanations"] if e["kind"] == "health")
    assert any("somatic cell count 450,000 cells/mL" in ev for ev in health["evidence"]) and health["confidence"] == 0.75


def test_the_tank_s_bacteria_and_a_positive_residue(client):
    r = _sample(client, sample_type="milk_tank", results=[{"analyte_code": "TBC", "value": 250000}, {"analyte_code": "SCC", "value": 180000}])
    assert r.status_code == 201, r.text
    items = [i for i in _items(client) if i["source_type"] == "lab_result"]
    assert any("Total bacteria count — the tank" in i["title"] and i["priority"] == "high" for i in items)
    assert not any("Somatic cell count — the tank" in i["title"] for i in items)  # 180,000 is within the tank's limit
    r = _sample(client, sample_type="milk_animal", subject_id=LUNA, results=[{"analyte_code": "RESIDUE", "qualitative": "positive"}])
    assert r.status_code == 201, r.text
    crit = next(i for i in _items(client) if i["source_type"] == "lab_result" and "residue" in i["title"].lower())
    assert crit["priority"] == "critical" and crit["module_code"] == "milk_production" and "out of the tank" in crit["description"]


def test_voided_samples_leave_the_feed_but_stay_in_the_history(client):
    s = _sample(client, sample_type="milk_animal", subject_id=LUNA, results=[{"analyte_code": "SCC", "value": 900000}]).json()
    assert client.post(f"{API}/lab/samples/{s['id']}/void", headers=auth_headers(client), json={"reason": ""}).status_code == 422
    assert client.post(f"{API}/lab/samples/{s['id']}/void", headers=auth_headers(client, WORKER), json={"reason": "x"}).status_code == 403
    r = client.post(f"{API}/lab/samples/{s['id']}/void", headers=auth_headers(client), json={"reason": "Sample mislabelled at the lab"})
    assert r.status_code == 200 and r.json()["status"] == "voided"
    assert not any(i["source_type"] == "lab_result" and i["entity_id"] == LUNA for i in _items(client))
    history = client.get(f"{API}/lab/samples", headers=auth_headers(client), params={"subject_id": LUNA}).json()
    assert history[0]["status"] == "voided" and history[0]["void_reason"] == "Sample mislabelled at the lab"


def test_the_rules(client, db_session):
    db, _ = db_session
    assert _sample(client, sample_type="milk_animal", subject_id=LUNA, results=[{"analyte_code": "TBC", "value": 1}]).status_code == 422
    assert _sample(client, sample_type="milk_animal", subject_id=LUNA, results=[{"analyte_code": "SCC", "value": -5}]).status_code == 422
    assert _sample(client, sample_type="milk_animal", subject_id=LUNA, results=[{"analyte_code": "RESIDUE", "qualitative": "maybe"}]).status_code == 422
    assert _sample(client, sample_type="milk_animal", subject_id=LUNA, results=[]).status_code == 422
    assert _sample(client, sample_type="milk_animal", subject_id="no-such-cow", results=[{"analyte_code": "SCC", "value": 1}]).status_code == 404
    assert _sample(client, sample_type="milk_animal", subject_id=LUNA, sampled_at=(_now() + timedelta(days=2)).isoformat(),
                   results=[{"analyte_code": "SCC", "value": 1}]).status_code == 422
    at = (_now() - timedelta(days=2)).isoformat()
    a = _sample(client, sample_type="milk_animal", subject_id=LUNA, sampled_at=at, reference="R-1", results=[{"analyte_code": "SCC", "value": 100}]).json()
    b = _sample(client, sample_type="milk_animal", subject_id=LUNA, sampled_at=at, reference="R-1", results=[{"analyte_code": "SCC", "value": 100}]).json()
    assert a["id"] == b["id"]
    from app.core.security import hash_password
    from app.domain import models

    db.add(models.Farm(id="farm-other", name="Other", country="Lebanon", region="North", timezone="Asia/Beirut", default_currency="USD"))
    db.add(models.User(id="user-other", farm_id="farm-other", name="Other Manager", email="m@other.farm", password_hash=hash_password("farmos123"),
                       role="manager", language="en"))
    db.commit()
    assert client.get(f"{API}/lab/samples", headers=auth_headers(client, "m@other.farm")).json() == []
    assert _sample(client, "m@other.farm", sample_type="milk_animal", subject_id=LUNA, results=[{"analyte_code": "SCC", "value": 1}]).status_code == 404
    limits = client.get(f"{API}/lab/analytes", headers=auth_headers(client)).json()["limits"]
    assert any(l["sample_type"] == "milk_tank" and l["analyte_code"] == "SCC" and l["above"] == 400000 for l in limits)
