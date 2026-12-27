"""The compiled policy: what one agent may carry to one destination, resolved once and read per field.

A policy's rows are resolved against a Graph's active versions into a ``GraphView``: per ``Model.Type``, each
property's level. A policy's rows are cached by its ``version``, so a change rebuilds them; once a run's ``Reach``
is made, the gateway's check reads dicts, never the database::

    reach = await compile_reach(session, agent_id=agent.id, destination=provider, graph=graph)
    reach.field("Care.Patient", "name")       # Resolved(level=Level.MASKED, limited_by="cap")
    reach.path(store.id, "notes/a.md")        # Resolved(access=FileAccess.READ, limited_by="job")
    reach.tool(server.id, "post_message", in_settings=True)  # Resolved(mode=Mode.DENY, limited_by="job")
    reach.tool(None, "read_model")            # Resolved(mode=Mode.ALLOW): Invana's own, not named by the job

What a call carries is the lower of the agent's **job** and the destination's **cap**; the Graph's owner sees every
value, so nothing limits people. A field's level in one policy: a ``Model.Type.field`` row, else a ``Model.Type``
row, else a ``*.field`` row, else the strictest ``tag:`` row that reaches it, else its model's default; a model the
policy does not cover is Hidden. The built-in **Metadata only** covers every model at Metadata only.

A path: ``*`` matches within one folder and ``**`` across folders (``matches``); the most specific glob that matches
wins, and a ``none`` that matches always wins; a store or path not listed is None. A cap limits reading only; writing
is the job's alone. A tool: its switch in Settings, then its mode in the job, the stricter winning; a job that does
not name one of Invana's own tools allows it, one that does not name an MCP tool denies it. An MCP server's cap must
be attached, and limits only what the call carries.
"""

