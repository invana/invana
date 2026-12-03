"""Making, changing, attaching and deleting access policies, each change a ``policy_changed`` event.

A policy names Graphs and models by name and stores their ids; its tabs are replaced whole on save. A change that
lets anything see more (a model, path or tool added, a level raised, a record filter dropped, a job attached, a cap
attached to a Cloud destination) needs a fresh sign-in; narrowing needs none. Every change raises the policy's
``version``, so the compiled policy is rebuilt::

    out = await save_policy(session, principal, context, PolicyIn(name="Records finder", models=[...]))
    await attach(session, principal, context, out.id, agent_id=agent.id)        # its job
    await attach(session, principal, context, out.id, connection_id=slack.id)   # Slack's cap
    draft = await suggest(session, principal, agent_id=agent.id)                # from the instructions; not saved

The built-in **Metadata only** is read only. A policy that is attached is not deleted.
"""

import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field
from sqlalchemy import delete, func, select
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
from invana.backend.ontology.models.base import Model
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.scope.guardrails import resolve_target
from invana.backend.policies.destinations import is_private, private_networks
from invana.backend.policies.errors import PolicyInUse, PolicyInvalid, PolicyNotFound
from invana.backend.policies.models import (
    LEVELS,
    AccessPolicy,
    AttachedAs,
    FileAccess,
    Level,
    PolicyAttachment,
    PolicyField,
    PolicyModel,
    PolicyPath,
    PolicyRecords,
    PolicyTool,
)
from invana.backend.policies.starter import ensure_starter

ACCESS_ORDER = list(FileAccess)  # none · read · read_write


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
    """The records of one type the policy reaches: a QueryPlan filter."""

    graph: str
    type: str  # Model.Type
    filter: dict[str, Any]


class PathAccess(BaseModel):
    """A path of a file store and how much of it."""

    connection_id: uuid.UUID
    path: str
    access: FileAccess


class ToolSwitch(BaseModel):
    """One tool of an MCP server, on or off."""

    connection_id: uuid.UUID
    tool: str
    on: bool = False


class PolicyIn(BaseModel):
    """A policy's four tabs, saved whole."""

    name: str = Field(min_length=1, max_length=80)
    note: str = ""
    models: list[ModelLevel] = []
    fields: list[FieldLevel] = []
    records: list[WhichRecords] = []
    paths: list[PathAccess] = []
    tools: list[ToolSwitch] = []


class AttachmentOut(BaseModel):
    """What a policy is attached to: an agent as its job, or a connection as its cap."""

    kind: AttachedAs
    agent_id: uuid.UUID | None = None
    connection_id: uuid.UUID | None = None
    name: str  # the agent's or the connection's
    private: bool | None = None  # a cap's destination: Private or Cloud


class PolicyOut(PolicyIn):
    """A policy with its tabs, what it is attached to, and the Graphs it covers."""

    id: uuid.UUID
    builtin: bool
    version: int
    attached: list[AttachmentOut]
    graphs: list[str]
    updated_at: datetime


async def _policy(session: AsyncSession, policy_id: uuid.UUID) -> AccessPolicy:
    row = await session.get(AccessPolicy, policy_id)
    if row is None:
        raise PolicyNotFound("No such policy.")
    return row


async def _graph(session: AsyncSession, name: str) -> Graph:
    graph = await session.scalar(select(Graph).where(Graph.name == name))
    if graph is None:
        raise PolicyInvalid(f"There is no Graph named {name!r}.")
    return graph


async def _out(session: AsyncSession, row: AccessPolicy) -> PolicyOut:
    graphs = {g.id: g.name for g in await session.scalars(select(Graph))}
    models = {m.id: m.name for m in await session.scalars(select(Model))}
    connections = {c.id: c for c in await session.scalars(select(Connection))}
    agents = {a.id: a.name for a in await session.scalars(select(Agent))}
    networks = await private_networks(session)

    def rows[T](kind: type[T]) -> Any:
        return select(kind).where(kind.policy_id == row.id)  # type: ignore[attr-defined]

    pm = list(await session.scalars(rows(PolicyModel)))
    pf = list(await session.scalars(rows(PolicyField)))
    pr = list(await session.scalars(rows(PolicyRecords)))
    attached = []
    for a in await session.scalars(select(PolicyAttachment).where(PolicyAttachment.policy_id == row.id)):
        if a.agent_id is not None:
            attached.append(AttachmentOut(kind=a.kind, agent_id=a.agent_id, name=agents.get(a.agent_id, "")))
        elif a.connection_id in connections:
            c = connections[a.connection_id]
            attached.append(
                AttachmentOut(kind=a.kind, connection_id=c.id, name=c.name, private=await is_private(c, networks))
            )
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
        records=[WhichRecords(graph=graphs[r.graph_id], type=r.type, filter=r.filter) for r in pr],
        paths=[
            PathAccess(connection_id=p.connection_id, path=p.path, access=p.access)
            for p in await session.scalars(rows(PolicyPath))
        ],
        tools=[
            ToolSwitch(connection_id=t.connection_id, tool=t.tool, on=t.on)
            for t in await session.scalars(rows(PolicyTool))
        ],
        attached=attached,
        graphs=sorted(graphs[g] for g in used) if not row.builtin else sorted(graphs.values()),
        updated_at=row.updated_at,
    )


