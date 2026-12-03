"""From a shortage to a purchase order ready for approval (vision gap W3).

    the forecast says a feed will run short (days of cover, lead time,
      programs at risk) and how much to reorder
    → what is already on order (open lines of draft or approved orders, less
      what was accepted) is subtracted: an order placed is not proposed twice
    → each supplier's quote for the remaining quantity: raised to their
      minimum order, costed in USD at today's rate, with its lead time and
      whether it arrives before the stock runs out, and the price of their
      last delivery
    → each supplier's record on this farm over the last year: lots received,
      over a lab limit, quarantined/blocked/recalled, partly rejected (none
      received: "unknown", never "good")
    → one recommendation (the cheapest that arrives in time, else the
      cheapest; passed over for one in time without a recorded problem when
      its lots had problems) with why — or "no quote" when nobody has priced it
    → one tap makes the draft purchase order; the manager approves it in the
      usual order approval

A proposal is never a purchase: the order is a draft until approved, and
nothing moves in stock until it is received.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import models
from app.domain import procurement_models as prm
from app.feeding import uom
from app.repositories.base import ensure_utc
from app.services import feed_forecast_service as forecast
from app.services import purchase_orders_service as orders
from app.services.purchase_orders_service import ProcurementError

OPEN_ORDER_STATUSES = ("draft", "approved", "partially_received")


def on_order(db: Session, product: fm.FeedProduct) -> dict:
    """What is ordered and not yet accepted, in the feed's own unit."""
    rows = db.execute(select(prm.PurchaseOrderLine, prm.PurchaseOrder)
                      .join(prm.PurchaseOrder, prm.PurchaseOrder.id == prm.PurchaseOrderLine.purchase_order_id)
                      .where(prm.PurchaseOrderLine.feed_product_id == product.id, prm.PurchaseOrder.status.in_(OPEN_ORDER_STATUSES),
                             prm.PurchaseOrderLine.status.notin_(("cancelled", "closed", "received")))).all()
    received = orders._received(db, [line.id for line, _ in rows])
    total, out = 0.0, []
    for line, po in rows:
        open_qty = max(line.ordered_quantity - received[line.id][1], 0.0)
        if open_qty <= 0:
            continue
        try:
            qty = uom.convert(open_qty, line.uom_code, product.unit)
        except Exception:  # noqa: BLE001 - a unit that cannot be compared is not counted as cover
            continue
        total += qty
        out.append({"purchase_order_id": po.id, "po_no": po.po_no, "status": po.status, "open_quantity": round(qty, 3), "unit": product.unit,
                    "expected_delivery_date": ensure_utc(po.expected_delivery_date).isoformat() if po.expected_delivery_date else None})
    return {"quantity": round(total, 3), "orders": out}


def _options(db: Session, farm_id: str, product: fm.FeedProduct, need: float, days_of_cover: float | None) -> list[dict]:
    out = []
    for q in orders.quotes_for(db, farm_id, product.inventory_item_id):
        try:
            qty = uom.convert(need, product.unit, q["purchase_uom"]) if q["purchase_uom"] else need
        except Exception:  # noqa: BLE001
            continue
        raised = bool(q["minimum_order_quantity"] and qty < q["minimum_order_quantity"])
        if raised:
            qty = q["minimum_order_quantity"]
        price = q["unit_price_usd"]
        lead = q["standard_lead_time_days"]
        in_time = None if lead is None or days_of_cover is None else lead <= days_of_cover
        out.append({"supplier_id": q["supplier_id"], "supplier_name": q["supplier_name"], "quote_id": q["id"], "quantity": round(qty, 3),
                    "unit": q["purchase_uom"], "unit_price": q["unit_price"], "currency": q["currency"], "unit_price_usd": price,
                    "total_usd": round(price * qty, 2) if price is not None else None, "raised_to_minimum": raised,
                    "lead_time_days": lead, "arrives_before_stockout": in_time, "price_updated_at": q["price_updated_at"],
                    "last_delivery": q["last_delivery"], "quality": q["quality"]})
    return out


def _concerns(o: dict) -> bool:
    return (o.get("quality") or {}).get("level") == "concerns"


