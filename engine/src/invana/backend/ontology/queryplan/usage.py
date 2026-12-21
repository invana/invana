"""A model's Usage and Performance, counted from the query log.

A run belongs to a model when it touched one of its types (``query_runs.model_ids``).
Usage counts ``ok`` runs: each type, property and stitch of the model's active
version, how often it was read, by whom, and a signal (hot, unused, cold) once the
Graph has ``SIGNAL_RUNS`` runs in the window. Performance counts ``ok`` and
``failed`` runs: percentiles, errors and each query shape with the index advice
the model gives for it::

    usage = await model_usage(session, graph, model, days=30)
    performance = await model_performance(session, graph, model, days=30)
"""

import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import Select, func, select
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import User
from invana.backend.connectors.sources.graph.base import Advice
from invana.backend.core.config import get_settings
from invana.backend.core.db import utcnow
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.actors import CallerKind
from invana.backend.ontology.models.base import Content, IndexChoice, Model
from invana.backend.ontology.models.hierarchy import ancestors
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.queryplan.ir import QueryPlan
from invana.backend.ontology.queryplan.log import QueryRun, RunStatus
from invana.backend.ontology.stitches import StitchKind, StitchState, list_stitches

SIGNAL_RUNS = 50  # under this many runs on the Graph in the window, nothing is hot, cold or unused
HOT_SHARE = 0.5
COLD_SHARE = 0.01
SLOW_MS = 500.0
TOP_CALLERS = 3
MAX_DAYS = 90

Signal = Literal["hot", "unused", "cold"]


class CallerCount(BaseModel):
    """One caller and how many runs it made."""

    kind: CallerKind
    id: uuid.UUID | None
    name: str  # the user's username; the kind when there is none
    runs: int


class TopCallers(BaseModel):
    """The top callers, and how many more there were."""

    top: list[CallerCount] = []
    more: int = 0


class TypeUsage(BaseModel):
    """How a node or edge type of the model was read."""

    key: uuid.UUID  # lineage key
    name: str
    kind: Literal["node", "edge"]
    runs: int
    share: float  # of the model's runs, 0 to 1
    callers: TopCallers
    last_at: datetime | None
    signal: Signal | None


class PropertyUsage(BaseModel):
    """How often a property was filtered on, grouped or measured."""

    type_key: uuid.UUID
    type: str
    property: str
    runs: int
    share: float
    last_at: datetime | None
    signal: Signal | None


class StitchUsage(BaseModel):
    """How often a stitch of the model was crossed."""

    id: uuid.UUID
    kind: StitchKind
    name: str | None  # a relationship stitch's name; none for an anchor
    from_model: str
    from_type: str
    to_model: str
    to_type: str
    runs: int
    last_at: datetime | None


class ModelUsage(BaseModel):
    """A model's Usage over the last ``days``."""

    model: str
    days: int
    graph_runs: int  # the Graph's ok runs in the window; under SIGNAL_RUNS, no signals
    signals: bool
    runs: int
    callers: int
    caller_kinds: dict[CallerKind, int]  # distinct callers of each kind
    hot: list[str]
    unused: list[str]
    stitches_crossed: int
    stitches_total: int
    types: list[TypeUsage]
    properties: list[PropertyUsage]
    stitches: list[StitchUsage]


class ShapeTiming(BaseModel):
    """One query shape of the model, timed."""

    shape_hash: str
    summary: str  # the plan in model names: airport (name contains ?) → route → airport
    aggregate: bool
    filters: int  # the conditions the plan filters on; advice is only for these
    runs: int
    failed: int
    avg_rows: float
    p95_ms: float
    slow: bool
    callers: TopCallers
    advice: list[Advice]


class ErrorCount(BaseModel):
    """Failed runs of one error code."""

    code: str
    runs: int


class ModelPerformance(BaseModel):
    """A model's Performance over the last ``days``."""

    model: str
    days: int
    runs: int
    p50_ms: float | None
    p95_ms: float | None
    graph_p95_ms: float | None
    slow: int  # shapes whose p95 is over SLOW_MS
    failed: int
    errors: list[ErrorCount]
    shapes: list[ShapeTiming]
    advice: list[Advice]  # the shapes' advice, each once


def window(days: int) -> tuple[int, datetime]:
    """``days`` cut to 1 to 90 and the log's retention, and where that window starts."""
    days = max(1, min(days, MAX_DAYS, get_settings().query_log_retention_days))
    return days, utcnow() - timedelta(days=days)


