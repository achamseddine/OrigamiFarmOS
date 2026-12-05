"""Suggestions: stored, decided on by people, measured at follow-up (v0.8.31, Track B1).

What this service may write, and nothing else (readonly.audit_scope refuses
any other row at flush): intelligence_suggestions, their history
(intelligence_suggestion_events), the audit log and the event stream. It
never changes an animal, a feeding program, a milk record, stock, an order,
money, staff or a setting. Accepting a suggestion records the decision and
returns the ordinary workflow to open; the change, if the person makes it,
is made there, checked and audited as always.

    refresh(db, farm_id)       drafts read in a read-only session (suggestions.drafts);
                               one open suggestion per kind and subject: a new finding
                               refreshes it, a rejected one is not raised again for
                               SUPPRESS_DAYS, an accepted one waits for its follow-up;
                               an open one no longer found is expired
    decide(db, user, id, ...)  accept | reject | modify, with the version the person saw
                               (409 when it changed) and a client_ref (a replay returns
                               the first decision); a vet suggestion is accepted or
                               rejected by the veterinarian only
    measure_due(db, farm_id)   at follow-up, the expected outcome checked against the
                               records: improved / not_improved / workflow_followed /
                               workflow_not_followed / unknown
"""
from __future__ import annotations

from datetime import timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, object_session

from app.core import permissions as perms
from app.domain import health_models as hm
from app.domain import intelligence_models as im
from app.domain import models
from app.intelligence import suggestions as gen
from app.intelligence.readonly import audit_scope, read_only_session
from app.repositories.base import ensure_utc, now, write_audit_log, write_event

WRITES = (im.IntelligenceSuggestion, im.IntelligenceSuggestionEvent, models.AuditLog, models.Event)
SUPPRESS_DAYS = 7
VET_ROLE = "veterinarian"
EDITABLE = ("proposed_action", "expected_outcome", "follow_up_days", "responsible_role")
HANDOFF_NOTE = ("Accepting records your decision only: no farm record was changed. Open the workflow to make the change; "
                "it is checked and recorded there as usual.")


class SuggestionError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _event(db: Session, s: im.IntelligenceSuggestion, event: str, actor: str | None, *, note: str | None = None,
           changes: dict | None = None, client_ref: str | None = None) -> im.IntelligenceSuggestionEvent:
    e = im.IntelligenceSuggestionEvent(farm_id=s.farm_id, suggestion_id=s.id, event=event, actor_id=actor, version=s.version, note=note,
                                       changes=changes or {}, client_ref=client_ref, created_at=now())
    db.add(e)
    return e


def _envelope(db: Session, s: im.IntelligenceSuggestion, event_type: str, actor: str, payload: dict | None = None) -> None:
    write_event(db, farm_id=s.farm_id, entity_type="intelligence_suggestion", entity_id=s.id, event_type=event_type,
                payload={"kind": s.kind, "subject_type": s.subject_type, "subject_id": s.subject_id, "status": s.status,
                         "version": s.version, **(payload or {})}, created_by=actor)


