"""MCP tool calls: a run's agent calls the tools its job names on the person's MCP servers, through the gateway.

A run offers every tool its job names, whatever its mode, so one the job denies is a refusal the person reads in
Activity, not a tool the LLM never saw. Each call takes ``call()``'s checks (``registry.checked``: the tool's switch
in Settings, its mode in the job, a cap on the server, a request under ``ask``), is written as a ``tool`` step, run,
and its answer cut to ``ANSWER_CHARS`` goes back to the LLM::

    offers = await offered(pool, principal, record, reach)          # llm name → McpOffer
    specs = [o.spec for o in offers.values()]                       # beside Invana's own tools
    text = await call(run, offers[name], arguments)                 # run: the turn's ToolRun

The arguments go as the LLM wrote them, but a stand-in whose field is Readable at the server goes as its real value.
The step keeps them as they left, with each field they carry and the level it went at: a field a stand-in names, and
one whose Readable value the LLM was sent in this conversation and wrote itself. The answer is not Invana's data, so no
policy applies to it.
"""

import asyncio
import hashlib
import json
import re
import time
import uuid
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

from invana.backend.access.identity.models import Principal
from invana.backend.ai.tools import registry
from invana.backend.ai.tools.registry import ToolRun
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.guard import CallRecord
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.base import ToolSpec
from invana.backend.connectors.sources.tools.base import ToolConnector
from invana.backend.connectors.tools import Kind
from invana.backend.core.errors import InvanaError, NotFound, PermissionDenied, SourceRefused, SourceUnavailable
from invana.backend.core.logging import get_logger
from invana.backend.policies.compiled import Reach
from invana.backend.policies.errors import LogUnavailable, ToolDenied
from invana.backend.policies.gateway import Gateway
from invana.backend.policies.models import Level, StepKind, StepState

log = get_logger(__name__)

ANSWER_CHARS = 20_000
CALL_SECONDS = 30
NAME_CHARS = 64  # the LLM APIs take [a-zA-Z0-9_-]{1,64}
_UNSAFE = re.compile(r"[^a-z0-9_-]")


@dataclass(frozen=True)
class McpOffer:
    """One MCP tool as the LLM is offered it: the server, the tool's own name, its verb and whether it warns it is
    destructive."""

    spec: ToolSpec
    connection: Connection
    tool: str
    verb: Kind
    destructive: bool

    @property
    def writes(self) -> bool:
        """Whether calling it changes things."""
        return self.verb is not Kind.READ


def llm_name(server: str, tool: str) -> str:
    """``<server>__<tool>`` as the LLM APIs take it: lower-cased, every other character ``_``; a longer name keeps
    its first 55 characters and an 8-character hash."""
    name = _UNSAFE.sub("_", f"{server}__{tool}".lower())
    if len(name) <= NAME_CHARS:
        return name
    return f"{name[:55]}_{hashlib.sha1(name.encode()).hexdigest()[:8]}"


async def offered(
    pool: ConnectorPool, principal: Principal, record: CallRecord | None, reach: Reach
) -> dict[str, McpOffer]:
    """Every tool the job names on the person's MCP servers, whatever its mode, that the server still lists; a server
    that can't be listed offers none."""
    found: dict[str, McpOffer] = {}
    if reach.job is None:
        return found
    async with pool.database.session() as session:
        servers = [await session.get(Connection, c) for c in reach.job.tools if c is not None]  # None: Invana's own
    for server in servers:
        if server is None or server.owner_id != principal.user_id:
            continue
        try:
            guarded = await pool.guarded(server, principal, record)
            if not isinstance(guarded.connector, ToolConnector):
                continue
            listed = {t.name: t for t in await guarded.tools()}
        except InvanaError, OSError:
            log.warning("mcp_tools_not_listed", server=str(server.id))
            continue
        for name in sorted(reach.job.tools.get(server.id, {})):
            tool = listed.get(name)
            if tool is None:
                continue
            spec = ToolSpec(
                name=llm_name(server.name, name),
                description=f"{tool.title} ({server.name}): {tool.description}",
                input_schema=tool.input_schema or {"type": "object", "properties": {}},
            )
            found[spec.name] = McpOffer(spec, server, name, tool.kind, tool.destructive)
    return found


def _answer(content: list[Any]) -> str:
    text = "\n".join(c.text if c.type == "text" else json.dumps(c.data, ensure_ascii=False) for c in content)
    if len(text) > ANSWER_CHARS:
        return json.dumps({"answer": text[:ANSWER_CHARS], "truncated": True}, ensure_ascii=False)
    return text


def _readable(reach: Reach, target: str) -> bool:
    """Whether the field ``target`` is Readable at the server: by the job and its cap both."""
    type_name, prop = target.rsplit(".", 1)
    return reach.field(type_name, prop).level is Level.READABLE


def _strings(value: Any, *, name: bool = False) -> Iterator[tuple[str, bool]]:
    """Every string and number in ``value`` as text, with whether it is a name in an object rather than a value."""
    if isinstance(value, str):
        yield value, name
    elif isinstance(value, int | float) and not isinstance(value, bool):
        yield str(value), name
    elif isinstance(value, list):
        for v in value:
            yield from _strings(v)
    elif isinstance(value, dict):
        for k, v in value.items():
            yield from _strings(k, name=True)
            yield from _strings(v)


