"""Findings that cross modules (v0.8.32, Track B5). Read-only.

Each chain follows relationships the records actually hold — a lot's id on a mix's components, a mix's output lot on
a feeding event, a feeding event on an animal or group, an animal's milk records — never a guess between names:

    lot exposure      a feed lot with a lab result over the farm's limit, or quarantined / blocked / recalled
                      → the numbered mixes it went into → the animals and groups fed it or those mixes
                      → how their milk has gone since (each cow's own milk investigation) and the lab findings
    feed price        a feed's latest lot dearer than the one before
                      → what the dairy's feed cost in the last 30 days against the 30 before
                      → milk value over feed in the same windows
    consumption       an item used much faster than usual (supply.anomalies) that is also running short
                      → the purchase it brings forward → the cash it needs

A chain shows the links and the figures on each; it never says one caused another. Severity follows the first link
(a lot over a lab limit is "act"); the links after it are context for the person deciding.
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import models
from app.intelligence.evidence import Fact, Insight, uncertainty
from app.repositories.base import ensure_utc, now

LOT_DAYS = 90
HELD = ("quarantined", "blocked", "recalled")
PRICE_RISE_PCT = 10.0
WINDOW_DAYS = 30
VOID = ("void", "voided", "reversed")
NOT_CAUSE = "Links in the records, not a proven cause."


def flagged_lots(db: Session, farm_id: str) -> list[tuple[fm.FeedLot, list[str], bool]]:
    """(lot, why, over a lab limit) for each lot received in the last LOT_DAYS with a result over the farm's limit or a
    held status."""
    from app.services import lab_service

    since = now() - timedelta(days=LOT_DAYS)
    lots = list(db.scalars(select(fm.FeedLot).where(fm.FeedLot.farm_id == farm_id, fm.FeedLot.received_at >= since)))
    failed = lab_service.lot_findings(db, farm_id, [lot.id for lot in lots])
    out = []
    for lot in lots:
        lab = list(failed.get(lot.id, []))
        why = [f"{w}, over the farm's limit" for w in lab] + ([f"lot {lot.status}"] if lot.status in HELD else [])
        if why:
            out.append((lot, why, bool(lab)))
    return out


def exposure(db: Session, lot: fm.FeedLot) -> dict:
    """The mixes the lot went into, their output lots, and who was fed the lot or those output lots."""
    batches = list(db.scalars(select(fm.FeedBatch).join(fm.FeedBatchComponent, fm.FeedBatchComponent.batch_id == fm.FeedBatch.id)
                              .where(fm.FeedBatchComponent.lot_id == lot.id, fm.FeedBatch.farm_id == lot.farm_id).distinct()))
    lot_ids = {lot.id} | {b.output_lot_id for b in batches if b.output_lot_id}
    batch_ids = {b.id for b in batches}
    q = (select(fm.FeedingEvent).join(fm.FeedingEventComponent, fm.FeedingEventComponent.event_id == fm.FeedingEvent.id)
         .where(fm.FeedingEvent.farm_id == lot.farm_id, fm.FeedingEvent.status.not_in(VOID)))
    events = [e for e in db.scalars(q.where(fm.FeedingEventComponent.lot_id.in_(lot_ids)).distinct())]
    if batch_ids:
        events += [e for e in db.scalars(q.where(fm.FeedingEventComponent.batch_id.in_(batch_ids)).distinct()) if e not in events]
    animals, groups = {}, {}
    for e in events:
        if e.subject_type == "animal":
            a = db.get(models.Animal, e.subject_id)
            if a is not None:
                animals[a.id] = a
        elif e.subject_type == "group":
            g = db.get(models.Flock, e.subject_id)
            if g is not None:
                groups[g.id] = g
    first = min((ensure_utc(e.occurred_at) for e in events), default=None)
    return {"batches": sorted(batches, key=lambda b: b.mix_number), "animals": list(animals.values()), "groups": list(groups.values()),
            "events": len(events), "first_fed": first}


def lot_insights(db: Session, farm_id: str, *, milk: bool = True) -> list[Insight]:
    from app.services import milk_investigation_service as mi

    out = []
    t = now()
    for lot, why, lab in flagged_lots(db, farm_id):
        x = exposure(db, lot)
        supplier = db.get(models.Supplier, lot.supplier_id) if lot.supplier_id else None
        lot_ref = [{"type": "feed_lot", "id": lot.id}]
        facts = [Fact(f"Lot {lot.lot_code}" + (f" from {supplier.name}" if supplier else "") + f": {'; '.join(why)}.", None, None,
                      lot_ref + ([{"type": "supplier", "id": supplier.id}] if supplier else []), "finding", quality="verified")]
        if x["batches"]:
            facts.append(Fact(f"Lot {lot.lot_code} went into mix(es) " + ", ".join(f"#{b.mix_number}" for b in x["batches"][:8]) + ".", len(x["batches"]),
                              "mixes", lot_ref + [{"type": "feed_batch", "id": b.id} for b in x["batches"][:8]], "trace", quality="verified"))
        if x["animals"] or x["groups"]:
            names = [a.name for a in x["animals"][:10]] + [f"group {g.name}" for g in x["groups"][:5]]
            facts.append(Fact(f"Fed (the lot or its mixes) to: {', '.join(names)}" + (f", first on {x['first_fed'].date().isoformat()}" if x["first_fed"] else "")
                              + ".", len(x["animals"]) + len(x["groups"]), "subjects",
                              lot_ref + [{"type": "animal", "id": a.id} for a in x["animals"][:10]], "trace", quality="verified"))
        else:
            facts.append(Fact(f"No feeding of lot {lot.lot_code} or its mixes is recorded.", None, None, lot_ref, "trace", quality="verified"))
        fell, held, unjudged = [], [], []
        milked = set(db.scalars(select(models.MilkRecord.animal_id).where(
            models.MilkRecord.animal_id.in_([a.id for a in x["animals"]]), models.MilkRecord.recorded_at >= t - timedelta(days=60)))) \
            if x["animals"] and milk else set()
        for a in x["animals"]:
            if a.id not in milked:  # not in milk: nothing to judge
                continue
            r = mi.investigate(db, a)
            st = r.get("status")
            if st == "drop":
                fell.append(f"{a.name} ({r['change_pct']:+.1f} %)")
            elif st == "no_drop":
                held.append(a.name)
            else:
                unjudged.append(a.name)
        if fell or held:
            facts.append(Fact(f"Milk since, each against her own baseline: fell for {', '.join(fell) or 'none'}; held for {', '.join(held) or 'none'}"
                              + (f"; not judged (records incomplete): {', '.join(unjudged)}" if unjudged else "") + ".", len(fell), "animals",
                              [{"type": "milk_investigation", "path": f"/animals/{a.id}/milk-investigation"} for a in x["animals"][:10]],
                              "comparison", quality="provisional" if unjudged else "verified",
                              quality_reasons=["some animals' milk records are incomplete"] if unjudged else []))
        facts.append(Fact(f"Lot {lot.lot_code}: these are links in the records; the lot is not shown to have caused any change in the animals.",
                          None, None, lot_ref, "possible_explanation"))
        out.append(Insight(
            key=f"chain.lot.{lot.id}", domain="chain", title=f"Lot {lot.lot_code}: where it went and who ate it",
            summary=f"Followed from the lot to its mixes, the animals fed them and their milk since. {NOT_CAUSE}",
            severity="act" if lab and (x["animals"] or x["groups"]) else "watch", facts=facts,
            assumptions=["A mix contains the lot when one of its recorded components names it; an animal ate it when a recorded feeding names "
                         "the lot, the mix or the mix's output lot."],
            uncertainty=uncertainty("moderate", [NOT_CAUSE, "Feedings not recorded cannot be followed."]),
            actions=[{"kind": "check_lot", "text": f"Check what remains of lot {lot.lot_code} and its mixes, and decide on them in Feed. "
                                                  "Origami quarantines or withdraws nothing.", "entity_type": "feed_lot", "entity_id": lot.id}],
            subject={"type": "feed_lot", "id": lot.id}, method="feed lot → batch components → output lots → feeding events → milk investigation",
            generated_at=t))
    return out


def _usd(v: float | None) -> str:
    return "not known" if v is None else f"{v:,.2f} USD"


def _lot_prices(db: Session, product: fm.FeedProduct) -> list[fm.FeedLot]:
    return list(db.scalars(select(fm.FeedLot).where(fm.FeedLot.feed_product_id == product.id, fm.FeedLot.source_type == "purchased",
                                                     fm.FeedLot.unit_cost.is_not(None), fm.FeedLot.unit_cost > 0)
                           .order_by(fm.FeedLot.received_at.desc()).limit(2)))


def price_insights(db: Session, farm_id: str) -> list[Insight]:
    """A dearer feed lot, followed to the dairy's feed cost and milk value over feed (the dairy's own figures)."""
    from app.services import animal_profitability_service as prof
    from app.services import farm_time

    t = now()
    today = farm_time.today(db, farm_id)
    rises = []
    for product in db.scalars(select(fm.FeedProduct).where(fm.FeedProduct.farm_id == farm_id)):
        lots = _lot_prices(db, product)
        if len(lots) == 2 and ensure_utc(lots[0].received_at) >= t - timedelta(days=WINDOW_DAYS * 2):
            pct = (lots[0].unit_cost - lots[1].unit_cost) / lots[1].unit_cost * 100
            if pct >= PRICE_RISE_PCT:
                rises.append((product, lots, round(pct, 1)))
    if not rises:
        return []
    try:
        now_r = prof.report(db, farm_id, today - timedelta(days=WINDOW_DAYS), today - timedelta(days=1))
        was_r = prof.report(db, farm_id, today - timedelta(days=WINDOW_DAYS * 2), today - timedelta(days=WINDOW_DAYS + 1))
    except Exception:  # noqa: BLE001 - without the dairy's figures the chain stops at the price
        now_r = was_r = None
    out = []
    for product, lots, pct in rises:
        used = bool(now_r) and any(product.id in a["feed_by_product"] for a in now_r["animals"])
        ref = [{"type": "feed_product", "id": product.id}, {"type": "feed_lot", "id": lots[0].id}, {"type": "feed_lot", "id": lots[1].id}]
        facts = [Fact(f"{product.name}: lot {lots[0].lot_code} at {lots[0].unit_cost:g} USD/{product.unit} against {lots[1].unit_cost:g} for lot "
                      f"{lots[1].lot_code} ({pct:+g} %).", pct, "%", ref, "comparison", quality="verified")]
        if not used:
            facts.append(Fact(f"{product.name} was not fed to the cows in milk in the last {WINDOW_DAYS} days: the dairy's figures are not affected yet.",
                              None, None, [{"type": "feed_product", "id": product.id}], "trace", quality="verified"))
        else:
            nt, wt = now_r["totals"], was_r["totals"]

            def vof(tot: dict) -> float | None:
                return None if tot["milk_value"] is None or tot["feed_cost"] is None else round(tot["milk_value"] - tot["feed_cost"], 2)

            facts.append(Fact(f"The dairy's feed cost: {_usd(nt['feed_cost'])} over the last {WINDOW_DAYS} days against {_usd(wt['feed_cost'])} "
                              f"the {WINDOW_DAYS} before.", nt["feed_cost"], "USD", [{"type": "feeding_events", "farm_id": farm_id}], "comparison",
                              quality="provisional" if any("feed_without_price" in a["unknown"] for a in now_r["animals"]) else "verified"))
            a, b = vof(nt), vof(wt)
            facts.append(Fact("Milk value over feed: " + (f"{a:,.2f} USD over the last {WINDOW_DAYS} days against {b:,.2f} before" if a is not None and b is not None
                                                          else "not known (no milk price in one of the windows)") + "; not profit: other costs are not taken off.",
                              a, "USD", [{"type": "milk_records", "farm_id": farm_id}], "comparison",
                              quality="unavailable" if a is None or b is None else "verified"))
            facts.append(Fact("Milk volume, cows in milk and other feeds also changed between the windows: the price is one link, not the cause of "
                              "the whole difference.", None, None, [], "possible_explanation"))
        out.append(Insight(
            key=f"chain.price.{product.id}", domain="chain", title=f"{product.name} dearer: followed to the dairy's feed cost",
            summary=f"The new lot's price, set beside what the dairy spent on feed and its milk value over feed in the same windows. {NOT_CAUSE}",
            severity="watch" if used else "info", facts=facts,
            uncertainty=uncertainty("moderate", [NOT_CAUSE]),
            actions=[{"kind": "compare_suppliers", "text": f"Compare the quotes for {product.name} in Feed → Buying.", "entity_type": "feed_product",
                      "entity_id": product.id}],
            subject={"type": "feed_product", "id": product.id}, method="last two purchased lots' unit cost → animal profitability, two 30-day windows",
            generated_at=t))
    return out


def consumption_insights(db: Session, farm_id: str, all_rows: list[dict] | None = None) -> list[Insight]:
    from app.intelligence import supply

    rows = all_rows if all_rows is not None else supply.rows(db, farm_id)
    short = {r["item_id"]: r for r in rows if r["status"] in ("short", "low") and r["item_id"]}
    out = []
    for r in supply.anomalies(db, farm_id, rows):
        if r["item_id"] not in short:
            continue
        s = short[r["item_id"]]
        cover_fast = round(s["available"] / r["recent_daily"], 1) if r["recent_daily"] else None
        cost = (s["recommended"] or {}).get("total_usd")
        out.append(Insight(
            key=f"chain.consumption.{r['item_id']}", domain="chain", title=f"{r['name']}: faster use brings a purchase forward",
            summary=f"Use rose, so the stock runs out sooner and a purchase is needed earlier. {NOT_CAUSE}",
            severity="watch",
            facts=[Fact(f"{r['name']}: {r['recent_daily']:g} {r['unit']} a day over the last 7 days against {r['usual_daily']:g} before.", r["recent_daily"],
                        f"{r['unit']}/day", [{"type": "inventory_item", "id": r["item_id"]}], "anomaly", quality="verified"),
                   Fact(f"At that pace {s['available']:g} {r['unit']} last about {cover_fast:g} day(s)" if cover_fast is not None else
                        f"{s['available']:g} {r['unit']} available", cover_fast, "days", [{"type": "inventory_item", "id": r["item_id"]}], "forecast",
                        quality="provisional", quality_reasons=["if the recent pace continues"]),
                   Fact((f"Buying {s['recommended']['quantity']:g} {s['recommended']['unit']} from {s['recommended']['supplier_name']} would cost about "
                         f"{cost:,.2f} USD." if cost is not None else "No priced quote: the cash needed is not known."), cost, "USD",
                        [{"type": "inventory_item", "id": r["item_id"]}], "forecast", quality="provisional" if cost is not None else "unavailable",
                        quality_reasons=["a quote, not an order"] if cost is not None else ["no priced quote"])],
            uncertainty=uncertainty("moderate", ["A recent change in use may be a recording error or a one-off."]),
            actions=[{"kind": "procure", "text": f"Check the recent issues of {r['name']}, then review its purchase.",
                      "entity_type": s["workflow"]["entity_type"], "entity_id": s["workflow"]["entity_id"]}],
            subject={"type": "inventory_item", "id": r["item_id"]}, method="supply anomalies × shortages", generated_at=now()))
    return out


def insights(db: Session, farm_id: str, *, feed: bool = True, milk: bool = True, supply_rows: list[dict] | None = None) -> list[Insight]:
    out = []
    if feed:
        out += lot_insights(db, farm_id, milk=milk)
        if milk:
            out += price_insights(db, farm_id)
    out += consumption_insights(db, farm_id, supply_rows)
    return out
