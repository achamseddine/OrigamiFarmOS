"""The technical boundary of Origami Intelligence: it reads, it never writes.

Prompt rules are not the boundary; these are.

    read_only_session(bind)   every insight, context panel and Ask question
                              is gathered in a session of its own whose
                              database connection refuses writes:
                                PostgreSQL  SET TRANSACTION READ ONLY
                                SQLite      PRAGMA query_only = ON
                              and whose ORM refuses to flush any change.
                              A service that tries to write on this path
                              (an alert upsert, a score, a correction)
                              fails instead of changing a farm record.
    audit_only(session)       the one narrow write Intelligence makes —
                              the question asked, its evidence, the
                              model's text and the audit entry — goes
                              through a session that may only add or
                              change AiInteraction and AuditLog rows.

The language model never receives a session, a query or a tool: it is
given the facts as text and returns text, which is checked, then stored
by audit_only. Nothing it writes can reach a farm record.
"""
from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager

from sqlalchemy import event
from sqlalchemy.orm import Session


class ReadOnlyViolation(RuntimeError):
    """Something on the intelligence path tried to change a record."""


def _refuse_any_change(session: Session, flush_context, instances) -> None:  # noqa: ARG001 - SQLAlchemy's signature
    changed = [type(o).__name__ for o in (*session.new, *session.dirty, *session.deleted)]
    if changed:
        raise ReadOnlyViolation(f"Origami Intelligence is read-only; refused a change to: {', '.join(sorted(set(changed)))}")


@contextmanager
def read_only_session(bind) -> Iterator[Session]:
    """A session that cannot change the database, closed (and rolled back) on exit."""
    s = Session(bind=bind, autoflush=False, expire_on_commit=False)
    s.info["read_only"] = True
    event.listen(s, "before_flush", _refuse_any_change)
    conn = s.connection()
    dialect = conn.dialect.name
    if dialect == "postgresql":
        conn.exec_driver_sql("SET TRANSACTION READ ONLY")
    elif dialect == "sqlite":
        conn.exec_driver_sql("PRAGMA query_only = ON")
    try:
        yield s
    finally:
        try:
            if dialect == "sqlite":
                # The pragma belongs to the pooled connection: put it back before the pool hands it to a writer.
                s.connection().exec_driver_sql("PRAGMA query_only = OFF")
        finally:
            s.rollback()
            s.close()


def audit_only(session: Session, allowed: tuple[type, ...]) -> None:
    """Restrict [session] to adding or changing rows of [allowed] types for its lifetime."""

    def _only_audit(s: Session, flush_context, instances) -> None:  # noqa: ARG001
        others = [type(o).__name__ for o in (*s.new, *s.dirty, *s.deleted) if not isinstance(o, allowed) or o in s.deleted]
        if others:
            raise ReadOnlyViolation(f"Origami Intelligence may only record its own questions and audit; refused: {', '.join(sorted(set(others)))}")

    event.listen(session, "before_flush", _only_audit)


@contextmanager
def audit_scope(session: Session, allowed: tuple[type, ...]) -> Iterator[Session]:
    """audit_only for a block: the same refusal while the block runs, lifted after it, so a session shared with other
    work (a scheduler run) is not left restricted."""

    def _only_audit(s: Session, flush_context, instances) -> None:  # noqa: ARG001
        others = [type(o).__name__ for o in (*s.new, *s.dirty, *s.deleted) if not isinstance(o, allowed) or o in s.deleted]
        if others:
            raise ReadOnlyViolation(f"Origami Intelligence may only record its own suggestions and audit; refused: {', '.join(sorted(set(others)))}")

    if session.new or session.dirty or session.deleted:
        raise ReadOnlyViolation("Origami Intelligence starts its writes on a clean session; pending changes were refused.")
    event.listen(session, "before_flush", _only_audit)
    try:
        yield session
        session.flush()
    finally:
        event.remove(session, "before_flush", _only_audit)


def is_read_only(session: Session) -> bool:
    return bool(session.info.get("read_only"))
