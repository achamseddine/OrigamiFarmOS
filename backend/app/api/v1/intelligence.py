"""Origami Intelligence: the farm's own records, analysed and explained.

Every number comes from a deterministic service (see app/intelligence); a
language model, when one is configured, only words them and its text is
checked against the evidence before anyone sees it. Nothing here writes a
farm record: no feeding, treatment, order, milk release or money. Every read
runs in a session the database itself keeps read-only (intelligence/readonly.py).

    GET  /intelligence/status                 the model, if any, and whether it answers
    GET  /intelligence/insights               the manager's workspace (AI approve)
    GET  /intelligence/context/milk|feed      on the module's page
    GET  /intelligence/context/animal/{id}    on the animal's page
    GET  /intelligence/context/dairy          milk against feed: cost per litre, prices, mixes
    GET  /intelligence/context/health         early warnings per cow (B2) and the herd investigation (B3)
    GET  /intelligence/context/crops          crop cycles: below comparable cycles, yield/cost/water per m², missing records
    GET  /intelligence/context/supply         what to buy soon, its expected cost, cheaper quotes, use much faster than usual
                                              (feed, medicines, farm inputs: each where the reader may see it)
    GET  /intelligence/context/finance        gross margin, contribution margin and net profit (only when no cost is missing),
                                              dairy margins, the month before, cost lines well above usual
    GET  /intelligence/dairy/scenario         a formula's cost at a price or substitution typed in;
                                              nothing is written (no formula, version or price)
    POST /intelligence/ask                    a question; the evidence answer at once
    GET  /intelligence/ask/{id}               the same, with the narrative when ready
    GET  /intelligence/ask                    my recent questions
    GET  /intelligence/suggestions            suggestions (manager: all; veterinarian: the veterinary ones)
    GET  /intelligence/suggestions/{id}       one, with its decision history
    POST /intelligence/suggestions/refresh    store what the records support now (manager)
    POST /intelligence/suggestions/{id}/decision  accept | reject | modify; accepting returns the workflow
                                              to open and changes no farm record
"""
from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, sessionmaker

from app.api.deps import load_permission_map, require_any_permission
from app.core import permissions as perms
from app.db.base import get_db
from app.domain import intelligence_models as im
from app.domain import models
from app.intelligence import ask as ask_svc
from app.intelligence import chains as chain_intel
from app.intelligence import crops as crop_intel
from app.intelligence import dairy as dairy_intel
from app.intelligence import feed as feed_intel
from app.intelligence import health as health_intel
from app.intelligence import herd as herd_intel
from app.intelligence import llm
from app.intelligence import milk as milk_intel
from app.intelligence import money as money_intel
from app.intelligence import supply as supply_intel
from app.intelligence.readonly import read_only_session
from app.intelligence.verify import verify
from app.repositories.base import now
from app.services import command_center_service, signals_service, suggestion_service

router = APIRouter(prefix="/intelligence", tags=["intelligence"])
_USE = require_any_permission(perms.AI_INTELLIGENCE, action=perms.VIEW)
SEVERITY_ORDER = {"act": 0, "watch": 1, "info": 2}


def _can(pm: dict, module: str, action: str = perms.VIEW) -> bool:
    return bool((pm.get(module) or {}).get(action))


def _manager(pm: dict) -> bool:
    return _can(pm, perms.AI_INTELLIGENCE, perms.APPROVE)


def _for_audience(items: list[dict], full: bool) -> list[dict]:
    """A worker sees what to do; the evidence, method and uncertainty are the manager's."""
    out = sorted(items, key=lambda i: SEVERITY_ORDER.get(i["severity"], 3))
    if full:
        return out
    return [{"key": i["key"], "domain": i["domain"], "title": i["title"], "summary": i["summary"], "severity": i["severity"],
             "actions": i["actions"], "subject": i["subject"], "generated_at": i["generated_at"], "i18n": i.get("i18n")} for i in out]


def _envelope(items: list[dict], full: bool) -> dict:
    return {"generated_at": now().isoformat(), "audience": "manager" if full else "worker", "insights": _for_audience(items, full)}


@router.get("/status")
def status(current_user: models.User = Depends(_USE)) -> dict:
    p = llm.provider()
    s = p.status()
    out = {**s, "mode": "narrative" if s.get("available") else "evidence_only",
           "note": None if s.get("available") else "Answers come from the records alone; no wording by a model."}
    # v0.8.32: the model's memory, for the operator (what it holds, what is left, the limits set).
    memory = getattr(p, "memory", None)
    if callable(memory):
        out["memory"] = memory()
    return out


