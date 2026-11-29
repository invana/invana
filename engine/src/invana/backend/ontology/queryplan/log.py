"""The query log: every QueryPlan run, recorded without its values or results.

A run keeps the plan's shape (every filter value replaced by ``?``), so runs of
the same shape group and time together, and a guardrail can never be read back
through the log. Runs older than ``query_log_retention_days`` are pruned when a
run is recorded::

    run = await record_run(session, graph, plan, status="ok", rows=12, took_ms=4.2, caller=caller, touched=touched)
    log = await query_log(session, graph, since=None, shape=None)

A run in a World also names the model versions it read (``version_ids``) and its World's scope, kept once per hash
in ``world_snapshots`` while a run names it, so what answered a run can be told after a later publish or a World
change::

    detail = await read_run(session, graph, run.id)     # the run, its versions, and the scope it ran under
    marks = await deprecated_in(session, run)            # the deprecated types and properties it read, never stored
"""

import hashlib
import json
import uuid
from datetime import datetime, timedelta
from enum import StrEnum
from typing import Any

from pydantic import BaseModel
from sqlalchemy import Enum, ForeignKey, Index, Text, Uuid, delete, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import User
from invana.backend.access.record.recorder import add_day
from invana.backend.core.config import get_settings
from invana.backend.core.db import Base, HasCreatedAt, HasId, utcnow
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.actors import Caller, CallerKind
from invana.backend.ontology.models.base import Model, ModelVersion, Status
from invana.backend.ontology.models.store import version_view
from invana.backend.ontology.queryplan.ir import Aggregate, QueryPlan
from invana.backend.ontology.queryplan.validator import Touched
from invana.backend.ontology.scope.scope import Snapshot

LOG_LIMIT = 100


class RunStatus(StrEnum):
    """How a run ended."""

    OK = "ok"
    REFUSED = "refused"  # the validator stopped it
    FAILED = "failed"  # the database did


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class QueryRun(HasId, HasCreatedAt, Base):
    """One QueryPlan run: its shape, how it ended and how long it took."""

    __tablename__ = "query_runs"
    __table_args__ = (
        Index("ix_query_runs_graph_id_created_at", "graph_id", "created_at"),
        Index("ix_query_runs_model_ids", "model_ids", postgresql_using="gin"),
    )

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"))
    world_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("worlds.id", ondelete="SET NULL"))
    world_hash: Mapped[str | None] = mapped_column(index=True)  # its world_snapshots row
    caller_kind: Mapped[CallerKind] = mapped_column(_enum(CallerKind, "query_run_caller_kind"))
    caller_id: Mapped[uuid.UUID | None]
    shape: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the plan, every filter value a "?"
    shape_hash: Mapped[str]  # groups runs of one shape
    protocol: Mapped[str]  # cypher, gremlin
    status: Mapped[RunStatus] = mapped_column(_enum(RunStatus, "query_run_status"))
    error_code: Mapped[str | None]
    rows: Mapped[int] = mapped_column(default=0)  # nodes + edges returned; an aggregate's groups
    model_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list, server_default="{}")
    version_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list, server_default="{}")  # read
    type_keys: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list, server_default="{}")  # lineage
    stitch_ids: Mapped[list[uuid.UUID]] = mapped_column(ARRAY(Uuid), default=list, server_default="{}")
    filtered: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")  # type_key:property
    aggregated: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")  # type_key:property
    took_ms: Mapped[float] = mapped_column(default=0.0)


class WorldSnapshot(HasCreatedAt, Base):
    """A World's scope as runs had it, kept once per hash while a run names it."""

    __tablename__ = "world_snapshots"

    world_hash: Mapped[str] = mapped_column(primary_key=True)
    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"), index=True)
    scope: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the World, versions, hidden types, fields, guardrails


_KEEP_SNAPSHOT = text(
    "INSERT INTO world_snapshots (world_hash, graph_id, scope) VALUES (:hash, :graph_id, CAST(:scope AS jsonb)) "
    "ON CONFLICT (world_hash) DO NOTHING"
)

_PRUNE_SNAPSHOTS = text(
    "DELETE FROM world_snapshots s WHERE s.graph_id = :graph_id "
    "AND NOT EXISTS (SELECT 1 FROM query_runs r WHERE r.world_hash = s.world_hash)"
)


