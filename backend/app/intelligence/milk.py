"""Milk intelligence: the herd's trend, forecast and missing records, and
each cow in context. Every figure comes from the milk records; per-cow
drops and their explanations are the milk investigation's (W4), reused,
never recomputed differently.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.domain import models
from app.domain import reproduction_models as rm
from app.intelligence import forecast as fc
from app.intelligence.evidence import Fact, Insight, completeness, uncertainty
from app.repositories.base import ensure_utc, now
from app.services import farm_time
from app.services import milk_investigation_service as mi

HISTORY_DAYS = 56
RECENT_DAYS = 7
BASELINE_DAYS = 14
COVERAGE_OK = 0.8   # a day counts when at least this share of the cows in milk have a record
# Without a schedule, a milking the farm records on at least this share of its
# days is part of the routine. Low on purpose: a twice-a-day farm whose evenings
# go unrecorded on most days still has an evening milking, and its mornings
# alone must not make whole days (v0.8.31; it was half before).
INFER_SHARE = 0.2
HERD_DROP_PCT = 10.0


def _in_milk(db: Session, farm_id: str, lo, hi, species: str | None = None) -> list[rm.LactationEpisode]:
    q = (select(rm.LactationEpisode).where(rm.LactationEpisode.farm_id == farm_id, rm.LactationEpisode.started_at < hi)
         .where((rm.LactationEpisode.ended_at.is_(None)) | (rm.LactationEpisode.ended_at >= lo)))
    if species:
        q = q.join(models.Animal, models.Animal.id == rm.LactationEpisode.animal_id).where(models.Animal.species == species)
    return list(db.scalars(q))


def routine(day_sessions: dict[date, set[str]]) -> frozenset[str]:
    """The farm's milking routine, inferred when no schedule is set: the sessions
    recorded on at least INFER_SHARE of the days with any milk record.

    A cow-day is complete only when every one of them is recorded for her; a
    morning without its evening is a partial day, not a whole one.
    """
    if not day_sessions:
        return frozenset()
    counts: dict[str, int] = defaultdict(int)
    for ss in day_sessions.values():
        for s in ss:
            counts[s] += 1
    return frozenset(s for s, c in counts.items() if c >= INFER_SHARE * len(day_sessions))


def _records(db: Session, farm_id: str, lo, hi, animal_id: str | None = None, species: str | None = None):
    q = (select(models.MilkRecord.animal_id, models.MilkRecord.session, models.MilkRecord.liters, models.MilkRecord.recorded_at)
         .join(models.Animal, models.Animal.id == models.MilkRecord.animal_id)
         .where(models.Animal.farm_id == farm_id, models.MilkRecord.recorded_at >= lo, models.MilkRecord.recorded_at < hi))
    if animal_id:
        q = q.where(models.MilkRecord.animal_id == animal_id)
    if species:
        q = q.where(models.Animal.species == species)
    return db.execute(q).all()


def farm_routine(db: Session, farm_id: str, days: int = HISTORY_DAYS, species: str | None = None) -> frozenset[str]:
    """The routine inferred from the farm's records of the last [days] (never fewer than HISTORY_DAYS)."""
    tz = farm_time.farm_tz(db, farm_id)
    _first, _last, lo, hi = farm_time.complete_days(db, farm_id, max(days, HISTORY_DAYS))
    by: dict[date, set[str]] = defaultdict(set)
    for _aid, session, _l, at in _records(db, farm_id, lo, hi, species=species):
        by[farm_time.local_day(tz, at)].add(session)
    return routine(by)


class Routines:
    """What is expected of a cow on a day: the milking schedule in force (the
    group's, else the farm's), else the routine inferred from the records."""

    def __init__(self, db: Session, farm_id: str, first: date, last: date, species: str | None = None):
        from app.services import milking_schedule_service as schedules

        self.schedules = schedules.Resolver(db, farm_id, first, last)
        self.inferred = farm_routine(db, farm_id, (last - first).days + 1, species=species)

    def expected(self, animal_id: str, day: date) -> tuple[frozenset[str], str]:
        s = self.schedules.expected(animal_id, day)
        return (s, "schedule") if s is not None else (self.inferred, "inferred")

    def farm(self, day: date) -> tuple[frozenset[str], str]:
        s = self.schedules.farm_on(day)
        return (s, "schedule") if s is not None else (self.inferred, "inferred")


