"""The tool registry: every tool an agent may call, by name, and ``call()``, the one way to run one.

A tool is an async function of a ``ToolRun`` and its arguments, a Pydantic model, registered with ``@tool`` under a
skill, the named bundle an agent is offered. The JSON Schema the LLM is offered is made from the model and
flattened (no ``$defs``, no ``anyOf``) so every LLM provider takes it::

    GRAPH_READ = skill("graph.read")

    class ReadModel(BaseModel):
        model: Text

    @tool("read_model", GRAPH_READ, "One model's node and edge types with their properties.")
    async def read_model(run: ToolRun, args: ReadModel) -> ToolResult: ...

    run = ToolRun(..., skills=frozenset({"graph.read"}))   # an agent is offered the tools of its skills
    specs = offered(run)                                   # name → ToolSpec, as the LLM is offered them
    result = await call(run, "read_model", {"model": "AirRoutes"})
    result.text     # for the LLM
    result.blocks   # for the person

``call()`` holds every check, in order: the tool is offered, its arguments fit, then its mode (``checked``): off in
Settings or ``deny`` in the job is refused ``access.tool_denied``; ``ask`` from an outside caller goes to the run's
``asked`` handler (Invana's, ``refuse_ask``, refuses it ``access.tool_ask``), and from the assistant saves a request and
raises ``Waits``, so the turn waits for its person (``requests``). A tool the person approved runs as saved
(``approved``). Every call that runs is a ``tool`` step of the run, so an allowed call is in Agents' Runs as an
approved one is. An MCP tool's call takes the same checks.

A tool that reads a Graph takes ``OnGraph`` arguments: on a session with no Graph (Access, Agents) its ``graph``
argument names one, and ``graph_of`` reads on it. A proposal **kind** (``kind``) is a step ``propose`` may write: its
skill, its arguments, its check and its accept function; ``propose`` is offered to an agent holding a skill with
kinds. A built-in assistant (``builtin``) is a product's agent every person has: its skills, its rules file and what
its prompt starts with.

Invana's own tools register when ``invana.backend.ai.tools`` is imported; a package adds its own through the
``invana.tools`` entry point, imported at start by ``load_packages`` after Invana's. A name two tools, two skills, two
kinds or two built-ins claim fails the engine at start, naming the package that holds it and the one that claims it
again. A tool marked ``exposed`` may be called by an outside client
(MCP).
"""

import inspect
import json
import time
import uuid
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from importlib.metadata import EntryPoint, entry_points
from pathlib import Path
from typing import TYPE_CHECKING, Annotated, Any, Literal, get_type_hints

from pydantic import BaseModel, BeforeValidator, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.ai.tools import requests
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.guard import CallRecord
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.llm.base import ToolSpec
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph, get_graph
from invana.backend.ontology.queryplan.ir import Filter
from invana.backend.policies.compiled import Reach
from invana.backend.policies.errors import AccessHidden, FieldRefused, NoCap, Refused, ToolAsk, ToolDenied
from invana.backend.policies.gateway import Gateway
from invana.backend.policies.models import Level, Mode, StepKind, StepState

if TYPE_CHECKING:
    from invana.backend.ai.proposals import ProposalStep, Proposing, Written
    from invana.backend.ai.runtime import Context

ENTRY_POINTS = "invana.tools"

# A string argument; a number or a flag the LLM sends for one is read as its text.
Text = Annotated[str, BeforeValidator(lambda v: v if isinstance(v, str) else str(v))]


class ToolNameTaken(Exception):
    """Two tools, two skills, two kinds or two built-ins claim one name: the engine does not start."""


@dataclass(frozen=True)
class Skill:
    """A named bundle of tools; an agent is offered the tools of its skills, and ``propose`` with its kinds."""

    name: str
    title: str


class SkillTool(BaseModel):
    """One tool of a skill: its verb and what the LLM is told it is for."""

    name: str
    verb: Literal["read", "write"]  # write: it proposes or lays out something
    description: str


class SkillOut(BaseModel):
    """A skill as an agent's Skills tab lists it: its tools, each with its verb and description, and the proposal kinds
    it may write."""

    name: str
    title: str
    tools: list[SkillTool]
    kinds: list[str]


