"""Procurement and inventory intelligence (v0.8.32, Track B2). Read-only.

One reading of everything the farm buys, from the modules that own it — never a second stock figure:

    feed           the feed forecast (available after reservations and quarantine, against the programs' demand) and
                   its purchase proposals (what is on order, each supplier's quote, lead time and lot record)
    medicines      the pharmacy's eligible stock (expired, quarantined and reserved taken off) against the farm's
                   minimum / critical / target levels, and its consumption by administration
    farm inputs    seeds, fertiliser, plant treatments and supplies: the stock line against its reorder level and its
                   recorded use over the last 30 days

From those: what will run short, what buying it is expected to cost and from whom (cheapest quote that arrives in time,
passed over when that supplier's lots had recorded problems), where the last price paid is well above a current quote
(a saving to look at), consumption that jumped (an anomaly to check: a leak, a count error, or a real change), and the
cash these purchases will need. A purchase is never made here: a suggestion opens the ordinary purchase proposal,
pharmacy requisition or purchase request, which the manager approves as usual.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import models
from app.domain import pharmacy_models as pm
from app.feeding import uom
from app.intelligence.evidence import Fact, Insight, completeness, uncertainty
from app.repositories.base import now

USE_DAYS = 30            # recorded use over this window gives the daily rate
SPIKE_DAYS = 7           # the recent window an anomaly is read from
SPIKE_RATIO = 2.0        # recent daily use at least twice the usual
SPIKE_MIN_EVENTS = 2     # and on at least two movements: one large issue is not a trend
SAVING_PCT = 10.0        # last price paid above the cheapest current quote by more than this
COVER_MARGIN_DAYS = 7    # an input is short when its cover is less than its lead time and a week
NOT_INPUTS = ("produce", "feed", "medicine")


def _use(db: Session, item_id: str, start, end) -> tuple[float, int]:
    q = select(func.coalesce(func.sum(models.InventoryTransaction.quantity), 0.0), func.count(models.InventoryTransaction.id)).where(
        models.InventoryTransaction.item_id == item_id, models.InventoryTransaction.direction == "out",
        models.InventoryTransaction.created_at >= start, models.InventoryTransaction.created_at < end)
    total, n = db.execute(q).one()
    return float(total or 0.0), int(n or 0)


def _last_paid(db: Session, item_id: str) -> models.InventoryTransaction | None:
    return db.scalar(select(models.InventoryTransaction).where(
        models.InventoryTransaction.item_id == item_id, models.InventoryTransaction.direction == "in",
        models.InventoryTransaction.unit_cost.is_not(None), models.InventoryTransaction.unit_cost > 0)
        .order_by(models.InventoryTransaction.created_at.desc()).limit(1))


def _quotes(db: Session, farm_id: str, item_id: str) -> list[dict]:
    from app.services import purchase_orders_service as orders

    return orders.quotes_for(db, farm_id, item_id)


def _best_quote(quotes: list[dict], need: float, unit: str, cover_days: float | None) -> tuple[dict | None, str | None]:
    """The cheapest priced quote that arrives before the stock runs out; one with recorded lot problems is passed over
    for a clean one in time. Reuses the feed proposal's rule (procurement_proposal_service._recommend)."""
    from app.services.procurement_proposal_service import _recommend

    options = []
    for q in quotes:
        try:
            qty = uom.convert(need, unit, q["purchase_uom"]) if q["purchase_uom"] else need
        except Exception:  # noqa: BLE001 - a unit that cannot be compared is not offered
            continue
        if q["minimum_order_quantity"] and qty < q["minimum_order_quantity"]:
            qty = q["minimum_order_quantity"]
        price, lead = q["unit_price_usd"], q["standard_lead_time_days"]
        options.append({"supplier_id": q["supplier_id"], "supplier_name": q["supplier_name"], "quote_id": q["id"], "quantity": round(qty, 3),
                        "unit": q["purchase_uom"] or unit, "unit_price": q["unit_price"], "currency": q["currency"], "unit_price_usd": price,
                        "total_usd": round(price * qty, 2) if price is not None else None, "lead_time_days": lead,
                        "arrives_before_stockout": None if lead is None or cover_days is None else lead <= cover_days,
                        "quality": q["quality"], "last_delivery": q.get("last_delivery")})
    return _recommend(options)


