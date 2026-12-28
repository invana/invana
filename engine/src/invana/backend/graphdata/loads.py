"""Loads: one write of rows into one type of a model, and the log of what it did.

A load writes a file or a dataset into a node or edge type of a model, pinned to
the active version when it is made. What it wrote is logged in Postgres beside
the ``_inv_*`` provenance it stamps in the graph: every record it created or
updated (``LoadRecord``, with the stamp the record had before), every value it
changed with the value before (``LoadChange``), and every row it refused with
its reason (``LoadRefusal``). Undo reads that log::

    load = Load(graph_id=graph.id, model_id=model.id, version_id=version.id, type_key=airport.key,
                type_kind=TypeKind.NODE, how=How.UPLOAD, source="airports-2026.csv", created_by=user.id)

A record's history and each value's last writer are one indexed read, as the
log rows carry the Graph and the type beside the record's key. One running load
per type is enforced by the database. Reading loads::

    page = await list_loads(session, graph, state=LoadState.PARTLY, limit=50)
    tiles = await loads_summary(session, graph, since=a_week_ago)

Making, mapping, previewing and running a load are in ``run.py``.
"""

import uuid
from datetime import datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel
from sqlalchemy import BigInteger, Enum, ForeignKey, Index, Text, func, select, text
from sqlalchemy.dialects.postgresql import ARRAY, JSONB
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import User
from invana.backend.core.db import Base, HasCreatedAt, HasId
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.models.base import Model
from invana.backend.ontology.models.store import active_version, get_model, version_view


def _enum(kind: type[StrEnum], name: str) -> Enum:
    return Enum(kind, name=name, values_callable=lambda e: [m.value for m in e])


class TypeKind(StrEnum):
    """What a load writes into."""

    NODE = "node"
    EDGE = "edge"


class How(StrEnum):
    """Where a load's rows come from."""

    UPLOAD = "upload"  # a file sent with the request, kept in storage
    CONNECTION = "connection"  # a dataset of a connection
    FIX = "fix"  # values typed into records that exist, held in input
    ADD = "add"  # records typed by hand, held in input
    MERGE = "merge"  # records folded into one survivor, named in input
    UNDO = "undo"  # the reverse of another load


class LoadState(StrEnum):
    """Where a load is in its life."""

    DRAFT = "draft"  # mapping and preview may change; nothing written
    RUNNING = "running"
    WRITTEN = "written"  # every row written or already equal
    PARTLY = "partly"  # written, with refusals
    FAILED = "failed"  # stopped part way; what it wrote is logged and can be undone
    UNDONE = "undone"


class FileFormat(StrEnum):
    """An uploaded file's format."""

    CSV = "csv"
    JSON = "json"
    JSONL = "jsonl"


class RecordKind(StrEnum):
    """What a load did to one record."""

    CREATED = "created"
    UPDATED = "updated"
    REMOVED = "removed"  # by a merge or an undo
    RESTORED = "restored"  # by an undo


class Load(HasId, HasCreatedAt, Base):
    """One write of rows into one type of a model."""

    __tablename__ = "loads"
    __table_args__ = (
        Index("ix_loads_graph_id_created_at", "graph_id", text("created_at DESC")),
        Index("ix_loads_graph_id_type_key_state", "graph_id", "type_key", "state"),
        Index(
            "uq_loads_one_running_per_type",
            "graph_id",
            "type_key",
            unique=True,
            postgresql_where=text("state = 'running'"),
        ),
    )

    graph_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("graphs.id", ondelete="CASCADE"))
    model_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_models.id", ondelete="CASCADE"), index=True)
    version_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("ontology_model_versions.id", ondelete="CASCADE"))
    type_key: Mapped[uuid.UUID]  # the type's lineage key
    type_kind: Mapped[TypeKind] = mapped_column(_enum(TypeKind, "load_type_kind"))
    how: Mapped[How] = mapped_column(_enum(How, "load_how"))
    source: Mapped[str]  # the file name, or "connection · dataset"
    connection_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("connections.id", ondelete="SET NULL"))
    dataset: Mapped[str | None]  # for how=connection
    read_as: Mapped[str | None]  # for how=connection: the exact name it reads, the source's ``pinned(dataset)``
    file_path: Mapped[str | None]  # for how=upload: the object in storage
    file_bytes: Mapped[int | None] = mapped_column(BigInteger)
    file_format: Mapped[FileFormat | None] = mapped_column(_enum(FileFormat, "load_file_format"))
    columns: Mapped[list[str]] = mapped_column(JSONB, default=list)  # the source's columns, from its first rows
    mapping: Mapped[dict[str, Any]] = mapped_column(
        JSONB, default=dict
    )  # column → property or null; from, to, lat, lon
    input: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # fix, add: rows typed; merge: into, from, keep
    note: Mapped[str | None]  # why, as typed
    state: Mapped[LoadState] = mapped_column(_enum(LoadState, "load_state"), default=LoadState.DRAFT)
    rows: Mapped[int | None]  # rows in the source, once known
    progress: Mapped[int] = mapped_column(default=0)  # rows done
    created: Mapped[int] = mapped_column(default=0)  # records created; set when the load settles
    updated: Mapped[int] = mapped_column(default=0)  # records with a value changed
    unchanged: Mapped[int] = mapped_column(default=0)  # rows whose record already held every value
    values_changed: Mapped[int] = mapped_column(default=0)
    refused: Mapped[int] = mapped_column(default=0)
    removed: Mapped[int] = mapped_column(default=0)  # an undo's records removed
    restored: Mapped[int] = mapped_column(default=0)  # an undo's values put back
    kept: Mapped[int] = mapped_column(default=0)  # an undo's values changed since, so left as they are
    merged: Mapped[int] = mapped_column(default=0)  # a merge's records removed into the survivor
    edges_moved: Mapped[int] = mapped_column(default=0)  # a merge's edges made again on the survivor
    edges_dropped: Mapped[int] = mapped_column(default=0)  # a merge's edges the survivor had, or self-loops
    preview: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the last preview's counts; a new mapping clears it
    steps: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, default=list)  # [{step, at, detail}]
    undo_of: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("loads.id", ondelete="SET NULL"), index=True)
    error: Mapped[str | None]  # why it failed
    warnings: Mapped[list[str]] = mapped_column(ARRAY(Text), default=list, server_default="{}")  # deprecated, written
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    started_at: Mapped[datetime | None]
    finished_at: Mapped[datetime | None]


