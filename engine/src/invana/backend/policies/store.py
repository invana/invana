"""Making, changing, attaching and deleting access policies, each change a ``policy_changed`` event.

A policy names Graphs and models by name and stores their ids; its tabs are replaced whole on save. A change that
lets anything see more (``shows_more``, a job attached, a cap attached to a Cloud destination) needs a fresh sign-in;
narrowing needs none. Every change raises the policy's ``version``, so the compiled policy is rebuilt::

    out = await save_policy(session, principal, context, PolicyIn(name="Records finder", models=[...]))
    await attach(session, principal, context, out.id, agent_id=agent.id)        # its job
    await attach(session, principal, context, out.id, connection_id=slack.id)   # Slack's cap
    draft = await suggest(session, principal, agent_id=agent.id)                # from the instructions; not saved

A policy is its person's: another person's is ``not_found``. The built-in **Metadata only** is the install's: every
person reads and attaches it, no one changes it. A policy that is attached is not deleted.
"""

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import ColumnElement, delete, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.auth.fresh import require_fresh
from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessAction, AccessContext, AccessEvent, Outcome
from invana.backend.ai.agents import Agent
from invana.backend.connectors.connections import Connection, connector_kind, list_connections
from invana.backend.connectors.sources.llm.base import LlmProvider
from invana.backend.connectors.sources.tools.base import ToolConnector
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, Model, NodeTypeShape
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.models.targets import reach, resolve_target
from invana.backend.ontology.queryplan.ir import Filter, filter_problem
from invana.backend.policies.compiled import GraphView, specificity, view_of
from invana.backend.policies.destinations import DestinationKind, destination_kind, is_private, private_networks
from invana.backend.policies.errors import PolicyInUse, PolicyInvalid, PolicyNotFound
from invana.backend.policies.models import (
    LEVELS,
    MODES,
    AccessPolicy,
    AttachedAs,
    FileAccess,
    Level,
    Mode,
    PolicyAttachment,
    PolicyField,
    PolicyModel,
    PolicyPath,
    PolicyRecords,
    PolicyTool,
)
from invana.backend.policies.paths import opens_more
from invana.backend.policies.starter import ensure_starter


class ModelLevel(BaseModel):
    """A model the policy covers, and the level of its fields not listed."""

    graph: str
    model: str
    default_level: Level = Level.METADATA_ONLY


class FieldLevel(BaseModel):
    """A field whose level differs from its model's: ``Model.Type.field``, ``Model.Type``, ``*.field`` or ``tag:x``."""

    graph: str
    target: str
    level: Level


class WhichRecords(BaseModel):
    """The records of one type the policy reaches: QueryPlan filters, every one holding."""

    graph: str
    type: str  # Model.Type
    where: list[Filter] = Field(min_length=1)


class PathAccess(BaseModel):
    """A path of a file store and how much of it."""

    connection_id: uuid.UUID
    path: str
    access: FileAccess


class ToolMode(BaseModel):
    """One tool the job names, with its mode: an MCP server's, or one of Invana's own (``connection_id`` null)."""

    connection_id: uuid.UUID | None = None
    tool: str
    mode: Mode = Mode.DENY


class PolicyIn(BaseModel):
    """A policy's four tabs, saved whole."""

    name: str = Field(min_length=1, max_length=80)
    note: str = ""
    models: list[ModelLevel] = []
    fields: list[FieldLevel] = []
    records: list[WhichRecords] = []
    paths: list[PathAccess] = []
    tools: list[ToolMode] = []


class AttachmentOut(BaseModel):
    """What a policy is attached to: an agent as its job, or a connection as its cap."""

    kind: AttachedAs
    agent_id: uuid.UUID | None = None
    connection_id: uuid.UUID | None = None
    name: str  # the agent's or the connection's
    destination_kind: DestinationKind | None = None  # a cap's destination: LLM provider or MCP server
    private: bool | None = None  # a cap's destination: Private or Cloud


class HistoryRow(BaseModel):
    """One change of a policy, from its ``policy_changed`` event."""

    at: datetime
    by: str | None  # the person who made it
    change: str  # created · changed · attached · detached
    showed_more: bool
    before: Any  # its tabs, or what it was attached to
    after: Any