# ------------------------------------------------------------------ refresh
def refresh(db: Session, farm_id: str) -> dict:
    """Store what the records support now. Generation reads in a read-only session; the writes that follow can only
    touch suggestion rows, their history, the audit log and the event stream."""
    with read_only_session(db.get_bind()) as ro:
        drafts = gen.drafts(ro, farm_id)
    t = now()
    created = refreshed = suppressed = expired = reopened = 0
    with audit_scope(db, WRITES):
        rows = list(db.scalars(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.farm_id == farm_id)
                               .order_by(im.IntelligenceSuggestion.created_at.desc())))
        by_subject: dict[tuple, list[im.IntelligenceSuggestion]] = {}
        for r in rows:
            by_subject.setdefault((r.kind, r.subject_type, r.subject_id), []).append(r)
        live = set()
        for d in drafts:
            key = (d.kind, d.subject_type, d.subject_id)
            live.add(key)
            same = by_subject.get(key, [])
            open_ = next((r for r in same if r.status == "open"), None)
            if open_ is not None:
                if _changed(open_, d):
                    _apply(open_, d)
                    open_.updated_at = t
                    _event(db, open_, "refreshed", None, note="The records changed; the evidence was read again.")
                    refreshed += 1
                continue
            if any(r.status == "accepted" for r in same):
                continue  # decided; its follow-up measures it
            lapsed = next((r for r in same if r.status == "expired" and ensure_utc(r.updated_at) > t - timedelta(days=SUPPRESS_DAYS)), None)
            if lapsed is not None:  # the same finding back within days: the same suggestion again, not a new alert
                _apply(lapsed, d)
                lapsed.status, lapsed.updated_at = "open", t
                lapsed.version += 1
                _event(db, lapsed, "reopened", None, note="Found in the records again.")
                _envelope(db, lapsed, "intelligence_suggestion_reopened", "system")
                reopened += 1
                continue
            recent_no = next((r for r in same if r.status == "rejected" and r.decided_at
                              and ensure_utc(r.decided_at) > t - timedelta(days=SUPPRESS_DAYS)), None)
            if recent_no is not None or any(r.fingerprint == d.fingerprint for r in same):
                suppressed += 1
                continue
            s = im.IntelligenceSuggestion(
                farm_id=farm_id, fingerprint=d.fingerprint, kind=d.kind, source_key=d.source_key, subject_type=d.subject_type,
                subject_id=d.subject_id, subject_label=d.subject_label, issue=d.issue, proposed_action=d.proposed_action,
                evidence=d.evidence, sources=d.sources, assumptions=d.assumptions, uncertainty=d.uncertainty, impact=d.impact,
                responsible_role=d.responsible_role, requires_vet=d.requires_vet, expected_outcome=d.expected_outcome,
                follow_up_days=d.follow_up_days, workflow=d.workflow, baseline=d.baseline, status="open", version=1,
                generated_by="rules", created_at=t, updated_at=t, root_key=d.root_key, related=d.related or [],
                responsible_user_id=(d.responsible or {}).get("user_id"))
            try:
                with db.begin_nested():
                    db.add(s)
                    db.flush()
            except IntegrityError:  # the same finding stored at the same moment by another run: one suggestion
                suppressed += 1
                continue
            _event(db, s, "created", None)
            _envelope(db, s, "intelligence_suggestion_created", "system")
            created += 1
        for r in rows:
            if r.status == "open" and (r.kind, r.subject_type, r.subject_id) not in live:
                r.status, r.updated_at = "expired", t
                r.version += 1
                _event(db, r, "expired", None, note="No longer found in the records.")
                expired += 1
    return {"created": created, "refreshed": refreshed, "suppressed": suppressed, "expired": expired, "reopened": reopened}


def _changed(s: im.IntelligenceSuggestion, d: gen.Draft) -> bool:
    return (s.evidence != d.evidence or s.issue != d.issue or (s.related or []) != (d.related or []) or s.root_key != d.root_key
            or s.responsible_user_id != (d.responsible or {}).get("user_id"))


def _apply(s: im.IntelligenceSuggestion, d: gen.Draft) -> None:
    """The records read again: evidence, sources, related findings and owner follow them; a person's own edits
    (proposed action, expected outcome, follow-up, role) are kept."""
    s.issue, s.evidence, s.sources, s.uncertainty, s.impact, s.baseline = d.issue, d.evidence, d.sources, d.uncertainty, d.impact, d.baseline
    s.root_key, s.related, s.responsible_user_id = d.root_key, d.related or [], (d.responsible or {}).get("user_id")


# ------------------------------------------------------------------ decide
def _check_role(user: models.User, pm: dict, s: im.IntelligenceSuggestion, action: str) -> None:
    manager = bool((pm.get(perms.AI_INTELLIGENCE) or {}).get(perms.APPROVE))
    if s.requires_vet and action in ("accept", "reject"):
        if user.role != VET_ROLE:
            raise SuggestionError("A veterinary suggestion is accepted or rejected by the veterinarian.", 403)
        return
    if s.requires_vet and user.role == VET_ROLE:
        return
    if not manager:
        raise SuggestionError("Deciding on a suggestion is the farm manager's (Origami Intelligence approve).", 403)