@dataclass(frozen=True)
class Stores:
    """The person's file stores the job gives a path on, by name: to list and read, and to write."""

    read: dict[str, Connection] = field(default_factory=dict)
    write: dict[str, Connection] = field(default_factory=dict)


type AskHandler = Callable[[ToolRun, str, Connection | None, str], Awaitable[None]]


async def refuse_ask(run: ToolRun, name: str, server: Connection | None, sent: str) -> None:
    """An outside caller's call of ``name`` (``server``'s, or one of Invana's own) under ``ask``, with the arguments
    ``sent``: no one can be asked, so it is a refused step, ``access.tool_ask``.

    Invana's ``AskHandler``; a handler returns to let the call run, or raises to refuse it.
    """
    assert run.gate is not None
    target = f"{server.name}.{name}" if server else name
    unasked = ToolAsk(f"{target} asks its person at each call, and no one can be asked here.", side="job")
    await run.gate.refuse(StepKind.TOOL, server, name, unasked, sent)


@dataclass
class ToolRun:
    """Who a tool runs as, and what it reaches."""

    database: Database
    pool: ConnectorPool
    principal: Principal
    settings: Settings
    record: CallRecord | None
    graph_id: uuid.UUID | None = None  # the session's Graph; none for a run on no Graph
    session_id: uuid.UUID | None = None  # the turn a proposal belongs to; propose needs both
    turn_id: uuid.UUID | None = None
    context: list[dict[str, Any]] = field(default_factory=list)  # the turn's chips: {kind, ref, label}
    reach: Reach | None = None  # what the LLM may get; None outside a turn, where nothing is sent
    gate: Gateway | None = None  # the turn's gateway, for the queries a tool runs
    carried: dict[str, Level] = field(default_factory=dict)  # Model.Type.field → the level the LLM got it at
    destination: Connection | None = None  # the LLM the turn sends to; a file read is checked against its cap
    stores: Stores = field(default_factory=Stores)
    skills: frozenset[str] = frozenset()  # the agent's skills: it is offered their tools
    agent_id: uuid.UUID | None = None  # the agent; a proposal never targets it or its job
    caller: Literal["assistant", "external"] = "assistant"  # a conversation or Run it; external: an outside client
    asked: AskHandler | None = None  # what an outside caller's ``ask`` comes to; None: refused ``access.tool_ask``
    hidden: list[dict[str, Any]] = field(default_factory=list)  # what the turn's reads hid: {model, type?, side, …}

    async def hide(self, tool: str, model: str, type_name: str | None = None, prop: str | None = None) -> None:
        """Record that ``tool`` hit ``model`` (or its type ``type_name``, by its property ``prop``) and the job or the
        cap keeps it from the LLM: once in ``hidden``, and as a refused step, ``access.hidden``, for the person. The
        LLM still reads it as not found; nothing is recorded outside a turn."""
        connection = self.destination.name if self.destination else None
        item = self.reach.hidden(model, type_name, prop, connection=connection) if self.reach else None
        if item is None or any(h["model"] == model and h.get("type") == type_name for h in self.hidden):
            return
        self.hidden.append(item)
        if self.gate is not None:
            target = f"{model}.{type_name}" if type_name else model
            refused = AccessHidden(
                f"{target} was hidden from the LLM by {item['policy'] or 'no policy'} ({item['side']}).",
                side=item["side"],
                policy_id=uuid.UUID(item["policy_id"]) if "policy_id" in item else None,
                policy=item["policy"],
                target=target,
            )
            await self.gate.record_refusal(StepKind.TOOL, None, tool, refused, via=self.destination)

    def sees_model(self, model: str) -> bool:
        """Whether the LLM may know ``model`` is there: both the job and the cap cover it."""
        if self.reach is None:
            return True
        views = [self.reach.job_view, self.reach.cap_view]
        return all(v is not None and model in v.models for v in views)

    def knows(self, model: str, type_name: str, prop: str) -> bool:
        """Whether the LLM may know ``prop`` of ``model.type_name``, without counting it as carried."""
        return self.reach is None or not self.reach.field(f"{model}.{type_name}", prop).level.unnamed

    async def within(self, tool: str, model: str, type_name: str) -> list[Filter] | None:
        """The Which records filters of the job and the cap for ``model.type_name``, every one holding; None: all.
        A filter on a field Sealed for this agent refuses ``tool``'s read ``access.field``: which records it keeps
        would tell the field."""
        if self.reach is None:
            return None
        found = [
            Filter(**f)
            for view in (self.reach.job_view, self.reach.cap_view)
            if view is not None
            for f in view.records.get(f"{model}.{type_name}", [])
        ]
        for f in found:
            level = self.reach.field(f"{model}.{type_name}", f.property)
            if level.level is Level.SEALED:
                target = f"{model}.{type_name}.{f.property}"
                refused = FieldRefused(
                    f"Which records keeps {model}.{type_name} to its {f.property}, which is Sealed for this agent.",
                    **self.reach.blame("cap" if level.limited_by == "cap" else "job"),
                    target=target,
                )
                if self.gate is None:
                    raise refused
                await self.gate.refuse(StepKind.QUERY, None, tool, refused, target)
        return found or None

    def sees(self, model: str, type_name: str, prop: str) -> bool:
        """Whether the LLM may know ``prop`` of ``model.type_name``; what it may is counted as carried."""
        if self.reach is None:
            return True
        level = self.reach.field(f"{model}.{type_name}", prop).level
        if level.unnamed:
            return False
        self.carried[f"{model}.{type_name}.{prop}"] = level
        return True


