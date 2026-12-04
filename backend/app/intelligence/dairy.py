"""Dairy production and feed economics (Track B1): what the milk earns against
what the feed costs, per herd and per cow, and why it moved — read-only.

Every figure is an existing service's, reused, never computed a second way:

    litres, feed cost, milk value, margin   the cow profitability report
                                            (animal_profitability_service)
    complete cow-days                       the milk series (intelligence/milk.py)
    today's price of a kg of each feed      least-cost formulation's price_of
    lots, suppliers, formula versions,      the feed records as they are
    feeding events

    dairy.economics.herd     the last 14 complete farm days against the 14
                             before: litres a day, feed cost per litre, milk
                             value less feed per litre; how complete the milk
                             records were in each (a missing milking makes a
                             litre look dearer — said, not hidden)
    dairy.economics.cows     the cows that cost most in feed per litre and
                             earn least over feed, against the herd's median
    dairy.feed.measurement   how much of the feed fed has a measured intake
                             (consumed, refusals) and how much is "offered"
                             only — an estimate of what was eaten
    dairy.feed.prices        a feed's latest lot against its previous one, and
                             the same feed from different suppliers
    dairy.mix.changes        a change of the formula version fed, set beside
                             the herd's litres per cow at the same time — an
                             association, never a cause

    scenario(...)            the active formula's cost per kg at today's
                             prices against a price change or a substitution
                             the manager types, and what it would mean per
                             litre at the current intake. It changes nothing:
                             no formula, version, price or order is written;
                             a substitution is not nutrient-checked (a
                             balanced draft is least-cost formulation's job,
                             approved by a person).
"""
from __future__ import annotations

from collections import defaultdict
from datetime import timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import models
from app.intelligence import milk as milk_intel
from app.intelligence.evidence import Fact, Insight, completeness, uncertainty
from app.repositories.base import ensure_utc, now
from app.services import animal_profitability_service as profit
from app.services import farm_time
from app.services import least_cost_service as lcs

PERIOD_DAYS = 14
CHANGE_PCT = 5.0          # a cost or price change worth naming
MIN_COW_LITRES = 50.0     # a cow is compared only with this much milk in the period
PRICE_LOOKBACK_DAYS = 180
COMPLETE_OK = 0.9         # below this share of complete cow-days, per-litre figures are flagged


def _pct(new: float | None, old: float | None) -> float | None:
    return None if new is None or not old else (new - old) / old * 100


def _periods(db: Session, farm_id: str, days: int = PERIOD_DAYS):
    first, last, _lo, _hi = farm_time.complete_days(db, farm_id, days)
    prev_last = first - timedelta(days=1)
    return (first, last), (prev_last - timedelta(days=days - 1), prev_last)


def _complete_share(herd: list[dict], start, end) -> tuple[int, int]:
    rows = [r for r in herd if start <= r["day"] <= end]
    return sum(r["complete_cows"] for r in rows), sum(r["cows_in_milk"] for r in rows)


def _summary(rep: dict) -> dict:
    t = rep["totals"]
    litres = t["total_l"] or 0.0
    feed = t["feed_cost"]
    value = t["milk_value"]
    unpriced = sum(a["feed_unpriced_kg"] or 0 for a in rep["animals"])
    return {"litres": litres, "litres_day": litres / rep["days"] if rep["days"] else None, "feed": feed, "value": value,
            "feed_per_l": feed / litres if feed and litres else None,  # no priced feed is not free feed
            "over_feed_per_l": (value - feed) / litres if value is not None and feed is not None and litres else None,
            "unpriced_kg": unpriced, "price": rep["milk_price"]["price_per_liter"]}


