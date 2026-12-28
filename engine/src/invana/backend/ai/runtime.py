"""The assistant's runtime: one turn, from a question to its answer, streamed as events.

``begin`` checks what can be refused before anything streams (the session is the
person's, no turn is running, the LLM is still usable) and saves the turn as
``running``; ``run`` is the loop, as events::

    turn = await begin(ctx, session_id, question="Which types have no key?", context=[], page=None)
    async for event in run(ctx, turn):
        ...   # step: a tool ran · block: part of the answer · done: the turn · error: it failed

The loop converses with the session's LLM through the guard (so each call is checked
and recorded with its tokens), runs the tools it asks for as the person, and stops
at the person's ``max_steps`` tool calls (a call past them is answered "not run") with a last converse that takes no
tools and is told to answer with what it has. Between
steps it reads the turn's state, so ``stop_run`` from any engine process ends it; what
was read is kept. No database session stays open across an LLM call.

A tool call whose mode is ``ask`` waits for the person: the stream ends with a ``request`` event and ``done``
``state: waiting``, and the turn keeps its loop (``Loop``) encrypted in ``resume``. ``resume`` decides the request
and carries the same turn on from that call: the approved call runs as saved, a denied one answers the LLM that the
person denied it::

    begun = await resume(ctx, request_id, scope=Scope.ONCE, approver=RunsPerson(), by=me)   # None: deny
    async for event in run(ctx, begun):
        ...
"""

import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import anyio
import structlog
from pydantic import BaseModel, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai import mcp_tools
from invana.backend.ai.agents import Agent, builtin_of
from invana.backend.ai.errors import AssistantBoardConversation, AssistantBusy, AssistantLlmNoTools, AssistantNoLlm
from invana.backend.ai.preferences import turn_limits
from invana.backend.ai.prompt import HIDDEN_NOTE, RULES_DIR, board_text, context_text, history, system_prompt
from invana.backend.ai.sessions import (
    Session,
    Turn,
    TurnLimit,
    TurnState,
    clear_late,
    conversation,
    own_session,
    without_text,
)
from invana.backend.ai.tools import graph, registry
from invana.backend.ai.tools.files import FILES, stores
from invana.backend.ai.tools.registry import Stores, ToolResult, ToolRun
from invana.backend.ai.tools.requests import Approver, Decided, Scope, Waits, decide
from invana.backend.boards.boards import BoardNotFound, get_board, link_session
from invana.backend.boards.models import Board
from invana.backend.connectors.connections import Connection, get_connection
from invana.backend.connectors.guard import CallRecord, Conversation, Guarded, in_conversation
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.base import Conversed, LlmTakesNoTools, Message, ToolCall, ToolSpec
from invana.backend.connectors.sources.llm.tools import GENERATE
from invana.backend.connectors.tools import Feature, feature
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.core.errors import InvanaError, PermissionDenied, SourceUnavailable
from invana.backend.core.logging import get_logger
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.schema import NO_SCHEMA, SchemaService
from invana.backend.policies.compiled import Reach
from invana.backend.policies.errors import FieldRefused, RequestDenied
from invana.backend.policies.gateway import Gateway, as_text
from invana.backend.policies.models import LEVELS, Level, StepKind, StepState

log = get_logger(__name__)

ASSISTANT = Feature("assistant", "Assistant", (GENERATE,))
TITLE_CHARS = 80
KEPT_CHARS = 8_000  # what a step keeps of what the LLM saw; ``llm_chars`` says how much there was
CAME_BACK_CHARS = 300  # the start of what a tool answered, for its step's record


def _line(args: dict[str, Any]) -> str:
    """A call's arguments in one line: ``model Air · type airport``."""
    return " · ".join(
        f"{k} {json.dumps(v, ensure_ascii=False) if isinstance(v, (dict, list)) else v}"
        for k, v in args.items()
        if v not in (None, "")
    )


@dataclass
class Context:
    """Who asks, and what the runtime reaches."""

    database: Database
    pool: ConnectorPool
    settings: Settings
    principal: Principal
    record: CallRecord | None
    graph: Graph | None  # the session's; none for a session on no Graph
    schema: SchemaService = NO_SCHEMA  # what a publish an accepted step makes writes to the database through


class Event(BaseModel):
    """One event of a turn, as it streams."""

    event: Literal["step", "block", "request", "done", "error"]
    data: dict[str, Any]


