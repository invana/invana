"""``/api/assistant``: the person's sessions with their agents, in a Graph or on none, and a turn streamed as
server-sent events.

Every route is signed in and reads only the caller's own sessions; another person's session is not found. A session
runs as the agent it starts with: Explore and Model in a Graph, Access and Agents on none. A turn answers
``text/event-stream``: ``step`` per tool the LLM called, ``block`` per part of the answer, then ``done``, or ``error``;
a call that asks its person ends it with ``request`` and ``done`` ``state: waiting``, and approving or denying the
request streams the same turn on. What can be refused (busy, no LLM, a decided request) is refused before the stream
starts. A proposal's steps are accepted or rejected
here: a model step in the Graph the proposal was made in, a policy or agent step on none.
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
from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.accept import accept_all, accept_step, reject_step
from invana.backend.ai.preferences import (
    PreferencesIn,
    PreferencesOut,
    get_preferences,
    set_preferences,
)
from invana.backend.ai.proposals import Proposal, ProposalOut, get_proposal
from invana.backend.ai.runtime import Begun, Context, Event, begin, resume, run
from invana.backend.ai.sessions import (
    Hidden,
    Readiness,
    SessionDetail,
    SessionOut,
    SessionPage,
    delete_session,
    get_session,
    hidden_before,
    list_all_sessions,
    own_session,
    readiness_before,
    start_session,
)
from invana.backend.ai.tools.propose import fix_cap, fix_hidden, open_fixes
from invana.backend.ai.tools.requests import RequestOut, Scope, State, decidable, list_requests
from invana.backend.core.db import Database
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import Graph, get_graph

router = APIRouter(prefix="/api/assistant", tags=["assistant"])


@router.get("/preferences")
async def my_preferences(request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> PreferencesOut:
    """The caller's assistant preferences over the install's defaults."""
    async with database.session() as session:
        return await get_preferences(session, principal, request.app.state.settings)


@router.put("/preferences")
async def change_preferences(
    body: PreferencesIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> PreferencesOut:
    """Change the caller's preferences: a number sets, null goes back to the default, a key left out stays."""
    async with database.session() as session:
        return await set_preferences(session, principal, request.app.state.settings, body)


@router.get("/sessions")
async def all_sessions(
    principal: CurrentPrincipal,
    database: DatabaseDep,
    agent: uuid.UUID | None = None,
    own_agents: bool = False,
    graph: str | None = None,
    llm: str | None = None,
    state: Annotated[Literal["running", "answered", "stopped"] | None, Query()] = None,
    failed: bool = False,
    q: str | None = None,
    offset: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=200)] = 12,
) -> SessionPage:
    """The caller's sessions in every Graph and on none, with counters, filtered by agent, Graph, LLM, state, a
    failed call and title, and paged; ``own_agents`` adds the caller's conversations with their own agents."""
    async with database.session() as session:
        return await list_all_sessions(
            session,
            principal,
            agent_id=agent,
            own_agents=own_agents,
            graph=graph,
            llm=llm,
            state=state,
            failed=failed,
            q=q,
            offset=offset,
            limit=limit,
        )


class SessionIn(BaseModel):
    """The agent a session runs as, on its LLM, and its Graph: one for Explore and Model, none for Access and
    Agents."""

    agent_id: uuid.UUID
    graph: str | None = None


class TurnIn(BaseModel):
    """A question, what the person added for the assistant to look at, and the page they are on."""

    question: str = Field(min_length=1, max_length=4_000)
    context: list[dict[str, Any]] = []  # chips: {kind, ref, label}
    page: str | None = Field(default=None, max_length=200)


def _context(request: Request, database: Database, principal: Principal, graph: Graph | None) -> Context:
    state = request.app.state
    return Context(
        database, state.connector_pool, state.settings, principal, call_record(request), graph, state.services.schema
    )


