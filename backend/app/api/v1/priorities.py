"""Today's Priorities and the Audit History (tech spec §5/§23).

Priorities are the farm's whole actionable work list — alerts *and* open
tasks — scoped to what the signed-in user is responsible for. The tablet
shows the top few on the Morning Briefing and the full filtered list
behind "Expand".
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, load_permission_map, require_permission
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import models
from app.schemas.notifications import AuditEventOut, PrioritiesPage
from app.services import command_center_service, signals_service

router = APIRouter(tags=["priorities"])

_PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3, "info": 4}


@router.get("/priorities", response_model=PrioritiesPage)
def list_priorities(
    module: str | None = None,
    priority: str | None = Query(default=None, description="critical | high | medium | low | info"),
    kind: str | None = Query(default=None, description="alert | task"),
    assignment: str | None = Query(default=None, description="me | team | unassigned"),
    include_handled: bool = Query(default=False, description="Also the items snoozed, dismissed or done (with metadata.handled)"),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(get_current_user),
) -> dict:
    permission_map = load_permission_map(db, current_user)
    signals = command_center_service.apply_actions(db, current_user.farm_id, _visible(db, current_user, permission_map), include_handled=include_handled)
    # Several findings about one animal are one situation (W13).
    signals = command_center_service.connect(signals)

    # Counts describe everything the user can see, so the filter chips can
    # show "High (4)" while the list below shows only one module.
    counts_by_priority: dict[str, int] = {}
    counts_by_module: dict[str, int] = {}
    for signal in signals:
        counts_by_priority[signal.priority] = counts_by_priority.get(signal.priority, 0) + 1
        counts_by_module[signal.module_code] = counts_by_module.get(signal.module_code, 0) + 1

    if module:
        signals = [s for s in signals if s.module_code == module]
    if priority:
        signals = [s for s in signals if s.priority == priority]
    if kind:
        signals = [s for s in signals if s.kind == kind]
    if assignment == "me":
        signals = [s for s in signals if s.assigned_to == current_user.id]
    elif assignment == "unassigned":
        signals = [s for s in signals if s.assigned_to is None]
    elif assignment == "team":
        signals = [s for s in signals if s.assigned_to is not None and s.assigned_to != current_user.id]

    names = {
        u.id: u.name
        for u in db.scalars(select(models.User).where(models.User.farm_id == current_user.farm_id))
    }

    return {
        "total": len(signals),
        "counts_by_priority": counts_by_priority,
        "counts_by_module": counts_by_module,
        "priorities": [
            {
                "id": f"{s.source_type}:{s.source_id}",
                "kind": s.kind,
                "module_code": s.module_code,
                "notification_type": s.notification_type,
                "title": s.title,
                "description": s.description,
                "priority": s.priority,
                "status": s.status,
                "entity_type": s.entity_type,
                "entity_id": s.entity_id,
                "source_type": s.source_type,
                "source_id": s.source_id,
                "due_at": s.due_at,
                "assigned_to": s.assigned_to,
                "assigned_to_name": names.get(s.assigned_to) if s.assigned_to else None,
                "metadata": s.metadata,
            }
            for s in signals[:limit]
        ],
    }


def _visible(db: Session, user: models.User, permission_map: dict) -> list:
    signals = signals_service.collect_signals(db, user.farm_id)
    signals += signals_service.open_task_signals(db, user.farm_id)
    signals = signals_service.visible_to(signals, permission_map)
    signals.sort(key=lambda s: s.sort_key())
    return signals


class PriorityActionIn(BaseModel):
    action: str = Field(description="done | snoozed | dismissed")
    note: str | None = Field(default=None, max_length=1000)
    snooze_hours: int | None = Field(default=None, ge=1, le=command_center_service.MAX_SNOOZE_HOURS)


@router.post("/priorities/{item_id}/actions", status_code=201)
def act_on_priority(item_id: str, body: PriorityActionIn, db: Session = Depends(get_db),
                    current_user: models.User = Depends(get_current_user)) -> dict:
    """Done, snoozed or dismissed (with a reason). The item must be one the
    person can see; acting needs more than viewing its module, and
    dismissing needs the module's approval right."""
    permission_map = load_permission_map(db, current_user)
    visible = _visible(db, current_user, permission_map)
    related = command_center_service.children(visible, item_id)
    if related:
        return _act_on_connected(db, current_user, permission_map, item_id, related, body)
    signal = next((s for s in visible if f"{s.source_type}:{s.source_id}" == item_id), None)
    if signal is None:
        raise HTTPException(status_code=404, detail="This item is not in your priorities any more.")
    rights = permission_map.get(signal.module_code, {})
    needed = perms.APPROVE if body.action == "dismissed" else None
    if needed and not rights.get(needed):
        raise HTTPException(status_code=403, detail="Dismissing needs the approval right of this module; snooze it instead.")
    if not needed and not any(rights.get(a) for a in (perms.CREATE, perms.EDIT, perms.APPROVE)):
        raise HTTPException(status_code=403, detail="You can see this item but not act on it.")
    try:
        row = command_center_service.act(db, current_user, item_id, signal, action=body.action, note=body.note, snooze_hours=body.snooze_hours)
    except command_center_service.CommandError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return {"id": row.id, "item_id": item_id, "action": row.action, "note": row.note,
            "hidden_until": row.hidden_until.isoformat() if row.hidden_until else None, "acted_at": row.acted_at.isoformat()}


