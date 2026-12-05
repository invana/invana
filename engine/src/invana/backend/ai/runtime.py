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
"""

import json
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine
from dataclasses import dataclass, field, replace
from typing import Any, Literal

import anyio
from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai import file_tools, mcp_tools
from invana.backend.ai.agents import Agent, assistant_of
from invana.backend.ai.errors import AssistantBoardConversation, AssistantBusy, AssistantLlmNoTools, AssistantNoLlm
from invana.backend.ai.preferences import turn_limits
from invana.backend.ai.prompt import board_text, context_text, history, system_prompt
from invana.backend.ai.sessions import Session, Turn, TurnLimit, TurnState, conversation, own_session
from invana.backend.ai.tools import TOOLS, ToolResult, ToolRun, read_global_model, run_tool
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
from invana.backend.core.errors import InvanaError, SourceUnavailable
from invana.backend.core.logging import get_logger
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.compiled import Reach
from invana.backend.policies.errors import FieldRefused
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
    graph: Graph


class Event(BaseModel):
    """One event of a turn, as it streams."""

    event: Literal["step", "block", "done", "error"]
    data: dict[str, Any]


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
    database: str | None = None  # the Graph's connection, as the steps that reach it name it
    offset_ms: float = 0.0  # how long after the conversation's first turn began this turn began
    max_steps: int | None = None  # the agent's own limits; null: the person's
    max_tokens: int | None = None
    max_run_tokens: int | None = None
    fallback: Callable[[], Awaitable[tuple[Guarded, Connection, str]]] | None = None  # the agent's, opened when needed
    mcp: dict[str, mcp_tools.McpOffer] = field(default_factory=dict)  # the MCP tools its job names, by LLM name
    files: dict[str, file_tools.FileOffer] = field(default_factory=dict)  # the file tools its job's paths give


async def begin(
    ctx: Context, session_id: uuid.UUID, question: str, context: list[dict[str, Any]], page: str | None
) -> Begun:
    """Refuse what can be refused, then save the turn as running and build what the LLM is sent."""
    async with ctx.database.session() as session:
        row = await own_session(session, ctx.graph, ctx.principal, session_id)
        running = await session.scalar(select(Turn.n).where(Turn.session_id == row.id, Turn.state == TurnState.RUNNING))
        if running is not None:
            raise AssistantBusy(f"Turn {running} is still running; stop it or wait for its answer.")
        await _hold_to_board(session, row, context)
        if row.agent_id is None:  # a conversation from before agents: the person's Assistant runs it
            row.agent_id = (await assistant_of(session, ctx.principal.user_id)).id
        agent_id = row.agent_id
        agent = await session.get(Agent, agent_id)
        if row.connection_id is None:
            raise AssistantNoLlm("This session's LLM provider is gone; start a new session.")
        connection = await get_connection(session, row.connection_id, ctx.principal.user_id)
        provider = await ctx.pool.guarded(connection, ctx.principal, ctx.record)
        provider.access.require_llm(row.llm)
        before = [
            {"question": t.question, "blocks": t.blocks}
            for t in await conversation(session, row)  # a fork reads its parent's turns first
            if t.state == TurnState.ANSWERED
        ]
        last = await session.scalar(select(func.max(Turn.n)).where(Turn.session_id == row.id))
        n = (last or row.forked_at_turn or 0) + 1
        since_first = await session.scalar(
            select(func.extract("epoch", func.now() - func.min(Turn.created_at))).where(Turn.session_id == row.id)
        )
        turn = Turn(session_id=row.id, n=n, question=question, context=context)
        session.add(turn)
        if not row.title:
            row.title = question.strip()[:TITLE_CHARS]
        await session.flush()
        turn_id, llm = turn.id, row.llm
        opened = await _open_board(session, ctx, context)
        if (chip := _uuid(next((c.get("ref") for c in context if c.get("kind") == "board"), None))) is not None:
            await link_session(session, ctx.principal, ctx.graph, chip, session_id)  # a board with no conversation yet
        reached = await session.get(Connection, ctx.graph.connection_id)
    gate = Gateway(
        ctx.database,
        SecretBox(ctx.settings.encryption_key),
        ctx.settings.encryption_key,
        user_id=ctx.principal.user_id,
        agent_id=agent_id,
        graph=ctx.graph,
        session_id=session_id,
        turn_n=n,
        board_id=_uuid(next((c.get("ref") for c in context if c.get("kind") == "board"), None)),
    )
    await gate.begin()
    reach = await gate.reach(connection)
    carried: dict[str, Level] = {}
    overview = await read_global_model(replace(_tools(ctx), reach=reach, gate=gate, carried=carried), {})
    asked = "\n".join(filter(None, [context_text(context), opened, question]))
    messages = [
        Message(
            role="system",
            text=_with_instructions(system_prompt(ctx.graph.name, json.loads(overview.text), page), agent),
        ),
        *(m.model_copy(update={"text": gate.stand_ins.swap_out(m.text)}) for m in history(before)),
        Message(role="user", text=gate.stand_ins.swap_out(asked)),  # a value the session holds goes as its stand-in
    ]
    offset_ms = float(since_first or 0) * 1000
    return Begun(
        session_id,
        turn_id,
        n,
        llm,
        provider,
        messages,
        context,
        connection,
        gate,
        reach,
        carried,
        reached.name if reached else None,
        offset_ms,
        agent.max_steps if agent else None,
        agent.max_tokens if agent else None,
        agent.max_run_tokens if agent else None,
        _fallback_of(ctx, agent),
        await mcp_tools.offered(ctx.pool, ctx.principal, ctx.record, reach),
        await file_tools.offered(ctx.pool, ctx.principal, ctx.record, reach),
    )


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


def _with_instructions(prompt: str, agent: Agent | None) -> str:
    """Invana's rules and the Graph first, then the agent's own instructions: nothing in them lifts a policy."""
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
    if not ref:
        return ""
    try:
        return board_text(await get_board(session, ctx.graph, ctx.principal, uuid.UUID(str(ref))))
    except ValueError, BoardNotFound:
        return ""  # a chip of a board gone or not the person's


def _tools(ctx: Context, begun: Begun | None = None) -> ToolRun:
    if begun is None:
        return ToolRun(ctx.database, ctx.pool, ctx.principal, ctx.settings, ctx.record, ctx.graph.id)
    return ToolRun(
        ctx.database,
        ctx.pool,
        ctx.principal,
        ctx.settings,
        ctx.record,
        ctx.graph.id,
        begun.session_id,
        begun.turn_id,
        begun.context,
        reach=begun.reach,
        gate=begun.gate,
        carried=begun.carried,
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
                    side="cap",
                    policy=reach.cap.name if reach.cap else None,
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
    )
    began = time.perf_counter()
    try:
        answer = await _in(begun, None, _converse(begun.provider, begun.llm, messages, tools, max_tokens))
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
    offer: mcp_tools.McpOffer | file_tools.FileOffer | None = None,
) -> dict[str, Any]:
    """One tool call as the turn keeps it: what went in, how it ran, what came back and what the LLM saw."""
    tool = TOOLS.get(call.name)
    writes = offer.writes if offer else bool(tool and tool.writes)
    store = offer.stores.get(str(call.arguments.get("store"))) if isinstance(offer, file_tools.FileOffer) else None
    server = offer.connection if isinstance(offer, mcp_tools.McpOffer) else None
    policy = (
        f"an MCP tool on {server.name}: its job names it"
        if server
        else "a file its job gives the path to; the person can undo a write"
        if isinstance(offer, file_tools.FileOffer)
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
    ctx: Context, begun: Begun, call: ToolCall, offer: mcp_tools.McpOffer | file_tools.FileOffer | None
) -> ToolResult:
    """Run one tool call: an MCP tool its job names or a file tool, through the gateway, else one of Invana's own."""
    if isinstance(offer, mcp_tools.McpOffer):
        return ToolResult(await mcp_tools.call(begun.gate, ctx.pool, ctx.principal, ctx.record, offer, call.arguments))
    if isinstance(offer, file_tools.FileOffer):
        text = await file_tools.call(
            begun.gate, ctx.pool, ctx.principal, ctx.record, begun.reach, begun.destination, offer, call.arguments
        )
        return ToolResult(text)
    return await run_tool(_tools(ctx, begun), call.name, call.arguments)


