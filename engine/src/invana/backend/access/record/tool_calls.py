"""A person's own tool calls, read from the access record: a list to filter and one call in full.

Every call to a connection's tool is a ``tool_called`` event. A person reads only the calls they made, and an
assistant's calls are its person's; no one reads another's here. The content of a call is not kept, only its
argument keys and its error (see Tool calls in the access design)::

    page = await list_tool_calls(session, me.user_id, ToolCallFilter(outcomes=["failed"]), limit=12)
    call = await get_tool_call(session, me.user_id, page.calls[0].id)     # not found for another person's
"""

import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import ColumnElement, and_, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.record.recorder import AccessAction, AccessEvent, Outcome
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.registry import connector_registry
from invana.backend.core.db import utcnow
from invana.backend.core.errors import NotFound
from invana.backend.ontology.scope.world import World

DEFAULT_DAYS = 30
CallOutcome = Literal["ok", "failed", "refused"]


class ConnectionRef(BaseModel):
    """The connection a call reached; ``id`` is null once the connection is deleted."""

    id: uuid.UUID | None
    name: str | None  # the name at the time of the call when the connection is gone
    kind: str | None
    category: str | None


class WorldRef(BaseModel):
    """The World a call ran in."""

    id: uuid.UUID
    name: str | None  # null once the World is deleted


class Rule(BaseModel):
    """What refused a call: ``kind`` is ``tool_switch``, ``world`` or ``llm_access``, and the thing it names."""

    kind: str
    name: str | None = None


class ToolCallOut(BaseModel):
    """One call as a list row."""

    id: uuid.UUID
    occurred_at: datetime
    connection: ConnectionRef
    tool: str | None
    through: Literal["assistant"] | None  # set when the call was made through a conversation
    world: WorldRef | None
    duration_ms: int | None  # null for a refusal
    outcome: CallOutcome
    error: str | None


class ToolCallDetail(ToolCallOut):
    """One call in full; ``argument_keys`` are the names of the arguments, never their values."""

    request_id: str
    llm: str | None
    tokens_in: int | None
    tokens_out: int | None
    argument_keys: list[str]
    rule: Rule | None  # for a refusal
    session_id: uuid.UUID | None
    turn_n: int | None
    step_n: int | None


class ToolCallPage(BaseModel):
    """One page of calls, newest first; pass ``until`` back to keep later pages where they were."""

    calls: list[ToolCallOut]
    total: int
    until: uuid.UUID | None


@dataclass
class ToolCallFilter:
    """What narrows a list of calls; all of it is applied by the database."""

    start: datetime | None = None  # left out: the last 30 days
    end: datetime | None = None
    category: str | None = None
    kind: str | None = None
    connection_ids: list[uuid.UUID] = field(default_factory=list)
    tool: str | None = None
    outcomes: list[CallOutcome] = field(default_factory=list)
    world_id: uuid.UUID | None = None
    min_ms: int | None = None
    q: str | None = None  # part of a tool's name, ignoring case


def _outcomes(names: list[CallOutcome]) -> ColumnElement[bool]:
    wanted = {
        "ok": and_(AccessEvent.outcome == Outcome.ALLOWED, AccessEvent.ok.is_(True)),
        "failed": and_(AccessEvent.outcome == Outcome.ALLOWED, AccessEvent.ok.is_(False)),
        "refused": AccessEvent.outcome == Outcome.DENIED,
    }
    return or_(*[wanted[n] for n in names])


