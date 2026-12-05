"""The command center: what Today's Priorities did not yet see, and what a
person did about each item.

New sources of the priority feed (each one read from the canonical records,
none of them a stored alert):

- approvals waiting for the manager (mixes, corrections, overrides);
- milk held for review: kept out of the tank until someone decides;
- reproduction: a pregnancy check due, a dry-off due, a birth due soon or
  overdue, a return to heat to watch for;
- equipment maintenance due or overdue;
- a health case open for a week with nothing closing it.

And the actions on any item of the feed: done, snoozed, dismissed with a
reason. The feed hides an item while its snooze runs; an item marked done
comes back when the condition is still there a day later, so "done" that
did not fix anything is seen. The outcome of an action is read from the feed:
resolved when the condition is gone, still open when it is not.
"""
from __future__ import annotations

from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core import permissions as perms
from app.domain import approval_models as am
from app.domain import command_models as cm
from app.domain import health_models as hm
from app.domain import models
from app.domain import reproduction_models as rm
from app.repositories.base import ensure_utc, new_id, now

# A health case open this long without being closed is put back in front of the vet.
STALE_CASE_DAYS = 7
# A birth this close is announced; three days or less (or overdue) is urgent.
BIRTH_NOTICE_DAYS = 14
BIRTH_URGENT_DAYS = 3
# An item marked done is out of the feed for this long; if its condition is
# still there afterwards it comes back, marked as such.
DONE_QUIET_HOURS = 24
DISMISS_DAYS = 7
MAX_SNOOZE_HOURS = 24 * 14
ACTIONS = ("done", "snoozed", "dismissed")


class CommandError(ValueError):
    pass


def _signal(**kw):
    from app.services.signals_service import Signal  # the feed's own type; imported late (signals imports this module)

    return Signal(**kw)


def _date(dt) -> str | None:
    if not dt:
        return None
    if isinstance(dt, str):
        return dt[:10]
    return ensure_utc(dt).date().isoformat()


# ------------------------------------------------------------------ sources
def approval_signals(db: Session, farm_id: str) -> list:
    out = []
    for r in db.scalars(select(am.ApprovalRequest).where(am.ApprovalRequest.farm_id == farm_id, am.ApprovalRequest.status == "pending")):
        out.append(_signal(
            source_type="approval_request", source_id=r.id, module_code=r.module_code or perms.MORNING_OPERATIONS,
            notification_type="approval_waiting", title=f"Approval waiting: {r.summary}"[:300],
            description="Approve or reject it; the work waits until you do.", priority="high",
            entity_type="approval_request", entity_id=r.id, metadata={"kind": r.kind, "subject_type": r.subject_type, "subject_id": r.subject_id}))
    return out


def held_milk_signals(db: Session, farm_id: str) -> list:
    rows = db.execute(
        select(models.Animal.id, models.Animal.name, func.count(models.MilkRecord.id), func.sum(models.MilkRecord.liters), func.min(models.MilkRecord.recorded_at))
        .join(models.MilkRecord, models.MilkRecord.animal_id == models.Animal.id)
        .where(models.Animal.farm_id == farm_id, models.MilkRecord.release_status == "held")
        .group_by(models.Animal.id, models.Animal.name)).all()
    out = []
    for animal_id, name, count, liters, oldest in rows:
        out.append(_signal(
            source_type="held_milk", source_id=animal_id, module_code=perms.MILK_PRODUCTION, notification_type="milk_held",
            title=f"Milk held for review — {name}",
            description=f"{count} record(s), {round(liters or 0, 1)} L kept out of the tank since {_date(oldest)}. Release it or keep it out.",
            priority="high", entity_type="animal", entity_id=animal_id,
            metadata={"records": count, "liters": round(liters or 0, 1), "since": _date(oldest)}))
    return out