class QueryRunOut(BaseModel):
    """A recorded run."""

    id: uuid.UUID
    world_id: uuid.UUID | None
    world_hash: str | None
    caller_kind: CallerKind
    shape_hash: str
    protocol: str
    status: RunStatus
    error_code: str | None
    rows: int
    took_ms: float
    created_at: datetime


class RunVersion(BaseModel):
    """A model version a run read, as it was published."""

    model: str
    number: int
    published_at: datetime | None
    published_by: str | None  # the publisher's name; null once the user is gone
    note: str


class RunDetail(BaseModel):
    """One run with the versions it read and the World's scope it ran under; null scope for a run outside a World
    or one recorded before scopes were kept."""

    run: QueryRunOut
    shape: dict[str, Any]  # the plan, every filter value a "?"
    versions: list[RunVersion]
    scope: dict[str, Any] | None
    deprecated: list[str]  # Model.Type and Model.Type.property it read that are deprecated in those versions


class ShapeStats(BaseModel):
    """Runs of one shape, timed."""

    shape_hash: str
    shape: dict[str, Any]
    runs: int
    ok: int
    avg_ms: float
    max_ms: float
    last_at: datetime


class QueryLog(BaseModel):
    """The latest runs and the timings per shape."""

    runs: list[QueryRunOut]
    shapes: list[ShapeStats]


def plan_shape(plan: QueryPlan | Aggregate) -> tuple[dict[str, Any], str]:
    """The plan with every filter value replaced by ``?``, and a hash that groups runs of it; an aggregate is its
    plan's shape with its group and measures, ``kind`` ``aggregate``, so its hash is never a plan's."""
    shape = plan.model_dump(mode="json")
    body = shape["plan"] if isinstance(plan, Aggregate) else shape
    for where in [body["start"]["where"], *(s["where"] for s in body["steps"])]:
        for f in where:
            f["value"] = "?"
    if isinstance(plan, Aggregate):
        shape["kind"] = "aggregate"
    text = json.dumps(shape, sort_keys=True)
    return shape, hashlib.sha256(text.encode()).hexdigest()[:16]


async def record_run(
    session: AsyncSession,
    graph: Graph,
    plan: QueryPlan | Aggregate,
    *,
    world_id: uuid.UUID | None,
    snapshot: Snapshot | None = None,
    caller: Caller,
    protocol: str,
    status: RunStatus,
    error_code: str | None = None,
    rows: int = 0,
    took_ms: float = 0.0,
    aggregated: list[str] | None = None,
    touched: Touched | None = None,
) -> QueryRun:
    """Record one run with what it ``touched``, the versions it read and its World's ``snapshot``; add it to today's
    activity, and prune runs past the retention with the snapshots no run names any more."""
    shape, shape_hash = plan_shape(plan)
    touched = touched or Touched()
    if snapshot is not None:
        scope = json.dumps(snapshot.scope)
        await session.execute(_KEEP_SNAPSHOT, {"hash": snapshot.hash, "graph_id": graph.id, "scope": scope})
    run = QueryRun(
        graph_id=graph.id,
        world_id=world_id,
        world_hash=snapshot.hash if snapshot else None,
        caller_kind=caller.kind,
        caller_id=caller.id,
        shape=shape,
        shape_hash=shape_hash,
        protocol=protocol,
        status=status,
        error_code=error_code,
        rows=rows,
        took_ms=took_ms,
        model_ids=sorted(touched.model_ids),
        version_ids=sorted(v for m, v in (snapshot.versions if snapshot else {}).items() if m in touched.model_ids),
        type_keys=sorted(touched.type_keys),
        stitch_ids=sorted(touched.stitch_ids),
        filtered=sorted(touched.filtered),
        aggregated=aggregated or [],
    )
    session.add(run)
    await add_day(
        session,
        graph.id,
        run.model_ids,
        queries=1,
        refused=int(status == RunStatus.REFUSED),
        failed=int(status == RunStatus.FAILED),
        duration_ms=took_ms,
    )
    cutoff = utcnow() - timedelta(days=get_settings().query_log_retention_days)
    pruned = await session.execute(delete(QueryRun).where(QueryRun.created_at < cutoff))
    if pruned.rowcount:  # type: ignore[attr-defined]
        await session.execute(_PRUNE_SNAPSHOTS, {"graph_id": graph.id})
    await session.flush()
    return run


