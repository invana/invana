"""Who gains from a change of a policy, before it is saved: every agent it is the job of, at every place it sends, and
every agent that can still send to a destination it caps; what each gains, and what keeps the rest from it::

    out = await impact(session, pool, principal, policy_id, tabs)  # nothing is saved
    out.gains[0].paths                                             # what the first agent would newly read there
    out.gains[0].held                                              # what the change opens and this agent doesn't gain
    await confirm(session, principal, policy_id, tabs, out.seen)   # GainsChanged when that list no longer holds

Whether a path is gained comes from the paths alone (``some_path``); the store's list only counts its files, so a store
that can't be listed changes no answer but a number. At an MCP server, a path gained is one its agent's calls may follow
a read of.
"""

import contextlib
import hashlib
import json
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.auth.fresh import is_fresh
from invana.backend.access.identity.models import Principal
from invana.backend.ai.agents import Agent, builtin_of
from invana.backend.connectors.connections import Connection, connector_kind
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.datasets.files import FileConnector
from invana.backend.connectors.sources.llm.access import in_use
from invana.backend.core.errors import InvanaError
from invana.backend.ontology.models.base import Model
from invana.backend.policies.compiled import Policy, attached, load_policy, matches
from invana.backend.policies.destinations import destination_kind
from invana.backend.policies.errors import GainsChanged, PolicyNotFound
from invana.backend.policies.models import (
    LEVELS,
    MODES,
    AttachedAs,
    FileAccess,
    Level,
    Mode,
    PolicyAttachment,
    PolicyField,
    PolicyModel,
    PolicyRecords,
)
from invana.backend.policies.overview import SHOWN, Kind, Scope, fields_of, llm_of
from invana.backend.policies.paths import Rows, decider, given, some_path
from invana.backend.policies.store import PolicyIn, check_tabs, get_policy, own_policy, shows_more

type Sends = Literal["always", "fallback", "earlier"]


class FieldGain(BaseModel):
    """A field an agent would get more of, and the level it would get it at."""

    graph: str
    target: str  # Model.Type.field
    level: Level


class PathGain(BaseModel):
    """A path an agent would newly read, the part of it that its job gives, and the store's files that opens to it."""

    connection_id: uuid.UUID
    path: str
    job_path: str  # the job's glob that gives it; the same as ``path`` when the job names it, or is what changes
    part: bool  # the job gives only a part of ``path``
    files: int | None  # the files listed that it newly reads; null: the store can't be listed
    more_files: bool  # the store holds more than the files listed


class HeldBack(BaseModel):
    """Something the change opens that an agent does not gain, and what keeps it from the agent."""

    target: str | None  # a field, a model none of whose fields it gets, or a path; null: everything, or every file
    by: Literal["no_job", "job", "no_cap", "cap"]
    policy: str | None  # the job or the cap that holds it back
    level: Level | FileAccess | None  # what that policy gives; ``none`` for a path


class Gain(BaseModel):
    """What one agent would get more of at one destination, were the policy changed; every list empty is nothing, and
    ``held`` says why."""

    agent_id: uuid.UUID
    agent: str
    destination_id: uuid.UUID
    destination: str
    kind: Kind
    private: bool
    sends: Sends  # fallback: only when its LLM fails; earlier: only from a conversation started before it was moved
    by_job: bool  # the policy is its job, so it gains through that
    fields: list[FieldGain]  # the first few
    more_fields: int
    paths: list[PathGain]
    tools: list[str]
    held: list[HeldBack]  # the first few
    more_held: int


class Impact(BaseModel):
    """Who gains from a change of a policy; nothing is saved."""

    seen: str  # stands for this list: sent back on saving, it is refused when who gains what has changed
    raises: bool  # a destination the policy caps may be sent more
    fresh: bool  # saving asks for a fresh sign-in, the last one being too old
    gains: list[Gain]


@dataclass
class _Change:
    """What one agent's job and one cap make of the change: what is gained, what is held back and by which rows."""

    fields: list[FieldGain] = field(default_factory=list)
    paths: list[_Opened] = field(default_factory=list)
    held: list[HeldBack] = field(default_factory=list)


