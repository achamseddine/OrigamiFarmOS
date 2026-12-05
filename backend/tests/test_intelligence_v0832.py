"""v0.8.32 Track B: crops, buying, money and the chains across them.

Every insight is read in a read-only session, cites records of this farm, has fixed Arabic wording, and orders,
moves, pays or changes nothing.
"""
from __future__ import annotations

import pytest

from tests.conftest import auth_headers

API = "/api/v1"


@pytest.mark.parametrize("what", ["crops", "supply", "finance"])
def test_context_endpoints_answer_on_the_seed_farm(client, what):
    r = client.get(f"{API}/intelligence/context/{what}", headers=auth_headers(client))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["audience"] == "manager"
    for i in body["insights"]:
        assert i["i18n"]["ar"]["title"] and i["i18n"]["ar"]["summary"], (i["title"], i["summary"])
        for f in i["facts"]:
            assert f["verified"] in ("records", "recounted", "derived", "none"), f


def test_workspace_includes_track_b(client):
    r = client.get(f"{API}/intelligence/insights", headers=auth_headers(client))
    assert r.status_code == 200, r.text
    domains = {i["domain"] for i in r.json()["insights"]}
    assert {"supply", "finance"} <= domains, domains


def test_refresh_stores_track_b_suggestions_with_workflows(client, db_session):
    from app.domain import intelligence_models as im
    from sqlalchemy import select

    h = auth_headers(client)
    r = client.post(f"{API}/intelligence/suggestions/refresh", headers=h)
    assert r.status_code == 200, r.text
    first = r.json()
    rows = client.get(f"{API}/intelligence/suggestions?status=open", headers=h).json()["suggestions"]
    kinds = {s["kind"] for s in rows}
    assert "purchase_review" in kinds, kinds
    for s in rows:
        assert s["writes"] == "none" and s["workflow"] and s["expected_outcome"] and s["follow_up_days"] >= 1
        assert "related" in s and "responsible_person" in s
    # A second refresh with nothing changed creates nothing new.
    again = client.post(f"{API}/intelligence/suggestions/refresh", headers=h).json()
    assert again["created"] == 0 and again["reopened"] == 0, (first, again)
    session, _ = db_session
    keys = [(s.kind, s.subject_type, s.subject_id) for s in session.scalars(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.status == "open"))]
    assert len(keys) == len(set(keys))


# ---------------------------------------------------------------- scenarios
from datetime import timedelta  # noqa: E402

from sqlalchemy import select  # noqa: E402

from app.domain import intelligence_models as im  # noqa: E402
from app.domain import models  # noqa: E402
from app.domain import procurement_models as prm  # noqa: E402
from app.intelligence import chains, crops, money, suggestions, supply, templates  # noqa: E402
from app.intelligence.readonly import read_only_session  # noqa: E402
from app.intelligence.verify import verify  # noqa: E402
from app.repositories.base import new_id, now  # noqa: E402
from app.services import suggestion_service  # noqa: E402
from tests.test_crop_performance import _cycle, tomatoes  # noqa: E402,F401 - the fixture
from tests.test_intelligence_readonly import _changed, _farm  # noqa: E402
from tests.test_intelligence_suggestions import _farm_records  # noqa: E402 - every table but the suggestions' own
from tests.test_intelligence_track_b_v0831 import CLOVER, LUNA, herd_drop  # noqa: E402,F401 - the fixture

FARM = "farm-origami"
OUTSIDE_BENCHMARK = ("national average", "typical yield", "industry", "recommended rate", "should yield")


def _arabic_everywhere(items):
    for i in items:
        ar = templates.arabic(i.title, i.summary)
        assert ar["title"] and ar["summary"], (i.title, i.summary)


def _decide(client, sid, action="accept"):
    s = client.get(f"{API}/intelligence/suggestions/{sid}", headers=auth_headers(client)).json()
    return client.post(f"{API}/intelligence/suggestions/{sid}/decision", headers=auth_headers(client),
                       json={"action": action, "expected_version": s["version"], "client_ref": f"ref-{sid[:12]}-{action}"})


