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

import math
from collections import defaultdict
from datetime import timedelta
from statistics import median

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.domain import models
from app.feeding import uom
from app.intelligence import milk as milk_intel
from app.intelligence.evidence import Fact, Insight, completeness, uncertainty
from app.repositories.base import ensure_utc, now
from app.services import animal_profitability_service as profit
from app.services import farm_time
from app.services import feed_policy_service as policy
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


EPS = 1e-9


def _species_rows(rep: dict) -> dict[str, list[dict]]:
    """The animals milked in the period, by species: litres of one are never added to another's."""
    by: dict[str, list[dict]] = defaultdict(list)
    for a in rep["animals"]:
        by[a["species"]].append(a)
    return dict(sorted(by.items(), key=lambda kv: -sum(a["total_l"] or 0 for a in kv[1])))


def _summary(rep: dict, rows: list[dict]) -> dict:
    """Litres, the feed fed while in milk, and milk value, for these animals."""
    litres = sum(a["total_l"] or 0 for a in rows)
    saleable = sum(a["saleable_l"] or 0 for a in rows)
    feed = sum(a["feed_cost_lactating"] or 0 for a in rows)
    dry = sum((a["feed_cost"] or 0) - (a["feed_cost_lactating"] or 0) for a in rows)
    unpriced = sum(a["feed_unpriced_kg_lactating"] or 0 for a in rows)
    price = rep["milk_price"]["price_per_liter"]
    value = saleable * price if price is not None else None
    margins = [a["margin"] for a in rows]
    known = sum(margins) if margins and all(m is not None for m in margins) else None
    return {"litres": litres, "litres_day": litres / rep["days"] if rep["days"] else None, "feed": feed, "dry_feed": max(dry, 0.0), "value": value,
            # No priced feed is not free feed: the ratio is unavailable, never zero.
            "feed_per_l": feed / litres if feed > EPS and litres else None,
            "over_feed_per_l": (value - feed) / litres if value is not None and feed > EPS and litres else None,
            "known_margin_per_l": known / litres if known is not None and litres else None,
            "unknown": sorted({u for a in rows for u in a["unknown"]}),
            "unpriced_kg": unpriced, "price": price, "price_basis": rep["milk_price"]["basis"]}


def _feed_quality(s: dict, done: int, expected: int, schedule: bool) -> tuple[str, list[str]]:
    if s["feed_per_l"] is None:
        return "unavailable", ["No priced feed fed to animals in milk, or no milk recorded, in the period."]
    reasons = []
    if expected and done < expected:
        reasons.append(f"{expected - done} of {expected} cow-days without every milking: unrecorded milk makes each litre look dearer.")
    if s["unpriced_kg"] > EPS:
        reasons.append(f"{s['unpriced_kg']:.1f} kg fed without a price is not in the feed cost.")
    if not schedule:
        reasons.append("No milking schedule is set: a complete day is judged from the milkings the farm usually records.")
    return ("provisional" if reasons else "verified"), reasons


def _value_quality(s: dict, feed_q: tuple[str, list[str]]) -> tuple[str, list[str]]:
    if s["price"] is None:
        return "unavailable", ["No milk price: no milk sold yet."]
    if feed_q[0] == "unavailable":
        return "unavailable", feed_q[1]
    reasons = list(feed_q[1])
    if s["price_basis"] != "period_average":
        reasons.append("No milk sold in the period: valued at the last price sold at before it.")
    return ("provisional" if reasons else "verified"), reasons


def _species_label(db: Session, code: str) -> str:
    from app.domain import livestock_models as lm

    sp = db.get(lm.Species, code)
    return sp.name_en if sp is not None else code


def herd_economics(db: Session, farm_id: str) -> list[Insight]:
    generated = now()
    (c0, c1), (p0, p1) = _periods(db, farm_id)
    cur = profit.report(db, farm_id, c0, c1)
    prev = profit.report(db, farm_id, p0, p1)
    groups = _species_rows(cur) or {None: []}
    prev_groups = _species_rows(prev)
    out: list[Insight] = []
    for species, rows in groups.items():
        out += _herd_economics(db, farm_id, generated, cur, prev, species, rows, prev_groups.get(species, []), many=len(groups) > 1,
                               periods=((c0, c1), (p0, p1)))
    return out