def herd_economics(db: Session, farm_id: str) -> list[Insight]:
    generated = now()
    (c0, c1), (p0, p1) = _periods(db, farm_id)
    cur = profit.report(db, farm_id, c0, c1)
    prev = profit.report(db, farm_id, p0, p1)
    s, b = _summary(cur), _summary(prev)
    herd = milk_intel.herd_days(db, farm_id, PERIOD_DAYS * 2)
    c_done, c_exp = _complete_share(herd, c0, c1)
    p_done, p_exp = _complete_share(herd, p0, p1)
    rec_cur = [{"type": "milk_records", "farm_id": farm_id, "from": c0.isoformat(), "to": c1.isoformat()},
               {"type": "feeding_events", "farm_id": farm_id, "from": c0.isoformat(), "to": c1.isoformat()}]
    rec_prev = [{"type": "milk_records", "farm_id": farm_id, "from": p0.isoformat(), "to": p1.isoformat()},
                {"type": "feeding_events", "farm_id": farm_id, "from": p0.isoformat(), "to": p1.isoformat()}]
    out: list[Insight] = []
    window = f"{c0.isoformat()} to {c1.isoformat()}"
    facts = [Fact(f"{window}: {s['litres']:.1f} L recorded, {s['litres_day']:.1f} L a day.", round(s["litres_day"], 1), "L/day", rec_cur)]
    if b["litres"]:
        facts.append(Fact(f"The {PERIOD_DAYS} days before: {b['litres']:.1f} L recorded, {b['litres_day']:.1f} L a day.",
                          round(b["litres_day"], 1), "L/day", rec_prev))
    reasons, missing = [], []
    if c_exp and c_done / c_exp < COMPLETE_OK:
        reasons.append(f"Only {c_done} of {c_exp} cow-days of the period have every milking recorded: unrecorded milk makes each litre look dearer.")
        missing.append(f"{c_exp - c_done} cow-day(s) without every milking, {window}")
    if p_exp and p_done / p_exp < COMPLETE_OK:
        reasons.append(f"Only {p_done} of {p_exp} cow-days of the period before have every milking recorded.")
    if s["unpriced_kg"] > 0:
        reasons.append(f"{s['unpriced_kg']:.1f} kg fed without a price is not in the feed cost.")
        missing.append(f"price of {s['unpriced_kg']:.1f} kg fed")
    if s["price"] is None:
        missing.append("a milk price (no milk sold yet)")
    if s["feed_per_l"] is None:
        out.append(Insight(
            key="dairy.economics.herd", domain="dairy", title="Feed cost per litre cannot be worked out yet",
            summary="It needs priced feeding records and milk records in the same days.", severity="watch", facts=facts,
            completeness=completeness(c_exp, c_done, missing, "complete cow-days"),
            uncertainty=uncertainty("high", reasons or ["No priced feed or no milk recorded in the period."]),
            actions=[{"kind": "record", "text": "Record feedings from priced lots and every milking."}],
            method="cow profitability report, last 14 complete days", generated_at=generated))
        return out
    change = _pct(s["feed_per_l"], b["feed_per_l"])
    facts.append(Fact(f"Feed cost: {s['feed']:.2f} USD, {s['feed_per_l']:.3f} USD per litre.", round(s["feed_per_l"], 3), "USD/L", rec_cur))
    if b["feed_per_l"] is not None:
        facts.append(Fact(f"The {PERIOD_DAYS} days before: {b['feed_per_l']:.3f} USD of feed per litre.", round(b["feed_per_l"], 3), "USD/L", rec_prev))
        facts.append(Fact(f"Change in feed cost per litre: {change:+.1f} %.", round(change, 1), "%", rec_cur + rec_prev, "change"))
    if s["over_feed_per_l"] is not None:
        facts.append(Fact(f"Milk value less feed cost: {s['over_feed_per_l']:.3f} USD per litre at {s['price']:.3f} USD a litre of milk.",
                          round(s["over_feed_per_l"], 3), "USD/L", rec_cur + [{"type": "sales", "product_type": "milk", "farm_id": farm_id}]))
    if b["over_feed_per_l"] is not None:
        facts.append(Fact(f"The {PERIOD_DAYS} days before: {b['over_feed_per_l']:.3f} USD per litre over feed.", round(b["over_feed_per_l"], 3),
                          "USD/L", rec_prev))
    up, down = change is not None and change >= CHANGE_PCT, change is not None and change <= -CHANGE_PCT
    title = (f"Feed cost per litre up {change:.0f} %" if up else f"Feed cost per litre down {abs(change):.0f} %" if down
             else "Feed cost per litre: nothing to compare with before" if change is None else "Feed cost per litre is steady")
    out.append(Insight(
        key="dairy.economics.herd", domain="dairy", title=title,
        summary=f"{s['feed_per_l']:.3f} USD of feed per litre over the last {PERIOD_DAYS} days"
                + (f" against {b['feed_per_l']:.3f} USD the {PERIOD_DAYS} before." if b["feed_per_l"] is not None else "; nothing to compare with before."),
        severity="watch" if up else "info", facts=facts,
        assumptions=["Feed of the cows milked in the period: their own feedings and their equal share of group feedings; "
                     "dry cows' and young stock's feed is not in it.",
                     "Feed is costed at what each feeding was recorded at (its lot's cost); saleable milk at the farm's average sale price."],
        completeness=completeness(c_exp, c_done, missing, "complete cow-days"),
        uncertainty=uncertainty("low" if not reasons else "moderate" if len(reasons) == 1 else "high", reasons or ["Milk and priced feed are recorded for both periods."]),
        actions=([{"kind": "review", "text": "Look at which feeds and prices moved (feed prices, mixes) before changing anything; the nutritionist and the manager decide."}]
                 if up else []),
        method="cow profitability report (P3): feed cost ÷ litres recorded, last 14 complete days against the 14 before", generated_at=generated))

    # The cows: feed per litre and value over feed, against the herd's median.
    cows = [a for a in cur["animals"] if (a["total_l"] or 0) >= MIN_COW_LITRES and a["feed_cost_per_liter"] is not None]
    if len(cows) >= 3:
        med = median(a["feed_cost_per_liter"] for a in cows)
        dear = sorted((a for a in cows if a["feed_cost_per_liter"] > med * (1 + CHANGE_PCT / 100)), key=lambda a: -a["feed_cost_per_liter"])[:5]
        cfacts = [Fact(f"Herd median: {med:.3f} USD of feed per litre over {len(cows)} cows with at least {MIN_COW_LITRES:g} L in the period.",
                       round(med, 3), "USD/L", rec_cur)]
        for a in dear:
            over = f"; {a['margin_per_liter']:.3f} USD per litre over all known costs" if a["margin_per_liter"] is not None else ""
            cfacts.append(Fact(f"{a['name']}: {a['feed_cost_per_liter']:.3f} USD of feed per litre on {a['total_l']:.1f} L{over}.",
                               a["feed_cost_per_liter"], "USD/L", [{"type": "animal", "id": a["animal_id"]},
                                                                  {"type": "milk_records", "animal_id": a["animal_id"]},
                                                                  {"type": "feeding_events", "animal_id": a["animal_id"]}]))
        if any(a["unknown"] for a in cows):
            cfacts.append(Fact(f"{sum(1 for a in cows if a['unknown'])} cow(s) have figures missing: "
                               + "; ".join(sorted({u.replace('_', ' ') for a in cows for u in a['unknown']})) + ".", kind="completeness"))
        out.append(Insight(
            key="dairy.economics.cows", domain="dairy",
            title=f"{len(dear)} cow(s) cost more in feed per litre than the herd" if dear else "No cow stands out on feed cost per litre",
            summary=f"Each cow's feed per litre over the last {PERIOD_DAYS} days against the herd's median of {med:.3f} USD.",
            severity="watch" if dear else "info", facts=cfacts,
            assumptions=["A group feeding is shared equally by the heads it fed: a cow eating more or less than her share is not seen.",
                         "Litres are those recorded; a cow with milkings missing looks dearer than she is."],
            uncertainty=uncertainty("moderate", ["Per-cow feed cost rests on equal shares of group feedings."]),
            actions=[{"kind": "review", "text": f"Check {a['name']}'s stage of lactation, health and milk records before judging her.",
                      "entity_type": "animal", "entity_id": a["animal_id"]} for a in dear[:3]],
            method="cow profitability report (P3), per cow", generated_at=generated))
    return out