class PolicyOut(PolicyIn):
    """A policy with its tabs, what it is attached to, and the Graphs it covers."""

    id: uuid.UUID
    builtin: bool
    version: int
    attached: list[AttachmentOut]
    graphs: list[str]
    changed_by: str | None  # the person in its latest change
    updated_at: datetime


def visible(principal: Principal) -> ColumnElement[bool]:
    """The policies ``principal`` may read and attach: their own and the built-in."""
    return or_(AccessPolicy.builtin, AccessPolicy.owner_id == principal.user_id)


async def own_policy(session: AsyncSession, principal: Principal, policy_id: uuid.UUID) -> AccessPolicy:
    """The policy ``policy_id`` when ``principal`` may read it, else ``not_found``."""
    row = await session.scalar(select(AccessPolicy).where(AccessPolicy.id == policy_id, visible(principal)))
    if row is None:
        raise PolicyNotFound("No such policy.")
    return row


async def _graph(session: AsyncSession, principal: Principal, name: str) -> Graph:
    graph = await session.scalar(select(Graph).where(Graph.owner_id == principal.user_id, Graph.name == name))
    if graph is None:
        raise PolicyInvalid(f"There is no Graph named {name!r}.")
    return graph


async def _out(session: AsyncSession, principal: Principal, row: AccessPolicy) -> PolicyOut:
    """The policy as ``principal`` sees it: only their Graphs, and attached only to their agents and connections."""
    owned = {g.id: g for g in await session.scalars(select(Graph).where(Graph.owner_id == principal.user_id))}
    graphs = {gid: g.name for gid, g in owned.items()}
    models = {m.id: m.name for m in await session.scalars(select(Model).where(Model.graph_id.in_(graphs)))}
    connections = {c.id: c for c in await list_connections(session, principal.user_id)}
    agents = {a.id: a.name for a in await session.scalars(select(Agent).where(Agent.user_id == principal.user_id))}
    networks = await private_networks(session)

    def rows[T](kind: type[T]) -> Any:
        return select(kind).where(kind.policy_id == row.id)  # type: ignore[attr-defined]

    pm = list(await session.scalars(rows(PolicyModel)))
    pf = list(await session.scalars(rows(PolicyField)))
    pr = list(await session.scalars(rows(PolicyRecords)))
    attached = []
    for a in await session.scalars(select(PolicyAttachment).where(PolicyAttachment.policy_id == row.id)):
        if a.agent_id in agents:
            attached.append(AttachmentOut(kind=a.kind, agent_id=a.agent_id, name=agents.get(a.agent_id, "")))
        elif a.connection_id in connections:
            c = connections[a.connection_id]
            attached.append(
                AttachmentOut(
                    kind=a.kind,
                    connection_id=c.id,
                    name=c.name,
                    destination_kind=destination_kind(c),
                    private=await is_private(c, networks),
                )
            )
    pm = [m for m in pm if m.graph_id in graphs]
    pf = [f for f in pf if f.graph_id in graphs]
    pr = [r for r in pr if r.graph_id in graphs]
    used = {r.graph_id for r in [*pm, *pf, *pr]}
    return PolicyOut(
        id=row.id,
        name=row.name,
        note=row.note,
        builtin=row.builtin,
        version=row.version,
        models=[
            ModelLevel(graph=graphs[m.graph_id], model=models[m.model_id], default_level=m.default_level) for m in pm
        ],
        fields=[FieldLevel(graph=graphs[f.graph_id], target=f.target, level=f.level) for f in pf],
        records=[
            WhichRecords(graph=graphs[r.graph_id], type=r.type, where=[Filter(**f) for f in r.filter]) for r in pr
        ],
        paths=[
            PathAccess(connection_id=p.connection_id, path=p.path, access=p.access)
            for p in await session.scalars(rows(PolicyPath))
        ],
        tools=[
            ToolMode(connection_id=t.connection_id, tool=t.tool, mode=t.mode)
            for t in await session.scalars(rows(PolicyTool))
        ],
        attached=attached,
        graphs=sorted(graphs[g] for g in used) if not row.builtin else sorted(graphs.values()),
        changed_by=await session.scalar(
            _events(row.id).with_only_columns(AccessEvent.username).order_by(AccessEvent.id.desc()).limit(1)
        ),
        updated_at=row.updated_at,
    )


