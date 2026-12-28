"""What raising a cap would open for one agent: what the cap refused to its runs and does not give by now, no further
than the agent's job gives it::

    out = await raise_of(session, agent, job, cap, since)
    out.fields    # each field refused, at the job's level; of a model or type refused whole, each field the job gives
    out.paths     # the job's paths those files and folders are under: Read, since a cap limits only reading
    out.closed    # the cap's own None paths over them: None always wins, so a raise leaves these shut

It is read from the refused steps that name this cap, so a refusal of the job, or of another cap, raises nothing.
"""

import uuid
from collections.abc import Callable
from datetime import datetime

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.ai.agents import Agent
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.store import actives
from invana.backend.policies.compiled import Policy, graph_view, matches
from invana.backend.policies.models import LEVELS, FileAccess, Level, RunStep, StepKind, StepState
from invana.backend.policies.overview import fields_of
from invana.backend.policies.paths import Rows, decider, given, some_path

FIELDS = ("access.field", "access.hidden")  # the refusals whose target is a field, a type or a model
PATHS = "access.path"

type Wanted = Callable[[frozenset[str]], bool]


class FieldRaise(BaseModel):
    """A field to raise, and the level the agent's job gives it."""

    graph: str
    target: str  # Model.Type.field
    level: Level
    was: Level  # what the cap gives it now


class StorePath(BaseModel):
    """A path of a file store: one to raise to Read, or one that stays None."""

    connection_id: uuid.UUID
    path: str


class Raise(BaseModel):
    """What the cap refused to the agent's runs and a raise would open; no field and no path is nothing to raise."""

    fields: list[FieldRaise] = []
    paths: list[StorePath] = []
    closed: list[StorePath] = []  # the cap's None paths over what was refused or is raised, which stay None


async def raise_of(
    session: AsyncSession, agent: Agent, job: Policy | None, cap: Policy | None, since: datetime | None
) -> Raise:
    """What ``cap`` refused to ``agent``'s runs since ``since``, in every Graph and store, and a raise would open; the
    built-in is never raised."""
    if job is None or cap is None or cap.builtin or since is None:
        return Raise()
    refused = (
        await session.execute(
            select(
                RunStep.refusal,
                RunStep.refusal_detail["target"].astext,
                RunStep.graph_id,
                RunStep.kind,
                RunStep.connection_id,
                RunStep.rows,
                RunStep.session_id,
            )
            .where(
                RunStep.agent_id == agent.id,
                RunStep.state == StepState.REFUSED,
                RunStep.refusal.in_((*FIELDS, PATHS)),
                RunStep.refusal_detail["side"].astext == "cap",
                RunStep.cap_policy_id == cap.id,
                RunStep.created_at >= since,
            )
            .distinct()
        )
    ).all()
    targets: dict[uuid.UUID, set[str]] = {}
    files: dict[uuid.UUID, set[str]] = {}
    folders: dict[uuid.UUID, set[str]] = {}
    held: dict[uuid.UUID, set[str]] = {}  # conversation → the files it read that a later step was refused for
    for code, target, graph_id, kind, store, rows, conversation in refused:
        if code != PATHS:
            if graph_id is not None and target:
                targets.setdefault(graph_id, set()).add(target)
        elif kind is StepKind.FILE_READ:
            if store is not None:
                into = folders if rows is not None or not target or target.endswith("/") else files
                into.setdefault(store, set()).add(target or "")
        elif conversation is not None and target:
            held.setdefault(conversation, set()).add(target)
    for store, path in await _read_in(session, held):
        files.setdefault(store, set()).add(path)
    out = Raise(fields=await _fields(session, job, cap, targets))
    for store in sorted({*files, *folders}, key=str):
        paths, closed = _paths(
            list(job.paths.get(store, ())),
            list(cap.paths.get(store, ())),
            files.get(store, set()),
            folders.get(store, set()),
        )
        out.paths += [StorePath(connection_id=store, path=p) for p in sorted(paths)]
        out.closed += [StorePath(connection_id=store, path=p) for p in sorted(closed)]
    return out


async def _read_in(session: AsyncSession, held: dict[uuid.UUID, set[str]]) -> set[tuple[uuid.UUID, str]]:
    """The store of each file a conversation holds, from its own read of it: a step refused for holding a file names
    the file, not its store."""
    if not held:
        return set()
    reads = await session.execute(
        select(RunStep.session_id, RunStep.connection_id, RunStep.name)
        .where(
            RunStep.session_id.in_(held),
            RunStep.kind == StepKind.FILE_READ,
            RunStep.state == StepState.SENT,
            RunStep.rows.is_(None),
            RunStep.connection_id.is_not(None),
        )
        .distinct()
    )
    return {(store, path) for conversation, store, path in reads if path in held[conversation]}


async def _fields(
    session: AsyncSession, job: Policy, cap: Policy, targets: dict[uuid.UUID, set[str]]
) -> list[FieldRaise]:
    """Each field refused that the job gives more of than the cap does by now, at the job's level; of a type or a
    model, the fields the job gives at all."""
    out = []
    for graph in await session.scalars(select(Graph).where(Graph.id.in_(targets)).order_by(Graph.name)):
        models = await actives(session, graph)
        job_view, cap_view = graph_view(job, graph.id, models), graph_view(cap, graph.id, models)
        named = targets[graph.id]
        for type_name, prop in fields_of(models):
            field, level = f"{type_name}.{prop}", job_view.level(type_name, prop)
            held = cap_view.level(type_name, prop)
            whole = not level.unnamed and (type_name in named or type_name.split(".", 1)[0] in named)
            if (field in named or whole) and LEVELS.index(level) > LEVELS.index(held):
                out.append(FieldRaise(graph=graph.name, target=field, level=level, was=held))
    return out


def _paths(job: Rows, cap: Rows, files: set[str], folders: set[str]) -> tuple[set[str], set[str]]:
    """The job's paths to raise in one store, and the cap's None paths over what was refused or is raised."""
    raised: set[str] = set()
    closed: set[str] = set()
    globs = [g for g, _ in [*job, *cap]]
    shut = [g for g, access in cap if access is FileAccess.NONE]

    def refused(on: frozenset[str], path: str) -> bool:
        return decider(job, on) == path and given(cap, on) is FileAccess.NONE

    for file in files:
        on = frozenset(g for g in globs if matches(file, g))
        path = decider(job, on)
        if path is None or not refused(on, path):  # the job gives it no more, or the cap gives it by now
            continue
        over = {g for g in shut if g in on and g != path}
        closed |= over
        if not over:
            raised.add(path)
    for folder in folders:
        for path in {g for g, access in job if access is not FileAccess.NONE}:
            others = [g for g in shut if g != path]

            def opens(on: frozenset[str], path: str = path, others: list[str] = others) -> bool:
                return refused(on, path) and not any(g in on for g in others)

            if some_path(globs, opens, needs=[path], under=folder):
                raised.add(path)
            closed |= _over(others, globs, path, lambda on, path=path: refused(on, path), folder)
    for path in raised:
        closed |= _over(shut, globs, path, lambda on, path=path: decider(job, on) == path)
    return raised, closed - raised


def _over(shut: list[str], globs: list[str], path: str, wanted: Wanted, under: str = "") -> set[str]:
    """Which of the None globs ``shut`` match a path that ``path`` does and that is ``wanted``."""
    return {g for g in shut if some_path(globs, lambda on, g=g: g in on and wanted(on), needs=[path], under=under)}