def feed_measurement(db: Session, farm_id: str) -> list[Insight]:
    generated = now()
    c0, c1, lo, hi = farm_time.complete_days(db, farm_id, PERIOD_DAYS)
    comps = db.execute(select(fm.FeedingEventComponent).join(fm.FeedingEvent, fm.FeedingEvent.id == fm.FeedingEventComponent.event_id)
                       .where(fm.FeedingEvent.farm_id == farm_id, fm.FeedingEvent.status == "recorded", fm.FeedingEvent.occurred_at >= lo,
                              fm.FeedingEvent.occurred_at < hi, fm.FeedingEventComponent.unit == "kg")).scalars().all()
    if not comps:
        return []
    offered = sum(c.quantity_offered for c in comps)
    measured = [c for c in comps if c.quantity_consumed is not None]
    m_off = sum(c.quantity_offered for c in measured)
    eaten = sum(c.quantity_consumed for c in measured)
    share = m_off / offered * 100 if offered else 0.0
    rec = [{"type": "feeding_events", "farm_id": farm_id, "from": c0.isoformat(), "to": c1.isoformat()}]
    facts = [Fact(f"{offered:.1f} kg fed in the last {PERIOD_DAYS} days; {m_off:.1f} kg of it ({share:.0f} %) with the intake measured.",
                  round(share), "%", rec)]
    if measured:
        refused = m_off - eaten
        facts.append(Fact(f"Of the measured feed, {eaten:.1f} kg was eaten and {refused:.1f} kg refused ({refused / m_off * 100:.0f} %).",
                          round(refused / m_off * 100) if m_off else None, "%", rec))
    facts.append(Fact(f"{offered - m_off:.1f} kg was recorded as offered only: what the animals ate of it is an estimate, not a measure.",
                      round(offered - m_off, 1), "kg", rec, "completeness"))
    return [Insight(
        key="dairy.feed.measurement", domain="dairy", title=f"{share:.0f} % of the feed fed has a measured intake",
        summary="Feed cost per litre counts what was offered; where intake was weighed, what was eaten and refused is known.",
        severity="info" if share >= 50 else "watch", facts=facts,
        assumptions=["Offered feed without a measured intake is assumed eaten when costed."],
        completeness=completeness(len(comps), len(measured), unit="feed records with a measured intake"),
        uncertainty=uncertainty("low", ["Counted from the feeding records."]),
        actions=([{"kind": "record", "text": "Weigh refusals for the main ration on a few days a week so intake is measured, not assumed."}] if share < 50 else []),
        method="feeding records: quantity consumed (measured) against quantity offered", generated_at=generated)]


