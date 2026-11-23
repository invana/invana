"""``access_events`` and the recorder that writes it.

Each event is written in its own transaction, so a request that fails still
leaves its event, and a write that fails never fails the request (it is logged
as ``access_record_failed`` instead)::

    await recorder.record(AccessAction.SIGN_IN, context, status=200, user_id=user.id, username=user.username)
"""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import Enum, ForeignKey, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, Database, HasId
from invana.backend.core.logging import get_logger

log = get_logger(__name__)


class AccessAction(StrEnum):
    """What happened."""

    SIGN_IN = "sign_in"
    SIGN_IN_FAILED = "sign_in_failed"
    SIGN_OUT = "sign_out"
    REFRESH_REUSED = "refresh_reused"
    API_KEY_CREATED = "api_key_created"
    API_KEY_REVOKED = "api_key_revoked"
    ACCESS_DENIED = "access_denied"
    CONNECTION_CREATED = "connection_created"
    CONNECTION_UPDATED = "connection_updated"
    CONNECTION_DELETED = "connection_deleted"
    DATA_READ = "data_read"
    TOOL_CALLED = "tool_called"
    MODEL_REPAIRED = "model_repaired"
    WORLD_CHANGED = "world_changed"
    GUARDRAIL_CHANGED = "guardrail_changed"


class Outcome(StrEnum):
    """Whether the action was allowed."""

    ALLOWED = "allowed"
    DENIED = "denied"


DENIED_ACTIONS = frozenset({AccessAction.SIGN_IN_FAILED, AccessAction.REFRESH_REUSED, AccessAction.ACCESS_DENIED})


class AccessEvent(HasId, Base):
    """One security event; ids are UUIDv7, so newest first is ``id`` descending."""

    __tablename__ = "access_events"

    occurred_at: Mapped[datetime] = mapped_column(server_default=func.now())  # set by the database
    action: Mapped[AccessAction] = mapped_column(
        Enum(AccessAction, native_enum=False, length=40, values_callable=lambda e: [m.value for m in e]),
        index=True,
    )
    outcome: Mapped[Outcome] = mapped_column(
        Enum(Outcome, name="access_outcome", values_callable=lambda e: [m.value for m in e])
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"), index=True)
    username: Mapped[str | None]  # the user's, or what a failed sign-in typed
    via: Mapped[str | None]  # password · refresh_token · access_token · api_key
    method: Mapped[str]
    path: Mapped[str]
    status: Mapped[int]
    ip: Mapped[str | None]
    user_agent: Mapped[str | None]
    request_id: Mapped[str]
    detail: Mapped[dict[str, Any]] = mapped_column(JSONB, default=dict)


@dataclass(frozen=True)
class AccessContext:
    """The request an event came from."""

    method: str
    path: str
    request_id: str
    ip: str | None = None
    user_agent: str | None = None


class AccessRecorder:
    """Writes access events, each in its own transaction, never failing the caller."""

    def __init__(self, database: Database) -> None:
        self.database = database

    async def record(
        self,
        action: AccessAction,
        context: AccessContext,
        *,
        status: int,
        user_id: uuid.UUID | None = None,
        username: str | None = None,
        via: str | None = None,
        detail: dict[str, Any] | None = None,
    ) -> None:
        """Write one event; on failure, log ``access_record_failed`` and return."""
        event = AccessEvent(
            action=action,
            outcome=Outcome.DENIED if action in DENIED_ACTIONS else Outcome.ALLOWED,
            user_id=user_id,
            username=username,
            via=via,
            method=context.method,
            path=context.path,
            status=status,
            ip=context.ip,
            user_agent=context.user_agent,
            request_id=context.request_id,
            detail=detail or {},
        )
        try:
            async with self.database.session() as session:
                session.add(event)
        except Exception:
            log.exception("access_record_failed", action=action.value, request_id=context.request_id)


@dataclass(frozen=True)
class EventPage:
    """One page of events, how many match in all, and the newest id the paging is pinned to."""

    events: list[AccessEvent]
    total: int
    until: uuid.UUID | None


async def list_events(
    session: AsyncSession,
    *,
    actions: Sequence[AccessAction] = (),
    outcome: Outcome | None = None,
    user_id: uuid.UUID | None = None,
    username: str | None = None,
    until: uuid.UUID | None = None,
    offset: int = 0,
    limit: int = 50,
) -> EventPage:
    """Return one page of events, newest first, and the total that match.

    ``until`` pins paging to the events that existed when the first page was
    read, so new events do not shift later pages; leave it out to pin to the
    newest event now. ``username`` matches any part of the name, ignoring case.
    """
    if until is None:
        until = await session.scalar(select(AccessEvent.id).order_by(AccessEvent.id.desc()).limit(1))
    if until is None:
        return EventPage(events=[], total=0, until=None)
    where = [AccessEvent.id <= until]
    if actions:
        where.append(AccessEvent.action.in_(actions))
    if outcome is not None:
        where.append(AccessEvent.outcome == outcome)
    if user_id is not None:
        where.append(AccessEvent.user_id == user_id)
    if username:
        where.append(AccessEvent.username.icontains(username, autoescape=True))
    total = await session.scalar(select(func.count()).select_from(AccessEvent).where(*where))
    rows = await session.scalars(
        select(AccessEvent).where(*where).order_by(AccessEvent.id.desc()).offset(offset).limit(limit)
    )
    return EventPage(events=list(rows), total=total or 0, until=until)