def herd_days(db: Session, farm_id: str, days: int = HISTORY_DAYS, species: str | None = None) -> list[dict]:
    """Per whole farm day, from cow-days: a cow-day is complete when every milking expected of her is recorded —
    the schedule in force that day (her group's, else the farm's), else the routine inferred from the records.

        liters          every litre recorded that day (complete or not)
        per_cow         litres per cow over the complete cow-days only — None
                        when fewer than COVERAGE_OK of the cows in milk are
                        complete: the day is a gap, never a zero
        partial_cows    {cow: [the routine milkings missing]}
        missing_cows    cows in milk with no record at all
        fully_recorded  every cow in milk complete: the day's total is the herd's
        routine_source  "schedule" (every cow judged by a schedule), "inferred"
                        (none was), "mixed"
    """
    tz = farm_time.farm_tz(db, farm_id)
    first, last, lo, hi = farm_time.complete_days(db, farm_id, days)
    cow_day: dict[date, dict[str, dict]] = defaultdict(lambda: defaultdict(lambda: {"liters": 0.0, "sessions": set(), "records": 0}))
    for aid, session, liters, at in _records(db, farm_id, lo, hi, species=species):
        c = cow_day[farm_time.local_day(tz, at)][aid]
        c["liters"] += liters or 0
        c["sessions"].add(session)
        c["records"] += 1
    routines = Routines(db, farm_id, first, last, species=species)
    episodes = _in_milk(db, farm_id, lo, hi, species=species)
    out, d = [], first
    while d <= last:
        dlo, dhi = farm_time.day_bounds(tz, d)
        in_milk = {e.animal_id for e in episodes if ensure_utc(e.started_at) < dhi and (e.ended_at is None or ensure_utc(e.ended_at) >= dlo)}
        cows = cow_day.get(d, {})
        expected = len(in_milk | set(cows))
        want = {a: routines.expected(a, d) for a in in_milk | set(cows)}
        sources = {src for _s, src in want.values()}
        rt, _farm_src = routines.farm(d)
        complete = {a: c for a, c in cows.items() if want[a][0] and want[a][0] <= c["sessions"]}
        partial = {a: sorted(want[a][0] - c["sessions"]) for a, c in cows.items() if a not in complete}
        usable = bool(expected) and len(complete) / expected >= COVERAGE_OK
        liters_complete = sum(c["liters"] for c in complete.values())
        out.append({"day": d, "liters": round(sum(c["liters"] for c in cows.values()), 2), "cows_recorded": len(cows),
                    "cows_in_milk": expected, "complete_cows": len(complete), "liters_complete": round(liters_complete, 2),
                    "per_cow": round(liters_complete / len(complete), 3) if usable else None,
                    "milkings": sum(len(c["sessions"]) for c in cows.values()), "records": sum(c["records"] for c in cows.values()),
                    "partial_cows": partial, "missing_cows": sorted(in_milk - set(cows)), "routine": sorted(rt),
                    "routine_source": (sources.pop() if len(sources) == 1 else "mixed") if sources else _farm_src,
                    "complete": usable, "fully_recorded": bool(expected) and len(complete) == expected})
        d += timedelta(days=1)
    return out


def _avg(xs: list[float]) -> float | None:
    return sum(xs) / len(xs) if xs else None


def _names(db: Session, ids) -> dict[str, str]:
    ids = list(ids)
    if not ids:
        return {}
    return {a.id: a.name for a in db.scalars(select(models.Animal).where(models.Animal.id.in_(ids)))}


def _gaps_text(days: list[dict]) -> list[str]:
    """Each day left out, and why, in the farm's words."""
    out = []
    for r in days:
        if r["complete"]:
            continue
        if not r["cows_in_milk"]:
            out.append(f"{r['day'].isoformat()}: no cow in milk")
        else:
            out.append(f"{r['day'].isoformat()}: {r['complete_cows']} of {r['cows_in_milk']} cows fully recorded")
    return out