@dataclass
class ToolResult:
    """What a tool answers: text for the LLM, blocks for the person.

    ``result`` is the tool's own words for what it came to (``12 match``), shown at the end of its step's row;
    ``rows`` the records it counted; ``connection`` the Graph's connection when it reached the database.
    """

    text: str
    blocks: list[dict[str, Any]] = field(default_factory=list)
    result: str = ""
    rows: int = 0
    connection: bool = False


def as_json(value: Any) -> str:
    """``value`` as the text a tool answers the LLM."""
    return json.dumps(value, ensure_ascii=False, default=str)


class OnGraph(BaseModel):  # the arguments of a tool that reads a Graph: graph names it when the session has none
    graph: Text | None = Field(default=None, description="The Graph's name; list_graphs names them.")


async def graph_of(session: AsyncSession, run: ToolRun, name: str | None = None) -> Graph:
    """The run's Graph: the session's, else the person's Graph ``name``, which the turn's gateway then reads on.

    Not found when the session's Graph is gone or no Graph is named ``name``.
    """
    if run.graph_id is not None:
        graph = await session.get(Graph, run.graph_id)
        if graph is None:
            raise NotFound("The Graph is gone.")
        return graph
    if not name:
        raise ValidationFailed("This conversation has no Graph: name one as graph; list_graphs names them.")
    graph = await get_graph(session, name, run.principal.user_id)
    if run.gate is not None:
        run.gate.on(graph)
        run.reach = await run.gate.reach(run.destination)
    run.graph_id = graph.id
    return graph


type Narrow = Callable[[ToolRun, dict[str, Any]], dict[str, Any] | None]


@dataclass(frozen=True)
class Tool:
    """One tool: what the LLM is told it is for, its arguments, and its function.

    ``narrow`` shapes the schema for a run, or returns None when the run is not offered the tool (a file tool with no
    store its job reaches).
    """

    name: str
    description: str
    input: type[BaseModel]
    run: Callable[[ToolRun, Any], Awaitable[ToolResult]]
    skill: Skill | None  # None: offered with any skill that has proposal kinds
    writes: bool = False  # proposes or lays out something; every other tool only reads
    narrow: Narrow | None = None
    exposed: bool = False  # an outside client may call it (MCP)

    @property
    def verb(self) -> Literal["read", "write"]:
        """``write`` when the tool proposes or lays out something, else ``read``."""
        return "write" if self.writes else "read"

    def spec(self, run: ToolRun) -> ToolSpec | None:
        """The tool as ``run``'s LLM is offered it; None when it is not offered."""
        schema = flat_schema(self.input)
        if self.narrow is not None and (schema := self.narrow(run, schema)) is None:
            return None
        return ToolSpec(name=self.name, description=self.description, input_schema=schema)