def _saving(db: Session, item: models.InventoryItem, quotes: list[dict], daily_use: float | None) -> dict | None:
    last = _last_paid(db, item.id)
    priced = [q for q in quotes if q["unit_price_usd"] is not None]
    if last is None or not priced:
        return None
    best = None
    for q in priced:
        try:  # the quote's price per purchase unit, as a price per stock unit: 1 stock unit = k purchase units
            per_item_unit = q["unit_price_usd"] * uom.convert(1.0, item.unit, q["purchase_uom"]) if q["purchase_uom"] else q["unit_price_usd"]
        except Exception:  # noqa: BLE001 - a unit that cannot be compared is not a saving
            continue
        if best is None or per_item_unit < best[0]:
            best = (per_item_unit, q)
    if best is None or last.unit_cost <= best[0] * (1 + SAVING_PCT / 100):
        return None
    pct = (last.unit_cost - best[0]) / best[0] * 100
    monthly = daily_use * 30 if daily_use else None
    return {"last_paid": round(last.unit_cost, 4), "last_paid_at": last.created_at, "transaction_id": last.id, "cheapest": round(best[0], 4),
            "supplier_id": best[1]["supplier_id"], "supplier_name": best[1]["supplier_name"], "pct": round(pct, 1),
            "monthly_saving_usd": round((last.unit_cost - best[0]) * monthly, 2) if monthly else None, "unit": item.unit}


def _row(**kw) -> dict:
    base = {"kind": None, "item_id": None, "name": None, "unit": None, "available": None, "daily_use": None, "days_of_cover": None,
            "lead_time_days": None, "status": "ok", "need": 0.0, "on_order": 0.0, "recommended": None, "why": None, "records": [],
            "workflow": None, "demand_source": None, "reasons": []}
    base.update(kw)
    return base


def feed_rows(db: Session, farm_id: str) -> list[dict]:
    from app.services import feed_forecast_service as forecast
    from app.services import procurement_proposal_service as proposals

    props = {p["feed_product_id"]: p for p in proposals.proposals(db, farm_id)}
    out = []
    for r in forecast.cover_for_products(db, farm_id):
        product = db.get(fm.FeedProduct, r["feed_product_id"])
        p = props.get(r["feed_product_id"])
        short = r["status"] in ("stockout_risk", "below_minimum", "reorder")
        out.append(_row(kind="feed", item_id=product.inventory_item_id if product else None, product_id=r["feed_product_id"], name=r["name"],
                        unit=r["unit"], available=r["available"], daily_use=r["daily_demand"], days_of_cover=r["days_of_cover"],
                        lead_time_days=r["lead_time_days"], demand_source=r["demand_source"], reasons=r["reasons"],
                        status=("short" if r["status"] == "stockout_risk" else "low") if short and (p or {}).get("status") != "covered" else "ok",
                        need=(p or {}).get("quantity_to_order") or 0.0, on_order=((p or {}).get("on_order") or {}).get("quantity", 0.0),
                        recommended=(p or {}).get("recommended"), why=(p or {}).get("why"), proposal_status=(p or {}).get("status"),
                        records=[{"type": "feed_product", "id": r["feed_product_id"]},
                                 {"type": "inventory_ledger", "feed_product_id": r["feed_product_id"]}],
                        workflow={"route": f"/procurement/proposals/{r['feed_product_id']}", "label": "Open the purchase proposal",
                                  "entity_type": "feed_product", "entity_id": r["feed_product_id"], "action": "feed_proposal"}))
    return out