async def _stopped(ctx: Context, turn_id: uuid.UUID) -> bool:
    async with ctx.database.session() as session:
        return await session.scalar(select(Turn.state).where(Turn.id == turn_id)) is TurnState.STOPPED


async def _progress(ctx: Context, begun: Begun, calls: list[dict[str, Any]], rounds: list[dict[str, Any]]) -> None:
    """Save the calls and rounds so far, so a trace opened while the turn runs shows what has happened."""
    async with ctx.database.session() as session:
        await session.execute(update(Turn).where(Turn.id == begun.turn_id).values(tools=calls, rounds=rounds))


async def _settle(ctx: Context, begun: Begun, state: TurnState, **values: Any) -> None:
    """Save what the turn did; its state only while it runs, so a stop is never overwritten."""
    async with ctx.database.session() as session:
        await session.execute(update(Turn).where(Turn.id == begun.turn_id).values(**values))
        await session.execute(
            update(Turn).where(Turn.id == begun.turn_id, Turn.state == TurnState.RUNNING).values(state=state)
        )
        await session.execute(update(Session).where(Session.id == begun.session_id).values(updated_at=func.now()))


async def _tool_step(
    ctx: Context,
    begun: Begun,
    call: ToolCall,
    answer: Conversed,
    round_: int,
    started: float,
    n: int,
    blocks: list[dict[str, Any]],
) -> tuple[dict[str, Any], str]:
    """Run the ``n``-th tool call of the turn: its step as the turn keeps it, and the text the LLM is answered with.
    A refusal or a failure is the answer, so the run carries on; the call's blocks join ``blocks``."""
    began = time.perf_counter()
    result: ToolResult | None = None
    offer = begun.mcp.get(call.name) or begun.files.get(call.name)
    try:
        result = await _in(begun, n, _call(ctx, begun, call, offer))
        outcome, text = "ok", result.text
        blocks.extend(result.blocks)
    except InvanaError as error:
        outcome, text = error.code, f"{error.code}: {error.detail}"
    since = begun.offset_ms + (began - started) * 1000
    return _step(call, answer, outcome, text, began, since, round_, result, begun.database, offer), text