import functools
import glob
import re
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.connectors.connections import Connection
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.models.targets import TAG_TARGET, resolve_target
from invana.backend.policies.models import (
    LEVELS,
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

type Side = Literal["job", "cap", "settings"]


@dataclass(frozen=True)
class GraphView:
    """One policy resolved against one Graph's active versions."""

    models: dict[str, Level]  # covered model name → the level of its fields not listed
    fields: dict[str, dict[str, Level]]  # Model.Type → property → level
    records: dict[str, list[dict]]  # Model.Type → its QueryPlan filters, every one holding

    def level(self, type_name: str, prop: str) -> Level:
        """The level this policy gives ``prop`` of ``type_name`` (``Model.Type``)."""
        model = type_name.split(".", 1)[0]
        if model not in self.models:
            return Level.HIDDEN
        return self.fields.get(type_name, {}).get(prop, self.models[model])


@functools.cache
def _pattern(path_glob: str) -> re.Pattern[str]:
    return re.compile(glob.translate(path_glob, recursive=True, include_hidden=True, seps="/"))


def matches(path: str, path_glob: str) -> bool:
    """Whether ``path`` is under ``path_glob``: ``*`` matches within one folder, ``**`` across folders
    (``cases/*`` holds ``cases/a.md``, not ``cases/sealed/b.md``; ``cases/**`` holds both)."""
    return _pattern(path_glob).fullmatch(path) is not None


def access_of(matched: list[tuple[str, FileAccess]]) -> FileAccess:
    """What a path gets from the rows (glob, access) that match it: a ``none`` wins, then the most specific glob; no
    row is None."""
    if not matched or any(access is FileAccess.NONE for _, access in matched):
        return FileAccess.NONE
    return max(matched, key=lambda m: len(m[0].replace("*", "")))[1]


@dataclass(frozen=True)
class Policy:
    """One policy's rows, as loaded."""

    id: uuid.UUID
    name: str
    version: int
    builtin: bool
    models: tuple[PolicyModel, ...]
    fields: tuple[PolicyField, ...]
    records: tuple[PolicyRecords, ...]
    paths: dict[uuid.UUID, tuple[tuple[str, FileAccess], ...]]
    tools: dict[uuid.UUID | None, dict[str, Mode]]  # server (None: Invana's own) → tool → mode

    def path(self, connection_id: uuid.UUID, path: str) -> FileAccess:
        """How much of ``path`` on the store ``connection_id`` this policy gives."""
        return access_of([(g, access) for g, access in self.paths.get(connection_id, ()) if matches(path, g)])

    def tool(self, connection_id: uuid.UUID | None, tool: str) -> Mode:
        """This policy's mode for ``tool`` of the server ``connection_id`` (None: one of Invana's own); one it does not
        name is ``allow`` for Invana's own and ``deny`` for an MCP server's."""
        return self.tools.get(connection_id, {}).get(tool, Mode.ALLOW if connection_id is None else Mode.DENY)


_POLICIES: dict[tuple[uuid.UUID, int], Policy] = {}


async def load_policy(session: AsyncSession, policy_id: uuid.UUID) -> Policy | None:
    """The policy ``policy_id`` with its rows, from the cache while its ``version`` holds; None when it is gone."""
    row = await session.get(AccessPolicy, policy_id)
    if row is None:
        return None
    key = (row.id, row.version)
    if (cached := _POLICIES.get(key)) is not None:
        return cached

    def rows[T](kind: type[T]) -> object:
        return select(kind).where(kind.policy_id == row.id)  # type: ignore[attr-defined]

    paths: dict[uuid.UUID, list[tuple[str, FileAccess]]] = {}
    for p in await session.scalars(rows(PolicyPath)):  # type: ignore[call-overload]
        paths.setdefault(p.connection_id, []).append((p.path, p.access))
    tools: dict[uuid.UUID | None, dict[str, Mode]] = {}
    for t in await session.scalars(rows(PolicyTool)):  # type: ignore[call-overload]
        tools.setdefault(t.connection_id, {})[t.tool] = t.mode
    policy = Policy(
        id=row.id,
        name=row.name,
        version=row.version,
        builtin=row.builtin,
        models=tuple(await session.scalars(rows(PolicyModel))),  # type: ignore[call-overload]
        fields=tuple(await session.scalars(rows(PolicyField))),  # type: ignore[call-overload]
        records=tuple(await session.scalars(rows(PolicyRecords))),  # type: ignore[call-overload]
        paths={k: tuple(v) for k, v in paths.items()},
        tools=tools,
    )
    for stale in [k for k in _POLICIES if k[0] == row.id]:
        del _POLICIES[stale]
    _POLICIES[key] = policy
    return policy


def specificity(target: str) -> int:
    """How specific a target is: ``Model.Type.field`` 3, ``Model.Type`` 2, ``*.field`` 1, ``tag:`` 0."""
    if target.startswith(TAG_TARGET):
        return 0
    parts = target.split(".")
    if parts[0] == "*":
        return 1
    return 3 if len(parts) == 3 else 2


def view_of(
    covered: dict[str, Level],
    rows: list[tuple[str, Level]],
    records: dict[str, list[dict]],
    models: list[tuple[Model, Content]],
) -> GraphView:
    """One Graph's policy rows resolved against its active ``models``: ``covered`` model name → its default level,
    ``rows`` (target, level), ``records`` ``Model.Type`` → its Which records filters."""
    chosen: dict[str, dict[str, tuple[int, Level]]] = {}
    for target, level in sorted(rows, key=lambda r: specificity(r[0])):
        rank = specificity(target)
        for type_name, prop, _ in resolve_target(target, models):
            held = chosen.setdefault(type_name, {}).get(prop)
            if held is None or rank > held[0] or (rank == held[0] and LEVELS.index(level) < LEVELS.index(held[1])):
                chosen[type_name][prop] = (rank, level)
    fields = {t: {p: lv for p, (_, lv) in props.items()} for t, props in chosen.items()}
    return GraphView(models=covered, fields=fields, records=records)


def graph_view(policy: Policy, graph_id: uuid.UUID, models: list[tuple[Model, Content]]) -> GraphView:
    """``policy`` resolved against one Graph's active ``models``."""
    if policy.builtin:
        covered = {m.name: Level.METADATA_ONLY for m, _ in models}
    else:
        names = {m.id: m.name for m, _ in models}
        covered = {
            names[r.model_id]: r.default_level for r in policy.models if r.graph_id == graph_id and r.model_id in names
        }
    rows = [(f.target, f.level) for f in policy.fields if f.graph_id == graph_id]
    return view_of(covered, rows, {r.type: r.filter for r in policy.records if r.graph_id == graph_id}, models)


@dataclass(frozen=True)
class Resolved:
    """What one field, path or tool gets, and which side limited it (None when nothing did)."""

    level: Level | None = None
    access: FileAccess | None = None
    mode: Mode | None = None
    job: Level | FileAccess | Mode | None = None
    cap: Level | FileAccess | bool | None = None
    limited_by: Side | None = None


@dataclass
class Reach:
    """What one agent may carry to one destination, in one Graph or none."""

    job: Policy | None
    cap: Policy | None
    job_view: GraphView | None = None
    cap_view: GraphView | None = None
    lower: Level = Level.READABLE  # a session's own lower limit
    models: tuple[str, ...] = ()  # the Graph's active models: the ones a policy can cover

    def hidden(
        self, model: str, type_name: str | None = None, prop: str | None = None, *, connection: str | None = None
    ) -> dict[str, Any] | None:
        """What keeps ``model`` (or ``prop`` of its ``type_name``) from the LLM, as the person is shown it:
        ``{model, type?, side, policy, policy_id?, connection?}``, the job's side first, then the cap's (``connection``
        names the LLM the cap is on). None when both cover it, when it is not an
        active model, which no policy can cover, or when there is no job or no cap at all: that is ``access.no_job``
        or ``access.no_cap``, refused on its own."""
        if model not in self.models or self.job is None or self.cap is None:
            return None
        side: Literal["job", "cap"] | None = None
        if prop is not None and type_name is not None:
            found = self.field(f"{model}.{type_name}", prop)
            if found.level.unnamed and found.limited_by in ("job", "cap"):
                side = "job" if found.limited_by == "job" else "cap"
        elif self.job_view is None or model not in self.job_view.models:
            side = "job"
        elif self.cap_view is None or model not in self.cap_view.models:
            side = "cap"
        if side is None:
            return None
        policy = self.job if side == "job" else self.cap
        item: dict[str, Any] = {"model": model, "side": side, "policy": policy.name if policy else None}
        item |= {"type": type_name} if type_name else {}
        item |= {"policy_id": str(policy.id)} if policy else {}
        item |= {"connection": connection} if side == "cap" and connection else {}
        return item

    def blame(self, side: Literal["job", "cap"]) -> dict[str, Any]:
        """The ``side`` that refuses and its policy, as ``Refused`` takes them."""
        policy = self.job if side == "job" else self.cap
        return {"side": side, "policy_id": policy.id if policy else None, "policy": policy.name if policy else None}

    def field(self, type_name: str, prop: str) -> Resolved:
        """The level ``prop`` of ``type_name`` is carried at: the lowest of job, cap and the session."""
        job = self.job_view.level(type_name, prop) if self.job_view else Level.HIDDEN
        cap = self.cap_view.level(type_name, prop) if self.cap_view else Level.HIDDEN
        sides: list[tuple[Side | None, Level]] = [("job", job), ("cap", cap), (None, self.lower)]
        side, level = min(sides, key=lambda s: LEVELS.index(s[1]))
        limited = side if LEVELS.index(level) < LEVELS.index(Level.READABLE) else None
        return Resolved(level=level, job=job, cap=cap, limited_by=limited)

    def path(self, connection_id: uuid.UUID, path: str, *, write: bool = False) -> Resolved:
        """How much of ``path`` the agent gets; a write needs Read and write in the job, whatever the cap says."""
        job = self.job.path(connection_id, path) if self.job else FileAccess.NONE
        if write:
            ok = job is FileAccess.READ_WRITE
            return Resolved(access=job, job=job, limited_by=None if ok else "job")
        cap = self.cap.path(connection_id, path) if self.cap else FileAccess.NONE
        if job is FileAccess.NONE:
            return Resolved(access=FileAccess.NONE, job=job, cap=cap, limited_by="job")
        if cap is FileAccess.NONE:
            return Resolved(access=FileAccess.NONE, job=job, cap=cap, limited_by="cap")
        return Resolved(access=FileAccess.READ, job=job, cap=cap)

    def tool(self, server_id: uuid.UUID | None, tool: str, *, in_settings: bool = True) -> Resolved:
        """The mode the agent calls ``tool`` of a server (None: one of Invana's own) at: off in Settings
        (``in_settings``, the guard's switch) is ``deny``, then the job's mode; an MCP tool needs a cap attached. With
        no job, Invana's own tools are ``allow``, as the gateway refuses what a job-less agent sends."""
        if not in_settings:
            return Resolved(mode=Mode.DENY, limited_by="settings")
        default = Mode.ALLOW if server_id is None else Mode.DENY
        job = self.job.tool(server_id, tool) if self.job else default
        if job is Mode.DENY:
            return Resolved(mode=Mode.DENY, job=job, limited_by="job")
        if server_id is not None and self.cap is None:
            return Resolved(mode=Mode.DENY, job=job, limited_by="cap")
        return Resolved(mode=job, job=job, cap=server_id is not None, limited_by="job" if job is Mode.ASK else None)


async def attached(
    session: AsyncSession, *, agent_id: uuid.UUID | None = None, connection_id: uuid.UUID | None = None
) -> uuid.UUID | None:
    """The policy attached to an agent as its job, or to a connection as its cap; None when none is."""
    if agent_id is not None:
        where = (PolicyAttachment.agent_id == agent_id, PolicyAttachment.kind == AttachedAs.JOB)
    else:
        where = (PolicyAttachment.connection_id == connection_id, PolicyAttachment.kind == AttachedAs.CAP)
    return await session.scalar(select(PolicyAttachment.policy_id).where(*where))


async def compile_reach(
    session: AsyncSession, *, agent_id: uuid.UUID | None, destination: Connection | None, graph: Graph | None
) -> Reach:
    """What ``agent_id`` may carry to ``destination`` in ``graph``: its job and the destination's cap, each resolved
    against the Graph's active versions."""
    job_id = await attached(session, agent_id=agent_id) if agent_id else None
    cap_id = await attached(session, connection_id=destination.id) if destination else None
    reach = Reach(
        job=await load_policy(session, job_id) if job_id else None,
        cap=await load_policy(session, cap_id) if cap_id else None,
    )
    if graph is not None:
        models = await actives(session, graph)
        reach.models = tuple(m.name for m, _ in models)
        reach.job_view = graph_view(reach.job, graph.id, models) if reach.job else None
        reach.cap_view = graph_view(reach.cap, graph.id, models) if reach.cap else None
    return reach