@dataclass
class _Opened:
    """A path gained: whether a file of the store, by the globs that match it, is one it opens."""

    gain: PathGain
    globs: list[str]
    opens: Callable[[frozenset[str]], bool]
    limits: Rows  # the rows of the other side that reach it: they decide which part of the path is gained


@dataclass
class _Row:
    """A row of the list with nothing cut, as ``seen`` stands for it."""

    agent: Agent
    destination: Connection
    kind: Kind
    private: bool
    sends: Sends
    by_job: bool
    change: _Change
    tools: list[str]


async def policy_from(session: AsyncSession, principal: Principal, base: Policy, tabs: PolicyIn) -> Policy:
    """``base`` with ``tabs`` in place of its rows, as the compiled policy would read it; nothing is saved."""
    graphs = await check_tabs(session, principal, tabs)
    rows_m, rows_f, rows_r = [], [], []
    for m in tabs.models:
        graph = graphs[m.graph]
        model_id = await session.scalar(select(Model.id).where(Model.graph_id == graph.id, Model.name == m.model))
        rows_m.append(
            PolicyModel(policy_id=base.id, graph_id=graph.id, model_id=model_id, default_level=m.default_level)
        )
    rows_f = [
        PolicyField(policy_id=base.id, graph_id=graphs[f.graph].id, target=f.target, level=f.level) for f in tabs.fields
    ]
    rows_r = [
        PolicyRecords(
            policy_id=base.id, graph_id=graphs[r.graph].id, type=r.type, filter=[f.model_dump() for f in r.where]
        )
        for r in tabs.records
    ]
    paths: dict[uuid.UUID, list[tuple[str, FileAccess]]] = {}
    for p in tabs.paths:
        paths.setdefault(p.connection_id, []).append((p.path, p.access))
    tools: dict[uuid.UUID | None, dict[str, Mode]] = {}
    for t in tabs.tools:
        tools.setdefault(t.connection_id, {})[t.tool] = t.mode
    return Policy(
        id=base.id,
        name=tabs.name,
        version=base.version + 1,
        builtin=False,
        models=tuple(rows_m),
        fields=tuple(rows_f),
        records=tuple(rows_r),
        paths={k: tuple(v) for k, v in paths.items()},
        tools=tools,
    )


async def _earlier(session: AsyncSession, principal: Principal) -> dict[uuid.UUID, set[uuid.UUID]]:
    """Per agent, the LLM providers its conversations that can still go on send to: a conversation keeps the LLM it
    started with while that is in use, and one whose agent was deleted goes on as Explore."""
    from invana.backend.ai.sessions import Session, Source  # noqa: PLC0415 — sessions reads agents

    found: dict[uuid.UUID, set[uuid.UUID]] = {}
    rows = await session.execute(
        select(Session.agent_id, Session.llm, Connection)
        .join(Connection, Connection.id == Session.connection_id)
        .where(Session.user_id == principal.user_id, Session.source != Source.MCP)
        .ext(distinct_on(Session.agent_id, Session.llm, Connection.id))
    )
    for agent_id, llm, connection in rows.all():
        if in_use(connection, llm):
            runs_as = agent_id or (await builtin_of(session, principal.user_id, "explore")).id
            found.setdefault(runs_as, set()).add(connection.id)
    return found


async def _sends(
    session: AsyncSession, agent: Agent, job: Policy | None, earlier: set[uuid.UUID]
) -> dict[uuid.UUID, Sends]:
    """Every destination the agent can still send to, and when it does: its LLM and the MCP servers its job lets it
    call always, its fallback only when that LLM fails, and an LLM it was moved from only in earlier conversations."""
    found: dict[uuid.UUID, Sends] = {}
    if (own := await llm_of(session, agent)) is not None:
        found[own] = "always"
    if agent.fallback_connection_id is not None and agent.fallback_llm is not None:
        found.setdefault(agent.fallback_connection_id, "fallback")
    for connection_id in sorted(earlier, key=str):
        found.setdefault(connection_id, "earlier")
    for server_id, modes in (job.tools if job else {}).items():
        if server_id is not None and any(mode is not Mode.DENY for mode in modes.values()):
            found[server_id] = "always"
    return found


type _Sides = tuple[Policy | None, Policy | None]  # the job and the cap