def maintenance_signals(db: Session, farm_id: str) -> list:
    from app.services import maintenance_service

    out = []
    for p in maintenance_service.due(db, farm_id):
        if p["status"] not in ("due", "overdue"):
            continue
        overdue = p["status"] == "overdue"
        when = []
        if p["days_over"]:
            when.append(f"{p['days_over']} day(s) overdue")
        elif p["days_left"] is not None:
            when.append(f"due in {p['days_left']} day(s)" if p["days_left"] > 0 else "due today")
        if p["meter_over"]:
            when.append(f"{p['meter_over']} {p['meter_unit'] or ''} over".strip())
        elif p["meter_left"] is not None:
            when.append(f"{p['meter_left']} {p['meter_unit'] or ''} left".strip())
        out.append(_signal(
            source_type="maintenance_plan", source_id=p["plan_id"], module_code=perms.INVENTORY, notification_type="maintenance_due",
            title=f"{p['asset'] or 'Equipment'}: {p['title']}"[:300],
            description=("; ".join(when) + ". " if when else "") + ("A work order is open." if p["open_work_order_id"] else "Open a work order for it."),
            priority="high" if overdue else "medium", entity_type="farm_asset", entity_id=p["asset_id"],
            due_at=p["next_due_date"], metadata={"status": p["status"], "open_work_order_id": p["open_work_order_id"]}))
    return out


def reproduction_signals(db: Session, farm_id: str) -> list:
    from app.services import reproduction_service as rs

    out = []
    females = db.scalars(select(models.Animal).where(models.Animal.farm_id == farm_id, models.Animal.sex == "F", models.Animal.lifecycle_status == "active"))
    for a in females:
        s = rs.summary(db, a)
        if not (s["applies"]["breeding"] or s["applies"]["pregnancy"]):
            continue
        name = a.name
        birth_word = str((s.get("terminology") or {}).get("birth") or "birth")
        pregnancy = s.get("pregnancy") or {}
        days = pregnancy.get("days_to_due")
        if days is not None and days <= BIRTH_NOTICE_DAYS:
            when = f"{-days} day(s) overdue" if days < 0 else ("today" if days == 0 else f"in {days} day(s)")
            out.append(_signal(
                source_type="birth_due", source_id=pregnancy["id"], module_code=perms.ANIMALS, notification_type="birth_due",
                title=f"{birth_word.capitalize()} due {when} — {name}",
                description=("Move her to the birth area and check her twice a day." if days <= BIRTH_URGENT_DAYS else "Prepare for the birth.")
                            + f" Expected {_date(pregnancy.get('expected_due_date'))}.",
                priority="high" if days <= BIRTH_URGENT_DAYS else "medium", entity_type="animal", entity_id=a.id,
                due_at=_date(pregnancy.get("expected_due_date")), metadata={"days_to_due": days}))
        if s.get("dry_off_due"):
            out.append(_signal(
                source_type="dry_off_due", source_id=a.id, module_code=perms.MILK_PRODUCTION, notification_type="dry_off_due",
                title=f"Dry off {name}",
                description=f"Expected {birth_word} {_date(pregnancy.get('expected_due_date')) or 'date unknown'}; "
                            f"milking should stop {s['dry_off_days_before_birth']} days before.",
                priority="high", entity_type="animal", entity_id=a.id))
        if s.get("awaiting_pregnancy_check"):
            last = s.get("last_breeding") or {}
            out.append(_signal(
                source_type="pregnancy_check_due", source_id=last.get("id") or a.id, module_code=perms.ANIMALS, notification_type="pregnancy_check_due",
                title=f"Pregnancy check due — {name}",
                description=f"Served on {_date(last.get('occurred_at')) or 'an unknown date'} and not checked since.",
                priority="medium", entity_type="animal", entity_id=a.id))
        if s.get("heat_watch_now"):
            out.append(_signal(
                source_type="heat_watch", source_id=a.id, module_code=perms.ANIMALS, notification_type="heat_watch",
                title=f"Watch {name} for heat",
                description=f"A return to heat would show between {_date(s.get('heat_watch_from'))} and {_date(s.get('heat_watch_to'))}.",
                priority="low", entity_type="animal", entity_id=a.id))
    return out


