"""Farm-wide financial intelligence (v0.8.32, Track B3). Read-only.

Every amount is the books' own (finance_service.profit_loss: sales, expenses and bills, feed fed, medicine received,
farm-visit costs) or the dairy's own (animal_profitability_service: milk sold, feed, medicine, vet, labour attributed
at pay rates, power, per cow). The words are fixed, and said beside every figure:

    gross margin         an activity's revenue less its direct inputs: feed (feed fed, feed expenses) for the animals,
                         seeds and fertiliser for the crops, packaging for Mouneh
    contribution margin  revenue less every cost recorded against the activity (direct inputs, veterinary, labour,
                         fuel, repairs …); what the activity contributes to the farm's general costs
    net profit           all revenue less all recorded costs, general ones included. It is VERIFIED only when no cost
                         is known to be missing; otherwise it is PROVISIONAL and the missing costs are named. A
                         provisional figure is never presented as the farm's profit.

Compared periods are whole calendar months (the last complete month against the one before); a month still running
is never compared with a full one.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import crop_models as cm
from app.domain import feed_models as fm
from app.domain import models
from app.intelligence.evidence import Fact, Insight, uncertainty
from app.repositories.base import ensure_utc, now
from app.services import farm_time

DIRECT_LINES = {"feed_fed", "expense:feed", "expense:seeds", "expense:fertilizer", "expense:packaging"}
ANOMALY_RATIO = 1.5      # a cost line at least 1.5 times its usual month
ANOMALY_MIN_USD = 20.0   # and more than this above it
ANOMALY_MONTHS = 3       # usual = the mean of the 3 months before, when at least 2 of them had the line
CHANGE_PCT = 15.0
LINE_WORDS = {"feed_fed": "feed fed", "medicine_received": "medicine received", "visit_costs": "farm-visit costs"}


def line_label(line: str) -> str:
    return LINE_WORDS.get(line, line.removeprefix("expense:").replace("_", " "))


def _months_back(today: date, n: int) -> tuple[date, date]:
    """The first day of the month n months before this one, and the last day of last month."""
    y, m = today.year, today.month - n
    while m < 1:
        y, m = y - 1, m + 12
    end = date(today.year, today.month, 1) - timedelta(days=1)
    return date(y, m, 1), end


def _month_bounds(db: Session, farm_id: str, month: str) -> tuple[datetime, datetime]:
    tz = farm_time.farm_tz(db, farm_id)
    y, m = int(month[:4]), int(month[5:7])
    nxt = date(y + (m == 12), 1 if m == 12 else m + 1, 1)
    return (datetime(y, m, 1, tzinfo=tz).astimezone(timezone.utc), datetime(nxt.year, nxt.month, 1, tzinfo=tz).astimezone(timezone.utc))


def books(db: Session, farm_id: str) -> dict:
    """The last complete months of the books (oldest first)."""
    from app.services import finance_service as finance

    today = farm_time.today(db, farm_id)
    start, end = _months_back(today, ANOMALY_MONTHS + 2)
    return finance.profit_loss(db, farm_id, start, end)


def missing_costs(db: Session, farm_id: str, month: str, row: dict) -> list[dict]:
    """Costs known to exist in the month that the books do not carry: each named, with its amount when known."""
    from app.services import labour_attribution_service as la

    lo, hi = _month_bounds(db, farm_id, month)
    out = []
    unpriced_feed = db.scalar(select(fm.FeedingEventComponent.id).join(fm.FeedingEvent, fm.FeedingEvent.id == fm.FeedingEventComponent.event_id)
                              .where(fm.FeedingEvent.farm_id == farm_id, fm.FeedingEvent.status == "recorded",
                                     fm.FeedingEvent.occurred_at >= lo, fm.FeedingEvent.occurred_at < hi,
                                     fm.FeedingEventComponent.cost.is_(None)).limit(1))
    if unpriced_feed:
        out.append({"what": "feed fed without a price", "amount": None})
    if not row["cost_lines"].get("expense:labor"):
        y, m = int(month[:4]), int(month[5:7])
        first = date(y, m, 1)
        last = date(y + (m == 12), 1 if m == 12 else m + 1, 1) - timedelta(days=1)
        try:
            att = la.attributed(db, farm_id, first, last)
        except Exception:  # noqa: BLE001 - labour that cannot be read is named as unknown, never zero
            att = {"allocations": []}
        priced = sum(a.cost or 0 for a in att["allocations"] if a.cost is not None)
        unpriced = sum(1 for a in att["allocations"] if a.cost is None)
        if priced or unpriced:
            out.append({"what": "labour (wages are not posted; priced from work time at pay rates)" + (", partly unpriced" if unpriced else ""),
                        "amount": round(priced, 2) if priced else None})
        else:
            out.append({"what": "labour (no wages or work time recorded)", "amount": None})
    inputs = 0.0
    unpriced_inputs = False
    for op in db.scalars(select(cm.FieldOperation).where(cm.FieldOperation.farm_id == farm_id, cm.FieldOperation.status == "completed",
                                                         cm.FieldOperation.completed_at >= lo, cm.FieldOperation.completed_at < hi)):
        for i in op.inputs:
            if i.cost is None:
                unpriced_inputs = True
            else:
                inputs += i.cost
    if inputs or unpriced_inputs:
        out.append({"what": "crop inputs taken from stock (costed on the crop cycles, not in the books)" + (", some without a price" if unpriced_inputs else ""),
                    "amount": round(inputs, 2) if inputs else None})
    return out


def activity_margins(row: dict) -> list[dict]:
    out = []
    lines = row.get("cost_lines_by_activity") or {}
    for act in sorted(set(row["revenue_by_activity"]) | set(lines)):
        rev = row["revenue_by_activity"].get(act, 0.0)
        al = lines.get(act, {})
        direct = sum(v for k, v in al.items() if k in DIRECT_LINES)
        total = sum(al.values())
        out.append({"activity": act, "revenue": round(rev, 2), "direct": round(direct, 2), "other": round(total - direct, 2),
                    "gross_margin": round(rev - direct, 2), "contribution_margin": round(rev - total, 2)})
    return out


def anomalies(months: list[dict]) -> list[dict]:
    if len(months) < 3:
        return []
    last, before = months[-1], months[-1 - ANOMALY_MONTHS:-1]
    out = []
    for line, amount in last["cost_lines"].items():
        prior = [m["cost_lines"].get(line, 0.0) for m in before]
        had = [p for p in prior if p]
        if len(had) < 2:
            continue
        usual = sum(prior) / len(prior)
        if amount >= usual * ANOMALY_RATIO and amount - usual >= ANOMALY_MIN_USD:
            out.append({"line": line, "label": line_label(line), "amount": round(amount, 2), "usual": round(usual, 2),
                        "ratio": round(amount / usual, 1) if usual else None, "month": last["month"], "months_compared": [m["month"] for m in before]})
    return sorted(out, key=lambda a: -(a["amount"] - a["usual"]))


def dairy(db: Session, farm_id: str, month: str) -> dict | None:
    from app.services import animal_profitability_service as prof

    y, m = int(month[:4]), int(month[5:7])
    first, last = date(y, m, 1), date(y + (m == 12), 1 if m == 12 else m + 1, 1) - timedelta(days=1)
    try:
        r = prof.report(db, farm_id, first, last)
    except Exception:  # noqa: BLE001 - the dairy section is skipped, never guessed
        return None
    if not r["animals"]:
        return None
    t = r["totals"]
    reliable = [a for a in r["animals"] if not a["unknown"] and a["margin_per_liter"] is not None and a["total_l"]]
    unknown = sorted({u for a in r["animals"] for u in a["unknown"]})
    value = t["milk_value"]
    gross = round(value - (t["feed_cost"] or 0), 2) if value is not None else None
    other = sum(t[k] or 0 for k in ("medicine_cost", "vet_expenses", "labour_cost", "power_cost"))
    return {"month": month, "litres": t["total_l"], "milk_value": value, "sales_revenue": t["sales_revenue"], "price": r["milk_price"],
            "feed": t["feed_cost"], "other": round(other, 2), "gross_margin": gross,
            "contribution_margin": round(gross - other, 2) if gross is not None else None,
            "unknown": unknown, "labour_complete": r["reconciliation"]["labour"]["complete"],
            "animals": len(r["animals"]), "reliable": sorted(reliable, key=lambda a: a["margin_per_liter"])}


UNKNOWN_DAIRY = {"milk_price": "no milk price (no milk sold and none set)", "feed_without_price": "feed without a price",
                 "medicine_without_cost": "medicine without a cost", "labour_not_priced": "labour not priced"}


def insights(db: Session, farm_id: str) -> list[Insight]:
    t = now()
    pl = books(db, farm_id)
    months = pl["months"]
    out: list[Insight] = []
    if not months:
        return out
    last = months[-1]
    month = last["month"]
    miss = missing_costs(db, farm_id, month, last)
    net = round(last["revenue"] - last["costs"], 2)
    net_quality = "verified" if not miss else "provisional"
    margins = activity_margins(last)
    facts = []
    for a in margins:
        if not (a["revenue"] or a["direct"] or a["other"]):
            continue
        facts.append(Fact(f"{a['activity'].capitalize()} in {month}: revenue {a['revenue']:,.2f} USD; gross margin {a['gross_margin']:,.2f} USD "
                          f"(less {a['direct']:,.2f} of direct inputs); contribution margin {a['contribution_margin']:,.2f} USD "
                          f"(less {a['other']:,.2f} of its other recorded costs).", a["contribution_margin"], "USD",
                          [{"type": "profit_loss", "farm_id": farm_id, "month": month, "activity": a["activity"]}], "measure",
                          quality=net_quality, quality_reasons=[m["what"] for m in miss]))
    facts.append(Fact(f"Net profit {month}: {net:,.2f} USD ({last['revenue']:,.2f} revenue less {last['costs']:,.2f} of recorded costs)"
                      + (" — PROVISIONAL, not the farm's profit: it leaves out " + "; ".join(
                          m["what"] + (f" (about {m['amount']:,.2f} USD)" if m["amount"] else " (amount unknown)") for m in miss) if miss else " — verified: no cost is known to be missing")
                      + ".", net, "USD", [{"type": "profit_loss", "farm_id": farm_id, "month": month}], "measure",
                      quality=net_quality, quality_reasons=[m["what"] for m in miss]))
    out.append(Insight(
        key="finance.margins", domain="finance", title=f"Farm margins for {month}",
        summary="Gross margin is revenue less direct inputs; contribution margin is revenue less every cost recorded against the "
                "activity; net profit is all revenue less all recorded costs, and is provisional while a cost is known to be missing.",
        severity="watch" if miss else "info", facts=facts,
        assumptions=["Feed is a cost when it is fed and medicine when it is received; a bill for stock received is not a cost.",
                     "An expense with no activity is a general cost: it reduces net profit, not an activity's margin."],
        uncertainty=uncertainty("low" if not miss else "moderate",
                                ["Read from the books." if not miss else f"{len(miss)} kind(s) of cost are missing from the books this month."]),
        actions=[{"kind": "complete_records", "text": "Record the missing costs in Finance so the net profit can be verified.",
                  "entity_type": "expense", "entity_id": None}] if miss else [],
        method="finance_service.profit_loss for the last complete month; activity cost lines split into direct and other", generated_at=t))

    d = dairy(db, farm_id, month)
    if d is not None:
        dq = "unavailable" if d["milk_value"] is None else ("verified" if not d["unknown"] else "provisional")
        reasons = [UNKNOWN_DAIRY.get(u, u) for u in d["unknown"]]
        dfacts = [Fact(f"Dairy {month}: {d['litres']:g} L from {d['animals']} animal(s); "
                       + (f"milk value {_m(d['milk_value'])} USD at {_m(d['price']['price_per_liter'], 4)} USD/L ({d['price']['basis']})."
                          if d["milk_value"] is not None else "milk value not known: no milk sold in the month and no milk price set."), d["milk_value"], "USD",
                       [{"type": "milk_records", "farm_id": farm_id}], "measure", quality=dq, quality_reasons=reasons),
                  Fact(f"Dairy gross margin (milk value less feed {_usd(d['feed'])}): {_usd(d['gross_margin'])}; contribution margin "
                       f"(less medicine, vet, labour attributed at pay rates and power, {d['other']:,.2f} USD): {_usd(d['contribution_margin'])}.",
                       d["contribution_margin"], "USD", [{"type": "milk_records", "farm_id": farm_id}, {"type": "feeding_events", "farm_id": farm_id}],
                       "measure", quality=dq, quality_reasons=reasons)]
        rel = d["reliable"]
        if len(rel) >= 3:
            lo, hi = rel[0], rel[-1]
            dfacts.append(Fact(f"Of {len(rel)} cow(s) whose costs are all known: lowest contribution {lo['margin_per_liter']:g} USD/L ({lo['name']}), "
                               f"highest {hi['margin_per_liter']:g} USD/L ({hi['name']}).", lo["margin_per_liter"], "USD/L",
                               [{"type": "animal", "id": lo["animal_id"]}, {"type": "animal", "id": hi["animal_id"]}], "comparison",
                               quality="verified"))
        if len(rel) < d["animals"]:
            dfacts.append(Fact(f"{d['animals'] - len(rel)} animal(s) not ranked: a cost or the milk price is unknown for them.", None, None, [],
                               "missing"))
        out.append(Insight(
            key="finance.dairy", domain="finance", title=f"Dairy margins for {month}",
            summary="Milk value less feed is the dairy's gross margin; less medicine, vet, labour and power it is its contribution margin. "
                    "Neither is profit: general costs are not taken off.",
            severity="info", facts=dfacts,
            assumptions=["Labour is the work time recorded against the dairy, priced at each person's rate: it is not wages paid."],
            uncertainty=uncertainty("low" if dq == "verified" else "moderate", reasons or ["Every cost of every cow is known."]),
            method="animal_profitability_service.report for the month", generated_at=t))

    if len(months) >= 2:
        prev = months[-2]
        rc = _pct(last["revenue"], prev["revenue"])
        cc = _pct(last["costs"], prev["costs"])
        changes = sorted(({"line": k, "now": last["cost_lines"].get(k, 0.0), "before": prev["cost_lines"].get(k, 0.0)}
                          for k in set(last["cost_lines"]) | set(prev["cost_lines"])), key=lambda x: -abs(x["now"] - x["before"]))[:3]
        thin = len(prev["cost_lines"]) * 2 < len(last["cost_lines"])  # the month before barely recorded: not comparable
        if cc is None or thin:
            cc = None
            title = f"Costs in {month}: nothing to compare with"
        elif abs(cc) < CHANGE_PCT:
            title = f"Costs in {month} close to the month before"
        else:
            title = f"Costs {'up' if cc > 0 else 'down'} {abs(cc):g} % on the month before"
        pfacts = [Fact(f"{month}: revenue {last['revenue']:,.2f} USD against {prev['revenue']:,.2f} in {prev['month']}"
                       + (f" ({rc:+g} %)" if rc is not None else "") + f"; costs {last['costs']:,.2f} against {prev['costs']:,.2f}"
                       + (f" ({cc:+g} %)" if cc is not None else "") + ".", last["costs"], "USD",
                       [{"type": "profit_loss", "farm_id": farm_id, "month": month}], "comparison")]
        if thin:
            pfacts.append(Fact(f"{prev['month']} has {len(prev['cost_lines'])} cost line(s) recorded against {len(last['cost_lines'])} in {month}: "
                               "too few to compare the totals.", len(prev["cost_lines"]), "lines",
                               [{"type": "profit_loss", "farm_id": farm_id, "month": prev["month"]}], "missing"))
        for c in changes:
            if round(c["now"] - c["before"], 2):
                pfacts.append(Fact(f"{line_label(c['line']).capitalize()}: {c['now']:,.2f} USD against {c['before']:,.2f}.", c["now"], "USD",
                                   [{"type": "profit_loss", "farm_id": farm_id, "month": month}], "comparison"))
        out.append(Insight(
            key="finance.period", domain="finance", title=title,
            summary=f"{month} against {prev['month']}, whole months from the books; the cost lines that moved most are named.",
            severity="watch" if cc is not None and cc >= CHANGE_PCT else "info", facts=pfacts,
            uncertainty=uncertainty("low", ["Read from the books."]), method="finance_service.profit_loss, month against month",
            generated_at=t))

    odd = anomalies(months)
    if odd:
        out.append(Insight(
            key="finance.anomalies", domain="finance", title=f"{len(odd)} cost line(s) well above usual",
            summary="A cost line at least 1.5 times its average of the three months before (and more than 20 USD above it). "
                    "It may be a real change, a one-off or a recording error: the records say which.",
            severity="watch",
            facts=[Fact(f"{a['label'].capitalize()} in {a['month']}: {a['amount']:,.2f} USD against a usual {a['usual']:,.2f} USD a month "
                        f"({', '.join(a['months_compared'])}).", a["amount"], "USD",
                        [{"type": "profit_loss", "farm_id": farm_id, "month": a["month"], "line": a["line"]}], "anomaly") for a in odd],
            uncertainty=uncertainty("moderate", ["A change in spending, not its cause."]),
            actions=[{"kind": "review_spending", "text": f"Look at the {a['label']} of {a['month']} in Finance.", "entity_type": "expense",
                      "entity_id": None} for a in odd[:3]],
            method="cost line of the last complete month against the mean of the three before", generated_at=t))
    return out


def _m(v: float | None, n: int = 2) -> str:
    return "not known" if v is None else f"{v:,.{n}f}"


def _usd(v: float | None) -> str:
    return "not known" if v is None else f"{v:,.2f} USD"


def _pct(a: float, b: float) -> float | None:
    return round((a - b) / b * 100, 1) if b else None
