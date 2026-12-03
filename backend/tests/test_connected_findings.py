"""The findings about one animal are one situation (W13, Today's Priorities).

    Luna's milk dropped a third and her milk tested high in somatic cells:
    two items about her → each is marked with one situation, led by the most
    urgent, its summary naming the other finding; the milk drop says what it
    costs a day at the last milk sale price → "done" on the situation records
    done on each finding (each keeps its own outcome) → a critical finding in
    a situation: it cannot be dismissed as a whole → an animal with one
    finding is not a situation
"""
from __future__ import annotations

from sqlalchemy import select

from app.domain import command_models as cm
from tests.conftest import auth_headers
from tests.test_milk_investigation import LUNA, _at, _fresh, _milk

API = "/api/v1"


def _items(client):
    return client.get(f"{API}/priorities", headers=auth_headers(client), params={"limit": 500}).json()["priorities"]


def _drop(db):
    _fresh(db, LUNA)
    _milk(db, LUNA, {d: (12.0, 12.0) for d in range(4, 18)})
    _milk(db, LUNA, {d: (8.0, 8.0) for d in range(1, 4)})


def _sample(client, db, results):
    r = client.post(f"{API}/lab/samples", headers=auth_headers(client),
                    json={"sample_type": "milk_animal", "subject_id": LUNA, "sampled_at": _at(db, 1, 8).isoformat(), "results": results})
    assert r.status_code == 201, r.text


def test_her_findings_are_one_situation_with_what_the_drop_costs(client, db_session):
    db, _ = db_session
    _drop(db)
    sale = client.post(f"{API}/production/milk-sales", headers=auth_headers(client),
                       json={"liters": 5, "price_per_liter": 0.55, "buyer_name": "Dairy"})
    assert sale.status_code == 201, sale.text
    _sample(client, db, [{"analyte_code": "SCC", "value": 900000}])

    feed = _items(client)
    drop = next(i for i in feed if i["source_type"] == "milk_drop" and i["entity_id"] == LUNA)
    lab = next(i for i in feed if i["source_type"] == "lab_result" and i["entity_id"] == LUNA)
    # What the drop costs: 8 L a day less (24 → 16) at the last sale price.
    assert drop["metadata"]["impact"]["litres_per_day"] == 8.0 and drop["metadata"]["impact"]["value_per_day"] == 4.4
    assert "About 8 L a day less, 4.40 USD a day at the last milk price" in drop["description"]
    s = drop["metadata"]["situation"]
    assert s == lab["metadata"]["situation"]
    assert s["id"] == f"animal_findings:{LUNA}" and s["size"] == 2
    assert {r["id"] for r in s["related"]} == {drop["id"], lab["id"]}
    assert s["summary"].startswith("Her milk drop may be connected to: ") and lab["title"] in s["summary"]
    assert s["impact"]["value_per_day"] == 4.4

    r = client.post(f"{API}/priorities/{s['id']}/actions", headers=auth_headers(client), json={"action": "done", "note": "Checked her udder"})
    assert r.status_code == 201, r.text
    assert sorted(r.json()["items"]) == sorted([drop["id"], lab["id"]])
    done = {a.item_key for a in db.scalars(select(cm.PriorityAction).where(cm.PriorityAction.action == "done"))}
    assert {drop["id"], lab["id"]} <= done
    assert not [i for i in _items(client) if i["entity_id"] == LUNA and i["kind"] == "alert"]  # each one done, each hidden


def test_a_critical_finding_keeps_the_situation_from_being_dismissed(client, db_session):
    db, _ = db_session
    _drop(db)
    _sample(client, db, [{"analyte_code": "RESIDUE", "qualitative": "positive"}])
    s = next(i for i in _items(client) if i["source_type"] == "milk_drop" and i["entity_id"] == LUNA)["metadata"]["situation"]
    assert any(r["priority"] == "critical" for r in s["related"])
    r = client.post(f"{API}/priorities/{s['id']}/actions", headers=auth_headers(client), json={"action": "dismissed", "note": "Not now"})
    assert r.status_code == 422 and "critical" in r.json()["detail"]


def test_one_finding_is_not_a_situation(client, db_session):
    db, _ = db_session
    _drop(db)
    drop = next(i for i in _items(client) if i["source_type"] == "milk_drop" and i["entity_id"] == LUNA)
    others = [i for i in _items(client) if i["entity_type"] == "animal" and i["entity_id"] == LUNA and i["kind"] == "alert"]
    if len(others) == 1:
        assert "situation" not in drop["metadata"]
    unknown = client.post(f"{API}/priorities/animal_findings:cow-none/actions", headers=auth_headers(client), json={"action": "done"})
    assert unknown.status_code == 404
