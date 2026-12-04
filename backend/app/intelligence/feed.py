"""Feed intelligence: stock cover, numbered-mix performance, open feed
alerts and what feed costs against the milk it goes with. Every figure is
the feed module's own (feed forecast, feed performance engine, effective
feed value), read and worded here — never recomputed differently.
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import feed_models as fm
from app.intelligence.evidence import Fact, Insight, completeness, uncertainty
from app.repositories.base import ensure_utc, now
from app.services import feed_forecast_service as forecast
from app.services import feed_performance_service as perf

RISK = ("stockout_risk", "below_minimum", "reorder")


def stock_insights(db: Session, farm_id: str) -> list[Insight]:
    generated = now()
    rows = forecast.cover_for_products(db, farm_id)
    with_demand = [r for r in rows if r["daily_demand"]]
    at_risk = sorted((r for r in rows if r["status"] in RISK), key=lambda r: (r["days_of_cover"] is None, r["days_of_cover"] or 0))
    facts = []
    for r in at_risk:
        unit = r["unit"]
        facts.append(Fact(
            f"{r['name']}: {r['available']:g} {unit} available, {r['daily_demand']:g} {unit} a day ({r['demand_source']}), "
            f"{r['days_of_cover']} day(s) of cover" + (f", lead time {r['lead_time_days']:g} d" if r["lead_time_days"] is not None else ", lead time unknown")
            + f" — {r['status'].replace('_', ' ')}" + (f" ({'; '.join(r['reasons'][:2])})" if r["reasons"] else "") + ".",
            r["days_of_cover"], "days", [{"type": "feed_product", "id": r["feed_product_id"]}, {"type": "inventory_ledger", "feed_product_id": r["feed_product_id"]}],
            "stock"))
    no_demand = [r["name"] for r in rows if not r["daily_demand"]]
    out = []
    if at_risk:
        out.append(Insight(
            key="feed.stock.risk", domain="feed", title=f"{len(at_risk)} feed(s) running short",
            summary="Available stock (reservations and quarantine taken off) against the daily demand of the feeding programs, or past use where no program says.",
            severity="act" if any(r["status"] == "stockout_risk" for r in at_risk) else "watch", facts=facts,
            assumptions=["Demand stays at today's programs (or the recent average use where no program applies).",
                         "Stock that is quarantined, blocked or reserved is not counted as available."],
            completeness=completeness(len(rows), len(with_demand), [f"no demand known: {n}" for n in no_demand], "feeds with a known demand"),
            uncertainty=uncertainty("low" if all(r["demand_source"] == "programs" for r in at_risk) else "moderate",
                                    ["Demand from feeding programs." if all(r["demand_source"] == "programs" for r in at_risk)
                                     else "Part of the demand is estimated from past use."]),
            actions=[{"kind": "procure", "text": f"Review the purchase proposal for {r['name']}.", "entity_type": "feed_product", "entity_id": r["feed_product_id"]}
                     for r in at_risk[:5]],
            method="feed forecast: available ÷ daily demand, against lead time and reorder policy", generated_at=generated))
    else:
        out.append(Insight(
            key="feed.stock.risk", domain="feed", title="No feed is running short",
            summary=f"{len(with_demand)} feed(s) with a known demand all have enough cover for their lead time.",
            facts=[Fact(f"{r['name']}: {r['days_of_cover']} day(s) of cover.", r["days_of_cover"], "days", [{"type": "feed_product", "id": r["feed_product_id"]}], "stock")
                   for r in with_demand[:8] if r["days_of_cover"] is not None],
            completeness=completeness(len(rows), len(with_demand), [f"no demand known: {n}" for n in no_demand], "feeds with a known demand"),
            uncertainty=uncertainty("low", ["From the stock ledger and the feeding programs."]),
            method="feed forecast", generated_at=generated))
    return out


def mix_insights(db: Session, farm_id: str, limit: int = 6) -> list[Insight]:
    generated = now()
    scores = list(db.scalars(select(fm.FeedBatchPerformanceScore).where(fm.FeedBatchPerformanceScore.farm_id == farm_id)
                             .order_by(fm.FeedBatchPerformanceScore.evaluated_at.desc()).limit(limit)))
    alerts = list(db.scalars(select(fm.FeedPerformanceAlert).where(fm.FeedPerformanceAlert.farm_id == farm_id, fm.FeedPerformanceAlert.status != "resolved")
                             .order_by(fm.FeedPerformanceAlert.detected_at.desc()).limit(10)))
    out = []
    if scores:
        facts = []
        for s in scores:
            d = perf.batch_score_dict(db, s)
            # The engine scores 0–1 (1 = as good as it gets); said here out of 100.
            parts = [f"{k.replace('_score', '').replace('_', ' ')} {d[k] * 100:.0f}" for k in ("formula_compliance_score", "production_response_score",
                                                                                                "intake_response_score", "economic_score") if d.get(k) is not None]
            overall = round(d["overall_score"] * 100) if d.get("overall_score") is not None else None
            facts.append(Fact(
                f"Mix #{d['mix_number']} ({d['product_name']}): overall score {overall} out of 100" if overall is not None
                else f"Mix #{d['mix_number']} ({d['product_name']}): not scored yet",
                overall, "score/100", [{"type": "feed_batch", "id": d["feed_batch_id"]}], "mix")
            )
            if parts:
                facts[-1].statement += f" ({', '.join(parts)} out of 100)"
            exposure = (f"; eaten by {d['exposed_head_count']} head over {d['exposure_days']:g} day(s)."
                        if d.get("exposed_head_count") and d.get("exposure_days") else "; no animals recorded eating it yet, so its effect is not measured.")
            facts[-1].statement += exposure
        out.append(Insight(
            key="feed.mixes", domain="feed", title=f"How the last {len(scores)} numbered mixes performed",
            summary="Each mix is scored by the feed performance engine against its formula, the intake and the milk of the animals that ate it.",
            facts=facts,
            assumptions=["A score compares the animals fed the mix with their own baseline; a change in weather, health or lactation stage is a confounder, not excluded."],
            uncertainty=uncertainty("moderate", ["Associations in time between a mix and production, not proven causes."]),
            method="feed performance engine (batch scores)", generated_at=generated))
    if alerts:
        out.append(Insight(
            key="feed.alerts", domain="feed", title=f"{len(alerts)} open feed performance alert(s)",
            summary="Raised by the feed performance engine; each names its evidence.",
            severity="watch" if all(a.severity in ("low", "medium") for a in alerts) else "act",
            facts=[Fact(f"{a.title}: {a.explanation}", kind="alert", records=[{"type": "feed_performance_alert", "id": a.id}]) for a in alerts],
            uncertainty=uncertainty("moderate", ["The engine records its baseline and confounders with each alert."]),
            actions=[{"kind": "review", "text": "Review each alert on the Feed Performance page and record what was done."}],
            method="feed performance engine (alerts)", generated_at=generated))
    return out


def economics_insights(db: Session, farm_id: str) -> list[Insight]:
    generated = now()
    v = perf.effective_feed_value(db, farm_id, days=7)
    facts = [Fact(f"Feed cost over the last {v['window_days']} days: {v['feed_cost']:.2f} USD.", v["feed_cost"], "USD", [{"type": "feeding_events", "days": 7}]),
             Fact(f"Milk recorded over the same days: {v['milk_litres']:.1f} L.", v["milk_litres"], "L", [{"type": "milk_records", "days": 7}])]
    if v["cost_per_litre"] is not None:
        facts.append(Fact(f"Feed cost per litre of milk: {v['cost_per_litre']:.3f} USD.", v["cost_per_litre"], "USD/L", kind="ratio"))
    if v["milk_price_per_litre"] is not None:
        facts.append(Fact(f"Milk price (milk sales of the last 90 days): {v['milk_price_per_litre']:.3f} USD per litre.", v["milk_price_per_litre"], "USD/L",
                          [{"type": "sales", "product_type": "milk", "days": 90}]))
    if v["revenue_less_feed_cost"] is not None:
        facts.append(Fact(f"Milk value less feed cost over the {v['window_days']} days: {v['revenue_less_feed_cost']:.2f} USD.", v["revenue_less_feed_cost"], "USD", kind="ratio"))
    return [Insight(
        key="feed.economics", domain="feed", title="Feed cost against the milk",
        summary=(f"{v['cost_per_litre']:.3f} USD of feed per litre over the last {v['window_days']} days." if v["cost_per_litre"] is not None
                 else "Feed cost per litre cannot be worked out yet."),
        facts=facts, assumptions=["All feed recorded on the farm is set against all milk recorded, the dry cows' and young stock's feed included."],
        completeness={"expected": None, "present": None, "ratio": None, "unit": "figures", "missing": v["missing"],
                      "note": ("Missing: " + "; ".join(v["missing"]) + ".") if v["missing"] else "Every figure has its data."},
        uncertainty=uncertainty("moderate" if v["missing"] else "low", v["missing"] or ["From recorded feeding events, milk records and sales."]),
        method="effective feed value (feed performance engine)", generated_at=generated)]


def insights(db: Session, farm_id: str) -> list[Insight]:
    return stock_insights(db, farm_id) + mix_insights(db, farm_id) + economics_insights(db, farm_id)


def animal_feed_fact(db: Session, animal, days: int = 7) -> Fact | None:
    """What she was fed in the last days, from the feeding records (her own
    and her groups'), worded for her context."""
    from app.services import farm_time
    from app.services.feeding_program_service import groups_of_animal
    from app.services.milk_investigation_service import _feed_window

    _, _, lo, hi = farm_time.last_days(db, animal.farm_id, days)
    subjects = [("animal", animal.id)] + [("group", g.id) for g in groups_of_animal(db, animal)]
    w = _feed_window(db, subjects, lo, hi)
    if not w["events"]:
        return Fact(f"No feeding recorded for {animal.name} or her group in the last {days} days.", kind="unknown")
    return Fact(f"Fed in the last {days} days ({w['events']} feeding record(s)): {', '.join(sorted(w['products'].values()))}"
                + (f"; mixes {', '.join(sorted(w['mixes'].values()))}" if w["mixes"] else "") + f"; about {w['kg_per_head']:.1f} kg per head in all.",
                round(w["kg_per_head"], 1), "kg", [{"type": "feeding_events", "animal_id": animal.id, "days": days}], "feed")


def _ts(x):
    return ensure_utc(x).isoformat() if x else None