class Loop(BaseModel):
    """A turn's loop as it stands: what the LLM has been sent, what the turn has done, and the round's calls still to
    answer. A waiting turn keeps it, encrypted, in ``resume``."""

    messages: list[Message]
    blocks: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []
    tokens_in: int = 0
    tokens_out: int = 0
    took_ms: float = 0.0  # before this stretch: a waiting turn's clock stops while it waits
    carried: dict[str, Level] = {}  # every field the LLM has been sent in this turn, at its level
    hidden: list[dict[str, Any]] = []  # what the turn's reads hid from the LLM, for the answer's hidden block
    round: int = 0  # the round the pending calls are of
    answer: Conversed | None = None  # that round's converse
    pending: list[ToolCall] = []  # the round's calls still to answer, the waiting one first
    waits: dict[str, Any] | None = Field(default=None, exclude=True)  # the request a call waits on, as its event


@dataclass
class Begun:
    """A turn saved as running, with what its loop needs."""

    session_id: uuid.UUID
    turn_id: uuid.UUID
    n: int
    llm: str
    provider: Guarded
    messages: list[Message]
    context: list[dict[str, Any]]
    destination: Connection
    gate: Gateway
    reach: Reach
    carried: dict[str, Level]  # every field the LLM has been sent in this turn, at its level
    skills: frozenset[str]  # the agent's: it is offered their tools
    database: str | None = None  # the Graph's connection, as the steps that reach it name it
    offset_ms: float = 0.0  # how long after the conversation's first turn began this turn began
    max_steps: int | None = None  # the agent's own limits; null: the person's
    max_tokens: int | None = None
    max_run_tokens: int | None = None
    fallback: Callable[[], Awaitable[tuple[Guarded, Connection, str]]] | None = None  # the agent's, opened when needed
    mcp: dict[str, mcp_tools.McpOffer] = field(default_factory=dict)  # the MCP tools its job names, by LLM name
    stores: Stores = field(default_factory=Stores)  # the file stores its job's paths reach
    loop: Loop | None = None  # a waiting turn's, as it carries on
    agent: str = ""  # the agent's name, as the hidden block names it
    hidden: list[dict[str, Any]] = field(default_factory=list)  # what the turn's reads hid from the LLM
    decided: Decided | None = None  # the request it waited on, decided


async def begin(
    ctx: Context, session_id: uuid.UUID, question: str, context: list[dict[str, Any]], page: str | None
) -> Begun:
    """Refuse what can be refused, then save the turn as running and build what the LLM is sent."""
    async with ctx.database.session() as session:
        row = await own_session(session, ctx.principal, session_id)
        busy = await session.scalar(
            select(Turn).where(Turn.session_id == row.id, Turn.state.in_([TurnState.RUNNING, TurnState.WAITING]))
        )
        if busy is not None:
            why = "waits for your approval" if busy.state is TurnState.WAITING else "is still running"
            raise AssistantBusy(f"Turn {busy.n} {why}; decide or stop it first.")
        await _hold_to_board(session, row, context)
        agent, connection, provider = await _agent_and_llm(session, ctx, row)
        before = [
            {"question": t.question, "blocks": t.blocks}
            for t in await conversation(session, row)  # a fork reads its parent's turns first
            if t.state == TurnState.ANSWERED and t.question != ""  # a cleared turn has nothing to send
        ]
        last = await session.scalar(select(func.max(Turn.n)).where(Turn.session_id == row.id))
        n = (last or row.forked_at_turn or 0) + 1
        since_first = await _since_first(session, row.id)
        turn = Turn(session_id=row.id, n=n, question=question, context=context)
        session.add(turn)
        if not row.title:
            row.title = question.strip()[:TITLE_CHARS]
        await session.flush()
        turn_id, llm = turn.id, row.llm
        opened = await _open_board(session, ctx, context)
        chip = _uuid(next((c.get("ref") for c in context if c.get("kind") == "board"), None))
        if chip is not None and ctx.graph is not None:  # a board with no conversation yet
            await link_session(session, ctx.principal, ctx.graph, chip, session_id)
    begun = await _begun(ctx, agent, connection, provider, session_id, turn_id, n, llm, context, since_first)
    run = replace(_tools(ctx), reach=begun.reach, gate=begun.gate, carried=begun.carried, skills=begun.skills)
    prompt = await _prompt(run, agent, page)
    if any(begun.reach.hidden(m) for m in begun.reach.models):  # told once, never what or how many
        prompt = f"{prompt}\n{HIDDEN_NOTE}"
    asked = "\n".join(filter(None, [context_text(context), opened, question]))
    gate = begun.gate
    begun.messages = [
        Message(role="system", text=_with_instructions(prompt, agent)),
        *(m.model_copy(update={"text": gate.stand_ins.swap_out(m.text)}) for m in history(before)),
        Message(role="user", text=gate.stand_ins.swap_out(asked)),  # a value the session holds goes as its stand-in
    ]
    return begun