def _herd_economics(db, farm_id, generated, cur, prev, species, rows, prev_rows, *, many: bool, periods) -> list[Insight]:
    (c0, c1), (p0, p1) = periods
    s, b = _summary(cur, rows), _summary(prev, prev_rows)
    herd = milk_intel.herd_days(db, farm_id, PERIOD_DAYS * 2, species=species)
    schedule = bool(herd) and all(r.get("routine_source") == "schedule" for r in herd if c0 <= r["day"] <= c1 and r["cows_in_milk"])
    c_done, c_exp = _complete_share(herd, c0, c1)
    p_done, p_exp = _complete_share(herd, p0, p1)
    who = f"{_species_label(db, species)}: " if many and species else ""
    subject = {"type": "species", "id": species} if species else None
    rec_cur = [{"type": "milk_records", "farm_id": farm_id, "from": c0.isoformat(), "to": c1.isoformat()},
               {"type": "feeding_events", "farm_id": farm_id, "from": c0.isoformat(), "to": c1.isoformat()}]
    rec_prev = [{"type": "milk_records", "farm_id": farm_id, "from": p0.isoformat(), "to": p1.isoformat()},
                {"type": "feeding_events", "farm_id": farm_id, "from": p0.isoformat(), "to": p1.isoformat()}]
    out: list[Insight] = []
    window = f"{c0.isoformat()} to {c1.isoformat()}"
    def litres_ref(start, end, litres):  # recounted by verify.py with a query of its own
        return {"type": "milk_records", "farm_id": farm_id, "from": start.isoformat(), "to": end.isoformat(), "species": species,
                "recount": {"liters": round(litres, 1)}}

    facts = [Fact(f"{who}{window}: {s['litres']:.1f} L recorded, {s['litres_day']:.1f} L a day.", round(s["litres_day"], 1), "L/day",
                  [litres_ref(c0, c1, s["litres"])] + rec_cur[1:])]
    if b["litres"]:
        facts.append(Fact(f"{who}The {PERIOD_DAYS} days before: {b['litres']:.1f} L recorded, {b['litres_day']:.1f} L a day.",
                          round(b["litres_day"], 1), "L/day", [litres_ref(p0, p1, b["litres"])] + rec_prev[1:]))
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
    if not schedule:
        missing.append("the farm's milking schedule (completeness is judged from the usual milkings)")
    feed_q = _feed_quality(s, c_done, c_exp, schedule)
    value_q = _value_quality(s, feed_q)
    assumptions = ["Feed of the animals milked in the period, counted only while they were in milk (an open lactation): their own "
                   "feedings and their equal share of group feedings. Dry days, young stock and other species are not in it.",
                   "Feed is costed at what each feeding was recorded at (its lot's cost); saleable milk at the farm's average sale price.",
                   "Milk value less feed cost is not profit: veterinary, labour, power and the farm's other costs are not taken off."]
    if s["feed_per_l"] is None:
        facts.append(Fact(f"{who}Feed cost per litre: unavailable.", None, "USD/L", [], "completeness", quality="unavailable",
                          quality_reasons=feed_q[1]))
        out.append(Insight(
            key="dairy.economics.herd", domain="dairy", title="Feed cost per litre cannot be worked out yet",
            summary="It needs priced feeding records and milk records in the same days.", severity="watch", facts=facts,
            assumptions=assumptions, completeness=completeness(c_exp, c_done, missing, "complete cow-days"),
            uncertainty=uncertainty("high", reasons or ["No priced feed or no milk recorded in the period."]),
            actions=[{"kind": "record", "text": "Record feedings from priced lots and every milking."}], subject=subject,
            method="cow profitability report, last 14 complete days", generated_at=generated))
        return out
    change = _pct(s["feed_per_l"], b["feed_per_l"])
    facts.append(Fact(f"{who}Feed cost: {s['feed']:.2f} USD, {s['feed_per_l']:.3f} USD per litre (feed fed while in milk).",
                      round(s["feed_per_l"], 3), "USD/L", rec_cur, quality=feed_q[0], quality_reasons=feed_q[1]))
    if s["dry_feed"] > 0.005:
        facts.append(Fact(f"{who}{s['dry_feed']:.2f} USD of feed given to these animals while dry is left out of the cost per litre.",
                          round(s["dry_feed"], 2), "USD", rec_cur, "completeness"))
    if b["feed_per_l"] is not None:
        facts.append(Fact(f"{who}The {PERIOD_DAYS} days before: {b['feed_per_l']:.3f} USD of feed per litre.", round(b["feed_per_l"], 3), "USD/L", rec_prev))
        facts.append(Fact(f"{who}Change in feed cost per litre: {change:+.1f} %.", round(change, 1), "%", rec_cur + rec_prev, "change"))
    if s["over_feed_per_l"] is not None:
        facts.append(Fact(f"{who}Milk value less feed cost: {s['over_feed_per_l']:.3f} USD per litre at {s['price']:.3f} USD a litre of milk. "
                          "Not profit: other costs are not taken off.",
                          round(s["over_feed_per_l"], 3), "USD/L", rec_cur + [{"type": "sales", "product_type": "milk", "farm_id": farm_id}],
                          quality=value_q[0], quality_reasons=value_q[1]))
    else:
        facts.append(Fact(f"{who}Milk value less feed cost per litre: unavailable ({' '.join(value_q[1]).rstrip('.').lower()}). "
                          "Not profit either way: profit needs every other cost too.", None, "USD/L", [], "completeness", quality="unavailable",
                          quality_reasons=value_q[1]))
    if s["known_margin_per_l"] is not None:
        kq = ("provisional", ["Costs without a price: " + ", ".join(u.replace("_", " ") for u in s["unknown"]) + "."]) if s["unknown"] else \
            ("provisional" if value_q[0] != "verified" else "verified", value_q[1])
        facts.append(Fact(f"{who}Over every cost the records give these animals (feed, medicine, vet, labour, power): "
                          f"{s['known_margin_per_l']:.3f} USD per litre. Still not the farm's net profit: overheads, repairs, depreciation "
                          "and young stock are not in it.", round(s["known_margin_per_l"], 3), "USD/L", rec_cur, quality=kq[0], quality_reasons=kq[1]))
    if b["over_feed_per_l"] is not None:
        facts.append(Fact(f"{who}The {PERIOD_DAYS} days before: {b['over_feed_per_l']:.3f} USD per litre over feed.", round(b["over_feed_per_l"], 3),
                          "USD/L", rec_prev))
    up, down = change is not None and change >= CHANGE_PCT, change is not None and change <= -CHANGE_PCT
    title = (f"Feed cost per litre up {change:.0f} %" if up else f"Feed cost per litre down {abs(change):.0f} %" if down
             else "Feed cost per litre: nothing to compare with before" if change is None else "Feed cost per litre is steady")
    out.append(Insight(
        key="dairy.economics.herd", domain="dairy", title=title,
        summary=f"{s['feed_per_l']:.3f} USD of feed per litre over the last {PERIOD_DAYS} days"
                + (f" against {b['feed_per_l']:.3f} USD the {PERIOD_DAYS} before." if b["feed_per_l"] is not None else "; nothing to compare with before."),
        severity="watch" if up else "info", facts=facts, assumptions=assumptions, subject=subject,
        completeness=completeness(c_exp, c_done, missing, "complete cow-days"),
        uncertainty=uncertainty("low" if not reasons else "moderate" if len(reasons) == 1 else "high", reasons or ["Milk and priced feed are recorded for both periods."]),
        actions=([{"kind": "review", "text": "Look at which feeds and prices moved (feed prices, mixes) before changing anything; the nutritionist and the manager decide."}]
                 if up else []),
        method="cow profitability report (P3): feed fed while in milk ÷ litres recorded, last 14 complete days against the 14 before", generated_at=generated))

    # The cows: feed per litre and value over feed, against the herd's median.
    cows = [a for a in rows if (a["total_l"] or 0) >= MIN_COW_LITRES and a["feed_cost_per_liter_lactating"] is not None
            and (a["feed_cost_lactating"] or 0) > EPS]
    if len(cows) >= 3:
        per_l = {a["animal_id"]: a["feed_cost_per_liter_lactating"] for a in cows}
        med = median(per_l.values())
        dear = sorted((a for a in cows if per_l[a["animal_id"]] > med * (1 + CHANGE_PCT / 100)), key=lambda a: -per_l[a["animal_id"]])[:5]
        cfacts = [Fact(f"{who}Herd median: {med:.3f} USD of feed per litre over {len(cows)} cows with at least {MIN_COW_LITRES:g} L in the period.",
                       round(med, 3), "USD/L", rec_cur)]
        for a in dear:
            over = f"; {a['margin_per_liter']:.3f} USD per litre over all known costs" if a["margin_per_liter"] is not None else ""
            cfacts.append(Fact(f"{a['name']}: {per_l[a['animal_id']]:.3f} USD of feed per litre on {a['total_l']:.1f} L{over}.",
                               per_l[a["animal_id"]], "USD/L", [{"type": "animal", "id": a["animal_id"]},
                                                               {"type": "milk_records", "animal_id": a["animal_id"]},
                                                               {"type": "feeding_events", "animal_id": a["animal_id"]}]))
        if any(a["unknown"] for a in cows):
            cfacts.append(Fact(f"{sum(1 for a in cows if a['unknown'])} cow(s) have figures missing: "
                               + "; ".join(sorted({u.replace('_', ' ') for a in cows for u in a['unknown']})) + ".", kind="completeness"))
        out.append(Insight(
            key="dairy.economics.cows", domain="dairy",
            title=f"{len(dear)} cow(s) cost more in feed per litre than the herd" if dear else "No cow stands out on feed cost per litre",
            summary=f"Each cow's feed per litre over the last {PERIOD_DAYS} days against the herd's median of {med:.3f} USD.",
            severity="watch" if dear else "info", facts=cfacts, subject=subject,
            assumptions=["A group feeding is shared equally by the heads it fed: a cow eating more or less than her share is not seen.",
                         "Only feed fed while she was in milk is counted.",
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
    """A what-if that cannot be worked out as asked; `status` is the HTTP answer (404 not found, 422 refused)."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


MAX_PRICE_PER_KG = 1000.0   # USD: above this a price is a typing error, not a feed
SCENARIO_NOTES = [
    "A cost comparison only: nothing is changed — no formula, version, price, stock, order or feeding program is written.",
    "A substitution is not checked for nutrients and is not a nutritional or veterinary approval: draft a balanced version with "
    "least-cost formulation and have it approved by the nutritionist and the manager before it is mixed.",
]


def _product(db: Session, farm_id: str, pid: str) -> fm.FeedProduct:
    p = db.get(fm.FeedProduct, pid)
    if p is None or p.farm_id != farm_id:
        raise ScenarioError(f"Feed product {pid} not found", 404)
    return p


def _price(value, name: str) -> float:
    try:
        v = float(value)
    except (TypeError, ValueError):
        raise ScenarioError(f"The price of {name} must be a number") from None
    if not math.isfinite(v):
        raise ScenarioError(f"The price of {name} must be a finite number")
    if v < 0:
        raise ScenarioError(f"The price of {name} cannot be negative")
    if v > MAX_PRICE_PER_KG:
        raise ScenarioError(f"The price of {name} ({v:g} USD per kg) is not a feed price; check the figure")
    return v


def _kg_unit(p: fm.FeedProduct) -> bool:
    if not p.unit or p.unit == "kg":
        return True
    try:
        uom.convert(1.0, p.unit, "kg")
        return True
    except Exception:  # noqa: BLE001 - a unit that is not a weight
        return False


def scenario(db: Session, farm_id: str, formula_version_id: str, *, prices: dict[str, float] | None = None,
             substitute: dict[str, str] | None = None) -> dict:
    """The formula version's cost per kg at today's prices against the manager's what-if. Writes nothing.

    Refused (422): a price that is not a finite number from 0 to MAX_PRICE_PER_KG, a price for a feed that is not
    in this scenario, a substitution for a feed the version does not contain, a feed substituted by itself, by a
    feed that is not active or not weighed, or by a feed the farm's feed-usage policy does not allow in this formula.
    Not found (404): the version, or a feed named, is not this farm's.
    """
    prices, substitute = dict(prices or {}), dict(substitute or {})
    v = db.get(fm.FeedFormulaVersion, formula_version_id)
    if v is None or v.formula is None or v.formula.farm_id != farm_id:
        raise ScenarioError("Formula version not found", 404)
    total = sum(c.target_quantity or 0.0 for c in v.components)
    if total <= 0:
        raise ScenarioError("This formula version has no quantities")
    component_ids = {c.feed_product_id for c in v.components}
    target = policy.Target(species_code=v.formula.species_code, partial=True, label=f"the formula {v.formula.name}")
    for frm, to in substitute.items():
        a, b = _product(db, farm_id, frm), _product(db, farm_id, to)
        if frm not in component_ids:
            raise ScenarioError(f"{a.name} is not in {v.formula.name} v{v.version}: only its own feeds can be substituted")
        if frm == to:
            raise ScenarioError(f"{a.name} cannot be substituted by itself")
        if b.status != "active":
            raise ScenarioError(f"{b.name} is not an active feed")
        if not _kg_unit(b):
            raise ScenarioError(f"{b.name} is counted in {b.unit}, not by weight: it cannot replace {a.name} kilo for kilo")
        share = sum(c.target_quantity or 0 for c in v.components if c.feed_product_id == frm) / total * 100
        decision = policy.evaluate(db, b, target, inclusion_pct=share, through_formula=True)
        if not decision.allowed:
            raise ScenarioError(" ".join(decision.reasons))
    used = (component_ids - set(substitute)) | set(substitute.values())
    clean: dict[str, float] = {}
    for pid, value in prices.items():
        p = _product(db, farm_id, pid)
        if pid not in used:
            raise ScenarioError(f"A price was given for {p.name}, which is not in this scenario")
        clean[pid] = _price(value, p.name)

    lines, now_cost, new_cost, unknown = [], 0.0, 0.0, []
    for c in v.components:
        p = db.get(fm.FeedProduct, c.feed_product_id)
        share = (c.target_quantity or 0.0) / total
        price, src = lcs.price_of(db, p)
        to_id = substitute.get(p.id)
        q = db.get(fm.FeedProduct, to_id) if to_id else p
        alt_price = clean.get(q.id)
        alt_src = "typed" if alt_price is not None else None
        if alt_price is None:
            alt_price, alt = lcs.price_of(db, q) if q is not p else (price, src)
            alt_src = alt.get("source")
        if price is None or alt_price is None:
            unknown.append(p.name if price is None else q.name)
        now_cost += (price or 0.0) * share
        new_cost += (alt_price or 0.0) * share
        lines.append({"feed_product_id": p.id, "name": p.name, "share_pct": round(share * 100, 2), "price_per_kg": price, "price_source": src.get("source"),
                      "scenario_product_id": q.id, "scenario_product": q.name, "scenario_price_per_kg": alt_price, "scenario_price_source": alt_src,
                      "substituted": q is not p})
    complete = not unknown
    per_kg_change = new_cost - now_cost

    # What it means per litre: this mix's kg eaten by animals while they were in milk, per litre those animals gave.
    # Feed of the same mix given to dry animals, young stock, other species or heads a group feeding cannot name is
    # not in the ratio, and is counted apart.
    c0, c1, lo, hi = farm_time.complete_days(db, farm_id, PERIOD_DAYS)
    pid = v.formula.feed_product_id
    farm_kg = sum(q or 0.0 for (q,) in db.execute(select(fm.FeedingEventComponent.quantity_offered)
                                                 .join(fm.FeedingEvent, fm.FeedingEvent.id == fm.FeedingEventComponent.event_id)
                                                 .where(fm.FeedingEvent.farm_id == farm_id, fm.FeedingEvent.status == "recorded",
                                                        fm.FeedingEvent.event_type.in_(profit.FED),
                                                        fm.FeedingEvent.occurred_at >= lo, fm.FeedingEvent.occurred_at < hi,
                                                        fm.FeedingEventComponent.feed_product_id == pid,
                                                        fm.FeedingEventComponent.unit == "kg")).all())
    rep = profit.report(db, farm_id, c0, c1)
    per_species = []
    attributed = 0.0
    for species, rows in _species_rows(rep).items():
        eaters = [a for a in rows if ((a["feed_by_product"].get(pid) or {}).get("kg_lactating") or 0) > EPS]
        kg = sum(a["feed_by_product"][pid]["kg_lactating"] for a in eaters)
        attributed += kg
        litres = sum(a["total_l"] or 0 for a in eaters)
        if not eaters or not litres:
            continue
        kpl = kg / litres
        per_species.append({"species": species, "animals": len(eaters), "kg": round(kg, 1), "litres": round(litres, 1),
                            "kg_per_litre": round(kpl, 3),
                            "cost_per_litre_now": round(now_cost * kpl, 4) if complete else None,
                            "cost_per_litre_change": round(per_kg_change * kpl, 4) if complete else None})
    per_species.sort(key=lambda x: (x["species"] != v.formula.species_code, -x["kg"]))
    main = per_species[0] if per_species else None
    herd = milk_intel.herd_days(db, farm_id, PERIOD_DAYS, species=main["species"]) if main else []
    c_done, c_exp = _complete_share(herd, c0, c1)
    quality_reasons = []
    if not complete:
        quality_reasons.append("No price for: " + ", ".join(sorted(set(unknown))) + ".")
    if main is None:
        quality_reasons.append("No feeding of this mix to animals in milk in the last 14 days: the per-litre effect cannot be given.")
    else:
        if c_exp and c_done < c_exp:
            quality_reasons.append(f"{c_exp - c_done} of {c_exp} cow-days without every milking: the litres, so the kg per litre, are uncertain.")
        if not all(r.get("routine_source") == "schedule" for r in herd if r["cows_in_milk"]):
            quality_reasons.append("No milking schedule is set: complete days are judged from the usual milkings.")
    quality = "unavailable" if not complete or main is None else ("provisional" if quality_reasons else "verified")
    excluded = max(farm_kg - attributed, 0.0)
    return {
        "formula": v.formula.name, "version": v.version, "status": v.status, "species": v.formula.species_code, "lines": lines,
        "comparison": "cost_only", "nutrients_checked": False, "veterinary_approval": False, "approved_for_use": False,
        "cost_per_kg_now": round(now_cost, 4) if complete else None, "cost_per_kg_scenario": round(new_cost, 4) if complete else None,
        "change_pct": round(_pct(new_cost, now_cost), 1) if complete and now_cost else None,
        "kg_per_litre": main["kg_per_litre"] if main else None,
        "cost_per_litre_change": main["cost_per_litre_change"] if main else None,
        "per_litre": per_species,
        "fed_kg": {"farm": round(farm_kg, 1), "to_animals_in_milk": round(attributed, 1), "excluded": round(excluded, 1)},
        "quality": quality, "quality_reasons": quality_reasons,
        "unknown_prices": unknown,
        "notes": SCENARIO_NOTES
                 + ([f"Per litre: {main['kg']:.1f} kg of this mix eaten by {main['animals']} animal(s) while in milk over the last {PERIOD_DAYS} days, "
                     f"for the {main['litres']:.1f} L they gave; the intake may change."] if main else
                    ["No feeding of this mix with milk in the last 14 days: the per-litre effect cannot be given."])
                 + ([f"{excluded:.1f} kg of this mix fed to dry animals, young stock, other species or unnamed group heads is not in the per-litre figure."]
                    if excluded > 0.05 else []),
        "writes": "none",
    }