def stale_case_signals(db: Session, farm_id: str) -> list:
    cutoff = now() - timedelta(days=STALE_CASE_DAYS)
    out = []
    for c in db.scalars(select(hm.HealthCase).where(hm.HealthCase.farm_id == farm_id, hm.HealthCase.status == "open")):
        if ensure_utc(c.opened_at) > cutoff:
            continue
        animal = db.get(models.Animal, c.animal_id) if c.animal_id else None
        days = (now() - ensure_utc(c.opened_at)).days
        out.append(_signal(
            source_type="health_case_review", source_id=c.id, module_code=perms.ANIMAL_HEALTH, notification_type="health_case_review",
            title=f"Health case open {days} days{f' — {animal.name}' if animal else ''}",
            description=f"{c.primary_problem_code or c.case_code}: reassess, record the outcome or close it.",
            priority="medium", entity_type="health_case", entity_id=c.id, assigned_to=c.responsible_user_id))
    return out


def milk_drop_signals(db: Session, farm_id: str) -> list:
    from app.services.milk_investigation_service import milk_drop_signals as signals

    return signals(db, farm_id)


def lab_signals(db: Session, farm_id: str) -> list:
    from app.services.lab_service import signals

    return signals(db, farm_id)


def personnel_signals(db: Session, farm_id: str) -> list:
    from app.services.personnel_service import coverage_signals, missing_attendance_signals, open_shift_signals

    from app.services.labour_attribution_service import signals as labour_signals

    return (coverage_signals(db, farm_id) + missing_attendance_signals(db, farm_id) + open_shift_signals(db, farm_id)
            + labour_signals(db, farm_id))


# Suggestions (v0.8.31 B4) raised only where no other source already says the same thing: a cow's milk drop and her
# missing milkings are milk_drop items already, so only the vet reviews, the herd investigations and the follow-ups
# measured as not improved come in here; a vet review joins her other findings as one situation (connect()).
# v0.8.32: a feed lot's investigation (who ate a lot that failed its test, the milk drops folded into it) is raised
# too; with the lot's lab result it is one situation about the lot (connect()).
SUGGESTION_SIGNAL_KINDS = ("vet_review", "herd_shared_cause", "lot_exposure_check")
_SIGNAL_TITLES = {"vet_review": "Vet review suggested", "herd_shared_cause": "Herd milk investigation",
                  "lot_exposure_check": "Feed lot investigation"}
FOLLOW_UP_DAYS = 7


def suggestion_signals(db: Session, farm_id: str) -> list:
    from app.domain import intelligence_models as im

    out = []
    for sg in db.scalars(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.farm_id == farm_id,
                                                                im.IntelligenceSuggestion.status == "open",
                                                                im.IntelligenceSuggestion.kind.in_(SUGGESTION_SIGNAL_KINDS))):
        vet = sg.kind == "vet_review"
        lot = sg.subject_type == "feed_lot"
        out.append(_signal(
            source_type="ai_suggestion", source_id=sg.id, module_code=perms.ANIMAL_HEALTH if vet else perms.AI_INTELLIGENCE,
            notification_type="ai_suggestion",
            title=f"{_SIGNAL_TITLES[sg.kind]} — {sg.subject_label}",
            description=f"{sg.issue[:220]} Suggested, not done: {('the vet decides' if vet else 'the manager decides')}.",
            priority="high" if vet or lot else "medium",
            entity_type=sg.subject_type if sg.subject_type in ("animal", "feed_lot") else "intelligence_suggestion",
            entity_id=sg.subject_id if sg.subject_type in ("animal", "feed_lot") else sg.id,
            metadata={"suggestion_id": sg.id, "kind": sg.kind, "version": sg.version, "requires_vet": sg.requires_vet}))
    since = now() - timedelta(days=FOLLOW_UP_DAYS)
    for sg in db.scalars(select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.farm_id == farm_id,
                                                                im.IntelligenceSuggestion.status == "closed",
                                                                im.IntelligenceSuggestion.outcome.in_(("not_improved", "workflow_not_followed")))):
        if ensure_utc(sg.updated_at) < since:
            continue
        out.append(_signal(
            source_type="ai_suggestion_follow_up", source_id=sg.id, module_code=perms.AI_INTELLIGENCE, notification_type="ai_suggestion",
            title=f"Follow-up: {sg.subject_label} — {'not improved' if sg.outcome == 'not_improved' else 'workflow not opened'}",
            description=f"Accepted {ensure_utc(sg.decided_at).date().isoformat() if sg.decided_at else ''}: {sg.expected_outcome[:160]}",
            priority="medium", entity_type="intelligence_suggestion", entity_id=sg.id,
            metadata={"suggestion_id": sg.id, "kind": sg.kind, "outcome": sg.outcome, "outcome_detail": sg.outcome_detail}))
    return out