def _events(policy_id: uuid.UUID) -> Any:
    """The ``policy_changed`` events of one policy."""
    return select(AccessEvent).where(
        AccessEvent.action == AccessAction.POLICY_CHANGED, AccessEvent.detail["policy_id"].astext == str(policy_id)
    )


async def policy_history(session: AsyncSession, principal: Principal, policy_id: uuid.UUID) -> list[HistoryRow]:
    """Every change of one of the caller's policies, newest first, from its ``policy_changed`` events."""
    row = await own_policy(session, principal, policy_id)
    return [
        HistoryRow(
            at=e.occurred_at,
            by=e.username,
            change=e.detail.get("change", ""),
            showed_more=bool(e.detail.get("showed_more")),
            before=e.detail.get("before"),
            after=e.detail.get("after"),
        )
        for e in await session.scalars(_events(row.id).order_by(AccessEvent.id.desc()))
    ]


async def list_policies(
    session: AsyncSession, principal: Principal, *, graph: str | None = None, kind: AttachedAs | None = None
) -> list[PolicyOut]:
    """The caller's policies, the built-in first, then by name; filtered to those covering ``graph`` or attached as
    ``kind``."""
    await ensure_starter(session)
    rows = await session.scalars(
        select(AccessPolicy).where(visible(principal)).order_by(AccessPolicy.builtin.desc(), AccessPolicy.name)
    )
    found = [await _out(session, principal, r) for r in rows]
    if graph is not None:
        found = [p for p in found if graph in p.graphs]
    if kind is not None:
        found = [p for p in found if any(a.kind is kind for a in p.attached)]
    return found


async def get_policy(session: AsyncSession, principal: Principal, policy_id: uuid.UUID) -> PolicyOut:
    """One of the caller's policies, or the built-in, with its four tabs and what it is attached to."""
    return await _out(session, principal, await own_policy(session, principal, policy_id))


def _rank(level: Level) -> int:
    return LEVELS.index(level)


def _view(name: str, data: PolicyIn, models: list[tuple[Model, Content]]) -> GraphView:
    """``data`` resolved against the published ``models`` of Graph ``name``, without its Which records."""
    covered = {m.model: m.default_level for m in data.models if m.graph == name}
    return view_of(covered, [(f.target, f.level) for f in data.fields if f.graph == name], {}, models)


def _fields_raised(was: GraphView, now: GraphView, models: list[tuple[Model, Content]]) -> bool:
    """Whether ``now`` covers a model ``was`` did not, or gives a model's default or any field a higher level."""
    if any(m not in was.models or _rank(level) > _rank(was.models[m]) for m, level in now.models.items()):
        return True
    return any(
        _rank(now.level(type_name, p.name)) > _rank(was.level(type_name, p.name))
        for type_name, p, _, _ in reach(models)
    )


def _records_opened(name: str, was: PolicyIn, now: PolicyIn) -> bool:
    """Whether a type of Graph ``name`` that ``now`` still covers lost one of its Which records filters: every filter
    holds, so one added only narrows."""
    covered = {m.model for m in now.models if m.graph == name}
    kept = {r.type: [f.model_dump_json() for f in r.where] for r in now.records if r.graph == name}
    return any(
        f.model_dump_json() not in kept.get(r.type, [])
        for r in was.records
        if r.graph == name and r.type.split(".")[0] in covered
        for f in r.where
    )