async def list_policies(
    session: AsyncSession, *, graph: str | None = None, kind: AttachedAs | None = None
) -> list[PolicyOut]:
    """Every policy, the built-in first, then by name; filtered to those covering ``graph`` or attached as ``kind``."""
    await ensure_starter(session)
    rows = await session.scalars(select(AccessPolicy).order_by(AccessPolicy.builtin.desc(), AccessPolicy.name))
    found = [await _out(session, r) for r in rows]
    if graph is not None:
        found = [p for p in found if graph in p.graphs]
    if kind is not None:
        found = [p for p in found if any(a.kind is kind for a in p.attached)]
    return found


async def get_policy(session: AsyncSession, policy_id: uuid.UUID) -> PolicyOut:
    """One policy with its four tabs and what it is attached to."""
    return await _out(session, await _policy(session, policy_id))


def _rank(level: Level) -> int:
    return LEVELS.index(level)


def shows_more(before: PolicyIn | None, after: PolicyIn) -> bool:
    """Whether ``after`` lets anything see more than ``before``: a model, path or tool added or raised, a field raised
    above what it had, or a record filter dropped or changed."""
    was = before or PolicyIn(name=after.name)
    models = {(m.graph, m.model): m.default_level for m in was.models}
    for m in after.models:
        held = models.get((m.graph, m.model))
        if held is None or _rank(m.default_level) > _rank(held):
            return True
    fields = {(f.graph, f.target): f.level for f in was.fields}
    for f in after.fields:
        model_default = next(
            (lv for (g, name), lv in models.items() if g == f.graph and f.target.split(".")[0] == name), Level.HIDDEN
        )
        held = fields.get((f.graph, f.target), model_default)
        if _rank(f.level) > _rank(held):
            return True
    records = {(r.graph, r.type): r.filter for r in was.records}
    if any(records.get((r.graph, r.type)) != r.filter for r in after.records if (r.graph, r.type) in records):
        return True
    if set(records) - {(r.graph, r.type) for r in after.records}:
        return True
    paths = {(p.connection_id, p.path): p.access for p in was.paths}
    for p in after.paths:
        held = paths.get((p.connection_id, p.path), FileAccess.NONE)
        if ACCESS_ORDER.index(p.access) > ACCESS_ORDER.index(held):
            return True
    tools = {(t.connection_id, t.tool): t.on for t in was.tools}
    return any(t.on and not tools.get((t.connection_id, t.tool), False) for t in after.tools)