def medicine_rows(db: Session, farm_id: str) -> list[dict]:
    from app.services import pharmacy_service as ph

    out = []
    for product in db.scalars(select(pm.MedicineProduct).where(pm.MedicineProduct.farm_id == farm_id)):
        item = db.get(models.InventoryItem, product.inventory_item_id)
        if item is None:
            continue
        policy = ph.policy_for(db, product)
        stock = ph.stock_breakdown(db, product, persist=False)  # read-only: no lot status is refreshed on the row
        status = ph.stock_status(stock["eligible"], policy)
        daily = ph.average_daily_consumption(db, product)
        incoming = ph.confirmed_incoming(db, product)
        need = ph.recommended_reorder(product, policy, stock["eligible"], incoming)
        cover = round(stock["eligible"] / daily, 1) if daily else None
        alert = db.scalar(select(pm.PharmacyStockAlert).where(pm.PharmacyStockAlert.farm_id == farm_id,
                                                              pm.PharmacyStockAlert.inventory_item_id == product.inventory_item_id,
                                                              pm.PharmacyStockAlert.status != "resolved").limit(1))
        quotes = _quotes(db, farm_id, item.id) if status != "OK" and need > 0 else []
        best, why = _best_quote(quotes, need, item.unit, cover) if quotes else (None, None)
        out.append(_row(kind="medicine", item_id=item.id, name=item.name, unit=item.unit, available=round(stock["eligible"], 3),
                        daily_use=daily or None, days_of_cover=cover, lead_time_days=None, demand_source="administrations",
                        status={"OUT": "short", "CRITICAL": "short", "LOW": "low"}.get(status, "ok"), need=need, on_order=incoming,
                        recommended=best, why=why or ("No supplier has priced this medicine: record a quote to compare." if status != "OK" and need > 0 else None),
                        reasons=[f"pharmacy status {status}"] + ([f"{stock['expired']:g} {item.unit} expired"] if stock["expired"] else [])
                        + ([f"{stock['quarantined']:g} {item.unit} quarantined"] if stock["quarantined"] else []),
                        records=[{"type": "inventory_item", "id": item.id}],
                        workflow={"route": "/health/pharmacy", "label": "Open the pharmacy stock alert" if alert else "Open the medicine in the pharmacy",
                                  "entity_type": "pharmacy_stock_alert" if alert else "medicine_product",
                                  "entity_id": alert.id if alert else product.inventory_item_id, "action": "pharmacy_requisition"}))
    return out


def input_rows(db: Session, farm_id: str) -> list[dict]:
    """Seeds, fertiliser, plant treatments and supplies (not produce, feed or medicine)."""
    from app.services import crop_cycles_service as crops
    from app.services import procurement_service as procurement

    t = now()
    out = []
    for item in db.scalars(select(models.InventoryItem).where(models.InventoryItem.farm_id == farm_id).order_by(models.InventoryItem.name)):
        if (item.category or "").strip().lower() in NOT_INPUTS or not crops.is_crop_input(db, item):
            continue
        used, _n = _use(db, item.id, t - timedelta(days=USE_DAYS), t)
        daily = round(used / USE_DAYS, 4) if used else None
        available = float(item.current_qty or 0.0)
        cover = round(available / daily, 1) if daily else None
        incoming = procurement.incoming_quantity(db, farm_id, item.id, item.unit)
        quotes = _quotes(db, farm_id, item.id)
        lead = min((q["standard_lead_time_days"] for q in quotes if q["standard_lead_time_days"] is not None), default=None)
        below_level = bool(item.reorder_level) and available <= item.reorder_level
        runs_out = cover is not None and cover < (lead or 0) + COVER_MARGIN_DAYS
        short = (below_level or runs_out) and available + incoming <= max(item.reorder_level or 0, (daily or 0) * ((lead or 0) + COVER_MARGIN_DAYS))
        target = max((item.reorder_level or 0) * 2, (daily or 0) * ((lead or 0) + 30))
        need = round(max(target - available - incoming, 0.0), 3) if short else 0.0
        best, why = _best_quote(quotes, need, item.unit, cover) if short and need > 0 and quotes else (None, None)
        reasons = []
        if below_level:
            reasons.append(f"at or below its reorder level of {item.reorder_level:g} {item.unit}")
        if runs_out:
            reasons.append(f"{cover:g} day(s) of cover at the last {USE_DAYS} days' use" + (f", lead time {lead:g} d" if lead is not None else ""))
        out.append(_row(kind="input", item_id=item.id, name=item.name, unit=item.unit, available=round(available, 3), daily_use=daily,
                        days_of_cover=cover, lead_time_days=lead, demand_source=f"recorded use, last {USE_DAYS} days" if daily else None,
                        status=("short" if available <= 0 or (cover is not None and lead is not None and cover <= lead) else "low") if short else "ok",
                        need=need, on_order=incoming, recommended=best, quotes=quotes,
                        why=why or ("No supplier has priced this item: record a quote to compare." if short and need > 0 else None),
                        reasons=reasons, records=[{"type": "inventory_item", "id": item.id}],
                        workflow={"route": "/procurement/requisitions/new", "label": "Request this purchase", "entity_type": "inventory_item",
                                  "entity_id": item.id, "action": "request_purchase",
                                  "prefill": {"inventory_item_id": item.id, "item_name": item.name, "quantity": need, "unit": item.unit,
                                              "preferred_supplier_id": (best or {}).get("supplier_id"),
                                              "estimated_unit_price": (best or {}).get("unit_price_usd")}}))
    return out