def on_graph(run: ToolRun, schema: dict[str, Any]) -> dict[str, Any]:
    """An ``OnGraph`` tool's schema for ``run``: no ``graph`` on a session's Graph, ``graph`` required without one."""
    if run.graph_id is not None:
        schema["properties"].pop("graph", None)
    else:
        schema["required"] = ["graph", *schema.get("required", [])]
    return schema


def in_graph(run: ToolRun, schema: dict[str, Any]) -> dict[str, Any] | None:
    """A tool that writes in the session's Graph (a board) is offered only on a session with one."""
    return schema if run.graph_id is not None else None


type Check = Callable[[Proposing, list[Written]], Awaitable[None]]
type Accept = Callable[[AsyncSession, Context, ProposalStep, list[ProposalStep]], Awaitable[dict[str, Any]]]


@dataclass(frozen=True)
class Kind:
    """A proposal kind: a step ``propose`` may write when the agent holds ``skill``.

    ``args`` is what its step's ``args`` are read as (None: the check reads them); ``check`` checks every step of a
    proposal that shares it, together, and adds them to the proposal; ``accept`` applies one step as the person, through
    the function that does it by hand, and returns what it made, or raises ``Stale`` when the step no longer fits what
    it was proposed against. ``hint`` tells the LLM what its ``args`` hold; ``graph``: it needs the session's Graph.
    """

    name: str
    skill: Skill | None  # none: Invana's own, written from a refusal, never proposed by an agent
    args: type[BaseModel] | None
    hint: str
    check: Check
    accept: Accept
    graph: bool


type Opening = Callable[[ToolRun], Awaitable[str]]


@dataclass(frozen=True)
class Builtin:
    """A built-in assistant: an agent every person has, for one product.

    ``rules`` is its product's rules, after Invana's core rules; ``opening`` what its prompt starts with (the Graph,
    the person's policies or their agents); ``graph`` whether its sessions are on a Graph.
    """

    key: str
    name: str
    skills: tuple[Skill, ...]
    rules: Path
    opening: Opening
    graph: bool


REGISTRY: dict[str, Tool] = {}
SKILLS: dict[str, Skill] = {}
KINDS: dict[str, Kind] = {}  # by name, in the order offered
BUILTINS: dict[str, Builtin] = {}  # by ``builtin_key``, in product order
OWNERS: dict[tuple[str, str], str] = {}  # (what, name) → the package that registered it
_loading = "invana"  # the package registering now: Invana's own until ``load_packages`` imports one


def _claim(what: str, name: str, taken: bool) -> None:
    """Record the package registering ``what`` ``name``; one already ``taken`` fails, naming both packages."""
    if taken:
        held = OWNERS.get((what, name), "invana")
        raise ToolNameTaken(f"Two {what} are named {name}: {held} holds it and {_loading} claims it again.")
    OWNERS[(what, name)] = _loading


def skill(name: str, title: str) -> Skill:
    """Register the skill ``name``, ``title`` in words."""
    _claim("skills", name, name in SKILLS)
    SKILLS[name] = found = Skill(name, title)
    return found


def kind(
    name: str, of: Skill | None, args: type[BaseModel] | None, hint: str, check: Check, accept: Accept, *, graph: bool
) -> None:
    """Register the proposal kind ``name`` of the skill ``of``; with none, only Invana writes it."""
    _claim("proposal kinds", name, name in KINDS)
    KINDS[name] = Kind(name, of, args, hint, check, accept, graph)


def list_skills() -> list[SkillOut]:
    """Every skill with its tools, each with its verb and description, and proposal kinds, in the order they
    registered."""
    out = []
    for s in SKILLS.values():
        tools = tools_for([s.name])
        out.append(
            SkillOut(
                name=s.name,
                title=s.title,
                tools=[SkillTool(name=t.name, verb=t.verb, description=t.description) for t in tools],
                kinds=[k.name for k in KINDS.values() if k.skill is s],
            )
        )
    return out