async def resume(
    ctx: Context, request_id: uuid.UUID, *, scope: Scope | None, approver: Approver, by: Principal
) -> Begun:
    """Decide a request as ``by``, whom ``approver`` lets decide it (approve for ``scope``, or deny when None), and
    carry its turn on, as ``ctx``'s person, the run's, from the call it waited on."""
    async with ctx.database.session() as session:
        decided = await decide(session, approver, by, ctx.settings.encryption_key, request_id, scope=scope)
        turn = await session.get(Turn, decided.turn_id)
        assert turn is not None and turn.resume is not None
        row = await own_session(session, ctx.principal, turn.session_id)
        agent, connection, provider = await _agent_and_llm(session, ctx, row)
        since_first = await _since_first(session, row.id)
        kept = SecretBox(ctx.settings.encryption_key).decrypt(turn.resume)["loop"]
    loop = Loop.model_validate_json(kept)
    begun = await _begun(ctx, agent, connection, provider, row.id, turn.id, turn.n, row.llm, turn.context, since_first)
    begun.messages, begun.carried, begun.loop, begun.decided = loop.messages, loop.carried, loop, decided
    begun.hidden = loop.hidden
    return begun


async def _agent_and_llm(session: AsyncSession, ctx: Context, row: Session) -> tuple[Agent, Connection, Guarded]:
    """The session's agent, Explore for one whose agent is gone, and its LLM, still usable."""
    if row.agent_id is None:  # a conversation of a deleted agent, or a fork's: Explore runs it
        row.agent_id = (await builtin_of(session, ctx.principal.user_id, "explore")).id
    agent = await session.get(Agent, row.agent_id)
    assert agent is not None
    if row.connection_id is None:
        raise AssistantNoLlm("This session's LLM provider is gone; start a new session.")
    connection = await get_connection(session, row.connection_id, ctx.principal.user_id)
    provider = await ctx.pool.guarded(connection, ctx.principal, ctx.record)
    provider.access.require_llm(row.llm)
    return agent, connection, provider


async def _since_first(session: AsyncSession, session_id: uuid.UUID) -> float:
    """Seconds since the session's first turn began; none yet is 0."""
    since = await session.scalar(
        select(func.extract("epoch", func.now() - func.min(Turn.created_at))).where(Turn.session_id == session_id)
    )
    return float(since or 0)


async def _begun(
    ctx: Context,
    agent: Agent,
    connection: Connection,
    provider: Guarded,
    session_id: uuid.UUID,
    turn_id: uuid.UUID,
    n: int,
    llm: str,
    context: list[dict[str, Any]],
    since_first: float,
) -> Begun:
    """What the turn's loop needs, but the messages: its gateway, what the LLM may get, the MCP tools and file stores
    its job reaches."""
    async with ctx.database.session() as session:
        reached = await session.get(Connection, ctx.graph.connection_id) if ctx.graph else None
    gate = Gateway(
        ctx.database,
        SecretBox(ctx.settings.encryption_key),
        ctx.settings.encryption_key,
        user_id=ctx.principal.user_id,
        agent_id=agent.id,
        graph=ctx.graph,
        session_id=session_id,
        turn_n=n,
        board_id=_uuid(next((c.get("ref") for c in context if c.get("kind") == "board"), None)),
    )
    await gate.begin()
    reach = await gate.reach(connection)
    begun = Begun(
        session_id,
        turn_id,
        n,
        llm,
        provider,
        [],
        context,
        connection,
        gate,
        reach,
        {},
        frozenset(agent.skills),
        reached.name if reached else None,
        since_first * 1000,
        agent.max_steps,
        agent.max_tokens,
        agent.max_run_tokens,
        _fallback_of(ctx, agent),
        await mcp_tools.offered(ctx.pool, ctx.principal, ctx.record, reach),
        await stores(ctx.pool, ctx.principal, ctx.record, reach),
    )
    begun.agent = agent.name
    return begun