def herd_insights(db: Session, farm_id: str) -> list[Insight]:
    days = herd_days(db, farm_id)
    generated = now()
    recent, base = days[-RECENT_DAYS:], days[-(RECENT_DAYS + BASELINE_DAYS):-RECENT_DAYS]
    per_cow = lambda rows: [r["per_cow"] for r in rows if r["per_cow"] is not None]  # noqa: E731
    r_pc, b_pc = per_cow(recent), per_cow(base)
    full_recent = [r["liters"] for r in recent if r["fully_recorded"]]
    r_herd = _avg(full_recent)
    expected = sum(r["cows_in_milk"] for r in recent)
    present = sum(r["complete_cows"] for r in recent)
    partial_n = sum(len(r["partial_cows"]) for r in recent)
    missing_n = sum(len(r["missing_cows"]) for r in recent)
    names = _names(db, {a for r in recent for a in (*r["missing_cows"], *r["partial_cows"])})
    missing = []
    for r in recent:
        parts = [f"{names.get(a, a)} (no record)" for a in r["missing_cows"]]
        parts += [f"{names.get(a, a)} ({', '.join(m)} missing)" for a, m in r["partial_cows"].items()]
        if parts:
            missing.append(f"{r['day'].isoformat()}: {', '.join(parts)}")
    rt = days[-1]["routine"] if days else []
    out: list[Insight] = []
    window = f"{recent[0]['day'].isoformat()} to {recent[-1]['day'].isoformat()}" if recent else ""
    records = [{"type": "milk_records", "farm_id": farm_id, "from": days[0]["day"].isoformat() if days else None,
                "to": days[-1]["day"].isoformat() if days else None}]
    cow_day_rule = (f"A cow-day counts only when every routine milking ({', '.join(rt) or 'none recorded yet'}) is recorded; "
                    f"a farm day counts when at least {int(COVERAGE_OK * 100)} % of the cows in milk have a complete cow-day.")

    # 1. Trend: litres per cow, recent week against the two weeks before.
    if not r_pc or len(b_pc) < 5:
        out.append(Insight(
            key="milk.herd.trend", domain="milk", title="Not enough milk records to judge the herd's trend",
            summary=f"{len(r_pc)} complete day(s) in the last {RECENT_DAYS} and {len(b_pc)} in the {BASELINE_DAYS} before. " + cow_day_rule,
            severity="watch", facts=[Fact(f"{present} of {expected} cow-days in the last {RECENT_DAYS} days are fully recorded.", records=records, kind="completeness")],
            completeness=completeness(expected, present, missing, "complete cow-days"),
            uncertainty=uncertainty("high", ["Too few complete days to compare."]),
            actions=[{"kind": "record", "text": "Record every cow at every milking for a week."}], method="litres per recorded cow, complete days only",
            generated_at=generated))
    else:
        r_avg, b_avg = _avg(r_pc), _avg(b_pc)
        change = (r_avg - b_avg) / b_avg * 100 if b_avg else None
        facts = [
            Fact(f"Last {len(r_pc)} complete day(s) ({window}): {r_avg:.1f} L per cow per day.", round(r_avg, 1), "L/cow/day", records),
            Fact(f"The {len(b_pc)} complete day(s) before: {b_avg:.1f} L per cow per day.", round(b_avg, 1), "L/cow/day", records),
        ]
        if change is not None:
            facts.append(Fact(f"Change: {change:+.1f} % per cow.", round(change, 1), "%", records, kind="change"))
        if r_herd is not None:
            facts.append(Fact(f"Herd total on the {len(full_recent)} fully recorded day(s) of the last week: {r_herd:.1f} L per day.",
                              round(r_herd, 1), "L/day", records))
        else:
            facts.append(Fact("No day of the last week has every cow fully recorded, so no herd total is given: a partial total is not the herd's.",
                              kind="completeness", records=records))
        reasons = []
        if len(r_pc) < RECENT_DAYS:
            reasons.append(f"{RECENT_DAYS - len(r_pc)} day(s) of the last week left out for missing records.")
        if len(b_pc) < BASELINE_DAYS:
            reasons.append(f"Only {len(b_pc)} of {BASELINE_DAYS} earlier days are complete.")
        drop = change is not None and change <= -HERD_DROP_PCT
        rise = change is not None and change >= HERD_DROP_PCT
        title = (f"Herd milk per cow down {abs(change):.0f} %" if drop else f"Herd milk per cow up {change:.0f} %" if rise
                 else "Herd milk per cow is steady")
        actions = []
        if drop:
            actions.append({"kind": "check_shared", "text": "A herd-wide fall points to something the cows share: check water, the ration and its mix, the milking machine, heat stress."})
        out.append(Insight(
            key="milk.herd.trend", domain="milk", title=title,
            summary=f"{r_avg:.1f} L per cow per day in the last week against {b_avg:.1f} L in the two weeks before ({change:+.1f} %).",
            severity="act" if drop else "info", facts=facts,
            assumptions=["Litres per cow over complete cow-days only: a cow without a record does not count as a cow giving nothing, "
                         "and a cow with only some of her milkings recorded does not count as a whole day.", cow_day_rule],
            completeness=completeness(expected, present, missing, "complete cow-days"),
            uncertainty=uncertainty("low" if not reasons else "moderate", reasons or ["Every day of both periods is complete."]),
            actions=actions, method="litres per cow over complete cow-days per farm day, last 7 days against the 14 before; days without enough complete cow-days left out",
            generated_at=generated))

    # 2. Forecast: the herd per cow on its calendar (days that are gaps stay gaps), chosen by backtest, times the cows in milk now.
    series = [r["per_cow"] for r in days]
    observed = sum(v is not None for v in series)
    gap_days = _gaps_text(days)
    f = fc.forecast(series)
    in_milk_now = days[-1]["cows_in_milk"] if days else 0
    gap_fact = Fact(f"{len(days) - observed} of the last {len(days)} days have too few complete cow-days and are left out as gaps — "
                    "not counted as zero, and the days either side are not joined up.", len(days) - observed, "days", records, kind="completeness")
    if f is None:
        why = fc.why_not(series) or "The backtest could not score any method."
        out.append(Insight(
            key="milk.herd.forecast", domain="milk", title="No milk forecast yet",
            summary=why,
            facts=[Fact(f"{observed} complete day(s) of herd milk records in the last {HISTORY_DAYS} days.", observed, "days", records, kind="completeness"), gap_fact],
            completeness=completeness(len(days), observed, gap_days, unit="complete days"),
            uncertainty=uncertainty("high", [why]), method="none", generated_at=generated))
    else:
        herd_next = round(sum(f.values) / len(f.values) * in_milk_now, 1)
        per_cow_next = round(sum(f.values) / len(f.values), 1)
        facts = [
            Fact(f"Forecast for the next {f.horizon} days: {per_cow_next:.1f} L per cow per day.", per_cow_next, "L/cow/day", records, kind="forecast"),
            Fact(f"With the {in_milk_now} cows in milk now: about {herd_next:.1f} L per day for the herd.", herd_next, "L/day", records, kind="forecast"),
            Fact(f"Method chosen by backtest: {f.method.replace('_', ' ')}; on the last {f.backtest_origins} week(s) it was off by "
                 f"{f.mae:.1f} L per cow per day on average, scored on recorded days only.", f.mae, "L/cow/day",
                 [{"type": "backtest", "candidates": f.candidates}], kind="method"),
        ]
        if f.error_range is not None:
            facts.append(Fact(f"Four in five of those past forecasts were within {f.error_range:.1f} L per cow per day.", f.error_range, "L/cow/day", kind="range"))
        if f.gaps:
            facts.append(gap_fact)
        reasons = [f"Backtest mean error {f.mape:.1f} % on {f.points} complete days." if f.mape is not None else "Backtest error unknown."]
        if f.gaps:
            reasons.append(f"{f.gaps} day(s) of the {f.calendar_days} are gaps.")
        level = ("low" if (f.mape or 99) < 5 and f.points >= 28 and f.gaps <= f.calendar_days * 0.1
                 else "moderate" if (f.mape or 99) < 15 and f.gaps <= f.calendar_days * 0.3 else "high")
        out.append(Insight(
            key="milk.herd.forecast", domain="milk", title=f"Next week: about {herd_next:.0f} L a day",
            summary=f"{per_cow_next:.1f} L per cow per day for {in_milk_now} cows in milk, ±{f.error_range or f.mae:.1f} L per cow from past accuracy.",
            facts=facts,
            assumptions=["The cows in milk now stay in milk next week (no calving or drying off is modelled).",
                         "Next week behaves like the recent past: a change of feed, weather or health is not foreseen.",
                         "Days without enough complete cow-days are gaps in the calendar, not zero and not skipped over."],
            completeness=completeness(len(days), observed, gap_days, unit="complete days"),
            uncertainty=uncertainty(level, reasons),
            method=f"backtested baselines on the farm-day calendar ({', '.join(f.candidates)}), best: {f.method}", generated_at=generated))

    # 3. Cows whose milk fell: the milk investigation's own findings.
    drops = [s for s in mi.milk_drop_signals(db, farm_id) if s.metadata.get("status") != "incomplete_records"]  # missing milkings are not drops
    if drops:
        facts = [Fact(f"{s.title}: {s.description}", s.metadata.get("change_pct"), "%", [{"type": "animal", "id": s.entity_id},
                      {"type": "milk_investigation", "path": s.metadata.get("investigation")}], kind="anomaly") for s in drops]
        shared = len(drops) >= 3 and r_pc and b_pc and _avg(r_pc) < _avg(b_pc) * (1 - HERD_DROP_PCT / 100)
        out.append(Insight(
            key="milk.cows.drops", domain="milk",
            title=f"{len(drops)} cow(s) giving less milk" + (" — with the herd" if shared else ""),
            summary="Each drop is judged on her last 3 whole days against her 14 before, with what her records show around it.",
            severity="act", facts=facts,
            assumptions=["A drop is 10 % or more; missing milkings are named as such, not counted as a drop."],
            uncertainty=uncertainty("moderate", ["Explanations are associations in time read from her records, not a diagnosis."]),
            actions=[{"kind": "open", "text": f"Open {s.title.split(chr(39))[0]}'s investigation", "entity_type": "animal", "entity_id": s.entity_id} for s in drops[:5]],
            method="milk investigation (W4) per cow in milk", generated_at=generated))

    # 4. Missing and partial records, said as such.
    if missing:
        title = " and ".join(x for x in (f"{missing_n} cow-day(s) without a milk record" if missing_n else "",
                                          f"{partial_n} with a milking missing" if partial_n else "") if x) + " this week"
        out.append(Insight(
            key="milk.records.missing", domain="milk", title=title[0].upper() + title[1:],
            summary="Missing records are not zero milk, and a morning without its evening is not a whole day: these cow-days are left out of every average and forecast.",
            severity="watch", facts=[Fact(m, kind="missing", records=records) for m in missing[:7]],
            completeness=completeness(expected, present, missing, "complete cow-days"),
            uncertainty=uncertainty("low", ["Counted from the records, the farm's milking routine and the cows in milk."]),
            actions=[{"kind": "record", "text": "Complete the missing milk records, or record why a cow was not milked."}],
            method="cows in milk (lactation episodes) without every routine milking recorded that farm day", generated_at=generated))
    # How "complete" was judged: the farm's own schedule, or a routine read from the records.
    src = days[-1].get("routine_source") if days else None
    if src and src != "schedule":
        note = (f"No milking schedule is set for every cow: the milkings expected ({', '.join(rt) or 'none'}) are read from the records, "
                "so which days are complete is provisional. The manager can set the schedule on the milk routine page.")
        for ins in out:
            if ins.key in ("milk.herd.trend", "milk.records.missing", "milk.herd.forecast"):
                ins.facts.append(Fact(note, records=records, kind="completeness", quality="provisional",
                                      quality_reasons=["Milking schedule inferred from the records."]))
    return out


