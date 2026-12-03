"""Payroll (vision gap W10): a month's wages, posted once.

The month's labour summary (personnel_service: attendance at the rate in
force each day, salaries accrued per calendar day) becomes one line per person
and currency, and each line one labour expense owed to that person, in the
month it was earned. The expense is then paid like any other (Sales & Finance,
or the Pay button on the run), and cow profitability reads it as labour —
dairy labour when everything the person looks after is dairy.

Rules:
- only a month that is over; one posted run per farm and month (a database
  constraint): posting again returns the run already posted;
- nothing is guessed: a person with days present that have no rate (or no
  hours on an hourly rate), or with a daily or hourly rate and no attendance
  recorded at all, stops the run until it is fixed or the person is left out
  with a reason, kept on the run;
- the lines are kept as computed at posting; a later rate or attendance
  correction does not change a posted run — it is voided (with its reason,
  while none of its wages is paid) and posted again;
- labour expenses already recorded by hand for the month are pointed out, so
  wages are not counted twice.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.domain import models
from app.domain import personnel_models as pm
from app.repositories.base import new_id, now, write_audit_log, write_event
from app.services import farm_time
from app.services import finance_service as finance
from app.services import personnel_service as ps
from app.services.personnel_service import MODULE, PersonnelError

LINK = "payroll_line"
MONTH_NAMES = ("January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
               "November", "December")


def parse_month(value: str) -> date:
    try:
        year, month = (int(x) for x in (value or "").split("-"))
        return date(year, month, 1)
    except (TypeError, ValueError):
        raise PersonnelError("month is YYYY-MM, e.g. 2026-11.") from None


def month_end(month: date) -> date:
    return date(month.year + (month.month == 12), month.month % 12 + 1, 1) - timedelta(days=1)


def label(month: date) -> str:
    return f"{MONTH_NAMES[month.month - 1]} {month.year}"


def _activity(db: Session, farm_id: str, user_id: str, lo: datetime, hi: datetime) -> str:
    """The farm activity a person's wages belong to: the one activity of
    everything they looked after in the month, else general."""
    found = set()
    for r in db.scalars(select(models.WorkResponsibility).where(
            models.WorkResponsibility.farm_id == farm_id, models.WorkResponsibility.user_id == user_id,
            models.WorkResponsibility.valid_from < hi)):
        if r.valid_to is not None and r.valid_to < lo:
            continue
        if r.scope_type == "field":
            found.add("crops")
            continue
        species = r.scope_id if r.scope_type == "species" else None
        if r.scope_type == "group":
            g = db.get(models.Flock, r.scope_id)
            species = g.species if g is not None else None
        elif r.scope_type == "animal":
            a = db.get(models.Animal, r.scope_id)
            species = a.species if a is not None else None
        found.add(finance.ACTIVITY_OF_SPECIES.get(species, "livestock") if species else "general")
    return found.pop() if len(found) == 1 else "general"


def preview(db: Session, farm_id: str, month: date) -> dict:
    """What the month's run would post, person by person, and what stops it."""
    start, end = month, month_end(month)
    tz = farm_time.farm_tz(db, farm_id)
    lo, _ = farm_time.day_bounds(tz, start)
    _, hi = farm_time.day_bounds(tz, end)
    summary = {r["user_id"]: r for r in ps.labour_summary(db, farm_id, start, end, with_money=True)["people"]}
    users = {u.id: u for u in db.scalars(select(models.User).where(models.User.farm_id == farm_id))}
    rated: dict[str, list[pm.PayRate]] = {}
    for r in db.scalars(select(pm.PayRate).where(pm.PayRate.farm_id == farm_id, pm.PayRate.valid_from <= end)):
        if r.valid_to is None or r.valid_to >= start:
            rated.setdefault(r.user_id, []).append(r)
    people = []
    for uid in sorted(set(summary) | set(rated), key=lambda u: users[u].name if u in users else u):
        row = summary.get(uid)
        if row is None:  # a salary with no attendance recorded still accrues
            row = {"days_present": 0, "days_absent": 0, "days_leave": 0, "days_sick": 0, "hours_attended": 0.0,
                   **ps._cost(ps.rates(db, farm_id, uid), [], start, end)}
        away = row["days_absent"] + row["days_leave"] + row["days_sick"]
        bases = sorted({r.basis for r in rated.get(uid, [])})
        problem = code = None
        if row["unpriced_days"]:
            code = "unpriced"
            problem = f"{row['unpriced_days']} day(s) present without a pay rate, or without hours on an hourly rate"
        elif set(bases) - {"monthly"} and row["days_present"] + away == 0:
            code = "no_attendance"
            problem = "No attendance recorded this month (paid by the hour or the day)"
        pay = {cur: amt for cur, amt in row["cost"].items() if amt > 0}
        if not pay and problem is None:
            continue  # nothing earned, nothing wrong: not on the run
        people.append({"user_id": uid, "name": users[uid].name if uid in users else uid, "days_present": row["days_present"],
                       "days_away": away, "hours_attended": row["hours_attended"], "pay": pay, "bases": bases,
                       "activity": _activity(db, farm_id, uid, lo, hi), "problem": problem, "problem_code": code,
                       "unpriced_days": row["unpriced_days"]})
    by_hand = list(db.scalars(select(models.Expense).where(
        models.Expense.farm_id == farm_id, models.Expense.category == "labor", models.Expense.status == "recorded",
        models.Expense.incurred_at >= lo, models.Expense.incurred_at < hi,
        (models.Expense.linked_entity_type.is_(None)) | (models.Expense.linked_entity_type != LINK))))
    warnings = []
    if by_hand:
        warnings.append(f"{len(by_hand)} labour expense(s) of {sum(e.amount for e in by_hand):g} USD were already recorded by hand for "
                        f"{label(month)}. If they are these wages, cancel them, or they will be counted twice.")
    totals: dict[str, float] = {}
    for p in people:
        for cur, amt in p["pay"].items():
            totals[cur] = round(totals.get(cur, 0.0) + amt, 2)
    posted = posted_run(db, farm_id, month)
    return {"month": month.isoformat()[:7], "label": label(month), "over": end < farm_time.today(db, farm_id),
            "people": people, "total": totals, "warnings": warnings, "posted_run_id": posted.id if posted else None,
            "labour_by_hand": {"count": len(by_hand), "amount": round(sum(e.amount for e in by_hand), 2), "currency": "USD"}}