KINDS = ("feed", "medicine", "input")


def _daily(x: float) -> float:
    """A daily use as people say it: whole units from 10 up, one decimal below, two under 1."""
    return round(x) if x >= 10 else round(x, 1) if x >= 1 else round(x, 2)


def rows(db: Session, farm_id: str, kinds: tuple[str, ...] = KINDS) -> list[dict]:
    """Every item the reader may see: feed (feed & nutrition), medicines (animal health), farm inputs (inventory)."""
    makers = {"feed": feed_rows, "medicine": medicine_rows, "input": input_rows}
    return [r for k in KINDS if k in kinds for r in makers[k](db, farm_id)]


def anomalies(db: Session, farm_id: str, all_rows: list[dict]) -> list[dict]:
    """Recent daily use at least twice the usual, on at least two movements."""
    t = now()
    out = []
    for r in all_rows:
        if not r["item_id"]:
            continue
        recent, n = _use(db, r["item_id"], t - timedelta(days=SPIKE_DAYS), t)
        before, m = _use(db, r["item_id"], t - timedelta(days=SPIKE_DAYS + 28), t - timedelta(days=SPIKE_DAYS))
        if n < SPIKE_MIN_EVENTS or m < SPIKE_MIN_EVENTS or before <= 0:
            continue
        rd, bd = recent / SPIKE_DAYS, before / 28
        if rd >= bd * SPIKE_RATIO:
            item = db.get(models.InventoryItem, r["item_id"])
            out.append({**r, "recent_daily": _daily(rd), "usual_daily": _daily(bd), "ratio": round(rd / bd, 1),
                        "unit": item.unit if item else r["unit"]})
    return out


def savings(db: Session, farm_id: str, all_rows: list[dict]) -> list[dict]:
    out = []
    for r in all_rows:
        if not r["item_id"]:
            continue
        item = db.get(models.InventoryItem, r["item_id"])
        s = _saving(db, item, r.get("quotes") or _quotes(db, farm_id, item.id), r["daily_use"]) if item else None
        if s:
            out.append({**r, "saving": s})
    return out


def _cost(r: dict) -> float | None:
    return (r["recommended"] or {}).get("total_usd")