def decide(db: Session, user: models.User, pm: dict, suggestion_id: str, *, action: str, expected_version: int,
           client_ref: str | None, note: str | None = None, changes: dict | None = None) -> dict:
    if action not in ("accept", "reject", "modify"):
        raise SuggestionError("action must be accept, reject or modify")
    if client_ref:
        prior = db.scalar(select(im.IntelligenceSuggestionEvent).where(im.IntelligenceSuggestionEvent.farm_id == user.farm_id,
                                                                     im.IntelligenceSuggestionEvent.client_ref == client_ref))
        if prior is not None:
            return _replay(db, prior, suggestion_id, user)
    with audit_scope(db, WRITES):
        q = select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.id == suggestion_id,
                                                    im.IntelligenceSuggestion.farm_id == user.farm_id)
        s = db.scalar(q.with_for_update())
        if s is None:
            raise SuggestionError("Suggestion not found", 404)
        if client_ref:  # the same decision sent twice at once: the second waited for the row and finds the first
            prior = db.scalar(select(im.IntelligenceSuggestionEvent).where(im.IntelligenceSuggestionEvent.farm_id == user.farm_id,
                                                                         im.IntelligenceSuggestionEvent.client_ref == client_ref))
            if prior is not None:
                return _replay(db, prior, suggestion_id, user)
        _check_role(user, pm, s, action)
        if s.version != expected_version:
            raise SuggestionError(f"This suggestion changed since you saw it (version {s.version}, you saw {expected_version}): "
                                  "read it again before deciding.", 409)
        if s.status != "open":
            raise SuggestionError(f"This suggestion is {s.status}: it can no longer be decided on.", 409)
        t = now()
        diff = {}
        if action == "modify":
            for k, v in (changes or {}).items():
                if k not in EDITABLE:
                    raise SuggestionError(f"{k} cannot be changed on a suggestion")
                if k == "follow_up_days" and not (isinstance(v, int) and 1 <= v <= 60):
                    raise SuggestionError("follow_up_days must be a whole number from 1 to 60")
                if k == "responsible_role" and v not in im.SUGGESTION_ROLES:
                    raise SuggestionError(f"responsible_role must be one of {', '.join(im.SUGGESTION_ROLES)}")
                if k in ("proposed_action", "expected_outcome") and not (isinstance(v, str) and 3 <= len(v.strip()) <= 2000):
                    raise SuggestionError(f"{k} must be 3 to 2000 characters")
                if k == "responsible_role" and s.requires_vet and v != "vet":
                    raise SuggestionError("A veterinary suggestion stays with the vet")
                old = getattr(s, k)
                if old != v:
                    diff[k] = {"from": old, "to": v.strip() if isinstance(v, str) else v}
                    setattr(s, k, diff[k]["to"])
            if not diff and not note:
                raise SuggestionError("Nothing to modify")
        elif action == "accept":
            s.status = "accepted"
            s.follow_up_at = t + timedelta(days=s.follow_up_days)
        else:
            s.status = "rejected"
        if action != "modify":
            s.decided_by, s.decided_at, s.decision_note = user.id, t, note
        s.version += 1
        s.updated_at = t
        ev = _event(db, s, {"accept": "accepted", "reject": "rejected", "modify": "modified"}[action], user.id, note=note,
                    changes=diff, client_ref=client_ref)
        try:
            with db.begin_nested():
                db.flush()
        except IntegrityError:
            raise SuggestionError("This decision was already sent.", 409) from None
        write_audit_log(db, farm_id=s.farm_id, user_id=user.id, action=f"ai_suggestion_{ev.event}", entity_type="intelligence_suggestion",
                        entity_id=s.id, module_code=perms.AI_INTELLIGENCE, changes=diff or None,
                        summary=f"{ev.event.capitalize()} suggestion: {s.issue[:120]}")
        _envelope(db, s, f"intelligence_suggestion_{ev.event}", user.id, {"note": note})
    return {"suggestion": serialize(s), "replayed": False, **(_handoff(s) if action == "accept" else {})}