def posted_run(db: Session, farm_id: str, month: date) -> pm.PayrollRun | None:
    return db.scalar(select(pm.PayrollRun).where(pm.PayrollRun.farm_id == farm_id, pm.PayrollRun.month == month,
                                                 pm.PayrollRun.state == "posted"))


def post_run(db: Session, by: models.User, *, month: date, exclude: list[dict] | None = None) -> tuple[pm.PayrollRun, bool]:
    """(the run, whether it was posted now). Posting a month already posted
    returns that run, so a retry is one run."""
    farm_id = by.farm_id
    existing = posted_run(db, farm_id, month)
    if existing is not None:
        return existing, False
    if month_end(month) >= farm_time.today(db, farm_id):
        raise PersonnelError(f"{label(month)} is not over yet: wages are posted once the month has ended.")
    left_out: dict[str, str] = {}
    for x in exclude or []:
        reason = (x.get("reason") or "").strip()
        if not reason:
            raise PersonnelError("Say why each person is left out of the run.")
        left_out[str(x.get("user_id"))] = reason[:300]
    plan = preview(db, farm_id, month)
    stopped = [p for p in plan["people"] if p["problem"] and p["user_id"] not in left_out]
    if stopped:
        raise PersonnelError("Not posted — fix these first, or leave the person out with a reason: "
                             + "; ".join(f"{p['name']}: {p['problem']}" for p in stopped) + ".", 409)
    paid = [p for p in plan["people"] if p["user_id"] not in left_out and p["pay"]]
    if not paid:
        raise PersonnelError(f"Nothing to pay for {label(month)}.")
    run = pm.PayrollRun(id=new_id(), farm_id=farm_id, month=month, state="posted", posted_by=by.id, posted_at=now(),
                        excluded=[{"user_id": uid, "name": next((p["name"] for p in plan["people"] if p["user_id"] == uid), uid),
                                   "reason": reason} for uid, reason in left_out.items()])
    try:
        with db.begin_nested():
            db.add(run)
            db.flush()
    except IntegrityError:
        existing = posted_run(db, farm_id, month)
        if existing is None:
            raise
        return existing, False
    tz = farm_time.farm_tz(db, farm_id)
    earned_at = farm_time.day_bounds(tz, month_end(month))[1] - timedelta(seconds=1)
    for p in paid:
        for cur, amount in sorted(p["pay"].items()):
            line = pm.PayrollLine(id=new_id(), run_id=run.id, farm_id=farm_id, user_id=p["user_id"], amount=round(amount, 2), currency=cur,
                                  days_present=p["days_present"], days_away=p["days_away"], hours_attended=p["hours_attended"],
                                  bases=",".join(p["bases"]) or "-", activity=p["activity"])
            db.add(line)
            db.flush()
            try:
                expense = finance.record_expense(
                    db, by, category="labor", description=f"Wages {label(month)} — {p['name']}", amount=line.amount, currency=cur,
                    exchange_rate=None, incurred_at=earned_at, supplier_id=None, supplier_name=None, payment_status="pending",
                    due_date=None, reference=f"payroll {plan['month']}", notes=None, activity=line.activity, confirm_duplicate=False,
                    linked_entity_type=LINK, linked_entity_id=line.id)
            except finance.FinanceError as exc:
                raise PersonnelError(f"{p['name']}: {exc.message}", exc.status_code) from exc
            line.expense_id = expense.id
    total = ", ".join(f"{v:,.2f} {k}" for k, v in sorted(plan["total"].items()) if v)
    write_audit_log(db, farm_id=farm_id, user_id=by.id, action="payroll_posted", entity_type="payroll_run", entity_id=run.id,
                    module_code=MODULE, summary=(f"Payroll {label(month)} posted: {len(paid)} person(s)"
                                                 + (f", {len(left_out)} left out" if left_out else "") + f" ({total})")[:500],
                    metadata={"excluded": run.excluded})
    write_event(db, farm_id=farm_id, entity_type="payroll_run", entity_id=run.id, event_type="payroll_posted",
                payload={"month": plan["month"], "people": len(paid), "excluded": len(left_out)}, created_by=by.id)
    return run, True