def _runs(graph: Graph, since: datetime, statuses: Iterable[RunStatus], model: Model | None = None) -> Select:
    """The Graph's runs in the window, with ``statuses``, of ``model`` when given."""
    conditions = [QueryRun.graph_id == graph.id, QueryRun.created_at >= since, QueryRun.status.in_(list(statuses))]
    if model is not None:
        conditions.append(QueryRun.model_ids.contains([model.id]))
    return select(QueryRun).where(*conditions)


async def _names(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, str]:
    if not ids:
        return {}
    return dict((await session.execute(select(User.id, User.username).where(User.id.in_(ids)))).all())


async def _callers(
    session: AsyncSession, rows: Iterable[tuple[Any, CallerKind, uuid.UUID | None, int]]
) -> dict[Any, TopCallers]:
    """``(group, kind, id, runs)`` rows as each group's top callers by runs, named."""
    grouped: dict[Any, list[tuple[CallerKind, uuid.UUID | None, int]]] = defaultdict(list)
    for group, kind, caller_id, runs in rows:
        grouped[group].append((kind, caller_id, runs))
    names = await _names(session, {c for found in grouped.values() for _, c, _ in found if c is not None})
    tops = {}
    for group, found in grouped.items():
        found.sort(key=lambda c: (-c[2], str(c[1])))
        top = [
            CallerCount(kind=k, id=c, name=names.get(c, str(k)) if c else str(k), runs=r)
            for k, c, r in found[:TOP_CALLERS]
        ]
        tops[group] = TopCallers(top=top, more=max(0, len(found) - TOP_CALLERS))
    return tops


def _share(runs: int, total: int) -> float:
    return round(runs / total, 4) if total else 0.0


async def model_usage(session: AsyncSession, graph: Graph, model: Model, *, days: int = 30) -> ModelUsage:
    """How the model's active types, properties and stitches were read in the last ``days``."""
    days, since = window(days)
    content = {m.id: c for m, c in await actives(session, graph)}.get(model.id, Content())
    runs = _runs(graph, since, [RunStatus.OK], model).subquery()
    graph_runs = await session.scalar(select(func.count()).select_from(_runs(graph, since, [RunStatus.OK]).subquery()))
    total = await session.scalar(select(func.count()).select_from(runs)) or 0
    signals = (graph_runs or 0) >= SIGNAL_RUNS

    kinds = await session.execute(
        select(runs.c.caller_kind, func.count(func.distinct(runs.c.caller_id))).group_by(runs.c.caller_kind)
    )
    caller_kinds = dict(kinds.all())
    callers = await session.scalar(
        select(func.count()).select_from(select(runs.c.caller_kind, runs.c.caller_id).distinct().subquery())
    )

    key = func.unnest(runs.c.type_keys).label("key")
    per_type = select(key, runs.c.id, runs.c.caller_kind, runs.c.caller_id, runs.c.created_at).subquery()
    counted = {
        k: (n, last)
        for k, n, last in await session.execute(
            select(per_type.c.key, func.count(), func.max(per_type.c.created_at)).group_by(per_type.c.key)
        )
    }
    by_caller = await session.execute(
        select(per_type.c.key, per_type.c.caller_kind, per_type.c.caller_id, func.count()).group_by(
            per_type.c.key, per_type.c.caller_kind, per_type.c.caller_id
        )
    )
    tops = await _callers(session, by_caller)

    types = []
    for kind, shapes in (("node", content.node_types), ("edge", content.edge_types)):
        for t in shapes:
            n, last = counted.get(t.key, (0, None))
            share = _share(n, total)
            signal: Signal | None = None
            if signals and n == 0:
                signal = "unused"
            elif signals and share >= HOT_SHARE:
                signal = "hot"
            types.append(
                TypeUsage(
                    key=t.key,
                    name=t.name,
                    kind=kind,  # type: ignore[arg-type]
                    runs=n,
                    share=share,
                    callers=tops.get(t.key, TopCallers()),
                    last_at=last,
                    signal=signal,
                )
            )
    types.sort(key=lambda t: (-t.runs, t.name))

    used = func.unnest(func.array_cat(runs.c.filtered, runs.c.aggregated)).label("used")
    per_property = select(runs.c.id, used, runs.c.created_at).distinct().subquery()
    touched = {
        p: (n, last)
        for p, n, last in await session.execute(
            select(per_property.c.used, func.count(), func.max(per_property.c.created_at)).group_by(per_property.c.used)
        )
    }
    properties = []
    for t in content.node_types:
        for p in t.properties:
            n, last = touched.get(f"{t.key}:{p.name}", (0, None))
            share = _share(n, total)
            properties.append(
                PropertyUsage(
                    type_key=t.key,
                    type=t.name,
                    property=p.name,
                    runs=n,
                    share=share,
                    last_at=last,
                    signal="cold" if signals and share < COLD_SHARE else None,
                )
            )
    properties.sort(key=lambda p: (-p.runs, p.type, p.property))

    sid = func.unnest(runs.c.stitch_ids).label("sid")
    per_stitch = select(sid, runs.c.created_at).subquery()
    crossed = {
        s: (n, last)
        for s, n, last in await session.execute(
            select(per_stitch.c.sid, func.count(), func.max(per_stitch.c.created_at)).group_by(per_stitch.c.sid)
        )
    }
    stitches = [
        StitchUsage(
            id=s.id,
            kind=s.kind,
            name=s.name,
            from_model=s.from_model,
            from_type=s.from_type,
            to_model=s.to_model,
            to_type=s.to_type,
            runs=crossed.get(s.id, (0, None))[0],
            last_at=crossed.get(s.id, (0, None))[1],
        )
        for s in await list_stitches(session, graph)
        if s.state is StitchState.ACTIVE and model.name in (s.from_model, s.to_model)
    ]
    stitches.sort(key=lambda s: (-s.runs, str(s.name)))

    return ModelUsage(
        model=model.name,
        days=days,
        graph_runs=graph_runs or 0,
        signals=signals,
        runs=total,
        callers=callers or 0,
        caller_kinds=caller_kinds,
        hot=[t.name for t in types if t.signal == "hot"],
        unused=[t.name for t in types if t.signal == "unused"],
        stitches_crossed=sum(1 for s in stitches if s.runs),
        stitches_total=len(stitches),
        types=types,
        properties=properties,
        stitches=stitches,
    )