@router.get("/insights")
def insights(days: int = Query(default=7, ge=1, le=60), db: Session = Depends(get_db), current_user: models.User = Depends(_USE)) -> dict:
    pm = load_permission_map(db, current_user)
    if not _manager(pm):
        raise HTTPException(status_code=403, detail="The intelligence workspace is for the farm manager (Origami Intelligence approve).")
    items, withheld = [], []
    with read_only_session(db.get_bind()) as ro:
        if _can(pm, perms.MILK_PRODUCTION):
            items += [i.to_dict() for i in verify(ro, current_user.farm_id, milk_intel.herd_insights(ro, current_user.farm_id))]
        else:
            withheld.append(perms.MILK_PRODUCTION)
        if _can(pm, perms.FEED_NUTRITION):
            items += [i.to_dict() for i in verify(ro, current_user.farm_id, feed_intel.insights(ro, current_user.farm_id))]
        else:
            withheld.append(perms.FEED_NUTRITION)
        if _can(pm, perms.MILK_PRODUCTION) and _can(pm, perms.FEED_NUTRITION):
            items += [i.to_dict() for i in verify(ro, current_user.farm_id, dairy_intel.insights(ro, current_user.farm_id))]
        items += [i.to_dict() for i in verify(ro, current_user.farm_id, _early(ro, current_user.farm_id, pm))]
        items += [i.to_dict() for i in verify(ro, current_user.farm_id, farm_wide(ro, current_user.farm_id, pm))]
        withheld += [m for m in (perms.AGRICULTURE, perms.FINANCE) if not _can(pm, m)]
        modules = {m for m, r in pm.items() if r.get(perms.VIEW)}
        # Measured outcomes: an action's item is "resolved" only when it is no longer among the open signals now.
        signals = signals_service.collect_signals(ro, current_user.farm_id) + signals_service.open_task_signals(ro, current_user.farm_id)
        current = {f"{s.source_type}:{s.source_id}" for s in signals_service.visible_to(signals, pm)}
        outcomes = command_center_service.history(ro, current_user.farm_id, current, days=days, visible_modules=modules)
    return {**_envelope(items, True), "withheld_modules": withheld, "outcomes": outcomes,
            "model": llm.provider().status()}


def _early(ro: Session, farm_id: str, pm: dict) -> list:
    """B2 and B3, each where the reader may see what it is read from: a cow's early warning needs animal health and
    milk; the herd investigation needs milk and feed. One milk investigation per cow serves both."""
    from app.services import milk_investigation_service as mi

    milk, feed, health = _can(pm, perms.MILK_PRODUCTION), _can(pm, perms.FEED_NUTRITION), _can(pm, perms.ANIMAL_HEALTH)
    if not milk or not (feed or health):
        return []
    inv = {a.id: mi.investigate(ro, a) for a in health_intel.cows_in_milk(ro, farm_id)}
    out = health_intel.early_warnings(ro, farm_id, inv) if health else []
    return (herd_intel.investigation(ro, farm_id, inv) if feed else []) + out


def supply_kinds(pm: dict) -> tuple[str, ...]:
    """Feed with feed & nutrition, medicines with animal health, farm inputs with inventory or agriculture."""
    return tuple(k for k, ok in (("feed", _can(pm, perms.FEED_NUTRITION)), ("medicine", _can(pm, perms.ANIMAL_HEALTH)),
                                 ("input", _can(pm, perms.INVENTORY) or _can(pm, perms.AGRICULTURE))) if ok)


def farm_wide(ro: Session, farm_id: str, pm: dict) -> list:
    """Track B (v0.8.32): crops, buying, money and the chains across them, each where the reader may see its records."""
    out = crop_intel.insights(ro, farm_id) if _can(pm, perms.AGRICULTURE) else []
    kinds = supply_kinds(pm)
    rows = supply_intel.rows(ro, farm_id, kinds) if kinds else []
    if kinds:
        out += supply_intel.insights(ro, farm_id, kinds, rows)
    if _can(pm, perms.FINANCE):
        out += money_intel.insights(ro, farm_id)
    out += chain_intel.insights(ro, farm_id, feed=_can(pm, perms.FEED_NUTRITION), milk=_can(pm, perms.MILK_PRODUCTION), supply_rows=rows)
    return out