SOURCES = (approval_signals, held_milk_signals, maintenance_signals, reproduction_signals, stale_case_signals, milk_drop_signals, lab_signals,
           personnel_signals, suggestion_signals)


# ------------------------------------------------------- connected findings (W13)
# Several items about one animal are one situation, not several alarms: her
# milk fell, a lab result is over its limit, her milk is held, her case is
# open. Each finding stays an item of its own (its own identity, handled
# state and outcome); each is marked with the situation it belongs to — its
# id, the lead (most urgent) finding, the others, why they are put together
# and what the situation costs — so a screen shows one situation, and acting
# on the situation acts on each finding in it.
CONNECTED = "animal_findings"
# Findings are connected per animal and, since v0.8.32, per feed lot (its lab result and who ate it). Ids are UUIDs,
# so one key space serves both.
_CONNECTABLE = ("animal", "feed_lot")


def _related(s) -> dict:
    return {"id": f"{s.source_type}:{s.source_id}", "title": s.title, "description": s.description, "priority": s.priority,
            "source_type": s.source_type, "module_code": s.module_code, "handled": s.metadata.get("handled")}


def connect(signals: list) -> list:
    """Marks the alerts about one animal (two or more) with their situation."""
    from collections import defaultdict

    by_animal: dict[str, list] = defaultdict(list)
    for s in signals:
        if s.entity_type in _CONNECTABLE and s.kind == "alert" and s.entity_id:
            by_animal[str(s.entity_id)].append(s)
    for animal_id, group in by_animal.items():
        if len(group) < 2:
            continue
        ordered = sorted(group, key=lambda x: x.sort_key())
        lead, others = ordered[0], ordered[1:]
        drop = next((x for x in group if x.source_type == "milk_drop"), None)
        hub = drop or lead
        why = ("Her milk drop may be connected to: " if drop is not None
               else "Also about this lot: " if lead.entity_type == "feed_lot" else "Also about this animal: ")
        situation = {
            "id": f"{CONNECTED}:{animal_id}", "lead": f"{lead.source_type}:{lead.source_id}", "size": len(group),
            "title": f"{lead.title} (+{len(others)} related)"[:300],
            "summary": why + "; ".join(o.title for o in ordered if o is not hub) + ".",
            "related": [_related(x) for x in ordered],
            "impact": hub.metadata.get("impact"), "investigation": hub.metadata.get("investigation"),
        }
        for x in group:
            x.metadata = {**x.metadata, "situation": situation}
    return signals


def children(signals: list, item_id: str) -> list:
    """The items a connected item stands for (none when it is not one)."""
    if not item_id.startswith(CONNECTED + ":"):
        return []
    animal_id = item_id.split(":", 1)[1]
    return [s for s in signals if s.entity_type in _CONNECTABLE and s.kind == "alert" and str(s.entity_id) == animal_id]


# ------------------------------------------------------------------ actions
def _latest_actions(db: Session, farm_id: str) -> dict[str, cm.PriorityAction]:
    latest: dict[str, cm.PriorityAction] = {}
    since = now() - timedelta(days=60)
    for a in db.scalars(select(cm.PriorityAction).where(cm.PriorityAction.farm_id == farm_id, cm.PriorityAction.acted_at >= since)
                        .order_by(cm.PriorityAction.acted_at)):
        latest[a.item_key] = a
    return latest


def apply_actions(db: Session, farm_id: str, signals: list, *, include_handled: bool = False) -> list:
    """Hides what a person has handled, and marks what came back."""
    latest = _latest_actions(db, farm_id)
    t = now()
    out = []
    for s in signals:
        a = latest.get(f"{s.source_type}:{s.source_id}")
        if a is not None:
            hidden = a.hidden_until is not None and ensure_utc(a.hidden_until) > t
            s.metadata = {**s.metadata, "handled": {"action": a.action, "at": ensure_utc(a.acted_at).isoformat(), "by": a.acted_by,
                                                    "note": a.note, "hidden_until": ensure_utc(a.hidden_until).isoformat() if a.hidden_until else None,
                                                    "still_open_after_action": not hidden}}
            if hidden and not include_handled:
                continue
        out.append(s)
    return out


