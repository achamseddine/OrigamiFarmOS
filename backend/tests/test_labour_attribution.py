"""Labour cost attribution (vision gap W10).

    Karim, $40 a day, present 8 h yesterday: 3 h on the dairy herd, 2 h on a
    greenhouse crop cycle, 1 h on a tractor work order
    → the six hours land on those three pieces of work at $5 an hour ($40 ÷
      8 h): $15, $10, $5; two hours and $10 unallocated
    → cow profitability takes the $15 (÷ the herd's cows that day) and the
      staff wage typed as an expense is not added again — a contractor's
      labour expense still is
    → the crop cycle's margin and the work order show their share
    → every line names the person, the rate and the work record
    → a resend is one entry; the same work twice is refused; a correction is a
      void with its reason; more hours on work than at work is flagged
    → a missing rate is unpriced, never zero; permissions
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import select

from app.domain import crop_models as cpm
from app.domain import livestock_models as lm
from app.domain import maintenance_models as mm
from app.domain import models
from app.domain import platform_models as plm
from app.services import labour_attribution_service as la
from tests.conftest import auth_headers

API = "/api/v1"
KARIM = "user-worker-1"
LAYLA = "user-vet-1"
HERD = "grp-dairy-herd"
TZ = ZoneInfo("Asia/Beirut")
KARIM_EMAIL = "karim.worker@origami.farm"


def _today() -> date:
    return datetime.now(TZ).date()


def _setup(client, db):
    """Karim's $40 day rate; the herd's members since well before; a crop
    cycle and an open tractor work order."""
    h = auth_headers(client)
    start = (_today() - timedelta(days=60)).isoformat()
    assert client.post(f"{API}/employees/{KARIM}/pay-rates", headers=h,
                       json={"basis": "daily", "amount": 40, "currency": "USD", "valid_from": start}).status_code == 201
    for m in db.scalars(select(lm.AnimalGroupMembership).where(lm.AnimalGroupMembership.animal_group_id == HERD)):
        m.valid_from = datetime.now(timezone.utc) - timedelta(days=90)
    cycle = db.scalar(select(models.CropPlanting).where(models.CropPlanting.status == "active"))
    asset = plm.FarmAsset(farm_id=cycle.farm_id, code="TR-1", name="Tractor", asset_type="tractor")
    db.add(asset)
    db.flush()
    wo = mm.MaintenanceWorkOrder(farm_id=cycle.farm_id, asset_id=asset.id, work_order_no="WO-T1", work_type="repair", status="open")
    db.add(wo)
    db.commit()
    return h, cycle, wo


def _work(client, h, **body):
    return client.post(f"{API}/work-time", headers=h, json=body)


def test_eight_hours_three_pieces_of_work(client, db_session):
    db, _ = db_session
    h, cycle, wo = _setup(client, db)
    day = (_today() - timedelta(days=1)).isoformat()
    assert client.post(f"{API}/attendance", headers=h, json={"user_id": KARIM, "work_date": day, "status": "present", "hours": 8}).status_code == 201
    for target_type, target_id, hours, task in (("group", HERD, 3, "milking"), ("crop_cycle", cycle.id, 2, "crop_care"),
                                                ("work_order", wo.id, 1, "repair")):
        r = _work(client, h, user_id=KARIM, work_date=day, hours=hours, target_type=target_type, target_id=target_id, task=task)
        assert r.status_code == 201, r.text
    # A staff wage typed as an expense, and a contractor's labour for the dairy.
    when = datetime.combine(_today() - timedelta(days=1), datetime.min.time(), tzinfo=TZ).replace(hour=15).isoformat()
    for body in ({"category": "labor", "amount": 40, "description": "Karim's day", "activity": "dairy"},
                 {"category": "labor", "amount": 7, "description": "Hoof trimmer", "supplier_name": "Trim Co", "activity": "dairy"}):
        assert client.post(f"{API}/finance/expenses", headers=h, json={**body, "payment_status": "paid", "incurred_at": when}).status_code == 201

    sheet = client.get(f"{API}/work-time/day", headers=h, params={"day": day}).json()
    karim = next(p for p in sheet["people"] if p["user_id"] == KARIM)
    assert (karim["hours_at_work"], karim["hours_on_work"], karim["hours_unallocated"]) == (8, 6, 2)
    assert {w["target_label"] for w in karim["work"]} >= {"WO-T1"}

    rep = client.get(f"{API}/labour/attribution", headers=h, params={"start": day, "end": day}).json()
    mine = [x for x in rep["lines"] if x["user_id"] == KARIM]
    costs = {x["target_type"]: x["cost"] for x in mine}
    assert costs == {"group": 15.0, "crop_cycle": 10.0, "work_order": 5.0}
    line = next(x for x in mine if x["target_type"] == "group")
    assert line["rate"]["basis"] == "daily" and line["rate"]["amount"] == 40 and line["basis"] == "daily"
    assert line["source_type"] == "work_time" and line["source_id"] and line["name"] == "Karim Youssef"
    person = next(p for p in rep["people"] if p["user_id"] == KARIM)
    assert (person["hours_unallocated"], person["allocated_cost"], person["unallocated_cost"]) == (2, 30.0, 10.0)
    assert rep["cost_centres"]["dairy"] == 15.0 and rep["cost_centres"]["crops"] == 10.0 and rep["cost_centres"]["maintenance"] == 5.0
    assert all(t["complete"] for t in rep["targets"])

    # Cow profitability: $15 shared by the herd, the $7 contractor shared by
    # days in milk, Karim's $40 typed as an expense not added again.
    prof = client.get(f"{API}/reports/profitability", headers=h, params={"start": day, "end": _today().isoformat()}).json()
    lab = prof["reconciliation"]["labour"]
    assert lab["basis"] == "attributed" and lab["attributed_to_groups"] == 15.0 and lab["staff_wage_expenses_not_added"] >= 40.0  # the seed has staff wages too
    assert lab["attributed_elsewhere"] == 15.0 and lab["complete"] is True
    assert abs(sum(a["labour_cost"] for a in prof["animals"]) - 22.0) < 0.05

    margin = client.get(f"{API}/crop-plantings/{cycle.id}/margin", headers=h).json()
    assert margin["labour_attribution"]["priced_at_rates"] == 10.0 and margin["labour_attribution"]["work_time_hours"] == 2
    assert la.target_labour(db, cycle.farm_id, "work_order", wo.id)["computed_cost"] == 5.0


def test_retries_duplicates_corrections_and_overallocation(client, db_session):
    db, _ = db_session
    h, cycle, wo = _setup(client, db)
    day = (_today() - timedelta(days=1)).isoformat()
    assert client.post(f"{API}/attendance", headers=h, json={"user_id": KARIM, "work_date": day, "status": "present", "hours": 8}).status_code == 201
    body = {"user_id": KARIM, "work_date": day, "hours": 3, "target_type": "group", "target_id": HERD, "task": "milking", "client_ref": "tab-1"}
    first = _work(client, h, **body)
    assert first.status_code == 201
    again = _work(client, h, **body)  # the tablet's retry
    assert again.status_code == 200 and again.json()["id"] == first.json()["id"]
    same = _work(client, h, **{**body, "client_ref": None})  # the same work and hours, sent again
    assert same.status_code == 200 and same.json()["id"] == first.json()["id"]
    other = _work(client, h, **{**body, "client_ref": "tab-2", "hours": 4})
    assert other.status_code == 409 and "void it" in other.json()["detail"]
    # Hours already on a crop operation are not added again.
    db.add(cpm.FieldOperation(farm_id=cycle.farm_id, crop_planting_id=cycle.id, field_id=cycle.field_id, operation_type="weeding",
                              completed_at=datetime.combine(_today() - timedelta(days=1), datetime.min.time(), tzinfo=TZ).replace(hour=10),
                              labour_hours=2, performed_by=KARIM, status="completed"))
    db.commit()
    twice = _work(client, h, user_id=KARIM, work_date=day, hours=2, target_type="crop_cycle", target_id=cycle.id)
    assert twice.status_code == 409 and "crop operation" in twice.json()["detail"]
    # No future days, no zero hours, an unknown target.
    assert _work(client, h, **{**body, "client_ref": None, "work_date": (_today() + timedelta(days=1)).isoformat()}).status_code == 422
    assert _work(client, h, **{**body, "client_ref": None, "hours": 0}).status_code == 422
    assert _work(client, h, user_id=KARIM, work_date=day, hours=1, target_type="group", target_id="nope").status_code == 404

    # A correction: voided with its reason, then recorded again.
    entry = first.json()["id"]
    assert client.post(f"{API}/work-time/{entry}/void", headers=h, json={"reason": " "}).status_code == 422
    assert client.post(f"{API}/work-time/{entry}/void", headers=h, json={"reason": "It was 4 hours"}).status_code == 200
    fixed = _work(client, h, **{**body, "client_ref": "tab-3", "hours": 4})
    assert fixed.status_code == 201
    # 4 h herd + 2 h crop operation + 3 h activity = 9 h on work, 8 h at work.
    assert _work(client, h, user_id=KARIM, work_date=day, hours=3, target_type="activity", target_id="general").status_code == 201
    rep = client.get(f"{API}/labour/attribution", headers=h, params={"start": day, "end": day}).json()
    assert any(f["kind"] == "overallocated" and f["user_id"] == KARIM for f in rep["flags"])
    karim = [x for x in rep["lines"] if x["user_id"] == KARIM]
    assert sum(x["hours"] for x in karim) == 9
    # The day's $40 is spread over the 9 h on work, never more than the day.
    assert abs(sum(x["cost"] for x in karim) - 40.0) < 0.05
    assert next(x for x in karim if x["target_type"] == "group")["cost"] == round(40 * 4 / 9, 2)
    titles = [p["title"] for p in client.get(f"{API}/priorities", headers=h, params={"limit": 500}).json()["priorities"]]
    assert any("on work but 8 h at work" in t for t in titles)


def test_missing_rate_and_permissions(client, db_session):
    db, _ = db_session
    h, _cycle, _wo = _setup(client, db)
    day = (_today() - timedelta(days=1)).isoformat()
    assert client.post(f"{API}/attendance", headers=h, json={"user_id": LAYLA, "work_date": day, "status": "present", "hours": 6}).status_code == 201
    assert _work(client, h, user_id=LAYLA, work_date=day, hours=2, target_type="group", target_id=HERD, task="health_care").status_code == 201
    rep = client.get(f"{API}/labour/attribution", headers=h, params={"start": day, "end": day}).json()
    layla = next(x for x in rep["lines"] if x["user_id"] == LAYLA)
    assert layla["cost"] is None and layla["unpriced_reason"] == "no_rate"
    herd = next(t for t in rep["targets"] if t["target_id"] == HERD)
    assert herd["complete"] is False and herd["unpriced_hours"] == 2
    prof = client.get(f"{API}/reports/profitability", headers=h, params={"start": day, "end": day}).json()
    assert prof["reconciliation"]["labour"]["unpriced_hours"] == 2 and prof["reconciliation"]["labour"]["complete"] is False

    # A worker records their own time, not someone else's, and corrects only their own.
    k = auth_headers(client, KARIM_EMAIL)
    own = _work(client, k, work_date=day, hours=1, target_type="activity", target_id="dairy", task="cleaning")
    assert own.status_code == 201 and own.json()["user_id"] == KARIM
    assert _work(client, k, user_id=LAYLA, work_date=day, hours=1, target_type="activity", target_id="dairy").status_code == 403
    layla_entry = next(x for x in rep["lines"] if x["user_id"] == LAYLA)["source_id"]
    assert client.post(f"{API}/work-time/{layla_entry}/void", headers=k, json={"reason": "no"}).status_code == 403
    assert client.post(f"{API}/work-time/{own.json()['id']}/void", headers=k, json={"reason": "Wrong day"}).status_code == 200
    assert client.get(f"{API}/labour/attribution", headers=k).status_code == 403
    assert client.get(f"{API}/work-time/day", headers=k).status_code == 403
    assert client.get(f"{API}/me/work-time", headers=k, params={"day": day}).status_code == 200
    targets = client.get(f"{API}/work-time/targets", headers=k).json()
    assert any(g["id"] == HERD for g in targets["groups"]) and "dairy" in targets["activities"]
    # Employees view without the pay right: hours, no money.
    db.add(models.UserModulePermission(farm_id=_cycle.farm_id, user_id=LAYLA, module_code="employees", can_view=True))
    db.commit()
    plain = client.get(f"{API}/labour/attribution", headers=auth_headers(client, "layla.vet@origami.farm"), params={"start": day, "end": day}).json()
    assert plain["with_money"] is False and "cost" not in plain["lines"][0] and "cost_centres" not in plain


def test_labour_well_above_the_week_before(client, db_session):
    db, _ = db_session
    h, _cycle, _wo = _setup(client, db)
    t = _today()
    for n, hours in ((9, 2), (2, 6), (1, 6)):  # one day the week before, two days this week
        d = (t - timedelta(days=n)).isoformat()
        assert client.post(f"{API}/attendance", headers=h, json={"user_id": KARIM, "work_date": d, "status": "present", "hours": 8}).status_code == 201
        assert _work(client, h, user_id=KARIM, work_date=d, hours=hours, target_type="group", target_id=HERD).status_code == 201
    rep = client.get(f"{API}/labour/attribution", headers=h,
                     params={"start": (t - timedelta(days=7)).isoformat(), "end": (t - timedelta(days=1)).isoformat()}).json()
    high = next(f for f in rep["flags"] if f["kind"] == "high_cost")
    assert high["evidence"]["cost"] == 60.0 and high["evidence"]["baseline_cost"] == 10.0 and "More hours" in high["action"]


def test_my_work_suggestions_and_dairy_labour_per_litre(client, db_session):
    """W11: a worker's own day suggests the work they are responsible for, and
    they put their own time on it; dairy labour per litre milked, against the
    period before, partial while a dairy hour is unpriced."""
    db, _ = db_session
    h, cycle, wo = _setup(client, db)
    farm_id = cycle.farm_id
    for r in db.scalars(select(models.WorkResponsibility).where(models.WorkResponsibility.user_id == KARIM)):
        r.status = "ended"
    db.add_all([
        models.WorkResponsibility(farm_id=farm_id, user_id=KARIM, scope_type="group", scope_id=HERD, duties=["milking", "feeding", "observation"]),
        models.WorkResponsibility(farm_id=farm_id, user_id=KARIM, scope_type="field", scope_id=cycle.field_id, duties=["crop_care"]),
        models.WorkResponsibility(farm_id=farm_id, user_id=KARIM, scope_type="species", scope_id="layer_hen", duties=["egg_collection"]),
    ])
    db.commit()
    k = auth_headers(client, KARIM_EMAIL)
    mine = client.get(f"{API}/me/work-time", headers=k).json()
    got = {(s["target_type"], s["target_id"]): s for s in mine["suggested"]}
    assert got[("group", HERD)]["tasks"] == ["milking", "feeding"]  # observation is not a task
    assert got[("crop_cycle", cycle.id)]["tasks"] == ["crop_care"] and got[("crop_cycle", cycle.id)]["label"]
    assert ("activity", "poultry") in got
    assert [p["user_id"] for p in mine["people"]] == [KARIM]

    # Karim puts his own time on the herd; 8 h at work at $40 a day.
    day = _today() - timedelta(days=1)
    assert client.post(f"{API}/attendance", headers=h, json={"user_id": KARIM, "work_date": day.isoformat(), "status": "present", "hours": 8}).status_code == 201
    r = _work(client, k, work_date=day.isoformat(), hours=4, target_type="group", target_id=HERD, task="milking", client_ref="mine-1")
    assert r.status_code == 201 and r.json()["user_id"] == KARIM
    # 200 L milked that day on the farm's own clock.
    members = [m.animal_id for m in db.scalars(select(lm.AnimalGroupMembership).where(lm.AnimalGroupMembership.animal_group_id == HERD))]
    noon = datetime.combine(day, datetime.min.time(), tzinfo=TZ).replace(hour=12)
    db.query(models.MilkRecord).filter(models.MilkRecord.recorded_at >= noon - timedelta(hours=12),
                                       models.MilkRecord.recorded_at < noon + timedelta(hours=12)).delete()
    db.add_all([models.MilkRecord(animal_id=a, session="AM", liters=200 / len(members), destination="tank", recorded_at=noon) for a in members])
    db.commit()
    rep = client.get(f"{API}/labour/attribution", headers=h, params={"start": day.isoformat(), "end": day.isoformat()}).json()
    pl = rep["dairy_per_litre"]
    assert pl["cost"] == 20.0 and abs(pl["litres"] - 200) < 0.5 and pl["per_litre"] == 0.1 and pl["complete"] is True
    assert pl["baseline_per_litre"] is None  # no dairy work the day before

    # Without the Employees approval or Finance right, no money and no per-litre.
    bare = client.get(f"{API}/labour/attribution", headers=k, params={"start": day.isoformat(), "end": day.isoformat()})
    assert bare.status_code in (200, 403)
    if bare.status_code == 200:
        assert "dairy_per_litre" not in bare.json()