def _handoff(s: im.IntelligenceSuggestion) -> dict:
    return {"handoff": {"workflow": s.workflow, "note": HANDOFF_NOTE}}


def _replay(db: Session, prior: im.IntelligenceSuggestionEvent, suggestion_id: str, user: models.User) -> dict:
    if prior.suggestion_id != suggestion_id:
        raise SuggestionError("This client_ref was used for another suggestion.", 409)
    s = db.get(im.IntelligenceSuggestion, suggestion_id)
    out = {"suggestion": serialize(s), "replayed": True}
    return {**out, **(_handoff(s) if prior.event == "accepted" else {})}


# ------------------------------------------------------------------ measure
def _litres(ro: Session, animal_ids: list[str]) -> float | None:
    from app.services import milk_investigation_service as mi

    vals = []
    for aid in animal_ids:
        a = ro.get(models.Animal, aid)
        r = mi.investigate(ro, a) if a is not None else {}
        if r.get("recent_avg_l") is None or r.get("status") == "incomplete_records":
            return None
        vals.append(r["recent_avg_l"])
    return round(sum(vals), 2) if vals else None


def _outcome(ro: Session, s: im.IntelligenceSuggestion) -> tuple[str, dict]:
    b = s.baseline or {}
    metric, ids = b.get("metric"), b.get("animal_ids") or []
    if metric == "animal_litres_per_day":
        v = _litres(ro, ids)
        if v is None:
            return "unknown", {"reason": "Her milkings over the last 3 whole days are not all recorded: the outcome cannot be judged.",
                               "baseline": b.get("value"), "target": b.get("target")}
        return ("improved" if v >= (b.get("target") or 0) else "not_improved"), {"now": v, "baseline": b.get("value"), "target": b.get("target"),
                                                                                 "unit": "L/day"}
    if metric == "complete_records":
        from app.services import milk_investigation_service as mi

        statuses = {aid: mi.investigate(ro, ro.get(models.Animal, aid)).get("status") for aid in ids if ro.get(models.Animal, aid)}
        done = all(st not in ("incomplete_records",) for st in statuses.values())
        return ("improved" if done else "not_improved"), {"statuses": statuses}
    if metric == "health_case_opened":
        since = ensure_utc(s.decided_at or s.created_at)
        cases = [c for c in ro.scalars(select(hm.HealthCase).where(hm.HealthCase.farm_id == s.farm_id, hm.HealthCase.animal_id.in_(ids)))
                 if ensure_utc(c.opened_at) >= since - timedelta(hours=1)]
        return ("workflow_followed" if cases else "workflow_not_followed"), {"health_cases": [c.case_code for c in cases]}
    if metric in TRACK_B_MEASURES:
        return TRACK_B_MEASURES[metric](ro, s, b)
    return "unknown", {"reason": f"No measure for {metric}"}


# v0.8.32: each measured from the records at follow-up, read-only, never from the suggestion's own text
def _lot_not_fed(ro: Session, s: im.IntelligenceSuggestion, b: dict) -> tuple[str, dict]:
    from app.domain import feed_models as fm

    since = ensure_utc(s.decided_at or s.created_at)
    lot_ids = {b.get("lot_id")} | {x.output_lot_id for x in ro.scalars(select(fm.FeedBatch).where(fm.FeedBatch.id.in_(b.get("batch_ids") or [])))
                                   if x.output_lot_id}
    q = (select(fm.FeedingEvent).join(fm.FeedingEventComponent, fm.FeedingEventComponent.event_id == fm.FeedingEvent.id)
         .where(fm.FeedingEvent.farm_id == s.farm_id, fm.FeedingEvent.occurred_at >= since, fm.FeedingEvent.status.not_in(("void", "voided", "reversed"))))
    fed = set(ro.scalars(q.where(fm.FeedingEventComponent.lot_id.in_(lot_ids)).with_only_columns(fm.FeedingEvent.id)))
    if b.get("batch_ids"):
        fed |= set(ro.scalars(q.where(fm.FeedingEventComponent.batch_id.in_(b["batch_ids"])).with_only_columns(fm.FeedingEvent.id)))
    return ("improved" if not fed else "not_improved"), {"feedings_since_decision": len(fed)}