def _where(user_id: uuid.UUID, found: ToolCallFilter) -> list[ColumnElement[bool]]:
    where = [
        AccessEvent.action == AccessAction.TOOL_CALLED,
        AccessEvent.user_id == user_id,
        AccessEvent.occurred_at >= (found.start or utcnow() - timedelta(days=DEFAULT_DAYS)),
    ]
    if found.end:
        where.append(AccessEvent.occurred_at <= found.end)
    if found.kind:
        where.append(Connection.kind == found.kind)
    if found.category:
        kinds = [k for k, c in connector_registry.items().items() if c.manifest.category == found.category]
        where.append(Connection.kind.in_(kinds))
    if found.connection_ids:
        where.append(AccessEvent.connection_id.in_(found.connection_ids))
    if found.tool:
        where.append(AccessEvent.tool == found.tool)
    if found.outcomes:
        where.append(_outcomes(found.outcomes))
    if found.world_id:
        where.append(AccessEvent.world_id == found.world_id)
    if found.min_ms is not None:
        where.append(AccessEvent.duration_ms >= found.min_ms)
    if found.q:
        where.append(AccessEvent.tool.icontains(found.q, autoescape=True))
    return where


def _call(event: AccessEvent, connection: Connection | None, world: World | None) -> dict[str, Any]:
    gone = event.detail.get("connection")
    category = None
    if connection is not None and connection.kind in connector_registry.items():
        category = connector_registry.items()[connection.kind].manifest.category
    outcome: CallOutcome = "refused" if event.outcome is Outcome.DENIED else ("ok" if event.ok else "failed")
    return {
        "id": event.id,
        "occurred_at": event.occurred_at,
        "connection": ConnectionRef(
            id=connection.id if connection else None,
            name=connection.name if connection else gone,
            kind=connection.kind if connection else None,
            category=str(category) if category else None,
        ),
        "tool": event.tool,
        "through": "assistant" if event.session_id else None,
        "world": WorldRef(id=event.world_id, name=world.name if world else None) if event.world_id else None,
        "duration_ms": event.duration_ms,
        "outcome": outcome,
        "error": event.error,
    }


def _select() -> Any:
    return (
        select(AccessEvent, Connection, World)
        .outerjoin(Connection, Connection.id == AccessEvent.connection_id)
        .outerjoin(World, World.id == AccessEvent.world_id)
    )


async def list_tool_calls(
    session: AsyncSession,
    user_id: uuid.UUID,
    found: ToolCallFilter,
    *,
    until: uuid.UUID | None = None,
    offset: int = 0,
    limit: int = 12,
) -> ToolCallPage:
    """The person's own calls that match, newest first, with how many match in all.

    ``until`` pins paging to the calls that existed when the first page was read; leave it out to pin to now.
    """
    where = _where(user_id, found)
    if until is None:
        until = await session.scalar(
            select(AccessEvent.id)
            .where(AccessEvent.action == AccessAction.TOOL_CALLED)
            .order_by(AccessEvent.id.desc())
            .limit(1)
        )
    if until is None:
        return ToolCallPage(calls=[], total=0, until=None)
    where.append(AccessEvent.id <= until)
    total = await session.scalar(
        select(func.count())
        .select_from(AccessEvent)
        .outerjoin(Connection, Connection.id == AccessEvent.connection_id)
        .where(*where)
    )
    rows = await session.execute(_select().where(*where).order_by(AccessEvent.id.desc()).offset(offset).limit(limit))
    return ToolCallPage(calls=[ToolCallOut(**_call(e, c, w)) for e, c, w in rows], total=total or 0, until=until)


async def get_tool_call(session: AsyncSession, user_id: uuid.UUID, call_id: uuid.UUID) -> ToolCallDetail:
    """One of the person's own calls in full; another person's, or none, is ``NotFound``."""
    row = (
        await session.execute(
            _select().where(
                AccessEvent.id == call_id,
                AccessEvent.action == AccessAction.TOOL_CALLED,
                AccessEvent.user_id == user_id,
            )
        )
    ).first()
    if row is None:
        raise NotFound("There is no such call.")
    event, connection, world = row
    rule = event.detail.get("rule")
    return ToolCallDetail(
        **_call(event, connection, world),
        request_id=event.request_id,
        llm=event.llm,
        tokens_in=event.tokens_in,
        tokens_out=event.tokens_out,
        argument_keys=list(event.detail.get("argument_keys", [])),
        rule=Rule(**rule) if rule else None,
        session_id=event.session_id,
        turn_n=event.turn_n,
        step_n=event.step_n,
    )