def feed_prices(db: Session, farm_id: str) -> list[Insight]:
    generated = now()
    tz = farm_time.farm_tz(db, farm_id)
    since = now() - timedelta(days=PRICE_LOOKBACK_DAYS)
    lots = list(db.scalars(select(fm.FeedLot).where(fm.FeedLot.farm_id == farm_id, fm.FeedLot.unit_cost.is_not(None),
                                                    fm.FeedLot.source_type == "purchased", fm.FeedLot.received_at >= since)
                           .order_by(fm.FeedLot.received_at, fm.FeedLot.lot_code)))
    by_product: dict[tuple[str, str], list[fm.FeedLot]] = defaultdict(list)
    for lot in lots:
        by_product[(lot.feed_product_id, lot.unit)].append(lot)
    pids = list({pid for pid, _ in by_product})
    names = {p.id: p.name for p in db.scalars(select(fm.FeedProduct).where(fm.FeedProduct.id.in_(pids)))} if pids else {}
    sids = list({lot.supplier_id for lot in lots if lot.supplier_id})
    suppliers = {s.id: s.name for s in db.scalars(select(models.Supplier).where(models.Supplier.id.in_(sids)))} if sids else {}
    facts = []
    for (pid, unit), ls in sorted(by_product.items(), key=lambda kv: names.get(kv[0][0], kv[0][0])):
        name = names.get(pid, pid)
        if len(ls) >= 2 and ls[-2].unit_cost:
            last, before = ls[-1], ls[-2]
            ch = _pct(last.unit_cost, before.unit_cost)
            if abs(ch) >= CHANGE_PCT:
                facts.append(Fact(f"{name}: {last.unit_cost:.3f} USD per {unit} (lot {last.lot_code}, {farm_time.local_day(tz, last.received_at).isoformat()}) "
                                  f"against {before.unit_cost:.3f} (lot {before.lot_code}): {ch:+.1f} %.", round(ch, 1), "%",
                                  [{"type": "feed_product", "id": pid}], "change"))
        by_supplier: dict[str, list[float]] = defaultdict(list)
        for lot in ls:
            by_supplier[suppliers.get(lot.supplier_id) or lot.supplier_label or "supplier not recorded"].append(lot.unit_cost)
        if len(by_supplier) >= 2:
            avg = {s: sum(v) / len(v) for s, v in by_supplier.items()}
            lo_s, hi_s = min(avg, key=avg.get), max(avg, key=avg.get)
            gap = _pct(avg[hi_s], avg[lo_s])
            if gap is not None and gap >= CHANGE_PCT:
                facts.append(Fact(f"{name}: {hi_s} averaged {avg[hi_s]:.3f} USD per {unit} against {lo_s} at {avg[lo_s]:.3f} "
                                  f"({gap:.1f} % more), over {len(ls)} lots in {PRICE_LOOKBACK_DAYS} days.", round(gap, 1), "%",
                                  [{"type": "feed_product", "id": pid}], "comparison"))
    if not facts:
        return []
    return [Insight(
        key="dairy.feed.prices", domain="dairy", title=f"{len(facts)} feed price change(s) and supplier difference(s)",
        summary=f"Bought lots of the last {PRICE_LOOKBACK_DAYS} days: each feed's latest price against its previous lot, and its suppliers against each other.",
        severity="watch", facts=facts,
        assumptions=["Prices as recorded on the lots received; delivery, quality and payment terms are not compared here."],
        uncertainty=uncertainty("low", ["Read from the lots' recorded costs."]),
        actions=[{"kind": "review", "text": "Compare suppliers on quality (lab results) and terms too before choosing; purchases go through Procurement."}],
        method="feed lots received (unit cost), latest against previous, per supplier", generated_at=generated)]