def insights(db: Session, farm_id: str, kinds: tuple[str, ...] = KINDS, all_rows: list[dict] | None = None) -> list[Insight]:
    t = now()
    all_rows = rows(db, farm_id, kinds) if all_rows is None else all_rows
    out: list[Insight] = []
    short = [r for r in all_rows if r["status"] in ("short", "low")]
    known = [r for r in all_rows if r["daily_use"]]
    comp = completeness(len(all_rows), len(known), [f"no recorded use: {r['name']}" for r in all_rows if not r["daily_use"]], "items with a known use")
    if short:
        facts = []
        for r in sorted(short, key=lambda r: (r["status"] != "short", r["days_of_cover"] if r["days_of_cover"] is not None else 10**6)):
            cover = f"{r['days_of_cover']:g} day(s) of cover" if r["days_of_cover"] is not None else "use not known"
            buy = ""
            if r["recommended"]:
                b = r["recommended"]
                buy = (f"; buy {b['quantity']:g} {b['unit']} from {b['supplier_name']}"
                       + (f" for about {b['total_usd']:,.2f} USD" if b["total_usd"] is not None else "")
                       + (f", {b['lead_time_days']:g} d lead time" if b["lead_time_days"] is not None else ""))
            elif r["need"]:
                buy = f"; {r['need']:g} {r['unit']} to buy, no priced quote"
            facts.append(Fact(f"{r['name']} ({r['kind']}): {r['available']:g} {r['unit']} available, {cover}"
                              + (f", {r['on_order']:g} {r['unit']} already ordered" if r["on_order"] else "")
                              + (f" ({'; '.join(r['reasons'])})" if r["reasons"] else "") + buy + ".",
                              r["days_of_cover"], "days", r["records"], "stock",
                              quality="verified" if r["daily_use"] else "provisional",
                              quality_reasons=[] if r["daily_use"] else ["no recorded use: cover cannot be worked out"]))
        out.append(Insight(
            key="supply.shortages", domain="supply", title=f"{len(short)} item(s) to buy soon",
            summary="Feed, medicines and farm inputs below the farm's minimum or reorder point, or whose available stock will not last "
                    "their lead time, with the quote Origami would look at first and its expected cost. Nothing is ordered: the manager "
                    "decides in the usual purchase workflow.",
            severity="act" if any(r["status"] == "short" for r in short) else "watch", facts=facts,
            assumptions=["Use continues at the feeding programs' demand, the last 30 days' administrations or the last 30 days' recorded use.",
                         "Stock that is quarantined, expired, blocked or reserved is not available."],
            completeness=comp,
            uncertainty=uncertainty("low" if all(r["daily_use"] for r in short) else "moderate",
                                    ["From the stock ledgers and the farm's quotes." if all(r["daily_use"] for r in short)
                                     else "Some items have no recorded use: their cover is not known."]),
            actions=[{"kind": "procure", "text": f"Review the purchase of {r['name']}.", "entity_type": r["workflow"]["entity_type"],
                      "entity_id": r["workflow"]["entity_id"]} for r in short[:6]],
            method="feed forecast, pharmacy stock policy and recorded use against lead time; quotes ranked by the purchase proposal's rule",
            generated_at=t))
    else:
        out.append(Insight(
            key="supply.shortages", domain="supply", title="Nothing needs buying yet",
            summary=f"{len(known)} item(s) with a known use all have enough cover for their lead time.",
            facts=[], completeness=comp, uncertainty=uncertainty("low", ["From the stock ledgers."]), method="stock cover against lead time",
            generated_at=t))

    priced = [r for r in short if _cost(r) is not None]
    if priced:
        total = round(sum(_cost(r) for r in priced), 2)
        unpriced = [r["name"] for r in short if _cost(r) is None and r["need"]]
        out.append(Insight(
            key="supply.cash", domain="supply", title=f"About {total:,.2f} USD of purchases needed",
            summary="What buying the items running short would cost at the quotes Origami would look at first — cash the farm will "
                    "need, not money spent.",
            severity="info",
            facts=[Fact(f"{r['name']}: about {_cost(r):,.2f} USD ({r['recommended']['supplier_name']}).", _cost(r), "USD", r["records"], "forecast",
                        quality="provisional", quality_reasons=["a quote, not an order: the price and quantity can change"]) for r in priced]
            + ([Fact(f"Not counted (no priced quote): {', '.join(unpriced)}.", None, None, [], "missing")] if unpriced else []),
            uncertainty=uncertainty("moderate", ["Quotes change; the quantities follow the current use."]),
            method="sum of the recommended quotes' totals for the items running short", generated_at=t))

    found = savings(db, farm_id, all_rows)
    if found:
        out.append(Insight(
            key="supply.savings", domain="supply", title=f"{len(found)} item(s) cheaper from another quote",
            summary="The last price paid is more than 10 % above a current quote for the same item. Check the quote's quality record "
                    "and terms before changing supplier.",
            severity="watch",
            facts=[Fact(f"{r['name']}: last paid {r['saving']['last_paid']:g} USD/{r['unit']}, {r['saving']['supplier_name']} quotes "
                        f"{r['saving']['cheapest']:g} USD/{r['unit']} ({r['saving']['pct']:g} % less)"
                        + (f"; about {r['saving']['monthly_saving_usd']:,.2f} USD a month at the current use" if r["saving"]["monthly_saving_usd"] else "")
                        + ".", r["saving"]["monthly_saving_usd"], "USD/month", r["records"], "comparison",
                        quality="provisional", quality_reasons=["a quote is not a delivered price"]) for r in found],
            uncertainty=uncertainty("moderate", ["Delivered quality, terms and transport are not in the comparison."]),
            method="last stock receipt's unit cost against the cheapest active quote, in the stock unit", generated_at=t))

    odd = anomalies(db, farm_id, all_rows)
    if odd:
        out.append(Insight(
            key="supply.anomalies", domain="supply", title=f"{len(odd)} item(s) used much faster than usual",
            summary="Use over the last 7 days is at least twice the usual daily use of the 28 days before. Check for a recording or count "
                    "error, waste or a leak before treating it as real demand.",
            severity="watch",
            facts=[Fact(f"{r['name']}: {r['recent_daily']:g} {r['unit']} a day over the last 7 days against {r['usual_daily']:g} before "
                        f"({r['ratio']:g} times).", r["recent_daily"], f"{r['unit']}/day", [{"type": "inventory_item", "id": r["item_id"]}],
                        "anomaly", quality="verified") for r in odd],
            uncertainty=uncertainty("moderate", ["A change in use, not its cause."]),
            method="stock ledger issues, last 7 days against the 28 before", generated_at=t))
    return out
