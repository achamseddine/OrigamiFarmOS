"""The milkings a farm, or a group, is milked at — with the dates they apply from (v0.8.31).

A complete cow-day is one with every milking of the schedule in force that
day recorded for the cow. Without a schedule, Intelligence infers the
routine from the records; every figure resting on an inferred routine is
marked provisional and says why.

    set_schedule   from a date, the farm (or a group) is milked at these
                   milkings; the schedule before is closed the day before.
                   History is not rewritten: a schedule cannot start on or
                   before the start of the one in force (start a later one).
    end_schedule   a group's own schedule stops from a date (its members
                   follow the farm's again); the farm's own cannot be ended,
                   only changed.
    Resolver       for a farm and a span of days: the milkings expected of a
                   cow on a day, and whether they come from a schedule.

Every change is audited (audit log + domain event). It is configuration of
how records are judged, never a milk record.
"""
from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime, timedelta

from sqlalchemy import or_, select
from sqlalchemy.orm import Session

from app.core import permissions as perms
from app.domain import livestock_models as lm
from app.domain import milk_models as mm
from app.domain import models
from app.repositories.base import ensure_utc, new_id, write_audit_log, write_event
from app.services import farm_time

SESSIONS = ("morning", "midday", "evening")
ORDER = {s: i for i, s in enumerate(SESSIONS)}


class ScheduleError(ValueError):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def to_dict(s: mm.MilkingSchedule, group_name: str | None = None) -> dict:
    return {"id": s.id, "group_id": s.group_id, "group_name": group_name, "sessions": list(s.sessions or []),
            "effective_from": s.effective_from.isoformat(), "effective_to": s.effective_to.isoformat() if s.effective_to else None,
            "note": s.note, "created_by": s.created_by, "created_at": s.created_at.isoformat() if s.created_at else None}


def list_schedules(db: Session, farm_id: str) -> list[dict]:
    rows = list(db.scalars(select(mm.MilkingSchedule).where(mm.MilkingSchedule.farm_id == farm_id)
                           .order_by(mm.MilkingSchedule.group_id.is_not(None), mm.MilkingSchedule.group_id, mm.MilkingSchedule.effective_from)))
    gids = {r.group_id for r in rows if r.group_id}
    names = {g.id: g.name for g in db.scalars(select(models.Flock).where(models.Flock.id.in_(gids)))} if gids else {}
    return [to_dict(r, names.get(r.group_id)) for r in rows]


def _clean_sessions(sessions: list[str]) -> list[str]:
    out = sorted({(s or "").strip().lower() for s in sessions}, key=lambda s: ORDER.get(s, 99))
    bad = [s for s in out if s not in ORDER]
    if bad or not out:
        raise ScheduleError(f"A schedule is one or more of {', '.join(SESSIONS)}" + (f"; not {', '.join(bad)}" if bad else "") + ".")
    return out


def _scope(db: Session, farm_id: str, group_id: str | None) -> list[mm.MilkingSchedule]:
    # The farm row is locked first: a farm's (or group's) first schedule has no row of its own to lock, and two
    # managers saving at once must not both insert one. Changes to one farm's schedules are taken one at a time.
    db.execute(select(models.Farm.id).where(models.Farm.id == farm_id).with_for_update())
    q = select(mm.MilkingSchedule).where(mm.MilkingSchedule.farm_id == farm_id)
    q = q.where(mm.MilkingSchedule.group_id == group_id) if group_id else q.where(mm.MilkingSchedule.group_id.is_(None))
    return list(db.scalars(q.order_by(mm.MilkingSchedule.effective_from).with_for_update()))


def set_schedule(db: Session, user: models.User, *, sessions: list[str], effective_from: date, group_id: str | None = None,
                 note: str | None = None) -> mm.MilkingSchedule:
    clean = _clean_sessions(sessions)
    group = None
    if group_id:
        group = db.get(models.Flock, group_id)
        if group is None or group.farm_id != user.farm_id:
            raise ScheduleError("Group not found", 404)
    today = farm_time.today(db, user.farm_id)
    if effective_from > today + timedelta(days=366):
        raise ScheduleError("A schedule starts within the coming year.")
    existing = _scope(db, user.farm_id, group_id)
    later = [s for s in existing if s.effective_from >= effective_from]
    if len(later) == 1 and later[0].effective_from == effective_from and list(later[0].sessions) == clean:
        return later[0]  # the same change sent again (a retry): it is already there
    if later:
        raise ScheduleError(f"A schedule already starts on {later[-1].effective_from.isoformat()}: a change starts after it "
                            "(the days before are judged by the schedule they had).", 409)
    before = None
    for s in existing:
        if s.effective_to is None or s.effective_to >= effective_from:
            before = {"id": s.id, "sessions": list(s.sessions), "effective_to": s.effective_to.isoformat() if s.effective_to else None}
            s.effective_to = effective_from - timedelta(days=1)
    row = mm.MilkingSchedule(id=new_id(), farm_id=user.farm_id, group_id=group_id, sessions=clean, effective_from=effective_from,
                             note=(note or "").strip()[:500] or None, created_by=user.id)
    db.add(row)
    db.flush()
    who = f"group {group.name}" if group else "the farm"
    write_audit_log(db, farm_id=user.farm_id, user_id=user.id, action="milking_schedule_set", entity_type="milking_schedule", entity_id=row.id,
                    module_code=perms.MILK_PRODUCTION, summary=f"Milking schedule of {who} from {effective_from.isoformat()}: {', '.join(clean)}"[:500],
                    changes={"closed": before, "sessions": clean, "effective_from": effective_from.isoformat(), "group_id": group_id})
    write_event(db, farm_id=user.farm_id, entity_type="milking_schedule", entity_id=row.id, event_type="milking_schedule_set",
                payload={"group_id": group_id, "sessions": clean, "effective_from": effective_from.isoformat(), "closed": before}, created_by=user.id)
    return row