def mix_changes(db: Session, farm_id: str) -> list[Insight]:
    """Formula versions fed in the period against the period before, beside the herd's litres per cow."""
    generated = now()
    (c0, c1), (p0, p1) = _periods(db, farm_id)
    tz = farm_time.farm_tz(db, farm_id)
    p_lo, _ = farm_time.day_bounds(tz, p0)
    _, c_hi = farm_time.day_bounds(tz, c1)
    c_lo, _ = farm_time.day_bounds(tz, c0)
    rows = db.execute(select(fm.FeedingEvent.occurred_at, fm.FeedBatch.formula_version_id, fm.FeedBatch.mix_number)
                      .join(fm.FeedingEventComponent, fm.FeedingEventComponent.event_id == fm.FeedingEvent.id)
                      .join(fm.FeedBatch, fm.FeedBatch.id == fm.FeedingEventComponent.batch_id)
                      .where(fm.FeedingEvent.farm_id == farm_id, fm.FeedingEvent.status == "recorded",
                             fm.FeedingEvent.occurred_at >= p_lo, fm.FeedingEvent.occurred_at < c_hi)).all()
    before = {v for at, v, _ in rows if v and ensure_utc(at) < c_lo}
    after = {v for at, v, _ in rows if v and ensure_utc(at) >= c_lo}
    new = after - before
    if not new or not before:
        return []
    versions = {v.id: v for v in db.scalars(select(fm.FeedFormulaVersion).where(fm.FeedFormulaVersion.id.in_(list(before | after))))}

    def label(vid):
        v = versions.get(vid)
        return f"{v.formula.name} v{v.version}" if v is not None and v.formula is not None else vid

    first_new = min(ensure_utc(at) for at, v, _ in rows if v in new)
    herd = milk_intel.herd_days(db, farm_id, PERIOD_DAYS * 2)
    pc_b = [r["per_cow"] for r in herd if p0 <= r["day"] <= p1 and r["per_cow"] is not None]
    pc_a = [r["per_cow"] for r in herd if c0 <= r["day"] <= c1 and r["per_cow"] is not None]
    facts = [Fact(f"From {farm_time.local_day(tz, first_new).isoformat()} the herd was fed {', '.join(sorted(label(v) for v in new))}; "
                  f"before: {', '.join(sorted(label(v) for v in before))}.", records=[{"type": "feeding_events", "farm_id": farm_id}], kind="feed")]
    for vid in sorted(new | before):
        v = versions.get(vid)
        if v is not None:
            parts = ", ".join(f"{c.target_percentage:g} % {db.get(fm.FeedProduct, c.feed_product_id).name}" for c in v.components
                              if c.target_percentage is not None and db.get(fm.FeedProduct, c.feed_product_id) is not None)
            if parts:
                facts.append(Fact(f"{label(vid)}: {parts}.", kind="feed", records=[{"type": "feed_product", "id": v.formula.feed_product_id}]))
    if len(pc_a) >= 5 and len(pc_b) >= 5:
        a, b = sum(pc_a) / len(pc_a), sum(pc_b) / len(pc_b)
        facts.append(Fact(f"Herd litres per cow: {b:.1f} L a day before, {a:.1f} L a day since ({_pct(a, b):+.1f} %), on complete days only.",
                          round(_pct(a, b), 1), "%", [{"type": "milk_records", "farm_id": farm_id}], "change"))
        facts.append(Fact("The change of mix and the change in milk happened in the same weeks; the records do not show that one caused the other "
                          "(stage of lactation, weather, health and other feeds changed too).", kind="explanation"))
    return [Insight(
        key="dairy.mix.changes", domain="dairy", title="The mix fed to the herd changed",
        summary="A new formula version was fed in the last 14 days; set beside the herd's milk at the same time, as an association.",
        severity="info", facts=facts,
        assumptions=["Formula versions as recorded on the numbered mixes fed."],
        uncertainty=uncertainty("moderate", ["An association in time, not a cause; the feed performance engine scores each mix against its baseline."]),
        actions=[{"kind": "review", "text": "See each mix's score on the Feed Performance page before drawing a conclusion."}],
        method="feeding records → numbered mixes → formula versions, two 14-day periods", generated_at=generated)]