def tool[I: BaseModel](
    name: str,
    of: Skill | None,
    description: str,
    *,
    writes: bool = False,
    narrow: Narrow | None = None,
    exposed: bool = False,
) -> Callable[[Callable[[ToolRun, I], Awaitable[ToolResult]]], Callable[[ToolRun, I], Awaitable[ToolResult]]]:
    """Register the decorated function as the tool ``name`` of the skill ``of`` (None: of every skill with proposal
    kinds); its arguments are the model its second parameter is annotated with. ``exposed``: an outside client may
    call it."""

    def register(
        function: Callable[[ToolRun, I], Awaitable[ToolResult]],
    ) -> Callable[[ToolRun, I], Awaitable[ToolResult]]:
        _claim("tools", name, name in REGISTRY)
        second = list(inspect.signature(function).parameters)[1]
        REGISTRY[name] = Tool(
            name, description, get_type_hints(function)[second], function, of, writes, narrow, exposed
        )
        return function

    return register


def builtin(key: str, name: str, skills: tuple[Skill, ...], rules: Path, opening: Opening, *, graph: bool) -> None:
    """Register the built-in assistant ``key``, made for every person as an agent named ``name``."""
    _claim("built-in assistants", key, key in BUILTINS)
    BUILTINS[key] = Builtin(key, name, skills, rules, opening, graph)


def flat_schema(model: type[BaseModel]) -> dict[str, Any]:
    """``model``'s JSON Schema as every LLM provider takes it: references inlined, an optional field as its own type,
    no titles."""
    schema = model.model_json_schema()
    defs = schema.pop("$defs", {})

    def walk(node: Any, names: bool = False) -> Any:
        if isinstance(node, list):
            return [walk(v) for v in node]
        if not isinstance(node, dict):
            return node
        if names:  # a properties mapping: its keys are field names, never keywords
            return {k: walk(v) for k, v in node.items()}
        if "$ref" in node:
            return walk(defs[node["$ref"].rsplit("/", 1)[1]])
        out = {k: walk(v, names=k == "properties") for k, v in node.items() if k != "title"}
        if (options := out.pop("anyOf", None)) is not None:
            kept = [o for o in options if o != {"type": "null"}]
            out = kept[0] | out if len(kept) == 1 else out | {"anyOf": kept}
        if out.get("default", ...) is None:
            del out["default"]
        return out

    found: dict[str, Any] = walk(schema)
    return found


def tools_for(skills: Iterable[str]) -> list[Tool]:
    """The tools of ``skills``, in the order they registered."""
    held = set(skills)
    proposes = any(k.skill is not None and k.skill.name in held for k in KINDS.values())
    return [t for t in REGISTRY.values() if (t.skill.name in held if t.skill else proposes)]


def offered(run: ToolRun) -> dict[str, ToolSpec]:
    """The tools ``run`` is offered, by name, as its LLM is offered them: its skills' tools that fit the run."""
    return {t.name: spec for t in tools_for(run.skills) if (spec := t.spec(run)) is not None}


async def checked(
    run: ToolRun,
    name: str,
    arguments: dict[str, Any],
    *,
    server: Connection | None = None,
    verb: str = "read",
    destructive: bool = False,
) -> None:
    """The mode checks of a call of ``name``, one of Invana's own tools or, with ``server``, an MCP server's.

    Off in Settings or ``deny`` in the job is a refused step, ``access.tool_denied``; an MCP server with no cap is
    ``access.no_cap``. Under ``ask``, an outside caller's call goes to ``run.asked`` (none refuses it
    ``access.tool_ask``); the assistant runs a tool the person approved for this session, else its call is saved as a
    request on an open step and ``Waits`` is raised. Outside a turn (no gateway) there is no job to read, and nothing
    is checked.
    """
    if run.gate is None:
        return
    reach = await run.gate.reach(server)
    target = f"{server.name}.{name}" if server else name
    in_settings = server is None or bool((server.tool_access or {}).get(name))
    resolved = reach.tool(server.id if server else None, name, in_settings=in_settings)
    sent = as_json(arguments)
    if resolved.limited_by == "settings" or (resolved.limited_by == "job" and resolved.mode is Mode.DENY):
        settings = resolved.limited_by == "settings"
        job = None if settings else reach.job
        where = "off in Settings" if settings else f"denied in its job, {job.name if job else 'none'}"
        error = ToolDenied(
            f"{target} is {where}.",
            side=resolved.limited_by,
            policy_id=job.id if job else None,
            policy=job.name if job else None,
            target=target,
            connection_id=server.id if settings and server else None,
            tab="tools",
        )
        await run.gate.refuse(StepKind.TOOL, server, name, error, sent)
    if resolved.limited_by == "cap" and server is not None:
        await run.gate.refuse(
            StepKind.TOOL,
            server,
            name,
            NoCap(f"{server.name} has no cap, so nothing is sent there.", connection_id=server.id),
            sent,
        )
    if resolved.mode is not Mode.ASK:
        return
    if run.caller == "external":
        await (run.asked or refuse_ask)(run, name, server, sent)
        return
    async with run.database.session() as session:
        if run.session_id and await requests.approved_in_session(
            session, run.session_id, name, server.id if server else None
        ):
            return
    step = await run.gate.open(StepKind.TOOL, server, name, sent=sent)
    policy = reach.job.name if reach.job else None  # ask is only ever the job's mode
    raise requests.Waits(
        await requests.save(run, name, server, arguments, step, verb=verb, destructive=destructive, policy=policy)
    )