def _change_of(scope: Scope, policy: tuple[Policy, Policy], before: _Sides, after: _Sides) -> _Change:
    """What an agent with these job and cap gains from ``policy`` going from its first to its second."""
    if after[0] is None:
        return _Change(held=[HeldBack(target=None, by="no_job", policy=None, level=None)])
    if after[1] is None:
        return _Change(held=[HeldBack(target=None, by="no_cap", policy=None, level=None)])
    change = _Change()
    by: Literal["job", "cap"] = "job" if after[1] is policy[1] else "cap"
    other = after[0] if by == "job" else after[1]
    _fields(scope, policy, before, after, by, change)
    for store in sorted(policy[1].paths, key=str):
        _paths(store, policy, after, by, change)
    if other is not policy[1] and not any(a is not FileAccess.NONE for rows in other.paths.values() for _, a in rows):
        closed = [h for h in change.held if h.level is FileAccess.NONE]
        if closed:  # it reads no file at all: said once
            change.held = [h for h in change.held if h.level is not FileAccess.NONE]
            change.held.append(closed[0].model_copy(update={"target": None}))
    return change


def _fields(
    scope: Scope,
    policy: tuple[Policy, Policy],
    before: _Sides,
    after: _Sides,
    by: Literal["job", "cap"],
    change: _Change,
) -> None:
    """Add to ``change`` each field ``policy`` raises: gained at the level the agent would get, else held back."""
    alone = (scope.reaches(policy[0], None), scope.reaches(policy[1], None))
    sides = (scope.reaches(*before), scope.reaches(*after))
    for (graph, models, p0), (_, _, p1), (_, _, r0), (_, _, r1) in zip(*alone, *sides, strict=True):
        for model, content in models:
            named, held = [], []
            of_model = fields_of([(model, content)])
            for type_name, prop in of_model:
                was, now = p0.field(type_name, prop).job, p1.field(type_name, prop).job
                if LEVELS.index(now) <= LEVELS.index(was):  # type: ignore[arg-type]
                    continue
                target, found = f"{type_name}.{prop}", r1.field(type_name, prop)
                named.append(target)
                if LEVELS.index(found.level) > LEVELS.index(r0.field(type_name, prop).level):  # type: ignore[arg-type]
                    change.fields.append(FieldGain(graph=graph.name, target=target, level=found.level))  # type: ignore[arg-type]
                else:
                    level = found.job if by == "job" else found.cap
                    name = (after[0] if by == "job" else after[1]).name  # type: ignore[union-attr]
                    held.append(HeldBack(target=target, by=by, policy=name, level=level))  # type: ignore[arg-type]
            view = (r1.job_view if by == "job" else r1.cap_view) if held else None
            if len(held) > 1 and view and all(view.level(t, p).unnamed for t, p in of_model):  # none of the model
                held = [held[0].model_copy(update={"target": model.name, "level": Level.HIDDEN})]
            change.held += held


def _paths(
    store: uuid.UUID,
    policy: tuple[Policy, Policy],
    after: _Sides,
    by: Literal["job", "cap"],
    change: _Change,
) -> None:
    """Add to ``change`` each path of ``store`` that ``policy`` opens: gained where the other side gives it too, else
    held back. A file is counted under the one path that decides it."""
    was, now = list(policy[0].paths.get(store, ())), list(policy[1].paths.get(store, ()))
    sides = [list(p.paths.get(store, ())) if p else [] for p in after]
    globs = [g for rows in (was, now, *sides) for g, _ in rows]

    def reads(rows: Rows, on: frozenset[str]) -> bool:
        return given(rows, on) is not FileAccess.NONE

    other = after[0] if by == "job" else after[1]
    limits: Rows = [] if other is policy[1] or other is None else list(other.paths.get(store, ()))
    for path, access in now:
        if access is FileAccess.NONE:
            continue

        def opened(on: frozenset[str], path: str = path) -> bool:
            return decider(now, on) == path and not reads(was, on)

        def gained(on: frozenset[str], opened: Callable[[frozenset[str]], bool] = opened) -> bool:
            return opened(on) and all(reads(rows, on) for rows in sides)

        if not some_path(globs, opened, needs=[path]):
            continue
        if not some_path(globs, gained, needs=[path]):
            name = other.name if other else None
            change.held.append(HeldBack(target=path, by=by, policy=name, level=FileAccess.NONE))
            continue
        reach_it = [(g, a) for g, a in limits if some_path([path, g], lambda on: len(on) == 2, needs=[path])]
        for job_path, part, opens in _parts(path, globs, gained, limits if by == "job" else []):
            gain = PathGain(connection_id=store, path=path, job_path=job_path, part=part, files=None, more_files=False)
            change.paths.append(_Opened(gain, globs, opens, reach_it))