def test_a_weak_crop_cycle_is_found_compared_within_the_farm_and_owned(client, db_session, tomatoes):
    db, _ = db_session
    _cycle(client, tomatoes, harvest=1200, waste=60, sold=1100, price=1.0, fert_kg=40)
    _cycle(client, tomatoes, harvest=1100, waste=50, sold=1000, price=1.0, fert_kg=40)
    weak = _cycle(client, tomatoes, harvest=600, waste=150, sold=440, price=1.0, fert_kg=60)
    db.add(models.WorkResponsibility(id=new_id(), farm_id=FARM, user_id="user-worker-1", scope_type="field", scope_id=tomatoes["field"]["id"],
                                     duties=["crop_care", "harvest"], status="active", valid_from=now() - timedelta(days=30)))
    db.commit()
    with read_only_session(db.get_bind()) as ro:
        items = verify(ro, FARM, crops.insights(ro, FARM))
    _arabic_everywhere(items)
    by = {i.key: i for i in items}
    under = by["crops.cycles.under"]
    assert under.title == "1 crop cycle(s) below comparable cycles"
    text = " ".join(f.statement for f in under.facts).lower()
    assert "median" in text and not any(w in text for w in OUTSIDE_BENCHMARK)
    assert all(f.quality in ("verified", "provisional") for f in under.facts)
    assert by["crops.cycles.efficiency"].title == "Crop cycles: yield, cost and water per m²"
    eff = " ".join(f.statement for f in by["crops.cycles.efficiency"].facts)
    assert "USD/m²" in eff and "kg/m²" in eff and "water not recorded" in eff  # no irrigation recorded is not zero water
    # The suggestion: the cycle's own workflow, the field's carer named, no irrigation or fertiliser change.
    client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client))
    before = _farm_records(db)
    rows = client.get(f"{API}/intelligence/suggestions", headers=auth_headers(client)).json()["suggestions"]
    s = next(x for x in rows if x["kind"] == "crop_cycle_review")
    assert s["subject_id"] == weak["id"] and s["workflow"]["entity_type"] == "crop_planting" and s["workflow"]["entity_id"] == weak["id"]
    assert s["responsible_person"] and s["responsible_person"]["user_id"] == "user-worker-1"
    assert "Origami changes none" in s["proposed_action"] and s["baseline"]["metric"] == "crop_margin_per_m2"
    r = _decide(client, s["id"])
    assert r.status_code == 200, r.text
    assert r.json()["handoff"]["workflow"]["entity_id"] == weak["id"]
    assert _changed(before, _farm_records(db)) == []  # accepting changed no farm record


def test_the_weak_cycle_follow_up_is_measured_from_the_records(client, db_session, tomatoes):
    db, _ = db_session
    _cycle(client, tomatoes, harvest=1200, waste=60, sold=1100, price=1.0, fert_kg=40)
    _cycle(client, tomatoes, harvest=1100, waste=50, sold=1000, price=1.0, fert_kg=40)
    _cycle(client, tomatoes, harvest=600, waste=150, sold=440, price=1.0, fert_kg=60)
    client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client))
    s = next(x for x in client.get(f"{API}/intelligence/suggestions", headers=auth_headers(client)).json()["suggestions"]
             if x["kind"] == "crop_cycle_review")
    assert _decide(client, s["id"]).status_code == 200
    row = db.get(im.IntelligenceSuggestion, s["id"])
    db.refresh(row)
    row.follow_up_at = now() - timedelta(minutes=1)
    db.commit()
    suggestion_service.measure_due(db, FARM)
    db.commit()
    db.refresh(row)
    assert row.status == "closed" and row.outcome == "not_improved"  # still below its comparable cycles
    assert row.outcome_detail["verdict"] == "under"


def test_a_contaminated_lot_is_one_investigation_from_lot_to_milk(client, herd_drop):
    db, _old, _new, lot = herd_drop
    with read_only_session(db.get_bind()) as ro:
        items = verify(ro, FARM, chains.lot_insights(ro, FARM))
    _arabic_everywhere(items)
    ins = next(i for i in items if i.key == f"chain.lot.{lot.id}")
    assert ins.severity == "act"
    text = " ".join(f.statement for f in ins.facts)
    assert "NEW-7" in text and "Aflatoxin B1" in text and "#9002" in text
    assert "Luna" in text and "Clover" in text and "Bella" not in text.split("Fed (the lot or its mixes) to:")[1].split(".")[0]
    assert "fell for" in text and "not shown to have caused" in text
    assert all("quarantin" not in a["text"].lower() or "nothing" in a["text"].lower() for a in ins.actions)
    # Suggestions: one investigation for the lot; the cows' milk drops and the herd finding are its related findings.
    client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client))
    rows = client.get(f"{API}/intelligence/suggestions", headers=auth_headers(client)).json()["suggestions"]
    lead = [x for x in rows if x["root_key"] == f"feed_lot:{lot.id}" and x["kind"] == "lot_exposure_check"]
    assert len(lead) == 1
    related = {(r["kind"], r["subject_id"]) for r in lead[0]["related"]}
    assert ("milk_drop_check", LUNA) in related and ("milk_drop_check", CLOVER) in related
    assert not [x for x in rows if x["kind"] == "milk_drop_check" and x["subject_id"] in (LUNA, CLOVER)]  # folded, not repeated
    assert lead[0]["baseline"]["metric"] == "lot_not_fed"