def _recommend(options: list[dict]) -> tuple[dict | None, str | None]:
    """The cheapest quote that arrives in time, unless the farm's records show
    problems with that supplier's lots and another supplier in time has none:
    then that one, and why. A recommendation only: the manager may order from
    any quoted supplier."""
    priced = [o for o in options if o["total_usd"] is not None]
    if not priced:
        return None, None
    in_time = [o for o in priced if o["arrives_before_stockout"] is not False]
    pool = in_time or priced

    def cost(o):
        return (o["total_usd"], o["lead_time_days"] if o["lead_time_days"] is not None else 10**6)

    cheapest = min(pool, key=cost)
    clean = [o for o in pool if not _concerns(o)]
    best = min(clean, key=cost) if clean and _concerns(cheapest) else cheapest
    if not in_time:
        why = "No quoted supplier delivers before the stock runs out; this is the cheapest. Ration or buy locally meanwhile."
    elif len(priced) == 1:
        why = "The only priced quote."
    elif best is not cheapest:
        why = (f"{cheapest['supplier_name']} is cheaper (USD {cheapest['total_usd']:,.2f}), but {orders.quality_text(cheapest['quality'])}. "
               f"{best['supplier_name']} is the cheapest quote that arrives before the stock runs out without a recorded problem "
               f"(USD {best['total_usd']:,.2f}).")
    else:
        why = "The cheapest quote that arrives before the stock runs out." if best["arrives_before_stockout"] else "The cheapest quote (its lead time is not known)."
    if best.get("quality"):
        why += f" Its record: {orders.quality_text(best['quality'])}."
        if _concerns(best):
            why += " Check this delivery on arrival (sample it before feeding)."
    return best, why


def proposals(db: Session, farm_id: str) -> list[dict]:
    out = []
    for r in forecast.reorder_recommendations(db, farm_id):
        product = db.get(fm.FeedProduct, r["feed_product_id"])
        if product is None or not product.inventory_item_id:
            continue
        oo = on_order(db, product)
        suggested = float(r["suggested_reorder_quantity"] or 0)
        need = round(max(suggested - oo["quantity"], 0.0), 3)
        options = _options(db, farm_id, product, need, r["days_of_cover"]) if need > 0 else []
        best, why = _recommend(options)
        status = "covered" if need <= 0 and oo["quantity"] > 0 else ("no_quote" if best is None else "ready")
        if need <= 0 and oo["quantity"] <= 0:
            status = "no_quantity"  # the forecast suggests nothing (no demand known): said, not guessed
        out.append({
            "feed_product_id": product.id, "name": product.name, "unit": product.unit, "status": status, "priority": r["priority"],
            "evidence": {k: r.get(k) for k in ("available", "reserved", "daily_demand", "days_of_cover", "lead_time_days", "projected_stockout_at",
                                                "programs_affected", "status")},
            "suggested_quantity": suggested, "on_order": oo, "quantity_to_order": need, "options": options,
            "recommended": best, "why": why if best else ("Already ordered: " + ", ".join(o["po_no"] for o in oo["orders"]) if status == "covered"
                                                          else "No supplier has priced this feed: record a quote to compare." if status == "no_quote"
                                                          else "The forecast has no demand to size an order on."),
        })
    return out


def proposal_for(db: Session, farm_id: str, feed_product_id: str) -> dict:
    p = next((p for p in proposals(db, farm_id) if p["feed_product_id"] == feed_product_id), None)
    if p is None:
        raise ProcurementError("This feed is not short: there is nothing to propose.", 404)
    return p


def order_from_proposal(db: Session, user: models.User, feed_product_id: str, *, supplier_id: str | None = None, quantity: float | None = None,
                        notes: str | None = None) -> prm.PurchaseOrder:
    """The draft purchase order of a proposal: the recommended supplier (or
    the one chosen), the quantity proposed (or the one given) at their quote."""
    p = proposal_for(db, user.farm_id, feed_product_id)
    if p["status"] == "covered" and quantity is None:
        raise ProcurementError(p["why"] + " Give a quantity to order more.", 409)
    product = db.get(fm.FeedProduct, feed_product_id)
    if supplier_id:
        options = p["options"] or _options(db, user.farm_id, product, float(quantity or p["suggested_quantity"] or 0), p["evidence"]["days_of_cover"])
        choice = next((o for o in options if o["supplier_id"] == supplier_id), None)
        if choice is None:
            raise ProcurementError("This supplier has no quote for this feed: record their price first.", 422)
    else:
        choice = p["recommended"]
        if choice is None:
            raise ProcurementError(p["why"], 422)
    if choice["unit_price"] is None:
        raise ProcurementError(f"{choice['supplier_name']} has not priced this feed.", 422)
    qty = float(quantity) if quantity is not None else choice["quantity"]
    if qty <= 0:
        raise ProcurementError("The quantity must be more than nothing.", 422)
    note = (notes or "").strip() or f"From the shortage of {p['name']}: {p['why']}"
    po = orders.create_order(db, user, supplier_id=choice["supplier_id"], currency=choice["currency"], notes=note[:1000],
                             lines=[{"feed_product_id": product.id, "quantity": qty, "unit": choice["unit"]}])
    return po