def act(db: Session, user: models.User, item_id: str, signal, *, action: str, note: str | None, snooze_hours: int | None) -> cm.PriorityAction:
    if action not in ACTIONS:
        raise CommandError(f"action must be one of {list(ACTIONS)}")
    note = (note or "").strip() or None
    t = now()
    # A tablet retrying the same tap is one action, not two.
    replay = db.scalar(select(cm.PriorityAction).where(cm.PriorityAction.farm_id == user.farm_id, cm.PriorityAction.item_key == item_id,
                                                       cm.PriorityAction.acted_by == user.id, cm.PriorityAction.action == action,
                                                       cm.PriorityAction.acted_at >= t - timedelta(minutes=2)))
    if replay is not None and (replay.note or None) == note:
        return replay
    if action == "snoozed":
        hours = snooze_hours or 24
        if not 1 <= hours <= MAX_SNOOZE_HOURS:
            raise CommandError(f"A snooze lasts between 1 hour and {MAX_SNOOZE_HOURS // 24} days.")
        hidden = t + timedelta(hours=hours)
    elif action == "dismissed":
        if not note:
            raise CommandError("Say why it is dismissed.")
        if signal.priority == "critical":
            raise CommandError("A critical item cannot be dismissed: handle it, or snooze it for a while.")
        hidden = t + timedelta(days=DISMISS_DAYS)
    else:
        hidden = t + timedelta(hours=DONE_QUIET_HOURS)
    row = cm.PriorityAction(id=new_id(), farm_id=user.farm_id, item_key=item_id, module_code=signal.module_code, entity_type=signal.entity_type,
                            entity_id=str(signal.entity_id) if signal.entity_id is not None else None, title=signal.title[:300], priority=signal.priority,
                            action=action, note=note, hidden_until=hidden, acted_by=user.id, acted_at=t)
    db.add(row)
    db.add(models.AuditLog(id=new_id(), farm_id=user.farm_id, user_id=user.id, action=f"priority_{action}", entity_type="priority_item",
                           entity_id=row.id, module_code=signal.module_code, summary=f"{action}: {signal.title}"[:500],
                           metadata_json={"item_key": item_id, "note": note, "hidden_until": hidden.isoformat()}))
    db.add(models.Event(id=new_id(), farm_id=user.farm_id, entity_type="priority_item", entity_id=row.id, event_type=f"priority_{action}",
                        payload_json={"item_key": item_id, "entity_type": signal.entity_type, "entity_id": signal.entity_id, "note": note},
                        created_by=user.id))
    db.commit()
    db.refresh(row)
    return row


def history(db: Session, farm_id: str, current_keys: set[str], *, days: int = 7, visible_modules: set[str] | None = None) -> list[dict]:
    """The actions of the last days with their outcome, read from the feed now."""
    since = now() - timedelta(days=days)
    rows = db.scalars(select(cm.PriorityAction).where(cm.PriorityAction.farm_id == farm_id, cm.PriorityAction.acted_at >= since)
                      .order_by(cm.PriorityAction.acted_at.desc())).all()
    names = {u.id: u.name for u in db.scalars(select(models.User).where(models.User.farm_id == farm_id))}
    out = []
    for r in rows:
        if visible_modules is not None and r.module_code not in visible_modules:
            continue
        out.append({"id": r.id, "item_id": r.item_key, "title": r.title, "priority": r.priority, "module_code": r.module_code,
                    "entity_type": r.entity_type, "entity_id": r.entity_id, "action": r.action, "note": r.note,
                    "acted_by": r.acted_by, "acted_by_name": names.get(r.acted_by), "acted_at": ensure_utc(r.acted_at).isoformat(),
                    "hidden_until": ensure_utc(r.hidden_until).isoformat() if r.hidden_until else None,
                    "outcome": "still_open" if r.item_key in current_keys else "resolved"})
    return out