NOT_RUN = "not run: this turn has used all its tool calls."


def _out_of(limit: TurnLimit) -> Message:
    """What the last converse is told once the turn is at its limit: answer now, with what it has."""
    spent = "used all its tool calls" if limit is TurnLimit.STEPS else "spent its tokens"
    return Message(
        role="user",
        text=f"This turn has {spent}, so no more tools can be called. Answer now with what you have, and say "
        "plainly what you could not finish.",
    )


async def run(ctx: Context, begun: Begun) -> AsyncIterator[Event]:  # noqa: PLR0915 - one loop, one place for its state
    """The turn's loop, as events; the turn is saved as answered, stopped or failed when it ends."""
    started = time.perf_counter()
    specs = [t.spec for t in (*TOOLS.values(), *begun.mcp.values(), *begun.files.values())]
    messages = list(begun.messages)
    blocks: list[dict[str, Any]] = []
    calls: list[dict[str, Any]] = []
    rounds: list[dict[str, Any]] = []
    tokens_in = tokens_out = 0
    async with ctx.database.session() as session:
        max_tokens, max_steps = await turn_limits(session, ctx.principal.user_id, ctx.settings)
    max_tokens, max_steps = begun.max_tokens or max_tokens, begun.max_steps or max_steps
    state = TurnState.FAILED
    limit: TurnLimit | None = None
    limit_at: int | None = None

    def totals() -> dict[str, Any]:
        took = (time.perf_counter() - started) * 1000
        return {
            "blocks": blocks,
            "tools": calls,
            "rounds": rounds,
            "tokens_in": tokens_in,
            "tokens_out": tokens_out,
            "took_ms": took,
            "limit": limit,
            "limit_at": limit_at,
        }

    try:
        answer: Conversed | None = None
        for round_ in range(max_steps):
            if await _stopped(ctx, begun.turn_id):
                state = TurnState.STOPPED
                break
            thinking = time.perf_counter()
            answer = await _llm_step(begun, messages, specs, max_tokens)
            rounds.append(_thought(begun, started, thinking, round_, answer))
            await _progress(ctx, begun, calls, rounds)
            tokens_in, tokens_out = tokens_in + answer.tokens_in, tokens_out + answer.tokens_out
            if not answer.tool_calls:
                break
            if begun.max_run_tokens and tokens_in + tokens_out >= begun.max_run_tokens:
                answer = None  # the run's tokens are spent: answer with what was read
                limit, limit_at = TurnLimit.TOKENS, begun.max_run_tokens
                break
            messages.append(Message(role="assistant", text=answer.text, tool_calls=answer.tool_calls))
            room = max_steps - len(calls)
            for call in answer.tool_calls[:room]:
                entry, text = await _tool_step(ctx, begun, call, answer, round_, started, len(calls) + 1, blocks)
                calls.append(entry)
                await _progress(ctx, begun, calls, rounds)
                yield Event(event="step", data=entry)
                messages.append(Message(role="tool", tool_call_id=call.id, text=text))
            # past the limit: not run, but every call the LLM asked for needs its answer
            messages += [Message(role="tool", tool_call_id=c.id, text=NOT_RUN) for c in answer.tool_calls[room:]]
            answer = None
            if len(calls) >= max_steps:
                break
        if state is not TurnState.STOPPED:
            if answer is None:  # the steps ran out on tool calls: answer with what was read
                limit, limit_at = (limit, limit_at) if limit else (TurnLimit.STEPS, max_steps)
                thinking = time.perf_counter()
                answer = await _llm_step(begun, [*messages, _out_of(limit)], [], max_tokens)
                rounds.append(_thought(begun, started, thinking, len(rounds), answer))
                tokens_in, tokens_out = tokens_in + answer.tokens_in, tokens_out + answer.tokens_out
            text, flagged = begun.gate.stand_ins.swap_back(answer.text)  # after the full answer, never mid-stream
            if flagged:
                log.warning("stand_ins_flagged", session=str(begun.session_id), turn=begun.n, tokens=flagged)
            blocks.append({"kind": "text", "text": text})
            state = TurnState.ANSWERED
        for block in blocks:
            yield Event(event="block", data=block)
        await _settle(ctx, begun, state, **totals())
        yield Event(event="done", data={"n": begun.n, "state": state.value, **totals()})
    except InvanaError as error:
        await _settle(ctx, begun, TurnState.FAILED, **totals())
        yield Event(event="error", data={"code": error.code, "detail": error.detail})
    except BaseException:
        with anyio.CancelScope(shield=True):  # the client went away: its stream is cancelled, the save must not be
            await _settle(ctx, begun, TurnState.STOPPED, **totals())
        raise
