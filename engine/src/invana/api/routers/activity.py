"""``/api/activity``: every step of the caller's runs, from the data's side.

The Dashboard (``summary``) and Events read the gateway's step log; every figure is the engine's. One event carries
exactly what was sent, behind a fresh sign-in. A person reads only their own steps, a platform admin included. The
platform admin exports the evidence pack, signed with the install's key, behind a fresh sign-in.
"""

import uuid
from datetime import date
from typing import Annotated

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel

from invana.api.auth.deps import CurrentPrincipal, PlatformAdminPrincipal
from invana.api.deps import DatabaseDep
from invana.backend.access.auth.fresh import require_fresh
from invana.backend.core.db import utcnow
from invana.backend.graphs.graphs import get_graph
from invana.backend.policies.activity import EventDetail, EventFilter, EventPage, Summary, event, events, summary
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
) -> Summary:
    """The Dashboard for a window of days (the last 30 by default), in one Graph or all."""
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id) if graph else None
        return await summary(session, principal, since=since, until=until, graph=g)


@router.get("/events")
async def list_events(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    agent: uuid.UUID | None = None,
    kind: StepKind | None = None,
    state: StepState | None = None,
    destination: uuid.UUID | None = None,
    field: str | None = None,
    since: date | None = None,
    until: date | None = None,
    min_ms: Annotated[float | None, Query(ge=0)] = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> EventPage:
    """The caller's steps, newest first, filtered by agent, kind, state, destination, field and time."""
    f = EventFilter(
        agent_id=agent,
        kind=kind,
        state=state,
        destination_id=destination,
        field=field,
        since=since,
        until=until,
        min_ms=min_ms,
    )
    async with database.session() as session:
        return await events(session, principal, f, offset=offset, limit=limit)


@router.get("/events/{step_id}")
async def one_event(
    step_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> EventDetail:
    """One step with the fields it carried and exactly what it sent; needs a fresh sign-in."""
    async with database.session() as session:
        return await event(session, principal, request.app.state.secret_box, step_id)


class EvidenceIn(BaseModel):
    """The period a pack covers; the last 30 days when left out."""

    since: date | None = None
    until: date | None = None


@router.post("/evidence", response_class=Response, responses={200: {"content": {"application/zip": {}}}})
async def evidence(
    body: EvidenceIn, request: Request, principal: PlatformAdminPrincipal, database: DatabaseDep
) -> Response:
    """The evidence pack for a period: the policies, their history and the steps by day, signed; fresh sign-in."""
    require_fresh(principal)
    async with database.session() as session:
        pack = await evidence_pack(session, request.app.state.secret_box, since=body.since, until=body.until)
    name = f"invana-evidence-{(body.until or utcnow().date()).isoformat()}.zip"
    return Response(
        pack, media_type="application/zip", headers={"Content-Disposition": f'attachment; filename="{name}"'}
    )


@router.get("/evidence/key")
async def evidence_keys(_: PlatformAdminPrincipal, database: DatabaseDep) -> list[SigningKey]:
    """The public keys that have signed evidence packs, newest first."""
    async with database.session() as session:
        return await signing_keys(session)