class LoadRecord(Base):
    """A record a load created, updated, removed or restored, with the provenance stamp it had before."""

    __tablename__ = "load_records"
    __table_args__ = (Index("ix_load_records_graph_type_record", "graph_id", "type_key", "record_key", "id"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)  # write order
    load_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("loads.id", ondelete="CASCADE"), index=True)
    graph_id: Mapped[uuid.UUID]  # the load's, so a record's history is one indexed read
    type_key: Mapped[uuid.UUID]  # the load's
    record_key: Mapped[str]  # the key value as text; an edge's is ``edge_key``
    key: Mapped[Any | None] = mapped_column(JSONB)  # the key value as written; an edge's is [from, to]
    kind: Mapped[RecordKind] = mapped_column(_enum(RecordKind, "load_record_kind"))
    stamp_before: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the _inv_* it had; null when created


def edge_key(source: Any, target: Any, number: int | None = None) -> str:
    """An edge's ``record_key``: ``from→to``, or ``from→to (2)`` for one of several a load made or removed."""
    return f"{source}→{target}" + (f" ({number})" if number else "")


class LoadChange(Base):
    """One value a load wrote, with the value before it; a created record logs its values with ``before`` null."""

    __tablename__ = "load_changes"
    __table_args__ = (
        Index("ix_load_changes_graph_type_record", "graph_id", "type_key", "record_key", "property", "id"),
        Index("ix_load_changes_load_id_id", "load_id", "id"),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)  # write order
    load_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("loads.id", ondelete="CASCADE"))
    graph_id: Mapped[uuid.UUID]
    type_key: Mapped[uuid.UUID]
    record_key: Mapped[str]
    property: Mapped[str]  # the model's property name
    before: Mapped[Any | None] = mapped_column(JSONB)  # null: it had no value
    after: Mapped[Any | None] = mapped_column(JSONB)  # null: the value was removed


class LoadRefusal(Base):
    """A row a load kept out, and why."""

    __tablename__ = "load_refusals"
    __table_args__ = (Index("ix_load_refusals_load_id_row", "load_id", "row"),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    load_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("loads.id", ondelete="CASCADE"))
    row: Mapped[int]  # in the source, from 1
    record_key: Mapped[str | None]  # null when the key itself was missing
    property: Mapped[str | None]  # the property at fault; null for the whole row
    code: Mapped[str]  # row.no_key, value.range, edge.no_endpoint, …
    message: Mapped[str]
    values: Mapped[dict[str, Any]] = mapped_column(JSONB)  # the row as read


class LoadRef(BaseModel):
    """The load behind a value or a record: what it was, who ran it and when."""

    id: uuid.UUID
    how: How
    source: str
    by: str | None  # the username; null when the user is gone
    by_name: str | None  # their display name; null when the user is gone
    at: datetime  # when it finished, or was made


async def load_refs(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, LoadRef]:
    """The loads ``ids`` names, with who ran each."""
    if not ids:
        return {}
    rows = await session.execute(
        select(Load, User.username, User.display_name)
        .outerjoin(User, User.id == Load.created_by)
        .where(Load.id.in_(ids))
    )
    return {
        load.id: LoadRef(
            id=load.id, how=load.how, source=load.source, by=by, by_name=name, at=load.finished_at or load.created_at
        )
        for load, by, name in rows
    }


class LoadsSummary(BaseModel):
    """The Loads tiles: what loads did since a moment."""

    loads: int
    running: int
    records_written: int  # records created or updated
    rows_refused: int
    loads_with_refusals: int
    by_state: dict[str, int]  # those loads per state
    last: LoadRef | None  # the newest of them