@router.get("/context/crops")
def crops_context(db: Session = Depends(get_db), current_user: models.User = Depends(require_any_permission(perms.AGRICULTURE))) -> dict:
    """Crop and greenhouse cycles against comparable cycles. Never changes an irrigation or fertiliser programme."""
    pm = load_permission_map(db, current_user)
    with read_only_session(db.get_bind()) as ro:
        return _envelope([i.to_dict() for i in verify(ro, current_user.farm_id, crop_intel.insights(ro, current_user.farm_id))], _manager(pm))


@router.get("/context/supply")
def supply_context(db: Session = Depends(get_db), current_user: models.User = Depends(
        require_any_permission(perms.INVENTORY, perms.FEED_NUTRITION, perms.ANIMAL_HEALTH, perms.AGRICULTURE))) -> dict:
    """What to buy soon and what it would cost. Orders nothing, moves no stock, pays nothing."""
    pm = load_permission_map(db, current_user)
    kinds = supply_kinds(pm)
    with read_only_session(db.get_bind()) as ro:
        rows = supply_intel.rows(ro, current_user.farm_id, kinds)
        items = supply_intel.insights(ro, current_user.farm_id, kinds, rows) + chain_intel.consumption_insights(ro, current_user.farm_id, rows)
        return {**_envelope([i.to_dict() for i in verify(ro, current_user.farm_id, items)], _manager(pm)), "kinds": list(kinds)}


@router.get("/context/finance")
def finance_context(db: Session = Depends(get_db), current_user: models.User = Depends(require_any_permission(perms.FINANCE))) -> dict:
    """Margins from the posted books; a net profit only when no cost is known to be missing."""
    pm = load_permission_map(db, current_user)
    with read_only_session(db.get_bind()) as ro:
        return _envelope([i.to_dict() for i in verify(ro, current_user.farm_id, money_intel.insights(ro, current_user.farm_id))], _manager(pm))


@router.get("/context/health")
def health_context(db: Session = Depends(get_db), current_user: models.User = Depends(require_any_permission(perms.ANIMAL_HEALTH))) -> dict:
    """Early warnings (B2) and, with feed access, the herd investigation (B3). Never a diagnosis, medicine or dose."""
    pm = load_permission_map(db, current_user)
    with read_only_session(db.get_bind()) as ro:
        return _envelope([i.to_dict() for i in verify(ro, current_user.farm_id, _early(ro, current_user.farm_id, pm))], _manager(pm))


@router.get("/context/milk")
def milk_context(db: Session = Depends(get_db), current_user: models.User = Depends(require_any_permission(perms.MILK_PRODUCTION))) -> dict:
    pm = load_permission_map(db, current_user)
    with read_only_session(db.get_bind()) as ro:
        return _envelope([i.to_dict() for i in verify(ro, current_user.farm_id, milk_intel.herd_insights(ro, current_user.farm_id))], _manager(pm))


@router.get("/context/feed")
def feed_context(db: Session = Depends(get_db), current_user: models.User = Depends(require_any_permission(perms.FEED_NUTRITION))) -> dict:
    pm = load_permission_map(db, current_user)
    with read_only_session(db.get_bind()) as ro:
        return _envelope([i.to_dict() for i in verify(ro, current_user.farm_id, feed_intel.insights(ro, current_user.farm_id))], _manager(pm))


def _dairy_reader(db: Session, user: models.User) -> dict:
    pm = load_permission_map(db, user)
    if not (_can(pm, perms.MILK_PRODUCTION) and _can(pm, perms.FEED_NUTRITION)):
        raise HTTPException(status_code=403, detail="Milk against feed needs both milk production and feed & nutrition access.")
    return pm


@router.get("/context/dairy")
def dairy_context(db: Session = Depends(get_db), current_user: models.User = Depends(require_any_permission(perms.FEED_NUTRITION))) -> dict:
    pm = _dairy_reader(db, current_user)
    with read_only_session(db.get_bind()) as ro:
        return _envelope([i.to_dict() for i in verify(ro, current_user.farm_id, dairy_intel.insights(ro, current_user.farm_id))], _manager(pm))


def _pairs(values: list[str], what: str) -> dict[str, str]:
    out = {}
    for v in values:
        a, sep, b = v.partition(":")
        a, b = a.strip(), b.strip()
        if not sep or not a or not b or len(a) > 36:
            raise HTTPException(status_code=422, detail=f"{what} must be written id:value")
        if a in out and out[a] != b:
            raise HTTPException(status_code=422, detail=f"Two different {what}s were given for {a}")
        out[a] = b
    return out