def shows_more(before: PolicyIn | None, after: PolicyIn, published: dict[str, list[tuple[Model, Content]]]) -> bool:
    """Whether ``after`` lets anything see more than ``before``: a model added, its default raised, or a field, path or
    tool that ends up with more once every row is resolved, or a record filter dropped or changed. Fields are compared
    over ``published``, the active models of each Graph ``after`` names."""
    was = before or PolicyIn(name=after.name)
    for name, models in published.items():
        if _fields_raised(_view(name, was, models), _view(name, after, models), models):
            return True
        if _records_opened(name, was, after):
            return True
    for store in {p.connection_id for p in after.paths}:
        held, given = ([(p.path, p.access) for p in tabs.paths if p.connection_id == store] for tabs in (was, after))
        if opens_more(held, given):
            return True
    tools = {(t.connection_id, t.tool): t.mode for t in was.tools}
    named = {(t.connection_id, t.tool) for t in after.tools}
    unnamed = [  # a mode the job no longer names falls back: allow for Invana's own tools
        ToolMode(connection_id=c, tool=t, mode=Mode.ALLOW) for c, t in tools if c is None and (c, t) not in named
    ]
    return any(MODES.index(t.mode) > MODES.index(_mode(tools, t)) for t in [*after.tools, *unnamed])


def _mode(was: dict[tuple[uuid.UUID | None, str], Mode], tool: ToolMode) -> Mode:
    """The mode ``tool`` had before: as named, else allow for one of Invana's own and deny for an MCP server's."""
    default = Mode.ALLOW if tool.connection_id is None else Mode.DENY
    return was.get((tool.connection_id, tool.tool), default)


def node_type(models: list[tuple[Model, Content]], type_name: str) -> NodeTypeShape | None:
    """The node type ``Model.Type`` among ``models``, or None."""
    model, _, name = type_name.partition(".")
    return next((t for m, c in models if m.name == model for t in c.node_types if t.name == name), None)


def where_problem(type_name: str, shape: NodeTypeShape, where: list[Filter]) -> str | None:
    """Why ``where`` can't filter ``shape``'s records, or None: a property it lacks, an op its range doesn't take."""
    for f in where:
        prop = next((p for p in shape.properties if p.name == f.property), None)
        if prop is None:
            return f"{type_name} has no property {f.property}."
        if problem := filter_problem(type_name, prop, f):
            return problem
    return None


class SealedFilter(BaseModel):
    """A Which records filter on a field the same policy seals: the policy cannot be saved while one is left."""

    graph: str
    type: str  # Model.Type
    property: str
    target: str | None  # the field row that seals it; None when it is the model's level


def _sealed(name: str, models: list[tuple[Model, Content]], data: PolicyIn) -> list[SealedFilter]:
    """Each Which records filter in Graph ``name`` on a field ``data`` seals, with the row that seals it."""
    rows = [(f.target, f.level) for f in data.fields if f.graph == name]
    view = _view(name, data, models)
    found = []
    for r in (r for r in data.records if r.graph == name):
        for prop in dict.fromkeys(f.property for f in r.where):
            if view.level(r.type, prop) is not Level.SEALED:
                continue
            target = next(
                (
                    t
                    for t, lv in sorted(rows, key=lambda row: -specificity(row[0]))
                    if lv is Level.SEALED and any(n == r.type and p == prop for n, p, _ in resolve_target(t, models))
                ),
                None,
            )
            found.append(SealedFilter(graph=name, type=r.type, property=prop, target=target))
    return found


async def sealed_filters(session: AsyncSession, principal: Principal, data: PolicyIn) -> list[SealedFilter]:
    """Each Which records filter on a field ``data`` seals, across its Graphs, before it is saved; nothing is saved."""
    found = []
    for name in dict.fromkeys(r.graph for r in data.records):
        found += _sealed(name, await actives(session, await _graph(session, principal, name)), data)
    return found


def _check_graph(name: str, models: list[tuple[Model, Content]], data: PolicyIn) -> None:
    """Refuse a model, field target or Which records in Graph ``name`` that its published ``models`` don't have, and
    a Which records filter on a field the policy seals."""
    known = {m.name for m, _ in models}
    for m in (m for m in data.models if m.graph == name):
        if m.model not in known:
            raise PolicyInvalid(f"{name} has no published model {m.model!r}.")
    for f in (f for f in data.fields if f.graph == name):
        if not resolve_target(f.target, models):
            raise PolicyInvalid(f"{f.target} matches no field in {name}'s published models.")
    for r in (r for r in data.records if r.graph == name):
        shape = node_type(models, r.type)
        if shape is None:
            raise PolicyInvalid(f"{r.type} is not a node type of {name}'s published models.")
        if (problem := where_problem(r.type, shape, r.where)) is not None:
            raise PolicyInvalid(problem)
    if sealed := _sealed(name, models, data):
        raise PolicyInvalid(
            f"Which records filters {sealed[0].type} on {sealed[0].property}, which this policy seals; make it Hidden "
            "to keep the filter, or remove the filter."
        )