def _fallback_of(ctx: Context, agent: Agent | None) -> Callable[[], Awaitable[tuple[Guarded, Connection, str]]] | None:
    """Opens the agent's fallback LLM when a step needs it; None when the agent names none."""
    if agent is None or agent.fallback_connection_id is None or agent.fallback_llm is None:
        return None
    connection_id, llm = agent.fallback_connection_id, agent.fallback_llm

    async def open_it() -> tuple[Guarded, Connection, str]:
        async with ctx.database.session() as session:
            connection = await get_connection(session, connection_id, ctx.principal.user_id)
        provider = await ctx.pool.guarded(connection, ctx.principal, ctx.record)
        provider.access.require_llm(llm)
        return provider, connection, llm

    return open_it


async def _prompt(run: ToolRun, agent: Agent, page: str | None) -> str:
    """Invana's rules, the product's and what the agent starts with: a built-in's own; the person's agent reads as
    Explore and Model on a session's Graph, and with Invana's core rules alone on none."""
    built = registry.BUILTINS.get(agent.builtin_key or "")
    if built is not None:
        return system_prompt([built.rules], await built.opening(run), page)
    if run.graph_id is not None:
        return system_prompt([RULES_DIR / "explore.md", RULES_DIR / "model.md"], await graph.opening(run), page)
    return system_prompt([], "", page)


def _with_instructions(prompt: str, agent: Agent | None) -> str:
    """Invana's rules and what it starts with first, then the agent's own instructions: nothing in them lifts a
    policy."""
    if agent is None or not agent.instructions.strip():
        return prompt
    return f"{prompt}\n\nYour instructions, within the rules above:\n{agent.instructions.strip()}"


async def _hold_to_board(session: AsyncSession, row: Session, context: list[dict[str, Any]]) -> None:
    """Refuse a turn whose ``board`` chip is not the session's board: one board, one conversation.

    A board linked to another session, or a session that is another board's conversation, is refused; a board with
    no conversation yet, asked from a session with no board, is linked when the turn begins.
    """
    chip = _uuid(next((c.get("ref") for c in context if c.get("kind") == "board"), None))
    if chip is None:
        return
    board = await session.get(Board, chip)
    if board is None or board.graph_id != row.graph_id or board.owner_id != row.user_id:
        return  # not the person's board: the chip reads as nothing, as ``_open_board`` does
    mine = await session.scalar(select(Board.id).where(Board.session_id == row.id))
    if (board.session_id not in (None, row.id)) or (mine is not None and mine != board.id):
        raise AssistantBoardConversation("This conversation is another board's; open the board's own conversation.")


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value)) if value else None
    except ValueError:
        return None


async def _open_board(session: AsyncSession, ctx: Context, context: list[dict[str, Any]]) -> str:
    """The turn's ``board`` chip as the LLM reads it: the board's spec, never its values; empty when none."""
    ref = next((c.get("ref") for c in context if c.get("kind") == "board"), None)
    if not ref or ctx.graph is None:
        return ""
    try:
        return board_text(await get_board(session, ctx.graph, ctx.principal, uuid.UUID(str(ref))))
    except ValueError, BoardNotFound:
        return ""  # a chip of a board gone or not the person's


def _tools(ctx: Context, begun: Begun | None = None) -> ToolRun:
    graph_id = ctx.graph.id if ctx.graph else None
    if begun is None:
        return ToolRun(ctx.database, ctx.pool, ctx.principal, ctx.settings, ctx.record, graph_id)
    return ToolRun(
        ctx.database,
        ctx.pool,
        ctx.principal,
        ctx.settings,
        ctx.record,
        graph_id,
        begun.session_id,
        begun.turn_id,
        begun.context,
        reach=begun.reach,
        gate=begun.gate,
        carried=begun.carried,
        destination=begun.destination,
        stores=begun.stores,
        skills=begun.skills,
        agent_id=begun.gate.agent_id,
        hidden=begun.hidden,
    )


async def _in[T](begun: Begun, step: int | None, call: Coroutine[Any, Any, T]) -> T:
    """Await ``call`` as the turn's step ``step`` (null for an LLM's own), so its calls record where they came from."""
    token = in_conversation.set(Conversation(begun.session_id, begun.n, step))
    try:
        return await call
    finally:
        in_conversation.reset(token)