@router.post("/sessions", status_code=status.HTTP_201_CREATED)
async def start(body: SessionIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> SessionOut:
    """Start a session run by one of the caller's agents, on its LLM: in use, allowed for their role, taking tools."""
    async with database.session() as session:
        graph = await get_graph(session, body.graph, principal.user_id) if body.graph else None
        return await start_session(
            session, request.app.state.connector_pool, principal, body.agent_id, graph, call_record(request)
        )


@router.get("/sessions/{session_id}")
async def session_detail(session_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> SessionDetail:
    """One of the caller's sessions, with its turns."""
    async with database.session() as session:
        return await get_session(session, principal, session_id)


@router.get("/hidden")
async def hidden(agent: uuid.UUID, graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> Hidden:
    """What a new conversation with one of the caller's agents in ``graph`` would have hidden from its LLM, so the
    panel warns before the first question; a session reads it as its ``hidden``."""
    async with database.session() as session:
        return await hidden_before(session, principal, agent, await get_graph(session, graph, principal.user_id))


class FixIn(BaseModel):
    model: str  # one of the session's hidden models


@router.post("/sessions/{session_id}/hidden/fix")
async def fix(session_id: uuid.UUID, body: FixIn, principal: CurrentPrincipal, database: DatabaseDep) -> ProposalOut:
    """Write the Fix of a model the session hides from its LLM: Invana's proposal of one step adding it at Metadata
    only to the policy that hides it; no LLM is asked, and nothing changes until the step is accepted."""
    return await fix_hidden(database, principal, session_id, body.model)


class CapFixIn(BaseModel):
    connection_id: uuid.UUID  # the LLM connection with no cap


@router.post("/sessions/{session_id}/cap/fix")
async def fix_no_cap(
    session_id: uuid.UUID, body: CapFixIn, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """Write the Fix of an LLM connection with no cap: Invana's proposal of one step attaching Metadata only as its
    cap; no LLM is asked, and nothing is attached until the step is accepted."""
    return await fix_cap(database, principal, session_id, body.connection_id)


@router.get("/sessions/{session_id}/fixes")
async def fixes(session_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> list[ProposalOut]:
    """The session's Fixes with an open step, oldest first, so its banner shows them after a reload."""
    return await open_fixes(database, principal, session_id)


@router.get("/ready")
async def ready(agent: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep) -> Readiness:
    """What would refuse a new conversation with one of the caller's agents (no LLM, an LLM that takes no tools, no
    job, no cap), so the panel says so before the first question rather than after a refusal."""
    async with database.session() as session:
        return await readiness_before(session, request.app.state.connector_pool, principal, agent, call_record(request))


@router.delete("/sessions/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(session_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> None:
    """Delete one of the caller's sessions with its turns and proposals."""
    async with database.session() as session:
        await delete_session(session, principal, session_id)


def _sse(events: AsyncIterator[Event]) -> AsyncIterator[str]:
    async def lines() -> AsyncIterator[str]:
        async for e in events:
            yield f"event: {e.event}\ndata: {json.dumps(e.data, default=str)}\n\n"

    return lines()


@router.post(
    "/sessions/{session_id}/turns",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "step, block, request, done or error"}},
)
async def ask(
    session_id: uuid.UUID, body: TurnIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> StreamingResponse:
    """Ask a question; the answer streams as it is made."""
    async with database.session() as session:
        row = await own_session(session, principal, session_id)
        graph = await session.get(Graph, row.graph_id) if row.graph_id else None
    ctx = _context(request, database, principal, graph)
    return _stream(ctx, await begin(ctx, session_id, body.question, body.context, body.page))


def _stream(ctx: Context, begun: Begun) -> StreamingResponse:
    """The turn's loop as a server-sent event stream."""
    return StreamingResponse(
        _sse(run(ctx, begun)),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/requests")
async def my_requests(
    request: Request, principal: CurrentPrincipal, database: DatabaseDep, state: State | None = None
) -> list[RequestOut]:
    """The caller's tool requests, newest first; ``pending`` is what waits for them."""
    async with database.session() as session:
        return await list_requests(session, principal, request.app.state.settings.encryption_key, state)


class ApproveIn(BaseModel):
    """What an approval covers: this call, or this tool for the rest of the conversation."""

    scope: Scope = Scope.ONCE


async def _carry_on(
    request: Request, database: Database, principal: Principal, request_id: uuid.UUID, scope: Scope | None
) -> StreamingResponse:
    """Decide the request as ``principal``, when the Approver lets them, and stream its turn on as the run's person."""
    approver = request.app.state.services.approver
    async with database.session() as session:
        asked = await decidable(session, approver, principal, request_id)
        person = principal
        if asked.user_id != principal.user_id:  # another decides: the turn still runs as its own person
            user = await session.get(User, asked.user_id)
            assert user is not None  # a request goes with its person
            person = Principal(user.id, user.username, principal.via)
        row = await own_session(session, person, asked.session_id)
        graph = await session.get(Graph, row.graph_id) if row.graph_id else None
    ctx = _context(request, database, person, graph)
    return _stream(ctx, await resume(ctx, request_id, scope=scope, approver=approver, by=principal))


@router.post(
    "/requests/{request_id}/approve",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "step, block, request, done or error"}},
)
async def approve(
    request_id: uuid.UUID, body: ApproveIn, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> StreamingResponse:
    """Approve a tool request: its call runs as saved and the turn it waited in streams on."""
    return await _carry_on(request, database, principal, request_id, body.scope)


@router.post(
    "/requests/{request_id}/deny",
    response_class=StreamingResponse,
    responses={200: {"content": {"text/event-stream": {}}, "description": "step, block, request, done or error"}},
)
async def deny(
    request_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> StreamingResponse:
    """Deny a tool request: the LLM is told the person denied it and the turn it waited in streams on."""
    return await _carry_on(request, database, principal, request_id, None)


async def _proposal_context(
    request: Request, database: Database, principal: Principal, proposal_id: uuid.UUID
) -> Context:
    """The context a proposal is decided in: the Graph it was made in, or none."""
    async with database.session() as session:
        proposal = await session.get(Proposal, proposal_id)
        if proposal is None:
            raise NotFound(f"No proposal {proposal_id}.")
        graph = await session.get(Graph, proposal.graph_id) if proposal.graph_id else None
    return _context(request, database, principal, graph)


@router.get("/proposals/{proposal_id}")
async def proposal(
    proposal_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """One of the caller's proposals with its steps."""
    return await get_proposal(await _proposal_context(request, database, principal, proposal_id), proposal_id)


@router.post("/proposals/{proposal_id}/steps/{n}/accept")
async def accept(
    proposal_id: uuid.UUID, n: int, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """Accept a step: checked again, then applied as the caller; a stale step is refused with ``proposal.stale``."""
    return await accept_step(await _proposal_context(request, database, principal, proposal_id), proposal_id, n)


@router.post("/proposals/{proposal_id}/steps/{n}/reject")
async def reject(
    proposal_id: uuid.UUID, n: int, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """Reject a step; nothing changes but the step."""
    return await reject_step(await _proposal_context(request, database, principal, proposal_id), proposal_id, n)


@router.post("/proposals/{proposal_id}/accept")
async def accept_every(
    proposal_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ProposalOut:
    """Accept every open step in order; stops at the first that is stale or refused."""
    return await accept_all(await _proposal_context(request, database, principal, proposal_id), proposal_id)