def _fertiliser(db, *, qty=20.0, reorder=50.0, last_paid=2.0, quote=1.5, lead=5):
    sup = db.scalar(select(models.Supplier).where(models.Supplier.farm_id == FARM, models.Supplier.name == "NutriPlus"))
    item = models.InventoryItem(id=new_id(), farm_id=FARM, name="Calcium nitrate", category="fertilizer", unit="kg", current_qty=qty,
                                unit_cost=last_paid, reorder_level=reorder)
    db.add(item)
    db.flush()
    t = now()
    db.add(models.InventoryTransaction(id=new_id(), item_id=item.id, direction="in", quantity=200, unit_cost=last_paid, reason="purchase",
                                       created_at=t - timedelta(days=40)))
    for d in range(1, 30, 3):
        db.add(models.InventoryTransaction(id=new_id(), item_id=item.id, direction="out", quantity=6, reason="crop_operation",
                                           created_at=t - timedelta(days=d)))
    db.add(prm.SupplierItem(id=new_id(), farm_id=FARM, supplier_id=sup.id, inventory_item_id=item.id, purchase_uom="kg",
                            standard_lead_time_days=lead, unit_price=quote, currency="USD", status="active", price_updated_at=t))
    db.commit()
    return item, sup


def test_a_short_farm_input_gets_a_priced_purchase_suggestion_that_orders_nothing(client, db_session):
    db, _ = db_session
    item, sup = _fertiliser(db)
    with read_only_session(db.get_bind()) as ro:
        rows = supply.rows(ro, FARM, ("input",))
        items = verify(ro, FARM, supply.insights(ro, FARM, ("input",), rows))
    _arabic_everywhere(items)
    row = next(r for r in rows if r["item_id"] == item.id)
    assert row["status"] in ("short", "low") and row["recommended"]["supplier_id"] == sup.id
    assert row["workflow"]["action"] == "request_purchase" and row["workflow"]["prefill"]["inventory_item_id"] == item.id
    by = {i.key: i for i in items}
    assert "Calcium nitrate" in " ".join(f.statement for f in by["supply.shortages"].facts)
    assert by["supply.cash"].title.startswith("About ") and "not money spent" in by["supply.cash"].summary
    assert "Calcium nitrate" in " ".join(f.statement for f in by["supply.savings"].facts)  # paid 2.00, quoted 1.50
    client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client))
    before = _farm_records(db)
    rows = client.get(f"{API}/intelligence/suggestions", headers=auth_headers(client)).json()["suggestions"]
    s = next(x for x in rows if x["subject_id"] == item.id and x["kind"] == "purchase_review")
    assert {r["kind"] for r in s["related"]} >= {"supplier_saving"}  # one suggestion for the item, the saving related
    assert s["impact"]["expected_cost_usd"] and "orders nothing" in s["proposed_action"]
    r = _decide(client, s["id"])
    assert r.status_code == 200 and r.json()["handoff"]["workflow"]["action"] == "request_purchase"
    assert _changed(before, _farm_records(db)) == []  # no requisition, order, stock movement or payment
    assert db.scalar(select(prm.PurchaseRequisition).where(prm.PurchaseRequisition.farm_id == FARM,
                                                           prm.PurchaseRequisition.created_at >= now() - timedelta(minutes=5))) is None


def _month_start(d):
    return d.replace(day=1)