@feature(ASSISTANT)
async def _converse(
    provider: Guarded, llm: str, messages: list[Message], tools: list[ToolSpec], max_tokens: int
) -> Conversed:
    """One step of the conversation, through the guard: checked against the LLM's switches and recorded."""
    try:
        return await provider.converse(llm=llm, messages=messages, tools=tools, max_tokens=max_tokens)
    except LlmTakesNoTools as refused:
        raise AssistantLlmNoTools(refused.detail) from None


async def _fall_back(begun: Begun) -> bool:
    """Move the run to the agent's fallback LLM, when it has one whose cap lets through what the run has sent.

    A fallback is checked against its own cap: a field the run has sent above what that cap allows refuses the move,
    named as the cap's refusal, rather than sending it there.
    """
    if begun.fallback is None:
        return False
    provider, destination, llm = await begun.fallback()
    begun.fallback = None
    reach = await begun.gate.reach(destination)
    for target, level in begun.carried.items():
        type_name, prop = target.rsplit(".", 1)
        if LEVELS.index(reach.field(type_name, prop).level) < LEVELS.index(level):
            await begun.gate.refuse(
                StepKind.LLM,
                destination,
                llm,
                FieldRefused(
                    f"The fallback {destination.name} is capped below what this run has sent ({target}).",
                    **reach.blame("cap"),
                    target=target,
                ),
            )
    begun.provider, begun.destination, begun.llm, begun.reach = provider, destination, llm, reach
    return True


async def _llm_step(begun: Begun, messages: list[Message], tools: list[ToolSpec], max_tokens: int) -> Conversed:
    """One converse as a gateway step: written with every field the LLM has been sent, then sent and settled; when
    the LLM does not answer, the agent's fallback takes the step."""
    try:
        return await _one_llm_step(begun, messages, tools, max_tokens)
    except SourceUnavailable:
        if not await _fall_back(begun):
            raise
        return await _one_llm_step(begun, messages, tools, max_tokens)


async def _one_llm_step(begun: Begun, messages: list[Message], tools: list[ToolSpec], max_tokens: int) -> Conversed:
    sent = as_text([m.model_dump() for m in messages])
    step = await begun.gate.open(
        StepKind.LLM,
        begun.destination,
        begun.llm,
        fields=dict(begun.carried),
        stand_ins=dict(begun.gate.sent_stand_ins),
        sent=sent,
        beside=as_text([t.model_dump() for t in tools]) if tools else "",
    )
    began = time.perf_counter()
    try:
        answer = await _in(begun, None, _converse(begun.provider, begun.llm, messages, tools, max_tokens))
    except PermissionDenied as error:  # the LLM connection's switches
        took = (time.perf_counter() - began) * 1000
        await begun.gate.switched_off(step, error, begun.destination, begun.llm, took_ms=took)
        raise
    except Exception:
        await begun.gate.settle(step, StepState.FAILED, took_ms=(time.perf_counter() - began) * 1000)
        raise
    await begun.gate.settle(
        step,
        StepState.SENT,
        tokens_in=answer.tokens_in,
        tokens_out=answer.tokens_out,
        took_ms=(time.perf_counter() - began) * 1000,
    )
    return answer


def _step(
    call: ToolCall,
    answer: Conversed,
    outcome: str,
    text: str,
    began: float,
    started_ms: float,
    round_: int,
    result: ToolResult | None,
    database: str | None,
    offer: mcp_tools.McpOffer | None,
    held: Stores,
) -> dict[str, Any]:
    """One tool call as the turn keeps it: what went in, how it ran, what came back and what the LLM saw."""
    tool = registry.REGISTRY.get(call.name)
    writes = offer.writes if offer else bool(tool and tool.writes)
    on_file = offer is None and tool is not None and tool.skill is FILES
    named = held.write if tool and tool.writes else held.read
    store = named.get(str(call.arguments.get("store"))) if on_file else None
    server = offer.connection if offer else None
    policy = (
        f"an MCP tool on {server.name}: its job names it"
        if server
        else "a file its job gives the path to; the person can undo a write"
        if on_file
        else "proposes; nothing changes until the person accepts"
        if writes
        else "reads as the person"
    )
    reached = server or store
    return {
        "name": call.name,
        "arguments": call.arguments,
        "outcome": outcome,
        "took_ms": round((time.perf_counter() - began) * 1000, 1),
        "started_ms": round(started_ms, 1),  # since the conversation's first turn began
        "round": round_,
        "summary": _line(call.arguments),
        "result": (result.result if result else "") or (f"{len(text):,} characters" if outcome == "ok" else ""),
        "writes": writes,
        "rows": result.rows if result else 0,
        "connection": reached.name if reached else database if result and result.connection else None,
        "went_in": json.dumps(call.arguments, ensure_ascii=False),
        "policy": policy,
        "came_back": text[:CAME_BACK_CHARS],
        "llm_saw": text[:KEPT_CHARS],
        "llm_chars": len(text),
        "tokens_in": answer.tokens_in,
        "tokens_out": answer.tokens_out,
    }