async def check_tabs(session: AsyncSession, principal: Principal, data: PolicyIn) -> dict[str, Graph]:
    """Refuse what cannot be saved: an unknown Graph or model, a target that matches nothing, a store or server that
    is not the caller's, or a duplicate row."""
    graphs = {
        name: await _graph(session, principal, name)
        for name in {*(m.graph for m in data.models), *(f.graph for f in data.fields), *(r.graph for r in data.records)}
    }
    for name, graph in graphs.items():
        _check_graph(name, await actives(session, graph), data)
    mine = {c.id: c for c in await list_connections(session, principal.user_id)}
    for p in data.paths:
        if p.connection_id not in mine:
            raise PolicyInvalid("A file store in Files is not one of your connections.")
    from invana.backend.ai.tools.registry import REGISTRY  # noqa: PLC0415 - the tools read policies

    for t in data.tools:
        if t.connection_id is None:
            if t.tool not in REGISTRY:
                raise PolicyInvalid(f"Invana has no tool {t.tool}.")
        elif t.connection_id not in mine or not issubclass(connector_kind(mine[t.connection_id].kind), ToolConnector):
            raise PolicyInvalid("A server in Tools is not one of your MCP servers.")
    keys = [
        *((m.graph, m.model) for m in data.models),
        *((f.graph, f.target) for f in data.fields),
        *((r.graph, r.type) for r in data.records),
        *((p.connection_id, p.path) for p in data.paths),
        *((t.connection_id, t.tool) for t in data.tools),
    ]
    if len(keys) != len(set(keys)):
        raise PolicyInvalid("A model, field, type, path or tool is listed twice.")
    return graphs


async def _write_tabs(session: AsyncSession, row: AccessPolicy, data: PolicyIn, graphs: dict[str, Graph]) -> None:
    for kind in (PolicyModel, PolicyField, PolicyRecords, PolicyPath, PolicyTool):
        await session.execute(delete(kind).where(kind.policy_id == row.id))
    for m in data.models:
        graph = graphs[m.graph]
        model_id = await session.scalar(select(Model.id).where(Model.graph_id == graph.id, Model.name == m.model))
        session.add(PolicyModel(policy_id=row.id, graph_id=graph.id, model_id=model_id, default_level=m.default_level))
    session.add_all(
        PolicyField(policy_id=row.id, graph_id=graphs[f.graph].id, target=f.target, level=f.level) for f in data.fields
    )
    session.add_all(
        PolicyRecords(
            policy_id=row.id, graph_id=graphs[r.graph].id, type=r.type, filter=[f.model_dump() for f in r.where]
        )
        for r in data.records
    )
    session.add_all(
        PolicyPath(policy_id=row.id, connection_id=p.connection_id, path=p.path, access=p.access) for p in data.paths
    )
    session.add_all(
        PolicyTool(policy_id=row.id, connection_id=t.connection_id, tool=t.tool, mode=t.mode) for t in data.tools
    )


def _changed(
    session: AsyncSession,
    principal: Principal,
    context: AccessContext,
    *,
    change: str,
    policy: AccessPolicy,
    before: Any,
    after: Any,
    showed_more: bool,
) -> None:
    """Add the ``policy_changed`` event to the change's own transaction."""
    session.add(
        AccessEvent(
            action=AccessAction.POLICY_CHANGED,
            outcome=Outcome.ALLOWED,
            user_id=principal.user_id,
            username=principal.username,
            via=principal.via,
            method=context.method,
            path=context.path,
            status=200,
            ip=context.ip,
            user_agent=context.user_agent,
            request_id=context.request_id,
            detail={
                "change": change,
                "policy_id": str(policy.id),
                "policy": policy.name,
                "before": before,
                "after": after,
                "showed_more": showed_more,
            },
        )
    )