def test_finance_keeps_gross_contribution_and_net_apart_and_flags_a_cost_line(client, db_session):
    db, _ = db_session
    from app.services import farm_time

    today = farm_time.today(db, FARM)
    first = _month_start(today)
    for back, amount in ((4, 100.0), (3, 110.0), (2, 90.0), (1, 400.0)):
        m = first
        for _ in range(back):
            m = _month_start(m - timedelta(days=1))
        when = m + timedelta(days=9)
        r = client.post(f"{API}/finance/expenses", headers=auth_headers(client), json={
            "category": "fuel", "amount": amount, "currency": "USD", "incurred_at": f"{when.isoformat()}T10:00:00Z", "description": f"diesel {when}",
            "confirm_duplicate": True})
        assert r.status_code in (200, 201), r.text
    with read_only_session(db.get_bind()) as ro:
        items = verify(ro, FARM, money.insights(ro, FARM))
    _arabic_everywhere(items)
    by = {i.key: i for i in items}
    margins = by["finance.margins"]
    net = next(f for f in margins.facts if f.statement.startswith("Net profit"))
    assert "gross margin" in " ".join(f.statement for f in margins.facts)
    assert "contribution margin" in " ".join(f.statement for f in margins.facts)
    assert net.quality == "provisional" and "PROVISIONAL" in net.statement  # labour is not posted on the seed farm
    odd = by["finance.anomalies"]
    assert any("400.00" in f.statement for f in odd.facts)
    client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client))
    rows = client.get(f"{API}/intelligence/suggestions", headers=auth_headers(client)).json()["suggestions"]
    kinds = {x["kind"] for x in rows}
    assert {"cost_line_check", "complete_cost_records"} <= kinds
    assert "posts no payroll" in next(x for x in rows if x["kind"] == "complete_cost_records")["proposed_action"]


def test_a_lapsed_suggestion_found_again_is_reopened_not_duplicated(client, db_session):
    db, _ = db_session
    item, _sup = _fertiliser(db)
    client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client))
    sid = db.scalar(select(im.IntelligenceSuggestion.id).where(im.IntelligenceSuggestion.subject_id == item.id,
                                                              im.IntelligenceSuggestion.kind == "purchase_review"))
    item.current_qty = 5000  # bought (outside Origami): the finding goes away
    db.commit()
    assert client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client)).json()["expired"] >= 1
    assert db.get(im.IntelligenceSuggestion, sid).status == "expired"
    item.current_qty = 10
    db.commit()
    out = client.post(f"{API}/intelligence/suggestions/refresh", headers=auth_headers(client)).json()
    assert out["reopened"] >= 1
    same = list(db.scalars(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.subject_id == item.id,
                                                                    im.IntelligenceSuggestion.kind == "purchase_review")))
    assert len(same) == 1 and same[0].id == sid and same[0].status == "open"
    events = [e["event"] for e in client.get(f"{API}/intelligence/suggestions/{sid}", headers=auth_headers(client)).json()["history"]]
    assert events[-2:] == ["expired", "reopened"]


def test_ask_routes_crops_buying_money_and_withholds_what_the_reader_cannot_see(db_session):
    from app.intelligence import ask

    db, _ = db_session
    routed = ask.route(db, FARM, "How are my greenhouse crops doing per m2?", None, None)
    assert "crops" in routed["topics"]
    assert "finance" in ask.route(db, FARM, "What was our net profit and margin last month?", None, None)["topics"]
    assert "crops" in ask.route(db, FARM, "كيف المحصول بالخيمة؟", None, None)["topics"]
    assert "finance" in ask.route(db, FARM, "قديش المصاريف والربح؟", None, None)["topics"]
    pm = {"ai_intelligence": {"view": True}, "agriculture": {"view": False}, "finance": {"view": False}}
    with read_only_session(db.get_bind()) as ro:
        out, withheld = ask.gather(ro, FARM, pm, {"topics": ["crops", "finance"], "animals": [], "treatment": False})
    assert out == [] and set(withheld) == {"agriculture", "finance"}


def test_context_endpoints_need_their_module(client):
    from tests.conftest import auth_headers as h

    # The worker has no finance access on the seed farm.
    r = client.get(f"{API}/intelligence/context/finance", headers=h(client, "karim.worker@origami.farm"))
    assert r.status_code == 403, r.text


def test_suggestion_drafts_are_read_in_a_read_only_session(db_session):
    db, _ = db_session
    _fertiliser(db)
    before = _farm(db)
    with read_only_session(db.get_bind()) as ro:
        made = suggestions.drafts(ro, FARM)
    assert made and _changed(before, _farm(db)) == []
    assert all(d.workflow for d in made)
    assert len({(d.kind, d.subject_type, d.subject_id) for d in made}) == len(made)