class ModelRuns(BaseModel):
    """One model's ``ok`` runs in the window."""

    model: str
    runs: int


class GraphUsage(BaseModel):
    """Each model's ``ok`` runs over the last ``days``: the Health tree's counts."""

    days: int
    runs: int  # the Graph's ok runs in the window, each once (a run touching several models counts once)
    slow: int  # distinct shapes across the Graph whose p95 over ok and failed runs is over SLOW_MS
    models: list[ModelRuns]  # each model, most runs first; a model with none reads 0


async def graph_usage(session: AsyncSession, graph: Graph, *, days: int = 30) -> GraphUsage:
    """Each model of the Graph with its ``ok`` runs in the window, a model with none counted as 0."""
    days, since = window(days)
    runs = _runs(graph, since, [RunStatus.OK]).subquery()
    mid = func.unnest(runs.c.model_ids).label("mid")
    per_model = select(mid).subquery()
    counted = dict((await session.execute(select(per_model.c.mid, func.count()).group_by(per_model.c.mid))).all())
    models = await session.scalars(select(Model).where(Model.graph_id == graph.id).order_by(Model.name))
    total = await session.scalar(select(func.count()).select_from(runs)) or 0
    timed = _runs(graph, since, [RunStatus.OK, RunStatus.FAILED]).subquery()
    per_shape = (
        select(func.percentile_cont(0.95).within_group(timed.c.took_ms).label("p95"))
        .group_by(timed.c.shape_hash)
        .subquery()
    )
    slow = await session.scalar(select(func.count()).select_from(per_shape).where(per_shape.c.p95 > SLOW_MS)) or 0
    ranked = sorted(((m, counted.get(m.id, 0)) for m in models), key=lambda pair: -pair[1])  # stable: by name on ties
    return GraphUsage(days=days, runs=total, slow=slow, models=[ModelRuns(model=m.name, runs=n) for m, n in ranked])


def advice_for(plan: QueryPlan, contents: dict[str, Content], used: Iterable[str] = ()) -> list[Advice]:
    """For each property ``plan`` filters on whose node type declares no key, unique or index on it, and that no
    index in ``used`` (an explain's) already serves: a ``range`` index, or ``text`` when filtered with ``contains``;
    on the type that declares the property, each once."""
    used = list(used)
    found: dict[tuple[str, str, str], Advice] = {}
    for type_name, where in [(plan.start.type, plan.start.where), *((s.to, s.where) for s in plan.steps)]:
        model, _, name = type_name.partition(".")
        content = contents.get(model)
        shape = content.node_type_named(name) if content else None
        if content is None or shape is None:
            continue  # a type renamed or gone since the run
        chain = [shape, *ancestors(content, shape)]
        for f in where:
            prop = next((p for p in shape.properties if p.name == f.property), None)
            if prop is None or prop.key or prop.unique or prop.index is not IndexChoice.NONE:
                continue
            if any(prop.db_key in u for u in used):
                continue
            declared = [t.name for t in chain if any(p.name == prop.name for p in t.properties)][-1]
            index: Literal["range", "text"] = "text" if f.op == "contains" else "range"
            found.setdefault(
                (model, declared, prop.name), Advice(model=model, type=declared, property=prop.name, index=index)
            )
    return list(found.values())