def get_run(db: Session, farm_id: str, run_id: str) -> pm.PayrollRun:
    run = db.get(pm.PayrollRun, run_id)
    if run is None or run.farm_id != farm_id:
        raise PersonnelError("Payroll run not found", 404)
    return run


def _lines(db: Session, run: pm.PayrollRun) -> list[tuple[pm.PayrollLine, models.Expense | None]]:
    return [(line, db.get(models.Expense, line.expense_id) if line.expense_id else None)
            for line in db.scalars(select(pm.PayrollLine).where(pm.PayrollLine.run_id == run.id))]


def void_run(db: Session, by: models.User, run: pm.PayrollRun, *, reason: str) -> pm.PayrollRun:
    reason = (reason or "").strip()
    if not reason:
        raise PersonnelError("Say why the payroll is voided.")
    if run.state == "voided":
        raise PersonnelError("This payroll run is already voided.", 409)
    lines = _lines(db, run)
    names = _names(db, run.farm_id)
    paid = [names.get(line.user_id, line.user_id) for line, e in lines if e is not None and e.status == "recorded" and e.payment_status != "pending"]
    if paid:
        raise PersonnelError(f"Wages already paid to {', '.join(paid)}: reverse those payments in Sales & Finance first.", 409)
    for _line, e in lines:
        if e is not None and e.status == "recorded":
            try:
                finance.cancel_expense(db, e, by, reason=f"Payroll {label(run.month)} voided: {reason}")
            except finance.FinanceError as exc:
                raise PersonnelError(exc.message, exc.status_code) from exc
    run.state, run.void_reason, run.voided_by, run.voided_at = "voided", reason[:300], by.id, now()
    write_audit_log(db, farm_id=run.farm_id, user_id=by.id, action="payroll_voided", entity_type="payroll_run", entity_id=run.id,
                    module_code=MODULE, summary=f"Payroll {label(run.month)} voided: {reason}"[:500],
                    changes={"state": {"from": "posted", "to": "voided"}}, metadata={"reason": reason})
    write_event(db, farm_id=run.farm_id, entity_type="payroll_run", entity_id=run.id, event_type="payroll_voided",
                payload={"month": run.month.isoformat()[:7], "reason": reason}, created_by=by.id)
    return run


