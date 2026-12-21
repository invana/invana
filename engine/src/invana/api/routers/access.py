"""``/api/access``: each person's own audit and tool calls."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep
from invana.backend.access.record.recorder import AccessAction, Outcome, list_events
from invana.backend.access.record.tool_calls import (
    CallOutcome,
    ToolCallDetail,
    ToolCallFilter,
    ToolCallPage,
    get_tool_call,
    list_tool_calls,
)

router = APIRouter(prefix="/api/access", tags=["access"])


class AccessEventOut(BaseModel):
    """One access event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    occurred_at: datetime
    action: AccessAction
    outcome: Outcome
    user_id: uuid.UUID | None
    username: str | None
    via: str | None
    method: str
    path: str
    status: int
    ip: str | None
    user_agent: str | None
    request_id: str
    detail: dict[str, Any]
    connection_id: uuid.UUID | None  # the connection a tool call reached
    tool: str | None
    world_id: uuid.UUID | None
    graph_id: uuid.UUID | None  # a governance event's Graph
    duration_ms: int | None  # null for a refusal
    ok: bool | None  # null for a refusal
    tokens_in: int | None  # LLM provider calls only
    tokens_out: int | None


class AccessEventsOut(BaseModel):
    """One page of events, newest first; pass ``until`` back to keep later pages where they were."""

    events: list[AccessEventOut]
    total: int
    until: uuid.UUID | None


async def _own_events(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    *,
    with_tool_calls: bool,
    action: list[AccessAction] | None,
    outcome: Outcome | None,
    until: uuid.UUID | None,
    offset: int,
    limit: int,
) -> AccessEventsOut:
    """One page of the caller's own events, newest first; ``with_tool_calls`` keeps ``tool_called`` rows in."""
    actions = [a for a in (action or list(AccessAction)) if with_tool_calls or a is not AccessAction.TOOL_CALLED]
    if not actions:
        return AccessEventsOut(events=[], total=0, until=until)
    async with database.session() as session:
        page = await list_events(
            session,
            actions=actions,
            outcome=outcome,
            user_id=principal.user_id,
            until=until,
            offset=offset,
            limit=limit,
        )
    return AccessEventsOut(
        events=[AccessEventOut.model_validate(e) for e in page.events], total=page.total, until=page.until
    )


@router.get("/audit")
async def audit(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    action: Annotated[list[AccessAction] | None, Query()] = None,
    outcome: Outcome | None = None,
    until: uuid.UUID | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AccessEventsOut:
    """The caller's own security and change events, newest first, a page at a time; tool calls are in Tool calls."""
    return await _own_events(
        principal,
        database,
        with_tool_calls=False,
        action=action,
        outcome=outcome,
        until=until,
        offset=offset,
        limit=limit,
    )


@router.get("/events")
async def events(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    action: Annotated[list[AccessAction] | None, Query()] = None,
    outcome: Outcome | None = None,
    until: uuid.UUID | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AccessEventsOut:
    """Every event of the caller's own, tool calls included, newest first, a page at a time."""
    return await _own_events(
        principal,
        database,
        with_tool_calls=True,
        action=action,
        outcome=outcome,
        until=until,
        offset=offset,
        limit=limit,
    )


@router.get("/tool-calls")
async def tool_calls(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    start: Annotated[datetime | None, Query(alias="from")] = None,
    end: Annotated[datetime | None, Query(alias="to")] = None,
    category: str | None = None,
    kind: str | None = None,
    connection_id: Annotated[list[uuid.UUID] | None, Query()] = None,
    tool: str | None = None,
    outcome: Annotated[list[CallOutcome] | None, Query()] = None,
    world_id: uuid.UUID | None = None,
    min_ms: Annotated[int | None, Query(ge=0)] = None,
    q: str | None = None,
    until: uuid.UUID | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 12,
) -> ToolCallPage:
    """The caller's own tool calls, newest first, a page at a time; left out, the last 30 days."""
    found = ToolCallFilter(
        start=start,
        end=end,
        category=category,
        kind=kind,
        connection_ids=connection_id or [],
        tool=tool,
        outcomes=outcome or [],
        world_id=world_id,
        min_ms=min_ms,
        q=q,
    )
    async with database.session() as session:
        return await list_tool_calls(session, principal.user_id, found, until=until, offset=offset, limit=limit)


@router.get("/tool-calls/{call_id}")
async def tool_call(call_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> ToolCallDetail:
    """One of the caller's own tool calls in full; another person's is not found."""
    async with database.session() as session:
        return await get_tool_call(session, principal.user_id, call_id)
