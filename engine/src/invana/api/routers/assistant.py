"""The assistant's routes: the person's sessions in a Graph, and a turn streamed as server-sent events.

Every route is signed in and reads only the caller's own sessions; another
person's session is not found. ``…/llms`` lists the LLMs a session may pick. A turn
answers ``text/event-stream``: ``step`` per tool the LLM called, ``block`` per part of
the answer, then ``done``, or ``error``.
What can be refused (busy, no LLM) is refused before the stream starts. A proposal's
steps are accepted or rejected here; accepting needs a modeller.
"""

import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import DatabaseDep, call_record
from invana.backend.access.identity.models import Principal
from invana.backend.ai.accept import accept_all, accept_step, reject_step
from invana.backend.ai.preferences import (
    PreferencesIn,
    PreferencesOut,
    get_preferences,
    set_preferences,
)
from invana.backend.ai.proposals import ProposalOut, get_proposal
from invana.backend.ai.runtime import Context, Event, begin, run, stop
from invana.backend.ai.sessions import (
    AssistantLlm,
    SessionDetail,
    SessionOut,
    SessionPage,
    delete_session,
    get_session,
    list_all_sessions,
    list_assistant_llms,
    list_sessions,
    start_session,
)
from invana.backend.core.db import Database
from invana.backend.graphs.graphs import get_graph

router = APIRouter(prefix="/api/graphs/{graph}/assistant", tags=["assistant"])
everywhere = APIRouter(prefix="/api/assistant", tags=["assistant"])


@everywhere.get("/preferences")
async def my_preferences(request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> PreferencesOut:
    """The caller's assistant preferences over the install's defaults."""
    async with database.session() as session:
        return await get_preferences(session, principal, request.app.state.settings)


@everywhere.put("/preferences")
async def change_preferences(
    body: PreferencesIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> PreferencesOut:
    """Change the caller's preferences: a number sets, null goes back to the default, a key left out stays."""
    async with database.session() as session:
        return await set_preferences(session, principal, request.app.state.settings, body)


@everywhere.get("/sessions")
async def all_sessions(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    graph: str | None = None,
    llm: str | None = None,
    state: Annotated[Literal["running", "answered", "stopped"] | None, Query()] = None,
    failed: bool = False,
    q: str | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 12,
) -> SessionPage:
    """The caller's sessions in every Graph, with counters, filtered and paged."""
    async with database.session() as session:
        return await list_all_sessions(
            session, principal, graph=graph, llm=llm, state=state, failed=failed, q=q, offset=offset, limit=limit
        )


class SessionIn(BaseModel):
    """The LLM a session thinks with; both left out, the ``assistant`` default."""

    connection_id: uuid.UUID | None = None
    llm: str | None = None


class TurnIn(BaseModel):
    """A question, what the person added for the assistant to look at, and the page they are on."""

    question: str = Field(min_length=1, max_length=4_000)
    context: list[dict[str, Any]] = []  # chips: {kind, ref, label}
    page: str | None = Field(default=None, max_length=200)


async def _context(request: Request, database: Database, graph: str, principal: Principal) -> Context:
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
    state = request.app.state
    return Context(database, state.connector_pool, state.settings, principal, call_record(request), g)


@router.get("/llms")
async def llms(graph: str, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> list[AssistantLlm]:
    """The LLMs the caller may pick for a session: in use and allowed for their role, each saying if it takes tools."""
    async with database.session() as session:
        await get_graph(session, graph, principal.user_id)
        return await list_assistant_llms(session, request.app.state.connector_pool, principal, call_record(request))


@router.get("/sessions")
async def sessions(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> list[SessionOut]:
    """The caller's sessions in the Graph, newest first."""
    async with database.session() as session:
        return await list_sessions(session, await get_graph(session, graph, principal.user_id), principal)


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def start(
    graph: str, body: SessionIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> SessionOut:
    """Start a session with an LLM that is in use, that the caller's role may use and that takes tools."""
    async with database.session() as session:
        return await start_session(
            session,
            request.app.state.connector_pool,
            principal,
            await get_graph(session, graph, principal.user_id),
            body.connection_id,
            body.llm,
            call_record(request),
        )


@router.get("/sessions/{session_id}")
async def session_detail(
    graph: str, session_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep
) -> SessionDetail:
    """One of the caller's sessions, with its turns."""
    async with database.session() as session:
        return await get_session(session, await get_graph(session, graph, principal.user_id), principal, session_id)


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(graph: str, session_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> None:
    """Delete one of the caller's sessions with its turns and proposals."""
    async with database.session() as session:
        await delete_session(session, await get_graph(session, graph, principal.user_id), principal, session_id)


def _sse(events: AsyncIterator[Event]) -> AsyncIterator[str]:
    async def lines() -> AsyncIterator[str]:
        async for e in events:
            yield f"event: {e.event}\ndata: {json.dumps(e.data, default=str)}\n\n"

    return lines()


@router.post(
    "/sessions/{session_id}/turns",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "step, block, done or error events"}},
)
async def ask(
    graph: str,
    session_id: uuid.UUID,
    body: TurnIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
) -> StreamingResponse:
    """Ask a question; the answer streams as it is made."""
    ctx = await _context(request, database, graph, principal)
    begun = await begin(ctx, session_id, body.question, body.context, body.page)
    return StreamingResponse(
        _sse(run(ctx, begun)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/sessions/{session_id}/turns/{n}/stop", status_code=status.HTTP_204_NO_CONTENT)
async def stop_turn(
    graph: str, session_id: uuid.UUID, n: int, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> None:
    """Stop a running turn; it ends before its next step, and what it read is kept."""
    await stop(await _context(request, database, graph, principal), session_id, n)


@router.get("/proposals/{proposal_id}")
async def proposal(
    graph: str, proposal_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """One of the caller's proposals with its steps."""
    return await get_proposal(await _context(request, database, graph, principal), proposal_id)


@router.post("/proposals/{proposal_id}/steps/{n}/accept")
async def accept(
    graph: str, proposal_id: uuid.UUID, n: int, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """Accept a step: checked again, then applied as the caller; a stale step is refused with ``proposal.stale``."""
    return await accept_step(await _context(request, database, graph, principal), proposal_id, n)


@router.post("/proposals/{proposal_id}/steps/{n}/reject")
async def reject(
    graph: str, proposal_id: uuid.UUID, n: int, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """Reject a step; nothing changes but the step."""
    return await reject_step(await _context(request, database, graph, principal), proposal_id, n)


@router.post("/proposals/{proposal_id}/accept")
async def accept_every(
    graph: str, proposal_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """Accept every open step in order; stops at the first that is stale or refused."""
    return await accept_all(await _context(request, database, graph, principal), proposal_id)