@router.get("/dairy/scenario")
def dairy_scenario(formula_version_id: str = Query(..., max_length=36), price: list[str] = Query(default=[]),
                   substitute: list[str] = Query(default=[]), db: Session = Depends(get_db),
                   current_user: models.User = Depends(require_any_permission(perms.FEED_NUTRITION))) -> dict:
    """What the formula would cost at a price or substitution the manager types in. A cost comparison only:
    the active formula, its versions, prices, stock, orders and feeding programs are untouched (the session
    cannot write), and a substitution is neither nutrient-checked nor approved for use."""
    _dairy_reader(db, current_user)
    if len(price) + len(substitute) > 40:
        raise HTTPException(status_code=422, detail="Too many changes in one scenario")
    prices, subs = _pairs(price, "price"), _pairs(substitute, "substitute")
    with read_only_session(db.get_bind()) as ro:
        try:
            return dairy_intel.scenario(ro, current_user.farm_id, formula_version_id, prices=prices, substitute=subs)
        except dairy_intel.ScenarioError as e:
            raise HTTPException(status_code=e.status, detail=str(e)) from None


@router.get("/context/animal/{animal_id}")
def animal_context(animal_id: str, db: Session = Depends(get_db),
                   current_user: models.User = Depends(require_any_permission(perms.ANIMALS))) -> dict:
    animal = db.get(models.Animal, animal_id)
    if animal is None or animal.farm_id != current_user.farm_id:
        raise HTTPException(status_code=404, detail="Animal not found")
    pm = load_permission_map(db, current_user)
    with read_only_session(db.get_bind()) as ro:
        routed = {"topics": [], "animals": [ro.get(models.Animal, animal_id)], "treatment": False}
        found, withheld = ask_svc.gather(ro, current_user.farm_id, pm, routed)
        return {**_envelope([i.to_dict() for i in found], _manager(pm)), "withheld": withheld}


class AskIn(BaseModel):
    question: str = Field(..., min_length=2, max_length=ask_svc.MAX_QUESTION)
    language: str | None = Field(None, pattern="^(en|ar)$")
    context_type: str | None = Field(None, pattern="^(animal|milk|feed|dairy)$")
    context_id: str | None = Field(None, max_length=36)
    client_ref: str | None = Field(None, max_length=64)


@router.post("/ask", status_code=201)
def ask(body: AskIn, background: BackgroundTasks, db: Session = Depends(get_db), current_user: models.User = Depends(_USE)) -> dict:
    pm = load_permission_map(db, current_user)
    try:
        row, created = ask_svc.create(db, current_user, pm, question=body.question, language=body.language, context_type=body.context_type,
                                      context_id=body.context_id, client_ref=body.client_ref)
        db.commit()
    except IntegrityError:
        # The same question sent twice at once (a double tap, a retry): the first one stands.
        db.rollback()
        row = db.scalar(select(im.AiInteraction).where(im.AiInteraction.farm_id == current_user.farm_id, im.AiInteraction.user_id == current_user.id,
                                                       im.AiInteraction.client_ref == body.client_ref)) if body.client_ref else None
        if row is None:
            raise
        created = False
    if created and row.status == "explaining":
        background.add_task(ask_svc.explain, sessionmaker(bind=db.get_bind(), expire_on_commit=False), row.id)
    return ask_svc.to_dict(row, include_rejected=_manager(pm))


def _mine(db: Session, user: models.User, interaction_id: str) -> im.AiInteraction:
    row = db.get(im.AiInteraction, interaction_id)
    if row is None or row.farm_id != user.farm_id:
        raise HTTPException(status_code=404, detail="Question not found")
    if row.user_id != user.id and not _manager(load_permission_map(db, user)):
        raise HTTPException(status_code=404, detail="Question not found")
    return row


@router.get("/ask/{interaction_id}")
def get_answer(interaction_id: str, db: Session = Depends(get_db), current_user: models.User = Depends(_USE)) -> dict:
    row = _mine(db, current_user, interaction_id)
    return ask_svc.to_dict(row, include_rejected=_manager(load_permission_map(db, current_user)))