def _crop_figures(ro: Session, b: dict):
    from app.services import crop_performance_service as perf

    c = ro.get(models.CropPlanting, b.get("crop_cycle_id"))
    return (c, perf.figures(ro, c)) if c is not None else (None, None)


def _crop_margin(ro: Session, s: im.IntelligenceSuggestion, b: dict) -> tuple[str, dict]:
    from app.services import crop_performance_service as perf

    c, f = _crop_figures(ro, b)
    if c is None:
        return "unknown", {"reason": "The crop cycle is no longer on record."}
    x = perf.explain(ro, c)
    return ("improved" if x["verdict"] != "under" else "not_improved"), {"now": f["margin_per_m2"], "baseline": b.get("value"),
                                                                        "target": b.get("target"), "verdict": x["verdict"], "unit": "USD/m²"}


def _crop_complete(ro: Session, s: im.IntelligenceSuggestion, b: dict) -> tuple[str, dict]:
    c, f = _crop_figures(ro, b)
    if c is None:
        return "unknown", {"reason": "The crop cycle is no longer on record."}
    left = [u for u in f["unknown"] if u != "nothing_harvested"]
    return ("improved" if not left else "not_improved"), {"still_missing": left}


def _item_covered(ro: Session, s: im.IntelligenceSuggestion, b: dict) -> tuple[str, dict]:
    from app.intelligence import supply

    row = next((r for r in supply.rows(ro, s.farm_id, (b.get("item_kind") or "input",))
                if r["item_id"] == b.get("item_id") or (b.get("product_id") and r.get("product_id") == b.get("product_id"))), None)
    if row is None:
        return "unknown", {"reason": "The item is no longer stocked."}
    covered = row["status"] == "ok" or (row["need"] and row["on_order"] >= row["need"])
    return ("improved" if covered else "not_improved"), {"days_of_cover": row["days_of_cover"], "on_order": row["on_order"], "status": row["status"]}


def _unit_cost_paid(ro: Session, s: im.IntelligenceSuggestion, b: dict) -> tuple[str, dict]:
    from app.intelligence import supply

    last = supply._last_paid(ro, b.get("item_id"))
    if last is None or last.id == b.get("since_transaction"):
        return "unknown", {"reason": "No receipt of the item since the suggestion: nothing to compare."}
    target = float(b.get("target") or 0)
    return ("improved" if last.unit_cost <= target * 1.02 else "not_improved"), {"now": round(last.unit_cost, 4), "baseline": b.get("value"),
                                                                                "target": target}


def _daily_use(ro: Session, s: im.IntelligenceSuggestion, b: dict) -> tuple[str, dict]:
    from app.intelligence import supply

    t = now()
    used, n = supply._use(ro, b.get("item_id"), t - timedelta(days=supply.SPIKE_DAYS), t)
    if n < supply.SPIKE_MIN_EVENTS:
        return "unknown", {"reason": "Too few recorded issues in the last 7 days to judge."}
    daily = round(used / supply.SPIKE_DAYS, 3)
    return ("improved" if daily <= float(b.get("target") or 0) else "not_improved"), {"now": daily, "baseline": b.get("value"),
                                                                                     "target": b.get("target")}


def _cost_line(ro: Session, s: im.IntelligenceSuggestion, b: dict) -> tuple[str, dict]:
    from app.intelligence import money

    months = [m for m in money.books(ro, s.farm_id)["months"] if m["month"] > (b.get("month") or "")]
    if not months:
        return "unknown", {"reason": "No complete month since: the next month's books are not closed yet."}
    m = months[0]
    amount = round(m["cost_lines"].get(b.get("line"), 0.0), 2)
    return ("improved" if amount <= float(b.get("target") or 0) else "not_improved"), {"month": m["month"], "now": amount,
                                                                                      "baseline": b.get("value"), "target": b.get("target")}