async def query_log(
    session: AsyncSession,
    graph: Graph,
    *,
    since: datetime | None,
    shape: str | None,
) -> QueryLog:
    """The latest ``LOG_LIMIT`` runs, and per shape: how many ran, how many were ok, their mean and worst times."""
    conditions = [QueryRun.graph_id == graph.id]
    if since is not None:
        conditions.append(QueryRun.created_at >= since)
    if shape is not None:
        conditions.append(QueryRun.shape_hash == shape)
    runs = await session.scalars(
        select(QueryRun).where(*conditions).order_by(QueryRun.created_at.desc()).limit(LOG_LIMIT)
    )
    stats = await session.execute(
        select(
            QueryRun.shape_hash,
            func.count(),
            func.count().filter(QueryRun.status == RunStatus.OK),
            func.coalesce(func.avg(QueryRun.took_ms), 0.0),
            func.coalesce(func.max(QueryRun.took_ms), 0.0),
            func.max(QueryRun.created_at),
            func.array_agg(QueryRun.shape, type_=ARRAY(JSONB))[1],  # every run of a hash has the same shape
        )
        .where(*conditions)
        .group_by(QueryRun.shape_hash)
        .order_by(func.count().desc())
    )
    shapes = []
    for shape_hash, count, ok, avg_ms, max_ms, last_at, plan in stats:
        shapes.append(
            ShapeStats(
                shape_hash=shape_hash,
                shape=plan,
                runs=count,
                ok=ok,
                avg_ms=round(float(avg_ms), 2),
                max_ms=round(float(max_ms), 2),
                last_at=last_at,
            )
        )
    return QueryLog(runs=[QueryRunOut.model_validate(r, from_attributes=True) for r in runs], shapes=shapes)


async def deprecated_in(session: AsyncSession, run: QueryRun) -> list[str]:
    """The types ``run`` read, and the properties it filtered or aggregated on, that are deprecated in the versions it
    read, as ``Model.Type`` and ``Model.Type.property``; worked out from the run, since a published version never
    changes."""
    if not run.version_ids or not run.type_keys:
        return []
    props: dict[uuid.UUID, set[str]] = {}
    for ref in [*run.filtered, *run.aggregated]:
        key, _, name = ref.partition(":")
        props.setdefault(uuid.UUID(key), set()).add(name)
    read = set(run.type_keys)
    found: list[str] = []
    rows = await session.execute(
        select(Model.name, ModelVersion)
        .join(ModelVersion, ModelVersion.model_id == Model.id)
        .where(ModelVersion.id.in_(run.version_ids))
    )
    for model_name, version in rows.all():
        content = await version_view(session, version)
        for t in [*content.node_types, *content.edge_types]:
            if t.key not in read:
                continue
            if t.status is Status.DEPRECATED:
                found.append(f"{model_name}.{t.name}")
            found += [
                f"{model_name}.{t.name}.{p.name}"
                for p in t.properties
                if p.name in props.get(t.key, ()) and p.status is Status.DEPRECATED
            ]
    return sorted(found)


async def read_run(session: AsyncSession, graph: Graph, run_id: uuid.UUID) -> RunDetail:
    """One run of ``graph`` with its versions and its World's scope; another Graph's run is not found."""
    run = await session.scalar(select(QueryRun).where(QueryRun.id == run_id, QueryRun.graph_id == graph.id))
    if run is None:
        raise NotFound("That run isn't here. It may have been pruned.")
    versions = await session.execute(
        select(Model.name, ModelVersion.number, ModelVersion.published_at, User.username, ModelVersion.note)
        .join(Model, Model.id == ModelVersion.model_id)
        .outerjoin(User, User.id == ModelVersion.published_by)
        .where(ModelVersion.id.in_(run.version_ids))
        .order_by(Model.name)
    )
    scope = await session.scalar(select(WorldSnapshot.scope).where(WorldSnapshot.world_hash == run.world_hash))
    return RunDetail(
        run=QueryRunOut.model_validate(run, from_attributes=True),
        shape=run.shape,
        versions=[
            RunVersion(model=m, number=n, published_at=at, published_by=by, note=note)
            for m, n, at, by, note in versions
        ],
        scope=scope,
        deprecated=await deprecated_in(session, run),
    )
