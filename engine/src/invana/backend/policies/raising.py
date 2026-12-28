"""What raising a cap would open for one agent: what the cap refused to its runs and does not give by now, no further
than the agent's job gives it::

    out = await raise_of(session, agent, job, cap, since)
    out.fields    # each field refused, at the job's level; of a model or type refused whole, each field the job gives
    out.paths     # the job's paths those files and folders are under: Read, since a cap limits only reading
    out.closed    # the cap's own None paths over them: None always wins, so a raise leaves these shut
    out.kept      # fields a raise would move without being asked to: it pins these at the level they have now
    out.blocked   # fields refused that no rows can raise alone, and the field that would have to move with each
    out.version   # the version of the cap all of this was worked out from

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
from invana.backend.ontology.models.base import Content, Model
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.models.targets import resolve_target
from invana.backend.policies.compiled import Policy, graph_view, matches, view_of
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


class FieldKept(BaseModel):
    """A field a raise pins at the level it has now, which the raise's other rows would otherwise move."""

    graph: str
    target: str  # Model.Type.field
    level: Level


class FieldBlocked(BaseModel):
    """A field refused that can't be raised alone: ``needs`` holds it, and was not refused."""

    graph: str
    target: str  # Model.Type.field
    needs: str  # the parent type's field, Model.Type.field


class StorePath(BaseModel):
    """A path of a file store: one to raise to Read, or one that stays None."""

    connection_id: uuid.UUID
    path: str


class Raise(BaseModel):
    """What the cap refused to the agent's runs and a raise would open; no field and no path is nothing to raise."""

    fields: list[FieldRaise] = []
    paths: list[StorePath] = []
    closed: list[StorePath] = []  # the cap's None paths over what was refused or is raised, which stay None
    kept: list[FieldKept] = []  # fields not raised, saved as rows of their own so that they stay as they are
    blocked: list[FieldBlocked] = []  # refused, and stays closed
    version: int | None = None  # the cap's, when this was worked out


async def raise_of(
    session: AsyncSession, agent: Agent, job: Policy | None, cap: Policy | None, since: datetime | None
) -> Raise:
    """What ``cap`` refused to ``agent``'s runs since ``since``, in every Graph and store, and a raise would open; the
    built-in is never raised."""
    if job is None or cap is None or cap.builtin or since is None:
        return Raise(version=cap.version if cap else None)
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
    out = await _fields(session, job, cap, targets)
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


async def _fields(session: AsyncSession, job: Policy, cap: Policy, targets: dict[uuid.UUID, set[str]]) -> Raise:
    """Each field refused that the job gives more of than the cap does by now, at the job's level; of a type or a
    model, the fields the job gives at all."""
    out = Raise(version=cap.version)
    for graph in await session.scalars(select(Graph).where(Graph.id.in_(targets)).order_by(Graph.name)):
        models = await actives(session, graph)
        job_view, cap_view = graph_view(job, graph.id, models), graph_view(cap, graph.id, models)
        named = targets[graph.id]
        wanted: dict[str, Level] = {}
        for type_name, prop in fields_of(models):
            field, level = f"{type_name}.{prop}", job_view.level(type_name, prop)
            whole = not level.unnamed and (type_name in named or type_name.split(".", 1)[0] in named)
            if (field in named or whole) and LEVELS.index(level) > LEVELS.index(cap_view.level(type_name, prop)):
                wanted[field] = level
        rows = [(f.target, f.level) for f in cap.fields if f.graph_id == graph.id]
        raised, kept, blocked = _exact(models, cap_view.models, rows, wanted)
        for target, level in raised.items():
            type_name, prop = target.rsplit(".", 1)
            was = cap_view.level(type_name, prop)
            out.fields.append(FieldRaise(graph=graph.name, target=target, level=level, was=was))
        out.kept += [FieldKept(graph=graph.name, target=t, level=level) for t, level in kept.items()]
        out.blocked += [FieldBlocked(graph=graph.name, target=t, needs=needs) for t, needs in blocked.items()]
    return out


def _exact(
    models: list[tuple[Model, Content]],
    covered: dict[str, Level],
    rows: list[tuple[str, Level]],
    wanted: dict[str, Level],
) -> tuple[dict[str, Level], dict[str, Level], dict[str, str]]:
    """The rows that raise ``wanted`` and move nothing else: what is raised, the rows that pin other fields where
    they are, and each field left out with the field that holds it.

    A row can move fields it does not name. Covering a model starts its ``*.field`` and ``tag:`` rows, and a type's
    row reaches its subtypes, the strictest of equals winning. So the result is resolved and checked, and what can't
    be had exactly is not raised."""
    fields = [(type_name, prop) for type_name, prop in fields_of(models)]
    before = view_of(covered, rows, {}, models)
    wanted, blocked = dict(wanted), {}
    while wanted:
        opened = covered | dict.fromkeys({t.split(".", 1)[0] for t in wanted} - set(covered), Level.HIDDEN)
        kept: dict[str, Level] = {}
        while True:
            saved = [(t, level) for t, level in rows if t not in wanted and t not in kept]
            saved += [*wanted.items(), *kept.items()]
            after = view_of(opened, saved, {}, models)
            higher = {
                f"{t}.{p}": before.level(t, p)
                for t, p in fields
                if f"{t}.{p}" not in wanted
                and f"{t}.{p}" not in kept
                and LEVELS.index(after.level(t, p)) > LEVELS.index(before.level(t, p))
            }
            if not higher:
                break
            kept |= higher
        short = [t for t, level in wanted.items() if after.level(*t.rsplit(".", 1)) != level]
        lowered = {
            p
            for t, p in fields
            if f"{t}.{p}" not in wanted
            and t.split(".", 1)[0] in covered
            and LEVELS.index(after.level(t, p)) < LEVELS.index(before.level(t, p))
        }
        out = short or [t for t in wanted if t.rsplit(".", 1)[1] in lowered]
        if not out:
            return wanted, kept, blocked
        for target in out:
            blocked[target] = _holder(models, saved, target, wanted[target])
        for target in out:
            del wanted[target]
    return {}, {}, blocked


def _holder(models: list[tuple[Model, Content]], rows: list[tuple[str, Level]], target: str, level: Level) -> str:
    """The row of another type that keeps ``target`` below ``level``, or that raising it would lower."""
    field = tuple(target.rsplit(".", 1))
    for other, held in rows:
        if other == target or other.count(".") != 2 or LEVELS.index(held) >= LEVELS.index(level):
            continue
        if any((t, p) == field for t, p, _ in resolve_target(other, models)):
            return other
    return target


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