def _tabs(out: PolicyOut | PolicyIn | None) -> dict[str, Any] | None:
    return None if out is None else PolicyIn.model_validate(out.model_dump()).model_dump(mode="json")


async def save_policy(
    session: AsyncSession,
    principal: Principal,
    context: AccessContext,
    data: PolicyIn,
    policy_id: uuid.UUID | None = None,
    *,
    drafted_for: uuid.UUID | None = None,
    attach_it: bool = False,
    seen: str | None = None,
) -> PolicyOut:
    """Make a policy, or replace one's tabs; showing more needs a fresh sign-in. A new one made from an agent's
    instructions keeps that agent as ``drafted_for``; another person's agent is not found. With ``attach_it`` it is
    also made that agent's job, in the same change: both happen, or neither. ``seen``, of the ``impact`` the person
    confirmed, refuses the save when who gains what has changed since (``GainsChanged``)."""
    if attach_it and (drafted_for is None or policy_id is not None):
        raise PolicyInvalid("Attaching on create needs the agent it was drafted for.")
    row = await own_policy(session, principal, policy_id) if policy_id else None
    if row is not None and row.builtin:
        raise PolicyInUse(f"{row.name} is built in; duplicate it to change it.")
    if row is not None and seen is not None:
        await session.refresh(row, with_for_update=True)  # of two confirming one list, the second reads the first's
    before = await _out(session, principal, row) if row else None
    graphs = await check_tabs(session, principal, data)
    more = shows_more(before, data, {name: await actives(session, graph) for name, graph in graphs.items()})
    if more:
        require_fresh(principal)
    if row is not None and seen is not None:
        from invana.backend.policies.gains import confirm  # noqa: PLC0415 - the gains read policies

        await confirm(session, principal, row.id, data, seen)
    if row is None:
        if drafted_for is not None:
            agent = await session.get(Agent, drafted_for)
            if agent is None or agent.user_id != principal.user_id:
                raise PolicyNotFound("No such agent.")
        row = AccessPolicy(owner_id=principal.user_id, name=data.name, note=data.note, drafted_for=drafted_for)
        session.add(row)
    else:
        row.name, row.note, row.version = data.name, data.note, row.version + 1
    try:
        await session.flush()
    except IntegrityError as error:
        raise PolicyInvalid(f"You already have a policy named {data.name!r}.") from error
    await _write_tabs(session, row, data, graphs)
    await session.flush()
    _changed(
        session,
        principal,
        context,
        change="changed" if before else "created",
        policy=row,
        before=_tabs(before),
        after=_tabs(data),
        showed_more=more,
    )
    await session.refresh(row)
    if attach_it:
        return await attach(session, principal, context, row.id, agent_id=drafted_for)
    return await _out(session, principal, row)


class ModeSet(BaseModel):
    """A tool's mode set in a policy, and how many agents have that policy as their job and get it too."""

    policy: PolicyOut
    agents: int  # agents whose job is this policy


async def set_tool_mode(
    session: AsyncSession, principal: Principal, context: AccessContext, policy_id: uuid.UUID, tool: ToolMode
) -> ModeSet:
    """Set one tool's mode in one of the caller's policies, as a whole save of its tabs: one ``policy_changed`` event,
    and a fresh sign-in when the mode shows more (``deny`` → ``ask`` → ``allow``)."""
    before = await get_policy(session, principal, policy_id)
    tabs = PolicyIn.model_validate(before.model_dump())
    rest = [t for t in tabs.tools if (t.connection_id, t.tool) != (tool.connection_id, tool.tool)]
    tabs.tools = [*rest, tool]
    saved = await save_policy(session, principal, context, tabs, policy_id)
    agents = await session.scalar(
        select(func.count()).where(
            PolicyAttachment.policy_id == policy_id,
            PolicyAttachment.kind == AttachedAs.JOB,
        )
    )
    return ModeSet(policy=saved, agents=agents or 0)