def _thought(begun: Begun, started: float, began: float, n: int, answer: Conversed) -> dict[str, Any]:
    """One converse as the turn keeps it: when the LLM began thinking, for how long, and what it asked for next."""
    return {
        "round": n,
        "started_ms": round(begun.offset_ms + (began - started) * 1000, 1),
        "took_ms": round((time.perf_counter() - began) * 1000, 1),
        "tokens_in": answer.tokens_in,
        "tokens_out": answer.tokens_out,
        "tool_calls": len(answer.tool_calls),
    }


async def _call(
    ctx: Context, begun: Begun, call: ToolCall, offer: mcp_tools.McpOffer | None, decided: Decided | None
) -> ToolResult:
    """Run one tool call: an MCP tool its job names, through the gateway, else one of Invana's own. ``decided``: the
    request this call waited on; approved, it runs the arguments as saved, denied, the LLM is told so."""
    if decided is not None and not decided.approved:
        raise RequestDenied(f"The person denied {decided.tool}; do not call it again for this.", target=decided.tool)
    arguments = decided.arguments if decided else call.arguments
    step = decided.step_id if decided else None
    if offer is not None:
        return ToolResult(await mcp_tools.call(_tools(ctx, begun), offer, arguments, step=step))
    return await registry.call(_tools(ctx, begun), call.name, arguments, approved=step)


async def _stopped(ctx: Context, turn_id: uuid.UUID) -> bool:
    async with ctx.database.session() as session:
        return await session.scalar(select(Turn.state).where(Turn.id == turn_id)) is TurnState.STOPPED


async def _progress(ctx: Context, begun: Begun, calls: list[dict[str, Any]], rounds: list[dict[str, Any]]) -> None:
    """Save the calls and rounds so far, so a trace opened while the turn runs shows what has happened."""
    async with ctx.database.session() as session:
        await session.execute(
            update(Turn).where(Turn.id == begun.turn_id, Turn.question != "").values(tools=calls, rounds=rounds)
        )  # an empty question: the conversation was cleared while the turn ran


async def _settle(ctx: Context, begun: Begun, state: TurnState, **values: Any) -> None:
    """Save what the turn did; its state only while it runs, so a stop is never overwritten. A waiting turn keeps its
    loop in ``resume``; any other state clears it. A turn whose conversation was cleared while it ran keeps only its
    counts."""
    async with ctx.database.session() as session:
        saved = await session.scalar(
            update(Turn).where(Turn.id == begun.turn_id, Turn.question != "").values(**values).returning(Turn.id)
        )
        if saved is None:
            turn = await session.get(Turn, begun.turn_id)
            if turn is not None:  # none: the conversation was deleted, not cleared
                await clear_late(session, turn)
                counts = {k: v for k, v in values.items() if k not in ("blocks", "tools", "resume")}
                await session.execute(
                    update(Turn).where(Turn.id == turn.id).values(**counts, tools=without_text(values["tools"]))
                )
            return
        await session.execute(
            update(Turn).where(Turn.id == begun.turn_id, Turn.state == TurnState.RUNNING).values(state=state)
        )
        await session.execute(update(Session).where(Session.id == begun.session_id).values(updated_at=func.now()))