def _names(db: Session, farm_id: str) -> dict[str, str]:
    return dict(db.execute(select(models.User.id, models.User.name).where(models.User.farm_id == farm_id)).all())


def _line_dict(line: pm.PayrollLine, e: models.Expense | None, names: dict[str, str]) -> dict:
    return {"id": line.id, "user_id": line.user_id, "name": names.get(line.user_id, line.user_id), "amount": line.amount,
            "currency": line.currency, "days_present": line.days_present, "days_away": line.days_away,
            "hours_attended": line.hours_attended, "bases": [b for b in line.bases.split(",") if b and b != "-"],
            "activity": line.activity, "expense_id": line.expense_id,
            "paid": e is not None and e.status == "recorded" and e.payment_status == "paid",
            "expense_status": e.status if e is not None else None}


def run_dict(db: Session, run: pm.PayrollRun) -> dict:
    names = _names(db, run.farm_id)
    lines = [_line_dict(line, e, names) for line, e in _lines(db, run)]
    lines.sort(key=lambda x: (x["name"], x["currency"]))
    total: dict[str, float] = {}
    for x in lines:
        total[x["currency"]] = round(total.get(x["currency"], 0.0) + x["amount"], 2)
    return {"id": run.id, "month": run.month.isoformat()[:7], "label": label(run.month), "state": run.state,
            "posted_by": names.get(run.posted_by, run.posted_by), "posted_at": run.posted_at, "excluded": run.excluded or [],
            "void_reason": run.void_reason, "voided_at": run.voided_at, "lines": lines, "total": total,
            "paid_lines": sum(x["paid"] for x in lines)}


def runs(db: Session, farm_id: str) -> list[dict]:
    return [run_dict(db, r) for r in db.scalars(select(pm.PayrollRun).where(pm.PayrollRun.farm_id == farm_id)
                                                 .order_by(pm.PayrollRun.month.desc(), pm.PayrollRun.posted_at.desc()).limit(24))]


def my_pay(db: Session, user: models.User) -> list[dict]:
    """A person's own wages, month by month, from posted runs."""
    out = []
    for line, run in db.execute(select(pm.PayrollLine, pm.PayrollRun).join(pm.PayrollRun, pm.PayrollRun.id == pm.PayrollLine.run_id)
                                .where(pm.PayrollLine.user_id == user.id, pm.PayrollRun.state == "posted")
                                .order_by(pm.PayrollRun.month.desc()).limit(36)):
        e = db.get(models.Expense, line.expense_id) if line.expense_id else None
        out.append({"month": run.month.isoformat()[:7], "label": label(run.month), **_line_dict(line, e, {user.id: user.name})})
    return out