async def delete_policy(
    session: AsyncSession, principal: Principal, context: AccessContext, policy_id: uuid.UUID
) -> None:
    """Delete a policy that is neither built in nor attached."""
    row = await own_policy(session, principal, policy_id)
    if row.builtin:
        raise PolicyInUse(f"{row.name} is built in.")
    if await session.scalar(select(func.count()).where(PolicyAttachment.policy_id == row.id)):
        raise PolicyInUse(f"{row.name} is attached; detach it first.")
    before = await _out(session, principal, row)
    _changed(
        session, principal, context, change="deleted", policy=row, before=_tabs(before), after=None, showed_more=False
    )
    await session.delete(row)
    await session.flush()


async def _attachable(
    session: AsyncSession, principal: Principal, agent_id: uuid.UUID | None, connection_id: uuid.UUID | None
) -> tuple[AttachedAs, str, Connection | None]:
    if (agent_id is None) == (connection_id is None):
        raise PolicyInvalid("Attach to one agent or one connection.")
    if agent_id is not None:
        agent = await session.get(Agent, agent_id)
        if agent is None or agent.user_id != principal.user_id:
            raise PolicyNotFound("No such agent.")
        return AttachedAs.JOB, agent.name, None
    connection = await session.get(Connection, connection_id)
    if connection is None or connection.owner_id != principal.user_id:
        raise PolicyNotFound("No such connection.")
    kind = connector_kind(connection.kind)
    if not issubclass(kind, (LlmProvider, ToolConnector)):
        raise PolicyInvalid(f"{connection.name} is not an LLM provider or MCP server; only those take a cap.")
    return AttachedAs.CAP, connection.name, connection


async def attach(
    session: AsyncSession,
    principal: Principal,
    context: AccessContext,
    policy_id: uuid.UUID,
    *,
    agent_id: uuid.UUID | None = None,
    connection_id: uuid.UUID | None = None,
) -> PolicyOut:
    """Attach a policy as an agent's job or a destination's cap, replacing the one it had.

    A job always shows the agent more than nothing; a cap shows more when its destination is Cloud. Either needs a
    fresh sign-in then.
    """
    row = await own_policy(session, principal, policy_id)
    kind, name, connection = await _attachable(session, principal, agent_id, connection_id)
    cloud = connection is not None and not await is_private(connection, await private_networks(session))
    more = kind is AttachedAs.JOB or cloud
    if more:
        require_fresh(principal)
    where = PolicyAttachment.agent_id == agent_id if agent_id else PolicyAttachment.connection_id == connection_id
    old = await session.scalar(select(PolicyAttachment).where(where))
    if old is not None:
        await session.delete(old)
        await session.flush()
    session.add(PolicyAttachment(policy_id=row.id, agent_id=agent_id, connection_id=connection_id, kind=kind))
    await session.flush()
    _changed(
        session,
        principal,
        context,
        change="attached",
        policy=row,
        before={"policy_id": str(old.policy_id)} if old else None,
        after={"as": kind.value, "to": name, "cloud": cloud},
        showed_more=more,
    )
    return await _out(session, principal, row)


async def detach(
    session: AsyncSession,
    principal: Principal,
    context: AccessContext,
    policy_id: uuid.UUID,
    *,
    agent_id: uuid.UUID | None = None,
    connection_id: uuid.UUID | None = None,
) -> PolicyOut:
    """Detach a policy: the agent or destination sees nothing until another is attached; no fresh sign-in."""
    row = await own_policy(session, principal, policy_id)
    kind, name, _ = await _attachable(session, principal, agent_id, connection_id)
    where = PolicyAttachment.agent_id == agent_id if agent_id else PolicyAttachment.connection_id == connection_id
    found = await session.scalar(select(PolicyAttachment).where(where, PolicyAttachment.policy_id == row.id))
    if found is None:
        raise PolicyNotFound(f"{row.name} is not attached to {name}.")
    await session.delete(found)
    await session.flush()
    _changed(
        session,
        principal,
        context,
        change="detached",
        policy=row,
        before={"as": kind.value, "to": name},
        after=None,
        showed_more=False,
    )
    return await _out(session, principal, row)