async def _tool_step(
    ctx: Context, begun: Begun, call: ToolCall, loop: Loop, started: float, decided: Decided | None
) -> tuple[dict[str, Any], str]:
    """Run the turn's next tool call: its step as the turn keeps it, and the text the LLM is answered with. A refusal
    or a failure is the answer, so the run carries on; the call's blocks join the loop's; ``ask`` raises ``Waits``.
    The text goes with every value the session holds a stand-in for swapped out, wherever it stands, so a readable
    field that holds a masked value carries its stand-in; the answer swaps it back for the person."""
    began = time.perf_counter()
    result: ToolResult | None = None
    offer = begun.mcp.get(call.name)
    hid = len(begun.hidden)
    assert loop.answer is not None
    try:
        result = await _in(begun, len(loop.calls) + 1, _call(ctx, begun, call, offer, decided))
        outcome, text = "ok", result.text
        loop.blocks.extend(result.blocks)
    except InvanaError as error:
        outcome, text = error.code, f"{error.code}: {error.detail}"
    if len(begun.hidden) > hid:  # the call hit something hidden: the LLM is told so, never what
        text = f"{text}\n{HIDDEN_NOTE}"
    text = begun.gate.stand_ins.swap_out(text)  # a value the session holds as a stand-in, inside a readable one too
    since = begun.offset_ms + (began - started) * 1000
    ran = call if decided is None else call.model_copy(update={"arguments": decided.arguments})
    entry = _step(
        ran, loop.answer, outcome, text, began, since, loop.round, result, begun.database, offer, begun.stores
    )
    return entry, text


async def _answer_calls(ctx: Context, begun: Begun, loop: Loop, started: float) -> AsyncIterator[Event]:
    """Answer the round's pending calls in order, a ``step`` event each; a call that waits for its person leaves it
    and the rest pending, with ``loop.waits`` its request."""
    while loop.pending:
        call = loop.pending[0]
        decided, begun.decided = begun.decided, None  # only the call the turn waited on is decided
        try:
            entry, text = await _tool_step(ctx, begun, call, loop, started, decided)
        except Waits as waiting:
            loop.waits = waiting.event
            return
        loop.pending.pop(0)
        loop.calls.append(entry)
        await _progress(ctx, begun, loop.calls, loop.rounds)
        yield Event(event="step", data=entry)
        loop.messages.append(Message(role="tool", tool_call_id=call.id, text=text))


def _hidden_block(begun: Begun, hidden: list[dict[str, Any]]) -> dict[str, Any]:
    """The answer's ``hidden`` block: each item the turn's reads hid, and the LLM and agent it was hidden from."""
    return {
        "kind": "hidden",
        "items": hidden,
        "llm": {"connection": begun.destination.name, "name": begun.llm},
        "agent": begun.agent,
    }


NOT_RUN = "not run: this turn has used all its tool calls."


def _out_of(limit: TurnLimit) -> Message:
    """What the last converse is told once the turn is at its limit: answer now, with what it has."""
    spent = "used all its tool calls" if limit is TurnLimit.STEPS else "spent its tokens"
    return Message(
        role="user",
        text=f"This turn has {spent}, so no more tools can be called. Answer now with what you have, and say "
        "plainly what you could not finish.",
    )