def _costs_complete(ro: Session, s: im.IntelligenceSuggestion, b: dict) -> tuple[str, dict]:
    from app.intelligence import money

    month = next((m for m in money.books(ro, s.farm_id)["months"] if m["month"] == b.get("month")), None)
    if month is None:
        return "unknown", {"reason": f"{b.get('month')} is no longer among the months read."}
    miss = money.missing_costs(ro, s.farm_id, month["month"], month)
    return ("improved" if not miss else "not_improved"), {"still_missing": [m["what"] for m in miss]}


TRACK_B_MEASURES = {"lot_not_fed": _lot_not_fed, "crop_margin_per_m2": _crop_margin, "crop_records_complete": _crop_complete,
                    "item_covered": _item_covered, "unit_cost_paid": _unit_cost_paid, "daily_use": _daily_use, "cost_line": _cost_line,
                    "costs_complete": _costs_complete}


def measure_due(db: Session, farm_id: str) -> dict:
    t = now()
    due = [s for s in db.scalars(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.farm_id == farm_id,
                                                                         im.IntelligenceSuggestion.status == "accepted"))
           if s.follow_up_at is not None and ensure_utc(s.follow_up_at) <= t]
    if not due:
        return {"measured": 0}
    with read_only_session(db.get_bind()) as ro:
        results = {s.id: _outcome(ro, s) for s in due}
    with audit_scope(db, WRITES):
        for s in due:
            outcome, detail = results[s.id]
            s.status, s.outcome, s.outcome_detail, s.updated_at = "closed", outcome, {**detail, "measured_at": t.isoformat()}, t
            s.version += 1
            _event(db, s, "measured", None, note=outcome, changes={"outcome": outcome})
            _envelope(db, s, "intelligence_suggestion_measured", "system", {"outcome": outcome})
    return {"measured": len(due)}


def cycle(db: Session, farm_id: str) -> dict:
    """The scheduled run (B4): measure what is due, then store what the records support now."""
    return {**measure_due(db, farm_id), **refresh(db, farm_id)}


# ------------------------------------------------------------------ read
def visible(user: models.User, pm: dict, s: im.IntelligenceSuggestion) -> bool:
    if bool((pm.get(perms.AI_INTELLIGENCE) or {}).get(perms.APPROVE)):
        return True
    return s.requires_vet and user.role == VET_ROLE


def history(db: Session, s: im.IntelligenceSuggestion) -> list[dict]:
    return [{"event": e.event, "actor_id": e.actor_id, "version": e.version, "note": e.note, "changes": e.changes,
             "at": ensure_utc(e.created_at).isoformat()}
            for e in db.scalars(select(im.IntelligenceSuggestionEvent).where(im.IntelligenceSuggestionEvent.suggestion_id == s.id)
                                .order_by(im.IntelligenceSuggestionEvent.created_at, im.IntelligenceSuggestionEvent.version))]


def serialize(s: im.IntelligenceSuggestion, events: list[dict] | None = None) -> dict:
    iso = lambda d: ensure_utc(d).isoformat() if d else None  # noqa: E731
    out = {k: getattr(s, k) for k in ("id", "kind", "source_key", "subject_type", "subject_id", "subject_label", "issue", "proposed_action",
                                      "evidence", "sources", "assumptions", "uncertainty", "impact", "responsible_role", "requires_vet",
                                      "expected_outcome", "follow_up_days", "workflow", "baseline", "status", "version", "generated_by",
                                      "decided_by", "decision_note", "outcome", "outcome_detail", "root_key", "related",
                                      "responsible_user_id")}
    out["related"] = out["related"] or []
    person = None
    sess = object_session(s)
    if s.responsible_user_id and sess is not None:
        u = sess.get(models.User, s.responsible_user_id)
        person = {"user_id": u.id, "name": u.name} if u is not None else None
    out["responsible_person"] = person
    out.update(decided_at=iso(s.decided_at), follow_up_at=iso(s.follow_up_at), created_at=iso(s.created_at), updated_at=iso(s.updated_at),
               writes="none", note=HANDOFF_NOTE)
    if events is not None:
        out["history"] = events
    return out