def _parts(
    path: str, globs: list[str], gained: Callable[[frozenset[str]], bool], job: Rows
) -> Iterator[tuple[str, bool, Callable[[frozenset[str]], bool]]]:
    """The job's globs that give ``path``: the closest one that holds it whole, else each that gives a part of it;
    whether it is a part, and the paths each decides. ``path`` itself with no ``job`` to give it: it is the job that
    changes, or both are."""
    if not job:
        yield path, False, gained
        return
    reading = sorted((g for g, a in job if a is not FileAccess.NONE), key=lambda g: (-len(g.replace("*", "")), g))
    for whole in reading:
        if whole == path or not some_path([path, whole], lambda on, w=whole: path in on and w not in on, needs=[path]):
            yield whole, False, gained
            return
    for part in reading:

        def opens(on: frozenset[str], part: str = part) -> bool:
            return gained(on) and decider(job, on) == part

        if some_path(globs, opens, needs=[path]):
            yield part, True, opens


async def _rows(session: AsyncSession, principal: Principal, scope: Scope, before: Policy, after: Policy) -> list[_Row]:
    """The list, nothing cut and no file counted."""
    earlier = await _earlier(session, principal)
    known: dict[tuple[uuid.UUID | None, uuid.UUID | None], _Change] = {}
    out = []
    for agent in await session.scalars(select(Agent).where(Agent.user_id == principal.user_id).order_by(Agent.name)):
        job_id = await attached(session, agent_id=agent.id)
        job = await load_policy(session, job_id) if job_id else None
        job_is = job_id == before.id
        new_job = after if job_is else job
        for destination_id, sends in (await _sends(session, agent, new_job, earlier.get(agent.id, set()))).items():
            cap_id = await attached(session, connection_id=destination_id)
            cap_is = cap_id == before.id
            if not (job_is or cap_is):
                continue
            destination = await session.get(Connection, destination_id)
            kind = destination_kind(destination) if destination else None
            if destination is None or kind is None:
                continue
            if (job_id, cap_id) not in known:
                cap = await load_policy(session, cap_id) if cap_id else None
                sides = (job, cap), (new_job, after if cap_is else cap)
                known[job_id, cap_id] = _change_of(scope, (before, after), *sides)
            tools = [
                t
                for c, ts in (after.tools.items() if job_is else ())
                for t, mode in ts.items()
                if MODES.index(mode) > MODES.index(before.tool(c, t))
            ]
            private = scope.private.get(destination_id, False)
            out.append(_Row(agent, destination, kind, private, sends, job_is, known[job_id, cap_id], tools))
    return out


def _digest(version: int, rows: list[_Row]) -> str:
    """What stands for the list: the policy's version and who gains which fields, paths and tools, with the rows that
    say which part of a path; without file counts, which change as files come and go."""

    def path(o: _Opened) -> list[object]:
        limits = sorted([g, access is FileAccess.NONE] for g, access in o.limits)
        return [str(o.gain.connection_id), o.gain.path, o.gain.job_path, limits]

    gaining = [
        [
            str(r.agent.id),
            str(r.destination.id),
            sorted([f.graph, f.target, f.level.value] for f in r.change.fields),
            sorted(path(o) for o in r.change.paths),
            sorted(r.tools),
        ]
        for r in rows
        if r.change.fields or r.change.paths or r.tools
    ]
    return hashlib.sha256(json.dumps([version, sorted(gaining)]).encode()).hexdigest()