def _plan_of(shape: dict[str, Any]) -> tuple[QueryPlan, bool]:
    """The plan a recorded shape holds, and whether it was an aggregate's."""
    aggregate = shape.get("kind") == "aggregate"
    return QueryPlan.model_validate(shape["plan"] if aggregate else shape), aggregate


def summary(plan: QueryPlan) -> str:
    """The plan in model names, its values left out: ``airport (name contains ?) → route (dist gt ?) → airport``."""

    def named(type_name: str, where: list) -> str:
        name = type_name.partition(".")[2] or type_name
        filters = ", ".join(f"{f.property} {f.op} ?" for f in where)
        return f"{name} ({filters})" if filters else name

    parts = [named(plan.start.type, plan.start.where)]
    for s in plan.steps:
        parts += [named(s.via, s.edge_where), named(s.to, s.where)]
    return " → ".join(parts)


async def _p95(session: AsyncSession, runs: Any) -> tuple[float | None, float | None]:
    p50, p95 = (
        await session.execute(
            select(
                func.percentile_cont(0.5).within_group(runs.c.took_ms),
                func.percentile_cont(0.95).within_group(runs.c.took_ms),
            )
        )
    ).one()
    return (round(p50, 2) if p50 is not None else None), (round(p95, 2) if p95 is not None else None)


async def model_performance(session: AsyncSession, graph: Graph, model: Model, *, days: int = 30) -> ModelPerformance:
    """How fast the model's runs were in the last ``days``: percentiles, errors, and each shape with its advice."""
    days, since = window(days)
    timed = [RunStatus.OK, RunStatus.FAILED]
    runs = _runs(graph, since, timed, model).subquery()
    p50, p95 = await _p95(session, runs)
    _, graph_p95 = await _p95(session, _runs(graph, since, timed).subquery())

    errors = [
        ErrorCount(code=code or "unknown", runs=n)
        for code, n in await session.execute(
            select(runs.c.error_code, func.count())
            .where(runs.c.status == RunStatus.FAILED)
            .group_by(runs.c.error_code)
            .order_by(func.count().desc(), runs.c.error_code)
        )
    ]

    rows = await session.execute(
        select(
            runs.c.shape_hash,
            func.count(),
            func.count().filter(runs.c.status == RunStatus.FAILED),
            func.avg(runs.c.rows),
            func.percentile_cont(0.95).within_group(runs.c.took_ms),
            func.array_agg(runs.c.shape, type_=ARRAY(JSONB))[1],  # every run of a hash has the same shape
        ).group_by(runs.c.shape_hash)
    )
    stats = rows.all()
    tops = await _callers(
        session,
        (
            await session.execute(
                select(runs.c.shape_hash, runs.c.caller_kind, runs.c.caller_id, func.count()).group_by(
                    runs.c.shape_hash, runs.c.caller_kind, runs.c.caller_id
                )
            )
        ),
    )
    contents = {m.name: c for m, c in await actives(session, graph)}

    shapes, advice = [], {}
    for shape_hash, n, failed, avg_rows, shape_p95, shape in stats:
        plan, aggregate = _plan_of(shape)
        found = advice_for(plan, contents)
        for a in found:
            advice.setdefault((a.model, a.type, a.property), a)
        p = round(float(shape_p95 or 0.0), 2)
        shapes.append(
            ShapeTiming(
                shape_hash=shape_hash,
                summary=summary(plan),
                aggregate=aggregate,
                filters=len(plan.start.where) + sum(len(st.where) + len(st.edge_where) for st in plan.steps),
                runs=n,
                failed=failed,
                avg_rows=round(float(avg_rows or 0.0), 2),
                p95_ms=p,
                slow=p > SLOW_MS,
                callers=tops.get(shape_hash, TopCallers()),
                advice=found,
            )
        )
    shapes.sort(key=lambda s: (-s.p95_ms, -s.runs))

    return ModelPerformance(
        model=model.name,
        days=days,
        runs=sum(s.runs for s in shapes),
        p50_ms=p50,
        p95_ms=p95,
        graph_p95_ms=graph_p95,
        slow=sum(1 for s in shapes if s.slow),
        failed=sum(e.runs for e in errors),
        errors=errors,
        shapes=shapes,
        advice=list(advice.values()),
    )
