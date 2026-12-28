"""``/api/activity``: every step of the caller's runs, from the data's side.

The Dashboard (``summary``) and Events read the gateway's step log; every figure is the engine's. One event carries
exactly what was sent, behind a fresh sign-in; Events export as CSV without one, since they hold what the list shows.
A person reads only their own steps, and exports their own evidence pack, signed with the install's key, behind a
fresh sign-in.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response
from pydantic import BaseModel

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep, call_record
from invana.backend.access.auth.fresh import require_fresh
from invana.backend.ai.tools.files import undo
from invana.backend.core.db import utcnow
from invana.backend.graphs.graphs import get_graph
from invana.backend.policies.activity import (
    EventDetail,
    EventFilter,
    EventOut,
    EventPage,
    Summary,
    event,
    events,
    export,
    fields,
    listed,
    summary,
    zone,
)
from invana.backend.policies.evidence import SigningKey, evidence_pack, signing_keys
from invana.backend.policies.models import StepKind, StepState

router = APIRouter(prefix="/api/activity", tags=["activity"])


@router.get("/summary")
async def dashboard(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    since: date | None = None,
    until: date | None = None,
    graph: str | None = None,
    tz: str | None = None,
) -> Summary:
    """The Dashboard for a window of days (the last 30 by default), in one Graph or all; days and hours are the
    person's in ``tz`` (an IANA name such as ``Asia/Kolkata``), UTC without one."""
    local = zone(tz)
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id) if graph else None
        return await summary(session, principal, since=since, until=until, graph=g, tz=local)


def event_filter(
    agent: uuid.UUID | None = None,
    kind: StepKind | None = None,
    state: StepState | None = None,
    destination: uuid.UUID | None = None,
    field: str | None = None,
    since: date | None = None,
    until: date | None = None,
    tz: str | None = None,
    min_ms: Annotated[float | None, Query(ge=0)] = None,
) -> EventFilter:
    """Events' filters, shared by the list and its export; ``since`` and ``until`` are days in ``tz``."""
    return EventFilter(
        agent_id=agent,
        kind=kind,
        state=state,
        destination_id=destination,
        field=field,
        since=since,
        until=until,
        tz=zone(tz),
        min_ms=min_ms,
    )


Filters = Annotated[EventFilter, Depends(event_filter)]


@router.get("/events")
async def list_events(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    f: Filters,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EventPage:
    """The caller's steps, newest first, filtered by agent, kind, state, destination, field and time."""
    async with database.session() as session:
        return await events(session, principal, f, offset=offset, limit=limit)


@router.get("/events/fields")
async def event_fields(principal: CurrentPrincipal, database: DatabaseDep, f: Filters) -> list[str]:
    """Every field the caller's steps carried for these filters, by name; no value."""
    async with database.session() as session:
        return await fields(session, principal, f)


@router.get("/events/export", response_class=Response, responses={200: {"content": {"text/csv": {}}}})
async def export_events(principal: CurrentPrincipal, database: DatabaseDep, f: Filters) -> Response:
    """Every step the list shows for these filters, as CSV; never a value or what was sent."""
    async with database.session() as session:
        text = await export(session, principal, f)
    name = f"invana-events-{utcnow().date().isoformat()}.csv"
    return Response(text, media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{name}"'})


@router.get("/events/{step_id}")
async def one_event(
    step_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> EventDetail:
    """One step with the fields it carried and exactly what it sent; needs a fresh sign-in."""
    async with database.session() as session:
        return await event(session, principal, request.app.state.secret_box, step_id)


@router.post("/events/{step_id}/undo")
async def undo_write(
    step_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> EventOut:
    """Put back what an agent's write replaced, or remove the file it made; needs a fresh sign-in. The undo is a step
    of the person's own."""
    require_fresh(principal)
    state = request.app.state
    done = await undo(
        database,
        state.secret_box,
        state.settings.encryption_key,
        state.connector_pool,
        principal,
        call_record(request),
        step_id,
    )
    async with database.session() as session:
        return await listed(session, principal, done)


class EvidenceIn(BaseModel):
    """The period a pack covers, days in ``tz`` (UTC without one); the last 30 days when left out."""

    since: date | None = None
    until: date | None = None
    tz: str | None = None  # an IANA zone, such as Asia/Kolkata


@router.post("/evidence", response_class=Response, responses={200: {"content": {"application/zip": {}}}})
async def evidence(body: EvidenceIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> Response:
    """The caller's evidence pack for a period: their policies, their history and their steps by day, signed; fresh
    sign-in."""
    require_fresh(principal)
    async with database.session() as session:
        pack = await evidence_pack(
            session, request.app.state.secret_box, principal, since=body.since, until=body.until, tz=zone(body.tz)
        )
    name = f"invana-evidence-{(body.until or utcnow().date()).isoformat()}.zip"
    return Response(
        pack, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/evidence/key")
async def evidence_keys(_: CurrentPrincipal, database: DatabaseDep) -> list[SigningKey]:
    """The public keys that have signed evidence packs, newest first."""
    async with database.session() as session:
        return await signing_keys(session)