async def run(ctx: Context, begun: Begun) -> AsyncIterator[Event]:  # noqa: PLR0912, PLR0915 - one loop, one place for its state
    """The turn's loop, as events; the turn is saved as answered, stopped, failed or waiting when it ends. A turn
    that waited carries on with the call it waited on. An error ends it ``failed`` with an ``error`` event, a bug
    too; only a client that went away (cancelled) saves it ``stopped``."""
    loop = begun.loop or Loop(messages=list(begun.messages))
    loop.carried, loop.hidden = begun.carried, begun.hidden
    started = time.perf_counter() - loop.took_ms / 1000
    specs = [*registry.offered(_tools(ctx, begun)).values(), *(o.spec for o in begun.mcp.values())]
    async with ctx.database.session() as session:
        max_tokens, max_steps = await turn_limits(session, ctx.principal.user_id, ctx.settings)
    max_tokens, max_steps = begun.max_tokens or max_tokens, begun.max_steps or max_steps
    state = TurnState.FAILED
    limit: TurnLimit | None = None
    limit_at: int | None = None

    def totals() -> dict[str, Any]:
        took = (time.perf_counter() - started) * 1000
        return {
            "blocks": loop.blocks,
            "tools": loop.calls,
            "rounds": loop.rounds,
            "tokens_in": loop.tokens_in,
            "tokens_out": loop.tokens_out,
            "took_ms": took,
            "limit": limit,
            "limit_at": limit_at,
        }

    try:
        answer: Conversed | None = None
        first = 0
        if loop.pending:  # a turn that waited: the round it waited in first
            async for event in _answer_calls(ctx, begun, loop, started):
                yield event
            first = loop.round + 1
        for round_ in range(first, max_steps):
            if loop.waits is not None or len(loop.calls) >= max_steps:
                break
            if await _stopped(ctx, begun.turn_id):
                state = TurnState.STOPPED
                break
            thinking = time.perf_counter()
            answer = await _llm_step(begun, loop.messages, specs, max_tokens)
            loop.rounds.append(_thought(begun, started, thinking, round_, answer))
            await _progress(ctx, begun, loop.calls, loop.rounds)
            loop.tokens_in, loop.tokens_out = loop.tokens_in + answer.tokens_in, loop.tokens_out + answer.tokens_out
            if not answer.tool_calls:
                break
            if begun.max_run_tokens and loop.tokens_in + loop.tokens_out >= begun.max_run_tokens:
                answer = None  # the run's tokens are spent: answer with what was read
                limit, limit_at = TurnLimit.TOKENS, begun.max_run_tokens
                break
            loop.messages.append(Message(role="assistant", text=answer.text, tool_calls=answer.tool_calls))
            room = max_steps - len(loop.calls)
            # past the limit: not run, but every call the LLM asked for needs its answer
            loop.messages += [Message(role="tool", tool_call_id=c.id, text=NOT_RUN) for c in answer.tool_calls[room:]]
            loop.round, loop.answer, loop.pending = round_, answer, list(answer.tool_calls[:room])
            async for event in _answer_calls(ctx, begun, loop, started):
                yield event
            answer = None
        if loop.waits is not None:
            loop.took_ms = (time.perf_counter() - started) * 1000
            kept = SecretBox(ctx.settings.encryption_key).encrypt({"loop": loop.model_dump_json()})
            await _settle(ctx, begun, TurnState.WAITING, **totals(), resume=kept)
            yield Event(event="request", data=loop.waits)
            yield Event(event="done", data={"n": begun.n, "state": TurnState.WAITING.value, **totals()})
            return
        if state is not TurnState.STOPPED:
            if answer is None:  # the steps ran out on tool calls: answer with what was read
                limit, limit_at = (limit, limit_at) if limit else (TurnLimit.STEPS, max_steps)
                thinking = time.perf_counter()
                answer = await _llm_step(begun, [*loop.messages, _out_of(limit)], [], max_tokens)
                loop.rounds.append(_thought(begun, started, thinking, len(loop.rounds), answer))
                loop.tokens_in, loop.tokens_out = loop.tokens_in + answer.tokens_in, loop.tokens_out + answer.tokens_out
            text, flagged = begun.gate.stand_ins.swap_back(answer.text)  # after the full answer, never mid-stream
            if flagged:
                log.warning("stand_ins_flagged", session=str(begun.session_id), turn=begun.n, tokens=flagged)
            loop.blocks.append({"kind": "text", "text": text})
            state = TurnState.ANSWERED
        if loop.hidden:  # the engine's, never the LLM's: what this turn could not use, first
            loop.blocks.insert(0, _hidden_block(begun, loop.hidden))
        for block in loop.blocks:
            yield Event(event="block", data=block)
        await _settle(ctx, begun, state, **totals(), resume=None)
        yield Event(event="done", data={"n": begun.n, "state": state.value, **totals()})
    except InvanaError as error:
        await _settle(ctx, begun, TurnState.FAILED, **totals(), resume=None)
        yield Event(event="error", data={"code": error.code, "detail": error.detail, **error.extra})
    except Exception:  # a bug: the turn failed, and the stream says so before it ends, never as a stop
        log.exception("turn_failed", session=str(begun.session_id), turn=begun.n)
        await _settle(ctx, begun, TurnState.FAILED, **totals(), resume=None)
        request_id = structlog.contextvars.get_contextvars().get("request_id")
        detail = {"code": InvanaError.code, "detail": "An unexpected error occurred."}
        yield Event(event="error", data={**detail, **({"request_id": request_id} if request_id else {})})
    except BaseException:
        with anyio.CancelScope(shield=True):  # the client went away: its stream is cancelled, the save must not be
            await _settle(ctx, begun, TurnState.STOPPED, **totals(), resume=None)
        raise