@router.get("/ask")
def my_questions(limit: int = Query(default=20, ge=1, le=100), db: Session = Depends(get_db),
                 current_user: models.User = Depends(_USE)) -> list[dict]:
    rows = db.scalars(select(im.AiInteraction).where(im.AiInteraction.farm_id == current_user.farm_id, im.AiInteraction.user_id == current_user.id)
                      .order_by(im.AiInteraction.created_at.desc()).limit(limit)).all()
    return [{"id": r.id, "question": r.question, "status": r.status, "language": r.language, "created_at": r.created_at.isoformat()} for r in rows]


# ------------------------------------------------------------------ suggestions (v0.8.31, B1)
# Drafts made by fixed rules from the records; a person reviews, modifies, rejects or accepts. Accepting records the
# decision and hands back the ordinary workflow to open: no farm record is created, changed or approved here, and the
# service can write only suggestion rows, their history, the audit log and the event stream (readonly.audit_scope).
class DecisionIn(BaseModel):
    action: str = Field(..., pattern="^(accept|reject|modify)$")
    expected_version: int = Field(..., ge=1)
    client_ref: str | None = Field(None, min_length=8, max_length=64)
    note: str | None = Field(None, max_length=1000)
    changes: dict | None = None


def _suggestion(db: Session, user: models.User, pm: dict, sid: str) -> im.IntelligenceSuggestion:
    s = db.get(im.IntelligenceSuggestion, sid)
    if s is None or s.farm_id != user.farm_id or not suggestion_service.visible(user, pm, s):
        raise HTTPException(status_code=404, detail="Suggestion not found")
    return s


@router.get("/suggestions")
def list_suggestions(status: str | None = Query(default="open", pattern="^(open|accepted|rejected|expired|closed|all)$"),
                     limit: int = Query(default=50, ge=1, le=200), db: Session = Depends(get_db),
                     current_user: models.User = Depends(_USE)) -> dict:
    pm = load_permission_map(db, current_user)
    q = select(im.IntelligenceSuggestion).where(im.IntelligenceSuggestion.farm_id == current_user.farm_id)
    if status != "all":
        q = q.where(im.IntelligenceSuggestion.status == status)
    rows = [s for s in db.scalars(q.order_by(im.IntelligenceSuggestion.created_at.desc()).limit(limit * 2))
            if suggestion_service.visible(current_user, pm, s)][:limit]
    return {"suggestions": [suggestion_service.serialize(s) for s in rows], "can_decide": _manager(pm),
            "is_vet": current_user.role == suggestion_service.VET_ROLE, "generated_at": now().isoformat()}


@router.get("/suggestions/{suggestion_id}")
def get_suggestion(suggestion_id: str, db: Session = Depends(get_db), current_user: models.User = Depends(_USE)) -> dict:
    pm = load_permission_map(db, current_user)
    s = _suggestion(db, current_user, pm, suggestion_id)
    return suggestion_service.serialize(s, suggestion_service.history(db, s))


@router.post("/suggestions/refresh")
def refresh_suggestions(db: Session = Depends(get_db), current_user: models.User = Depends(_USE)) -> dict:
    pm = load_permission_map(db, current_user)
    if not _manager(pm):
        raise HTTPException(status_code=403, detail="Refreshing suggestions is the farm manager's (Origami Intelligence approve).")
    out = suggestion_service.refresh(db, current_user.farm_id)
    db.commit()
    return out


@router.post("/suggestions/{suggestion_id}/decision")
def decide_suggestion(suggestion_id: str, body: DecisionIn, db: Session = Depends(get_db),
                      current_user: models.User = Depends(_USE)) -> dict:
    pm = load_permission_map(db, current_user)
    _suggestion(db, current_user, pm, suggestion_id)
    try:
        out = suggestion_service.decide(db, current_user, pm, suggestion_id, action=body.action, expected_version=body.expected_version,
                                        client_ref=body.client_ref, note=body.note, changes=body.changes)
        db.commit()
    except suggestion_service.SuggestionError as e:
        db.rollback()
        raise HTTPException(status_code=e.status, detail=str(e)) from None
    except IntegrityError:
        db.rollback()  # the same client_ref committed by a concurrent request in the meantime: answer with it
        prior = db.scalar(select(im.IntelligenceSuggestionEvent).where(im.IntelligenceSuggestionEvent.farm_id == current_user.farm_id,
                                                                     im.IntelligenceSuggestionEvent.client_ref == body.client_ref))
        if prior is None:
            raise
        out = suggestion_service._replay(db, prior, suggestion_id, current_user)
    return out