def _carried(
    gate: Gateway, reach: Reach, arguments: dict[str, Any], declared: set[str]
) -> tuple[dict[str, Level], dict[str, int]]:
    """The fields ``arguments`` carry to the server: Readable when a real value goes, a stand-in's or one the LLM was
    sent and wrote itself, with a stand-in inside it or not; else Masked, with how many stand-ins each goes as. A
    stand-in in a name always goes as it is. ``declared``: the arguments the tool itself names, whose names are never
    a value."""
    names = (name for name in arguments if name not in declared)
    texts = [*_strings(list(arguments.values())), *((name, True) for name in names)]
    real: set[str] = set()
    masked: dict[str, set[str]] = {}
    for text, is_name in texts:
        for token in gate.stand_ins.known_in(text):
            target = gate.stand_ins.targets[token]
            if not is_name and _readable(reach, target):
                real.add(target)
            else:
                masked.setdefault(target, set()).add(token)
        for target, tokens in gate.read_in(text, lambda t: _readable(reach, t)).items():
            if tokens:
                masked.setdefault(target, set()).update(tokens)
            else:
                real.add(target)
    fields = dict.fromkeys(masked, Level.MASKED) | dict.fromkeys(real, Level.READABLE)
    return fields, {target: len(tokens) for target, tokens in masked.items()}


def _values_in(gate: Gateway, reach: Reach, value: Any) -> Any:
    """``value`` with each stand-in whose field is Readable at the server swapped for its real value; every other
    stand-in, and any in a name, goes as it is. Names are recorded unencrypted, so they never take a value."""
    if isinstance(value, str):
        return gate.stand_ins.swap_in(value, lambda target: _readable(reach, target))
    if isinstance(value, list):
        return [_values_in(gate, reach, v) for v in value]
    if isinstance(value, dict):
        return {k: _values_in(gate, reach, v) for k, v in value.items()}
    return value


async def call(run: ToolRun, offer: McpOffer, arguments: dict[str, Any], *, step: uuid.UUID | None = None) -> str:
    """Check, write, run and settle one MCP tool call; the answer for the LLM. A refusal or a failure raises, its
    message the LLM's answer, and ``ask`` raises ``Waits``. ``step``: the open step of a request the person approved,
    which runs without the mode checks. One the connection's guard refuses, such as a tool switched off since it was
    approved, is a refused step that carried nothing."""
    gate = run.gate
    assert gate is not None
    server, sent = offer.connection, json.dumps(arguments, ensure_ascii=False)
    target = f"{server.name}.{offer.tool}"
    if step is None:
        await registry.checked(
            run, offer.tool, arguments, server=server, verb=offer.verb.value, destructive=offer.destructive
        )
        step = await gate.open(StepKind.TOOL, server, offer.tool, sent=sent)
    reach = await gate.reach(server)
    leaving = _values_in(gate, reach, arguments)
    fields, stand_ins = _carried(gate, reach, arguments, set(offer.spec.input_schema.get("properties", {})))
    began, let_through = time.perf_counter(), False

    async def before() -> None:
        """Write what the call carries, once the guard has let it through."""
        nonlocal let_through
        let_through = True
        if fields:
            await gate.carry(step, server, fields, stand_ins, json.dumps(leaving, ensure_ascii=False))

    try:
        guarded = await run.pool.guarded(server, run.principal, run.record)
        result = await asyncio.wait_for(guarded.call(offer.tool, leaving, before=before), CALL_SECONDS)
    except LogUnavailable as error:
        await gate.settle(step, StepState.REFUSED, refused=error)
        raise
    except (PermissionDenied, NotFound) as error:
        took = (time.perf_counter() - began) * 1000
        if let_through:
            await gate.settle(step, StepState.FAILED, took_ms=took)
            raise
        # off in Settings since it was approved, or a tool the server no longer offers
        settings = {"side": "settings", "connection_id": server.id, "tab": "tools"}
        refused = ToolDenied(error.detail, target=target, **(settings if isinstance(error, PermissionDenied) else {}))
        await gate.settle(step, StepState.REFUSED, took_ms=took, refused=refused)
        raise refused from error
    except TimeoutError:
        took = (time.perf_counter() - began) * 1000
        await gate.settle(step, StepState.FAILED, took_ms=took, unsent=not let_through)
        raise SourceUnavailable(f"{target} gave no answer in {CALL_SECONDS} seconds.") from None
    except BaseException:
        took = (time.perf_counter() - began) * 1000
        await gate.settle(step, StepState.FAILED, took_ms=took, unsent=not let_through)
        raise
    took = (time.perf_counter() - began) * 1000
    if result.is_error:
        await gate.settle(step, StepState.FAILED, took_ms=took)
        raise SourceRefused(f"{target} answered with an error: {_answer(result.content)[:2_000]}")
    await gate.settle(step, StepState.SENT, took_ms=took)
    return _answer(result.content)