def cow_series(db: Session, animal: models.Animal, days: int = HISTORY_DAYS, rt: frozenset[str] | None = None) -> list[dict]:
    """Her farm days: litres, the milkings recorded and whether the day is complete (every milking expected of
    her that day: the schedule in force, else the routine inferred; [rt] forces one routine for every day)."""
    tz = farm_time.farm_tz(db, animal.farm_id)
    first, last, lo, hi = farm_time.complete_days(db, animal.farm_id, days)
    routines = None if rt is not None else Routines(db, animal.farm_id, first, last, species=animal.species)
    by: dict[date, dict] = defaultdict(lambda: {"liters": 0.0, "sessions": set()})
    for _aid, session, liters, at in _records(db, animal.farm_id, lo, hi, animal.id):
        d = farm_time.local_day(tz, at)
        by[d]["liters"] += liters or 0
        by[d]["sessions"].add(session)
    out, d = [], first
    while d <= last:
        b = by.get(d)
        want, src = (rt, "given") if routines is None else routines.expected(animal.id, d)
        out.append({"day": d.isoformat(), "liters": round(b["liters"], 2) if b else None, "milkings": len(b["sessions"]) if b else 0,
                    "complete": bool(b) and bool(want) and want <= b["sessions"],
                    "missing_milkings": sorted(want - b["sessions"]) if b else sorted(want), "routine_source": src})
        d += timedelta(days=1)
    return out