def insights(db: Session, farm_id: str) -> list[Insight]:
    return herd_economics(db, farm_id) + feed_measurement(db, farm_id) + feed_prices(db, farm_id) + mix_changes(db, farm_id)


class ScenarioError(ValueError):
    pass


def scenario(db: Session, farm_id: str, formula_version_id: str, *, prices: dict[str, float] | None = None,
             substitute: dict[str, str] | None = None) -> dict:
    """The formula version's cost per kg at today's prices against the manager's what-if. Writes nothing."""
    prices, substitute = prices or {}, substitute or {}
    v = db.get(fm.FeedFormulaVersion, formula_version_id)
    if v is None or v.formula is None or v.formula.farm_id != farm_id:
        raise ScenarioError("Formula version not found")
    total = sum(c.target_quantity for c in v.components) or 0.0
    if total <= 0:
        raise ScenarioError("This formula version has no quantities")
    lines, now_cost, new_cost, unknown = [], 0.0, 0.0, []
    for c in v.components:
        p = db.get(fm.FeedProduct, c.feed_product_id)
        share = c.target_quantity / total
        price, src = lcs.price_of(db, p)
        to_id = substitute.get(p.id)
        q = db.get(fm.FeedProduct, to_id) if to_id else p
        if q is None or q.farm_id != farm_id:
            raise ScenarioError(f"Substitute for {p.name} not found")
        alt_price = prices.get(q.id)
        if alt_price is None:
            alt_price, _ = lcs.price_of(db, q) if q is not p else (price, src)
        if price is None or alt_price is None:
            unknown.append(p.name if price is None else q.name)
        now_cost += (price or 0.0) * share
        new_cost += (alt_price or 0.0) * share
        lines.append({"feed_product_id": p.id, "name": p.name, "share_pct": round(share * 100, 2), "price_per_kg": price, "price_source": src.get("source"),
                      "scenario_product": q.name, "scenario_price_per_kg": alt_price, "substituted": q is not p})
    # What it means per litre: kg of this formula's feed fed in the last 14 days per litre recorded.
    c0, c1, lo, hi = farm_time.complete_days(db, farm_id, PERIOD_DAYS)
    kg = sum(q for (q,) in db.execute(select(fm.FeedingEventComponent.quantity_offered)
                                      .join(fm.FeedingEvent, fm.FeedingEvent.id == fm.FeedingEventComponent.event_id)
                                      .where(fm.FeedingEvent.farm_id == farm_id, fm.FeedingEvent.status == "recorded",
                                             fm.FeedingEvent.occurred_at >= lo, fm.FeedingEvent.occurred_at < hi,
                                             fm.FeedingEventComponent.feed_product_id == v.formula.feed_product_id,
                                             fm.FeedingEventComponent.unit == "kg")).all())
    litres = profit.report(db, farm_id, c0, c1)["totals"]["total_l"] or 0.0
    kg_per_l = kg / litres if litres else None
    complete = not unknown
    return {
        "formula": v.formula.name, "version": v.version, "status": v.status, "lines": lines,
        "cost_per_kg_now": round(now_cost, 4) if complete else None, "cost_per_kg_scenario": round(new_cost, 4) if complete else None,
        "change_pct": round(_pct(new_cost, now_cost), 1) if complete and now_cost else None,
        "kg_per_litre": round(kg_per_l, 3) if kg_per_l is not None else None,
        "cost_per_litre_change": round((new_cost - now_cost) * kg_per_l, 4) if complete and kg_per_l is not None else None,
        "unknown_prices": unknown,
        "nutrients_checked": False,
        "notes": ["Nothing is changed: no formula, version, price or order is written.",
                  "A substitution is not checked for nutrients; draft a balanced version with least-cost formulation and have it approved."]
                 + (["Per litre: at the last 14 days' feeding of this mix, which may change."] if kg_per_l is not None else
                    ["No feeding of this mix with milk in the last 14 days: the per-litre effect cannot be given."]),
        "writes": "none",
    }