class LoadsCounts(BaseModel):
    """How many loads a Graph has: in all, per model by name, and per state."""

    total: int
    by_model: dict[str, int]
    by_state: dict[str, int]


async def loads_counts(session: AsyncSession, graph: Graph) -> LoadsCounts:
    """Every load of ``graph`` counted, undo loads among them, in the database."""
    by_model = dict(
        (
            await session.execute(
                select(Model.name, func.count())
                .join(Load, Load.model_id == Model.id)
                .where(Load.graph_id == graph.id)
                .group_by(Model.name)
            )
        ).all()
    )
    by_state = {
        str(state): n
        for state, n in await session.execute(
            select(Load.state, func.count()).where(Load.graph_id == graph.id).group_by(Load.state)
        )
    }
    return LoadsCounts(total=sum(by_state.values()), by_model=by_model, by_state=by_state)


async def read_from(session: AsyncSession, connection_id: uuid.UUID) -> set[str]:
    """The exact dataset names loads from ``connection_id`` read (their ``read_as``), so a source that keeps versions
    keeps every version a load read, as long as the load is kept."""
    found = await session.scalars(
        select(Load.read_as).where(Load.connection_id == connection_id, Load.read_as.is_not(None)).distinct()
    )
    return {name for name in found if name}


async def model_name(session: AsyncSession, load: Load) -> str | None:
    """The name of the model ``load`` writes into, as a governance event's detail names it, so History's Model
    filter keeps the model's loads; ``None`` once the model is gone."""
    return await session.scalar(select(Model.name).where(Model.id == load.model_id))


async def get_load(session: AsyncSession, graph: Graph, load_id: uuid.UUID) -> Load:
    """The load ``load_id`` of ``graph``, or ``NotFound``."""
    load = await session.get(Load, load_id)
    if load is None or load.graph_id != graph.id:
        raise NotFound(f"{graph.name} has no load {load_id}.")
    return load


async def list_loads(
    session: AsyncSession,
    graph: Graph,
    *,
    model_id: uuid.UUID | None = None,
    type_key: uuid.UUID | None = None,
    by: uuid.UUID | None = None,
    state: LoadState | None = None,
    q: str | None = None,
    after: uuid.UUID | None = None,
    limit: int = 50,
) -> list[Load]:
    """``graph``'s loads, newest first, after the load ``after``; ``q`` matches the source."""
    query = select(Load).where(Load.graph_id == graph.id)
    for column, value in (
        (Load.model_id, model_id),
        (Load.type_key, type_key),
        (Load.created_by, by),
        (Load.state, state),
    ):
        if value is not None:
            query = query.where(column == value)
    if q:
        query = query.where(Load.source.icontains(q, autoescape=True))
    if after is not None:
        query = query.where(Load.id < after)  # ids are UUIDv7: they sort by creation
    return list(await session.scalars(query.order_by(Load.id.desc()).limit(limit)))


async def loads_summary(session: AsyncSession, graph: Graph, *, since: datetime) -> LoadsSummary:
    """What ``graph``'s loads made since ``since`` did, counted in the database."""
    since_then = (Load.graph_id == graph.id, Load.created_at >= since, Load.how != How.UNDO)
    row = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(Load.state == LoadState.RUNNING),
                func.coalesce(func.sum(Load.created + Load.updated), 0),
                func.coalesce(func.sum(Load.refused), 0),
                func.count().filter(Load.refused > 0),
            ).where(*since_then)
        )
    ).one()
    by_state = dict(
        (await session.execute(select(Load.state, func.count()).where(*since_then).group_by(Load.state))).all()
    )
    newest = await session.scalar(select(Load.id).where(*since_then).order_by(Load.id.desc()).limit(1))
    last = (await load_refs(session, {newest})).get(newest) if newest is not None else None
    return LoadsSummary(
        loads=row[0],
        running=row[1],
        records_written=row[2],
        rows_refused=row[3],
        loads_with_refusals=row[4],
        by_state={str(state): n for state, n in by_state.items()},
        last=last,
    )


async def load_filters(
    session: AsyncSession, graph: Graph, *, model: str | None, type: str | None, by: str | None
) -> dict[str, uuid.UUID | None] | None:
    """``list_loads``'s filters from names: a model, a type in its active version, a username.

    ``None`` when ``by`` names no user, so the list is empty.
    """
    found: dict[str, uuid.UUID | None] = {"model_id": None, "type_key": None, "by": None}
    if type is not None and model is None:
        raise ValidationFailed("A type is named within a model.")
    if model is not None:
        named = await get_model(session, graph, model)
        found["model_id"] = named.id
        if type is not None:
            active = await active_version(session, named)
            content = await version_view(session, active) if active else None
            shapes = [*content.node_types, *content.edge_types] if content else []
            found["type_key"] = next((t.key for t in shapes if t.name == type), None)
            if found["type_key"] is None:
                raise ValidationFailed(f"{model} has no type {type}.")
    if by is not None:
        found["by"] = await session.scalar(select(User.id).where(User.username == by.lower()))
        if found["by"] is None:
            return None
    return found