class _Stores:
    """The files of each store, listed once however many paths ask."""

    def __init__(self, session: AsyncSession, pool: ConnectorPool, principal: Principal) -> None:
        self.session, self.pool, self.principal = session, pool, principal
        self.listed: dict[uuid.UUID, tuple[list[str], bool] | None] = {}

    async def _names(self, connection_id: uuid.UUID) -> tuple[list[str], bool] | None:
        if connection_id not in self.listed:
            self.listed[connection_id] = None
            connection = await self.session.get(Connection, connection_id)
            if connection is not None and issubclass(connector_kind(connection.kind), FileConnector):
                with contextlib.suppress(InvanaError, OSError):
                    store = await self.pool.guarded(connection, self.principal)
                    self.listed[connection_id] = await store.file_names()
        return self.listed[connection_id]

    async def counted(self, opened: _Opened) -> PathGain:
        """The path with the files listed that it opens; null when its store can't be listed."""
        found = await self._names(opened.gain.connection_id)
        if found is None:
            return opened.gain
        names, more = found
        globs = set(opened.globs)
        files = sum(opened.opens(frozenset(g for g in globs if matches(n, g))) for n in names)
        return opened.gain.model_copy(update={"files": files, "more_files": more})


async def _before(session: AsyncSession, principal: Principal, policy_id: uuid.UUID) -> Policy:
    await own_policy(session, principal, policy_id)
    if (found := await load_policy(session, policy_id)) is None:
        raise PolicyNotFound("No such policy.")
    return found


async def impact(
    session: AsyncSession,
    pool: ConnectorPool,
    principal: Principal,
    policy_id: uuid.UUID,
    tabs: PolicyIn,
    version: int | None = None,
) -> Impact:
    """Who would get more, and of what, were the policy's tabs these: every agent it is the job of, at every place it
    sends, and every agent that can still send to a place it caps; what each does not gain says why. Each path counts
    the files it newly opens to that agent. ``version``: the policy's version ``tabs`` were made from; an older one is
    refused (``GainsChanged``), as saving them would undo what changed since."""
    before = await _before(session, principal, policy_id)
    if version is not None and version != before.version:
        raise GainsChanged(f"{before.name} has changed since it was loaded; load it again before changing it.")
    after = await policy_from(session, principal, before, tabs)
    scope = await Scope.load(session, principal)
    rows = await _rows(session, principal, scope, before, after)
    stores = _Stores(session, pool, principal)
    gains = [
        Gain(
            agent_id=r.agent.id,
            agent=r.agent.name,
            destination_id=r.destination.id,
            destination=r.destination.name,
            kind=r.kind,
            private=r.private,
            sends=r.sends,
            by_job=r.by_job,
            fields=r.change.fields[:SHOWN],
            more_fields=max(0, len(r.change.fields) - SHOWN),
            paths=[await stores.counted(o) for o in r.change.paths],
            tools=r.tools,
            held=r.change.held[:SHOWN],
            more_held=max(0, len(r.change.held) - SHOWN),
        )
        for r in rows
    ]
    saved = await get_policy(session, principal, policy_id)
    published = {graph.name: models for graph, models in scope.graphs}
    caps = await session.scalar(
        select(PolicyAttachment.id)
        .where(PolicyAttachment.policy_id == policy_id, PolicyAttachment.kind == AttachedAs.CAP)
        .limit(1)
    )
    return Impact(
        seen=_digest(before.version, rows),
        raises=caps is not None and shows_more(_capping(saved), _capping(tabs), published),
        fresh=shows_more(saved, tabs, published) and not is_fresh(principal),
        gains=gains,
    )


def _capping(tabs: PolicyIn) -> PolicyIn:
    """``tabs`` as a cap reads them: a cap limits neither tools nor writing."""
    paths = [
        p.model_copy(update={"access": FileAccess.READ}) if p.access is FileAccess.READ_WRITE else p for p in tabs.paths
    ]
    return tabs.model_copy(update={"tools": [], "paths": paths})


async def confirm(session: AsyncSession, principal: Principal, policy_id: uuid.UUID, tabs: PolicyIn, seen: str) -> None:
    """Refuse the change when who gains what is no longer the list ``seen`` stands for."""
    before = await _before(session, principal, policy_id)
    after = await policy_from(session, principal, before, tabs)
    scope = await Scope.load(session, principal)
    if _digest(before.version, await _rows(session, principal, scope, before, after)) != seen:
        raise GainsChanged("Who gains has changed since the list was shown, so nothing was saved; look at it again.")