async def _check(session: AsyncSession, principal: Principal, data: PolicyIn) -> dict[str, Graph]:
    """Refuse what cannot be saved: an unknown Graph or model, a target that matches nothing, a store or server that
    is not the caller's, or a duplicate row."""
    graphs = {
        name: await _graph(session, name)
        for name in {*(m.graph for m in data.models), *(f.graph for f in data.fields), *(r.graph for r in data.records)}
    }
    for name, graph in graphs.items():
        models = await actives(session, graph)
        known = {m.name for m, _ in models}
        for m in (m for m in data.models if m.graph == name):
            if m.model not in known:
                raise PolicyInvalid(f"{name} has no published model {m.model!r}.")
        for f in (f for f in data.fields if f.graph == name):
            if not resolve_target(f.target, models):
                raise PolicyInvalid(f"{f.target} matches no field in {name}'s published models.")
        for r in (r for r in data.records if r.graph == name):
            if len(r.type.split(".")) != 2 or r.type.split(".")[0] not in known:
                raise PolicyInvalid(f"{r.type} is not a type of {name}'s published models.")
    mine = {c.id: c for c in await list_connections(session, principal.user_id)}
    for p in data.paths:
        if p.connection_id not in mine:
            raise PolicyInvalid("A file store in Files is not one of your connections.")
    for t in data.tools:
        if t.connection_id not in mine or not issubclass(connector_kind(mine[t.connection_id].kind), ToolConnector):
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
        PolicyRecords(policy_id=row.id, graph_id=graphs[r.graph].id, type=r.type, filter=r.filter) for r in data.records
    )
    session.add_all(
        PolicyPath(policy_id=row.id, connection_id=p.connection_id, path=p.path, access=p.access) for p in data.paths
    )
    session.add_all(
        PolicyTool(policy_id=row.id, connection_id=t.connection_id, tool=t.tool, on=t.on) for t in data.tools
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
) -> PolicyOut:
    """Make a policy, or replace one's tabs; showing more needs a fresh sign-in."""
    row = await _policy(session, policy_id) if policy_id else None
    if row is not None and row.builtin:
        raise PolicyInUse(f"{row.name} is built in; duplicate it to change it.")
    before = await _out(session, row) if row else None
    more = shows_more(before, data)
    if more:
        require_fresh(principal)
    graphs = await _check(session, principal, data)
    if row is None:
        row = AccessPolicy(name=data.name, note=data.note)
        session.add(row)
    else:
        row.name, row.note, row.version = data.name, data.note, row.version + 1
    try:
        await session.flush()
    except IntegrityError as error:
        raise PolicyInvalid(f"A policy named {data.name!r} already exists.") from error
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
    return await _out(session, row)


async def delete_policy(
    session: AsyncSession, principal: Principal, context: AccessContext, policy_id: uuid.UUID
) -> None:
    """Delete a policy that is neither built in nor attached."""
    row = await _policy(session, policy_id)
    if row.builtin:
        raise PolicyInUse(f"{row.name} is built in.")
    if await session.scalar(select(func.count()).where(PolicyAttachment.policy_id == row.id)):
        raise PolicyInUse(f"{row.name} is attached; detach it first.")
    before = await _out(session, row)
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
    row = await _policy(session, policy_id)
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
    return await _out(session, row)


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
    row = await _policy(session, policy_id)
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
    return await _out(session, row)


WORD = re.compile(r"[a-z0-9]+")


def _words(text: str) -> set[str]:
    """The words of ``text``, lowercased, each also without a plural ``s``."""
    found = set(WORD.findall(text.lower()))
    return found | {w[:-1] for w in found if len(w) > 3 and w.endswith("s")}


def _named(name: str, words: set[str]) -> bool:
    """Whether ``name`` (``CarePlan``, ``care_plan``) is in ``words``, whole or as its parts joined."""
    parts = [p.lower() for p in re.findall(r"[A-Z]?[a-z0-9]+|[A-Z]+(?![a-z])", name)]
    return name.lower() in words or (bool(parts) and all(p in words for p in parts))


async def suggest(session: AsyncSession, principal: Principal, *, agent_id: uuid.UUID) -> PolicyIn:
    """A draft policy from an agent's instructions: the models, fields and tools they name; nothing is saved.

    The models the instructions name, in the caller's Graphs, at Metadata only; each field they name at Readable;
    each MCP server tool they name, switched off, for the person to switch on.
    """
    agent = await session.get(Agent, agent_id)
    if agent is None or agent.user_id != principal.user_id:
        raise PolicyNotFound("No such agent.")
    words = _words(agent.instructions)
    draft = PolicyIn(name=f"{agent.name} job")
    for graph in await session.scalars(select(Graph).where(Graph.owner_id == principal.user_id).order_by(Graph.name)):
        for model, content in await actives(session, graph):
            hits = [
                (t.name, p.name)
                for t in [*content.node_types, *content.edge_types]
                for p in t.properties
                if _named(p.name, words) and (_named(t.name, words) or _named(model.name, words))
            ]
            types = [t.name for t in [*content.node_types, *content.edge_types] if _named(t.name, words)]
            if not (hits or types or _named(model.name, words)):
                continue
            draft.models.append(ModelLevel(graph=graph.name, model=model.name))
            draft.fields.extend(
                FieldLevel(graph=graph.name, target=f"{model.name}.{t}.{p}", level=Level.READABLE) for t, p in hits
            )
    for connection in await list_connections(session, principal.user_id):
        if not issubclass(connector_kind(connection.kind), ToolConnector):
            continue
        for name in connection.tool_access or {}:
            if _named(name, words):
                draft.tools.append(ToolSwitch(connection_id=connection.id, tool=name, on=False))
    return draft