def end_schedule(db: Session, user: models.User, schedule_id: str, *, last_day: date) -> mm.MilkingSchedule:
    s = db.get(mm.MilkingSchedule, schedule_id)
    if s is None or s.farm_id != user.farm_id:
        raise ScheduleError("Schedule not found", 404)
    if s.group_id is None:
        raise ScheduleError("The farm's schedule is changed, not ended: set the milkings from a date.")
    if s.effective_to is not None and s.effective_to <= last_day:
        raise ScheduleError(f"This schedule already ended on {s.effective_to.isoformat()}.", 409)
    if last_day < s.effective_from:
        raise ScheduleError("A schedule cannot end before it starts.")
    old = s.effective_to
    s.effective_to = last_day
    write_audit_log(db, farm_id=user.farm_id, user_id=user.id, action="milking_schedule_ended", entity_type="milking_schedule", entity_id=s.id,
                    module_code=perms.MILK_PRODUCTION, summary=f"Group milking schedule ends on {last_day.isoformat()}",
                    changes={"effective_to": {"from": old.isoformat() if old else None, "to": last_day.isoformat()}})
    write_event(db, farm_id=user.farm_id, entity_type="milking_schedule", entity_id=s.id, event_type="milking_schedule_ended",
                payload={"effective_to": last_day.isoformat()}, created_by=user.id)
    return s


class Resolver:
    """The milkings expected of a cow on a farm day, read once for a span of days.

    A group's schedule (the cow a member that day) wins over the farm's; a cow
    in two scheduled groups is expected at every milking either names. None:
    no schedule — the caller infers the routine from the records.
    """

    def __init__(self, db: Session, farm_id: str, first: date, last: date):
        rows = list(db.scalars(select(mm.MilkingSchedule).where(
            mm.MilkingSchedule.farm_id == farm_id, mm.MilkingSchedule.effective_from <= last,
            or_(mm.MilkingSchedule.effective_to.is_(None), mm.MilkingSchedule.effective_to >= first))))
        self.farm = [r for r in rows if r.group_id is None]
        self.groups: dict[str, list[mm.MilkingSchedule]] = defaultdict(list)
        for r in rows:
            if r.group_id:
                self.groups[r.group_id].append(r)
        self.members: dict[str, list[tuple[str, datetime, datetime | None]]] = defaultdict(list)
        self.tz = farm_time.farm_tz(db, farm_id)
        if self.groups:
            for m in db.scalars(select(lm.AnimalGroupMembership).where(lm.AnimalGroupMembership.animal_group_id.in_(list(self.groups)))):
                self.members[m.animal_id].append((m.animal_group_id, m.valid_from, m.valid_to))
        self.any = bool(rows)

    @staticmethod
    def _on(rows: list[mm.MilkingSchedule], day: date) -> frozenset[str] | None:
        for r in rows:
            if r.effective_from <= day and (r.effective_to is None or day <= r.effective_to):
                return frozenset(r.sessions or [])
        return None

    def farm_on(self, day: date) -> frozenset[str] | None:
        return self._on(self.farm, day)

    def expected(self, animal_id: str, day: date) -> frozenset[str] | None:
        if self.members.get(animal_id):
            lo, hi = farm_time.day_bounds(self.tz, day)
            noon = lo + (hi - lo) / 2
            found: set[str] = set()
            hit = False
            for gid, vf, vt in self.members[animal_id]:
                vf = ensure_utc(vf)
                vt = ensure_utc(vt) if vt else None
                if vf <= noon and (vt is None or vt > noon):
                    s = self._on(self.groups[gid], day)
                    if s is not None:
                        hit = True
                        found |= s
            if hit:
                return frozenset(found)
        return self.farm_on(day)
