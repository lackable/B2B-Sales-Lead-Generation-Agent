"""Declarative base, constraint naming conventions and shared column helpers."""

import uuid
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import DateTime, ForeignKey, MetaData, String, event
from sqlalchemy.orm import DeclarativeBase, Mapped, Session, mapped_column

# Deterministic constraint names keep Alembic migrations reproducible and let
# SQLite batch-mode ALTERs drop/recreate the right constraints.
NAMING_CONVENTION = {
    "ix": "ix_%(table_name)s_%(column_0_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


def utcnow() -> datetime:
    """Naive UTC timestamp — SQLite stores datetimes without an offset."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def new_uuid() -> str:
    """Primary keys are UUID4 strings so they are not guessable."""
    return str(uuid.uuid4())


class Base(DeclarativeBase):
    """Shared declarative base; importing it registers nothing on its own."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def _same_as_created_at(context) -> datetime:
    """On insert ``updated_at`` equals ``created_at`` (two ``utcnow()`` calls would differ)."""
    return context.get_current_parameters().get("created_at") or utcnow()


class TimestampMixin:
    """``created_at`` / ``updated_at`` pair maintained in UTC."""

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=_same_as_created_at, onupdate=utcnow, nullable=False
    )


class AuditMixin(TimestampMixin):
    """Timestamps plus ``updated_by``: the acting user, or NULL when the system made the change."""

    updated_by: Mapped[Optional[str]] = mapped_column(
        String(36), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )


def set_actor(db: Session, user_id: Optional[str]) -> None:
    """Record who is acting in this session; ORM flushes stamp it into ``updated_by``."""
    db.info["actor_id"] = user_id


def current_actor(db: Session) -> Optional[str]:
    return db.info.get("actor_id")


@event.listens_for(Session, "before_flush")
def _stamp_updated_by(db: Session, _flush_context, _instances) -> None:
    actor = current_actor(db)
    for obj in db.new:
        if isinstance(obj, AuditMixin):
            obj.updated_by = actor
    for obj in db.dirty:
        if isinstance(obj, AuditMixin) and db.is_modified(obj):
            obj.updated_by = actor