def _act_on_connected(db: Session, user: models.User, permission_map: dict, item_id: str, related: list, body: PriorityActionIn) -> dict:
    """A situation (several findings about one animal) acted on as one: the
    action is recorded on each finding the person may act on, so each keeps
    its own outcome — the milk drop is resolved when her milk is back, the
    lab item when the retest is in range."""
    if body.action == "dismissed" and any(s.priority == "critical" for s in related):
        raise HTTPException(status_code=422, detail="A critical finding is part of this: handle it, or snooze it for a while.")
    rows = []
    for s in related:
        rights = permission_map.get(s.module_code, {})
        allowed = rights.get(perms.APPROVE) if body.action == "dismissed" else any(rights.get(a) for a in (perms.CREATE, perms.EDIT, perms.APPROVE))
        if not allowed:
            continue
        try:
            rows.append(command_center_service.act(db, user, f"{s.source_type}:{s.source_id}", s, action=body.action, note=body.note,
                                                   snooze_hours=body.snooze_hours))
        except command_center_service.CommandError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not rows:
        raise HTTPException(status_code=403, detail="You can see these findings but not act on them.")
    first = rows[0]
    return {"id": first.id, "item_id": item_id, "action": first.action, "note": first.note,
            "hidden_until": first.hidden_until.isoformat() if first.hidden_until else None, "acted_at": first.acted_at.isoformat(),
            "items": [r.item_key for r in rows]}


@router.get("/priorities/handled")
def handled_priorities(days: int = Query(default=7, ge=1, le=60), db: Session = Depends(get_db),
                       current_user: models.User = Depends(get_current_user)) -> list[dict]:
    """What was done about the feed in the last days, and whether it worked:
    `resolved` when the condition is gone, `still_open` when it is not."""
    permission_map = load_permission_map(db, current_user)
    current = {f"{s.source_type}:{s.source_id}" for s in _visible(db, current_user, permission_map)}
    modules = {m for m, r in permission_map.items() if r.get(perms.VIEW)}
    return command_center_service.history(db, current_user.farm_id, current, days=days, visible_modules=modules)


@router.get("/audit", response_model=list[AuditEventOut])
def list_audit_events(
    entity_type: str | None = None,
    entity_id: str | None = None,
    module: str | None = None,
    user_id: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
    current_user: models.User = Depends(require_permission(perms.REPORTS, perms.VIEW)),
) -> list[dict]:
    """Audit History (tech spec §23). Gated on Reports/view — seeing who
    changed what across the farm is a supervisory capability, not something
    every employee holds by default.
    """
    stmt = select(models.AuditLog).where(models.AuditLog.farm_id == current_user.farm_id)
    if entity_type:
        stmt = stmt.where(models.AuditLog.entity_type == entity_type)
    if entity_id:
        stmt = stmt.where(models.AuditLog.entity_id == entity_id)
    if module:
        stmt = stmt.where(models.AuditLog.module_code == module)
    if user_id:
        stmt = stmt.where(models.AuditLog.user_id == user_id)

    rows = list(db.scalars(stmt.order_by(models.AuditLog.timestamp.desc()).limit(limit)))
    names = {
        u.id: u.name
        for u in db.scalars(select(models.User).where(models.User.farm_id == current_user.farm_id))
    }
    out = []
    for row in rows:
        item = AuditEventOut.model_validate(row).model_dump()
        item["user_name"] = names.get(row.user_id)
        out.append(item)
    return out