def _fitted(run: ToolRun, name: str, arguments: dict[str, Any]) -> tuple[Any, Any]:
    """The tool ``name`` as ``run`` is offered it, with ``arguments`` as its input; else the error the LLM reads."""
    tool_ = REGISTRY.get(name)
    if tool_ is None or tool_ not in tools_for(run.skills) or tool_.spec(run) is None:
        raise NotFound(f"There is no tool {name}; the tools are {', '.join(offered(run))}.")
    try:
        return tool_, tool_.input.model_validate(arguments)
    except ValidationError as error:
        where = "; ".join(f"{'.'.join(map(str, e['loc'])) or 'arguments'}: {e['msg']}" for e in error.errors())
        raise ValidationFailed(f"{name} does not fit: {where}") from None


async def call(run: ToolRun, name: str, arguments: dict[str, Any], *, approved: uuid.UUID | None = None) -> ToolResult:
    """Run the tool ``name`` as ``run``'s person, through every check; a tool it is not offered, an argument that does
    not fit or a refusal is an error the LLM reads, and ``ask`` raises ``Waits``. A call that runs is a ``tool`` step
    of the run, opened before it runs and settled with it: sent, failed, or refused by the tool itself.
    ``approved``: the step of a request the person approved, which runs without the mode checks; one that can no
    longer run is settled as refused."""
    try:
        tool_, args = _fitted(run, name, arguments)
    except (NotFound, ValidationFailed) as error:
        if approved is None:
            raise
        assert run.gate is not None
        refused = ToolDenied(f"The approved call was not run. {error.detail}", target=name)
        await run.gate.settle(approved, StepState.REFUSED, refused=refused)
        raise refused from error
    step = approved
    if step is None:
        await checked(run, name, arguments, verb=tool_.verb)
        if run.gate is None:  # outside a turn there is no run to write a step in
            return await tool_.run(run, args)
        step = await run.gate.open(StepKind.TOOL, None, name, sent=as_json(arguments))
    assert run.gate is not None
    began = time.perf_counter()
    try:
        result = await tool_.run(run, args)
    except Refused as refused:
        took = (time.perf_counter() - began) * 1000
        if refused.recorded:  # a step inside the tool was refused, and is its own row
            await run.gate.settle(step, StepState.FAILED, took_ms=took)
        else:
            await run.gate.settle(step, StepState.REFUSED, took_ms=took, refused=refused)
        raise
    except BaseException:
        await run.gate.settle(step, StepState.FAILED, took_ms=(time.perf_counter() - began) * 1000)
        raise
    await run.gate.settle(step, StepState.SENT, took_ms=(time.perf_counter() - began) * 1000)
    return result


def load_packages(found: Iterable[EntryPoint] | None = None) -> None:
    """Import every ``invana.tools`` module, after Invana's own tools; one that claims a taken name fails the start,
    naming both packages: the distribution's name, else the entry point's module."""
    global _loading  # noqa: PLW0603 — the package each registration is recorded for
    for entry_point in entry_points(group=ENTRY_POINTS) if found is None else found:
        _loading = entry_point.dist.name if entry_point.dist else entry_point.value
        try:
            entry_point.load()
        finally:
            _loading = "invana"