def _compare_with_herd(series: list[dict], herd: list[dict], days: int = BASELINE_DAYS) -> tuple[float, float, int] | None:
    """Her mean and the rest of the herd's per-cow mean over the same complete days of the last [days].

    Only days she is complete and the herd day counts; her own litres are
    taken out of the herd's. None when fewer than 5 days match.
    """
    herd_by = {r["day"].isoformat(): r for r in herd}
    pairs = []
    for s in series[-days:]:
        r = herd_by.get(s["day"])
        if s["complete"] and r and r["per_cow"] is not None and r["complete_cows"] > 1:
            pairs.append((s["liters"], (r["liters_complete"] - s["liters"]) / (r["complete_cows"] - 1)))
    if len(pairs) < 5:
        return None
    return sum(p[0] for p in pairs) / len(pairs), sum(p[1] for p in pairs) / len(pairs), len(pairs)


def cow_insights(db: Session, animal: models.Animal) -> list[Insight]:
    generated = now()
    inv = mi.investigate(db, animal)
    herd = herd_days(db, animal.farm_id)
    series = cow_series(db, animal)
    recorded = [s for s in series if s["complete"]]
    partial = [s for s in series if s["liters"] is not None and not s["complete"]]
    gaps = [f"{s['day']}: " + (f"{', '.join(s['missing_milkings'])} missing" if s["liters"] is not None else "no record")
            for s in reversed(series) if not s["complete"]]  # the most recent first: the list shown is cut at 10
    rec = [{"type": "milk_records", "animal_id": animal.id, "from": series[0]["day"] if series else None, "to": series[-1]["day"] if series else None}]
    out: list[Insight] = []
    if inv["status"] == "insufficient_data":
        out.append(Insight(key=f"milk.cow.{animal.id}", domain="milk", subject={"type": "animal", "id": animal.id},
                           title=f"Not enough records to judge {animal.name}'s milk", summary=inv["unknowns"][0], severity="watch",
                           facts=[Fact(f"{len(recorded)} of the last {len(series)} days have every milking recorded for {animal.name}.", len(recorded), "days", rec, "completeness")],
                           completeness=completeness(len(series), len(recorded), gaps, unit="complete days"),
                           uncertainty=uncertainty("high", ["Too few days recorded."]),
                           actions=[{"kind": a["kind"], "text": a["text"]} for a in inv["actions"]], method="milk investigation (W4)", generated_at=generated))
    else:
        facts = [Fact(f"Last 3 whole days ({inv['windows']['recent'][0]} to {inv['windows']['recent'][1]}): {inv['recent_avg_l']} L per day.",
                      inv["recent_avg_l"], "L/day", rec),
                 Fact(f"The 14 days before: {inv['baseline_avg_l']} L per day.", inv["baseline_avg_l"], "L/day", rec),
                 Fact(f"Change: {inv['change_pct']:+.1f} %.", inv["change_pct"], "%", rec, "change")]
        for i, e in enumerate(inv["explanations"]):
            facts.append(Fact(f"Possible explanation {i + 1} — {e['title']}: {'; '.join(e['evidence'][:3])}. {e['meaning']}", kind="explanation",
                              records=[{"type": "milk_investigation", "path": f"/animals/{animal.id}/milk-investigation"}]))
        for u in inv["unknowns"]:
            facts.append(Fact(f"Unknown: {u}", kind="unknown"))
        cmp = _compare_with_herd(series, herd)
        if cmp is not None:
            mine, theirs, n = cmp
            facts.append(Fact(f"On the same {n} complete day(s) of the last {BASELINE_DAYS}, she gave {mine:.1f} L a day; the rest of the herd {theirs:.1f} L per cow.",
                              round(mine - theirs, 1), "L/day", rec + [{"type": "milk_records", "farm_id": animal.farm_id}], "comparison"))
        drop = inv["status"] == "drop"
        incomplete = inv["status"] == "incomplete_records"
        out.append(Insight(
            key=f"milk.cow.{animal.id}", domain="milk", subject={"type": "animal", "id": animal.id},
            title=(f"{animal.name}'s milk down {abs(inv['change_pct']):.0f} %" if drop
                   else f"{animal.name}: milkings not recorded" if incomplete else f"{animal.name}'s milk is steady"),
            summary=(f"Her recorded litres fell to {inv['recent_avg_l']} L a day from {inv['baseline_avg_l']} L, but her litres per milking held: "
                     "missing records, not a judged drop." if incomplete
                     else f"{inv['recent_avg_l']} L per day against {inv['baseline_avg_l']} L ({inv['change_pct']:+.1f} %)."),
            severity="act" if drop else "watch" if incomplete else "info", facts=facts,
            assumptions=["Whole farm days only; today is not counted until it is over."],
            completeness=completeness(len(series), len(recorded), gaps, unit="complete days"),
            uncertainty=uncertainty("moderate" if inv["explanations"] or inv["unknowns"] else "low",
                                    (["Explanations are associations in time from her records, ranked by how well the records support them; not a diagnosis."]
                                     if inv["explanations"] else []) + inv["unknowns"][:2] or ["Her records are complete for both periods."]),
            actions=[{"kind": a["kind"], "text": a["text"]} for a in inv["actions"]], method="milk investigation (W4): last 3 whole days against the 14 before",
            generated_at=generated))
    # Her calendar: a day is her litres only when every milking is recorded; otherwise a gap (not zero, not skipped over).
    y = [s["liters"] if s["complete"] else None for s in series]
    f = fc.forecast(y)
    if f is None:
        why = fc.why_not(y) or "The backtest could not score any method."
        out.append(Insight(
            key=f"milk.cow.{animal.id}.forecast", domain="milk", subject={"type": "animal", "id": animal.id},
            title=f"No milk forecast for {animal.name} yet", summary=why,
            facts=[Fact(f"{len(recorded)} of the last {len(series)} days have every milking recorded for {animal.name}; "
                        f"{len(partial)} have a milking missing.", len(recorded), "days", rec, "completeness")],
            completeness=completeness(len(series), len(recorded), gaps, unit="complete days"),
            uncertainty=uncertainty("high", [why]), method="none", generated_at=generated))
    else:
        avg = round(sum(f.values) / len(f.values), 1)
        facts = [Fact(f"Forecast for the next {f.horizon} days: {avg:.1f} L per day.", avg, "L/day", rec, "forecast"),
                 Fact(f"Method chosen by backtest: {f.method.replace('_', ' ')}; mean error {f.mae:.1f} L per day on past weeks, scored on her complete days only.",
                      f.mae, "L/day", [{"type": "backtest", "candidates": f.candidates}], "method")]
        if f.gaps:
            facts.append(Fact(f"{f.gaps} of the last {f.calendar_days} days are gaps ({len(partial)} with a milking missing): left out, not counted as zero.",
                              f.gaps, "days", rec, "completeness"))
        reasons = [f"Backtest mean error {f.mape:.1f} %." if f.mape is not None else "Backtest error unknown."]
        if f.gaps:
            reasons.append(f"{f.gaps} of {f.calendar_days} days are gaps.")
        out.append(Insight(
            key=f"milk.cow.{animal.id}.forecast", domain="milk", subject={"type": "animal", "id": animal.id},
            title=f"{animal.name} next week: about {avg:.1f} L a day",
            summary=f"From {f.points} complete days; past forecasts were off by {f.mae:.1f} L a day on average.",
            facts=facts,
            assumptions=["Complete days only (every routine milking recorded); other days are gaps in the calendar, not zero and not skipped over.",
                         "No change of lactation stage, feed or health is foreseen."],
            completeness=completeness(len(series), len(recorded), gaps, unit="complete days"),
            uncertainty=uncertainty("moderate" if (f.mape or 99) < 15 and f.gaps <= f.calendar_days * 0.3 else "high", reasons),
            method=f"backtested baselines on her farm-day calendar, best: {f.method}", generated_at=generated))
    return out
