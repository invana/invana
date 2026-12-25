"""Making, mapping, previewing and running a load: the batch loop, provenance, and the runner.

Every function takes an ``Acting``: the session, the connector pool, the person
acting and where their tool calls are recorded. A load is made as a draft, mapped,
previewed and run; the run writes in the engine process and returns at once::

    acting = Acting(session, pool, principal, settings, record)
    load = await create_load(acting, graph, model="airways", type="Airport", file=("airports.csv", chunks))
    load = await map_load(acting, load, Mapping(columns={"iata": "code", "name": "name"}))
    preview = await preview_load(acting, load)        # nothing written; the per_run tools it needs asked for
    load = await run_load(acting, load)               # running; the rows are written by a task
    load = await wait_load(acting, load)              # written, partly or failed

Rows are read ``INVANA_LOAD_BATCH`` at a time. Each batch is checked, matched to
what the graph holds by key, and split into created, updated and unchanged rows;
only what changed is written, stamped with the ``_inv_*`` provenance, and logged
with the value before it. A batch commits after each graph write, so a load that
stops part way has logged everything it wrote. A load left running when the
engine stops is ended ``failed`` (``interrupted``) when it starts again.

A fix and an add (``how`` ``fix`` · ``add``) run through the same loop: their rows
are the ones typed by hand, held on the load, read by a ``TypedChecker``, and they
run as the ``hand_data`` feature; a value they clear is removed from the record.

A load given to these functions is one read in the acting session: a change to a
load from another session is never written.
"""

import asyncio
import contextlib
import re
import uuid
from collections import Counter
from collections.abc import AsyncIterable, AsyncIterator, Callable, Coroutine, Iterable
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import PurePosixPath
from typing import TYPE_CHECKING, Any

from pydantic import BaseModel
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.access.identity.users import people
from invana.backend.access.record.recorder import AccessAction, AccessContext, add_day, add_governance_event
from invana.backend.connectors.connections import Connection, connector_kind, get_connection
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.sources.graph.base import EdgeRow, End, NodeUpdate
from invana.backend.connectors.sources.graph.tools import CREATE_RECORDS, UPDATE_RECORDS
from invana.backend.connectors.storage import storage
from invana.backend.connectors.tools import Feature, Tool, feature, granted
from invana.backend.core.config import Settings
from invana.backend.core.db import utcnow
from invana.backend.core.errors import InvanaError, NotFound, SourceRefused, ValidationFailed
from invana.backend.core.logging import get_logger
from invana.backend.graphdata.check import (
    CheckedRow,
    Checker,
    HandRow,
    Mapping,
    Refusal,
    Target,
    TypedChecker,
    check_ends,
    check_held,
    check_mapping,
    check_new,
    check_single,
    typed_rows,
    unique_key,
)
from invana.backend.graphdata.errors import (
    AbstractType,
    LoadBusy,
    MappingInvalid,
    NoActiveVersion,
    NotDraft,
    TooLarge,
    UnknownType,
    Unreadable,
    VersionChanged,
)
from invana.backend.graphdata.features import HAND_DATA, LOAD_DATA
from invana.backend.graphdata.loads import (
    FileFormat,
    How,
    Load,
    LoadChange,
    LoadRecord,
    LoadRefusal,
    LoadState,
    RecordKind,
    TypeKind,
    model_name,
)
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology import conformance
from invana.backend.ontology.models.base import Content, Model, ModelVersion, Range, Status, is_provenance
from invana.backend.ontology.models.hierarchy import flatten
from invana.backend.ontology.models.store import active_version, get_model, version_view
from invana.backend.ontology.stitches import recount_stitches

if TYPE_CHECKING:
    from invana.backend.graphdata.merge import MergePreview

SHOWN_REFUSALS = 100  # refusals a preview returns
SAMPLES = 3  # values a preview shows per column
FROM, TO = {"from", "source", "src", "start"}, {"to", "target", "dst", "end"}  # an edge's end columns, normalised
LAT, LON = {"lat", "latitude"}, {"lon", "lng", "long", "longitude"}
TYPED = {How.FIX, How.ADD}  # loads whose rows are typed by hand
STAMPED = {How.FIX: "Fixed by hand", How.ADD: "Added by hand"}  # their _inv_source

_tasks: dict[uuid.UUID, asyncio.Task[None]] = {}  # the loads this process is writing

log = get_logger(__name__)


@dataclass(frozen=True)
class Acting:
    """Who acts and what they act through: every function here takes one."""

    session: AsyncSession
    pool: ConnectorPool
    principal: Principal
    settings: Settings
    record: CallRecord | None = None  # where the guard records their tool calls


class ColumnFit(BaseModel):
    """How one source column reads as the property it is mapped to."""

    column: str
    property: str | None  # null: not loaded, or an edge's end
    range: Range | None
    sample: list[Any]  # the first few values, as read from the source
    fits: int  # rows whose value reads
    refused: dict[str, int]  # refusal code → rows


class RefusedBy(BaseModel):
    """The rows refused for one reason: its code and the property at fault."""

    code: str
    property: str | None  # null: the whole row, such as a missing key
    rows: int


def refused_by(counts: dict[tuple[str, str | None], int]) -> list[RefusedBy]:
    """Refused rows per reason, the most rows first."""
    return [
        RefusedBy(code=code, property=prop, rows=rows)
        for (code, prop), rows in sorted(counts.items(), key=lambda kv: (-kv[1], kv[0][0], kv[0][1] or ""))
    ]


class LoadPreview(BaseModel):
    """What a load would write; nothing is written."""

    rows: int
    created: int
    updated: int  # records with a value changed
    written: int  # records it would create or update
    unchanged: int
    values_changed: int
    refused: int  # rows
    refused_by: list[RefusedBy]  # refused rows per reason and property
    columns: list[ColumnFit]
    columns_mapped: int  # source columns the mapping reads
    refusals: list[Refusal]  # the first ``SHOWN_REFUSALS``


class LoadView(BaseModel):
    """A load: what it reads, where it writes, how far it got and what it did."""

    id: uuid.UUID
    model: str
    type: str
    type_kind: TypeKind
    version: int  # the pinned version's number
    how: How
    source: str
    connection_id: uuid.UUID | None
    dataset: str | None
    read_as: str | None = None  # the exact name it reads: a source with versions names the one, as provenance
    file_bytes: int | None
    file_format: FileFormat | None
    columns: list[str]
    mapping: Mapping
    state: LoadState
    rows: int | None
    progress: int
    created: int
    updated: int
    unchanged: int
    values_changed: int
    refused: int
    removed: int
    restored: int
    kept: int
    merged: int
    edges_moved: int
    edges_dropped: int
    preview: dict[str, Any] | None
    steps: list[dict[str, Any]]
    undo_of: uuid.UUID | None
    note: str | None
    error: str | None
    warnings: list[str]  # the deprecated type or properties it writes; it runs all the same
    by: str | None  # the username of who made it
    by_name: str | None  # their display name
    match_key: str | None  # the property its rows matched records by; null for an edge type, matched by its ends
    written: int  # records created or updated
    changes: int  # values logged as changed, created records' values among them
    refused_by: list[RefusedBy]  # refused rows per reason and property
    columns_mapped: int  # source columns the mapping reads
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


async def load_views(session: AsyncSession, loads: list[Load]) -> list[LoadView]:
    """Loads as the API and the CLI show them, with their model and type by name and who made them."""
    who = await people(session, (x.created_by for x in loads))
    # Per pinned version: the model's name, the version's number, each type's name and a node type's key.
    names: dict[uuid.UUID, tuple[str, int, dict[uuid.UUID, str], dict[uuid.UUID, str]]] = {}
    for load in loads:
        if load.version_id not in names:
            model = await session.get(Model, load.model_id)
            version = await session.get(ModelVersion, load.version_id)
            assert model is not None and version is not None
            content = flatten(await version_view(session, version))
            types = {t.key: t.name for t in [*content.node_types, *content.edge_types]}
            keys = {t.key: p.name for t in content.node_types for p in t.properties if p.key}
            names[load.version_id] = (model.name, version.number, types, keys)
    ids = [x.id for x in loads]
    changes = dict(
        (
            await session.execute(
                select(LoadChange.load_id, func.count()).where(LoadChange.load_id.in_(ids)).group_by(LoadChange.load_id)
            )
        ).all()
    )
    refused: dict[uuid.UUID, dict[tuple[str, str | None], int]] = {}
    for load_id, code, prop, rows in await session.execute(
        select(LoadRefusal.load_id, LoadRefusal.code, LoadRefusal.property, func.count(func.distinct(LoadRefusal.row)))
        .where(LoadRefusal.load_id.in_(ids))
        .group_by(LoadRefusal.load_id, LoadRefusal.code, LoadRefusal.property)
    ):
        refused.setdefault(load_id, {})[(code, prop)] = rows
    out = []
    for load in loads:
        model, number, types, keys = names[load.version_id]
        person = who.get(load.created_by) if load.created_by else None
        mapping = Mapping.model_validate(load.mapping)
        out.append(
            LoadView.model_validate(
                {
                    **{c.key: getattr(load, c.key) for c in Load.__table__.columns},
                    "model": model,
                    "type": types.get(load.type_key, "?"),
                    "version": number,
                    "mapping": mapping,
                    "by": person.username if person else None,
                    "by_name": person.name if person else None,
                    "match_key": keys.get(load.type_key),
                    "written": load.created + load.updated,
                    "changes": changes.get(load.id, 0),
                    "refused_by": refused_by(refused.get(load.id, {})),
                    "columns_mapped": len(set(load.columns or []) & mapping.read()),
                }
            )
        )
    return out


# ── the type a load writes into ──


@dataclass(frozen=True)
class Into:
    """The type a load writes into, as the checks see it and as the database names it."""

    target: Target
    name: str  # the database label, or relationship type
    key: str | None = None  # a node type's key in the database
    source: End | None = None  # an edge type's ends
    to: End | None = None


def type_named(content: Content, name: str) -> uuid.UUID:
    for shape in [*content.node_types, *content.edge_types]:
        if shape.name == name:
            return shape.key
    raise UnknownType(f"The active version has no type named {name!r}.")


def deprecation_warnings(content: Content, type_key: uuid.UUID, mapping: Mapping) -> list[str]:
    """What a load with ``mapping`` writes that is deprecated: its type, and each property it maps; never refused."""
    shape = next((t for t in [*content.node_types, *content.edge_types] if t.key == type_key), None)
    if shape is None:
        return []
    found = [f"{shape.name} is deprecated."] if shape.status is Status.DEPRECATED else []
    mapped = {p for p in mapping.columns.values() if p} | set(mapping.points)
    return found + [
        f"{shape.name}.{p.name} is deprecated."
        for p in shape.properties
        if p.name in mapped and p.status is Status.DEPRECATED
    ]


def into(content: Content, type_key: uuid.UUID) -> Into:
    """The type ``type_key`` of ``content``, or ``UnknownType``."""
    nodes = {n.key: n for n in content.node_types}
    if type_key in nodes:
        node = nodes[type_key]
        if node.abstract:
            raise AbstractType(f"{node.name} is abstract and holds no nodes of its own; load into one of its subtypes.")
        target = Target.node(node)
        assert target.key is not None
        return Into(target, node.db_label, key=target.key.db_key)
    edge = next((e for e in content.edge_types if e.key == type_key), None)
    if edge is None:
        raise UnknownType("The type is not in the active version.")
    source, to = nodes[edge.source_key], nodes[edge.target_key]
    if source.abstract or to.abstract:
        raise AbstractType(f"{edge.name} joins an abstract type; loading edges between subtypes is not supported yet.")
    target = Target.edge(edge, source, to)
    assert target.source_key is not None and target.target_key is not None
    return Into(
        target,
        edge.db_type,
        source=End(label=source.db_label, key=target.source_key.db_key),
        to=End(label=to.db_label, key=target.target_key.db_key),
    )


async def pinned(session: AsyncSession, load: Load) -> tuple[Model, int, Into]:
    """The load's model, pinned version number and type; refused when the pinned version is no longer active."""
    model = await session.get(Model, load.model_id)
    assert model is not None  # a model's loads go with it
    active = await active_version(session, model)
    if active is None:
        raise NoActiveVersion(f"{model.name} has no active version.")
    if active.id != load.version_id:
        raise VersionChanged(f"{model.name} was published since this load was made; map it again.")
    return model, active.number, into(await version_view(session, active), load.type_key)


def protocol_of(connection: Connection) -> str:
    return connector_kind(connection.kind).manifest.protocol.value


def _norm(name: str) -> str:
    return re.sub(r"[\s_\-]", "", name).lower()


def suggest_mapping(target: Target, columns: list[str]) -> Mapping:
    """Columns matched to properties by name (case, spaces, ``_`` and ``-`` ignored); the rest not loaded.

    An edge type's ends are the columns named like ``from``/``source`` and ``to``/``target``; a lone point
    property takes a ``lat`` and a ``lon`` column. ``_inv_*`` columns are never loaded.
    """
    names: dict[str, str] = {}
    for p in target.properties:
        names.setdefault(_norm(p.name), p.name)
        names.setdefault(_norm(p.db_key), p.name)
    mapping = Mapping()
    if target.kind is TypeKind.EDGE:
        mapping.source = next((c for c in columns if _norm(c) in FROM), None)
        mapping.target = next((c for c in columns if _norm(c) in TO), None)
    used: set[str] = set()
    for column in columns:
        name = names.get(_norm(column))
        loaded = (
            name is not None
            and name not in used
            and not is_provenance(column)
            and column not in (mapping.source, mapping.target)
        )
        mapping.columns[column] = name if loaded else None
        if loaded and name is not None:
            used.add(name)
    points = [p.name for p in target.properties if p.range is Range.POINT and p.name not in used]
    lat = next((c for c in columns if _norm(c) in LAT and mapping.columns.get(c) is None), None)
    lon = next((c for c in columns if _norm(c) in LON and mapping.columns.get(c) is None), None)
    if len(points) == 1 and lat and lon:
        mapping.points[points[0]] = [lat, lon]
    return mapping


# ── where the rows come from ──


async def check_conformance(
    pool: ConnectorPool, principal: Principal, record: CallRecord | None, settings: Settings, load_id: uuid.UUID
) -> None:
    """Count again the Graph's stitches and the rules of the type a load wrote, before it settles; a failed check is
    logged, the last kept."""
    try:
        async with pool.database.session() as session:
            acting = Acting(session, pool, principal, settings, record)
            load = await session.get(Load, load_id)
            graph = await session.get(Graph, load.graph_id) if load else None
            if load is None or graph is None:
                return
            connector = await guarded_graph(acting, graph.id)
            await recount_stitches(session, graph, connector)  # an edge load changes a relationship stitch's count
            if load.type_kind is TypeKind.NODE:
                await conformance.check(session, graph, connector, type_keys={load.type_key})
    except Exception as error:  # the load has settled; its counts wait for the next check
        log.warning("conformance_check_failed", load=str(load_id), error=str(error))


async def guarded_graph(acting: Acting, graph_id: uuid.UUID) -> Guarded:
    """The Graph's connection, guarded for the person acting."""
    graph = await acting.session.get(Graph, graph_id)
    assert graph is not None
    connection = await get_connection(acting.session, graph.connection_id, graph.owner_id)
    return await acting.pool.guarded(connection, acting.principal, acting.record)


async def _rows_from(acting: Acting, load: Load) -> tuple[Guarded, str]:
    """The guarded connection a load reads its rows from, and the dataset to read."""
    if load.how is How.UPLOAD:
        assert load.file_path is not None
        return await storage(acting.session, acting.pool, acting.principal, acting.record), load.file_path
    if load.connection_id is None:
        raise NotFound(f"The connection {load.source} was read from is gone.")
    connection = await get_connection(acting.session, load.connection_id, acting.principal.user_id)
    assert load.dataset is not None
    return await acting.pool.guarded(connection, acting.principal, acting.record), load.read_as or load.dataset


type Batches = Callable[[], AsyncIterator[list[tuple[int, dict[str, Any]]]]]


@dataclass(frozen=True)
class Source:
    """Where a load's rows come from: the connection read (none for typed rows), its batches, and their checker."""

    rows: Guarded | None
    batches: Batches  # a fresh pass over the rows, numbered from 1
    checker: Callable[[], Checker]  # a fresh checker for each pass


def typed_of(load: Load) -> list[HandRow]:
    """The rows a fix or an add holds, as typed."""
    return [HandRow.model_validate(row) for row in (load.input or {}).get("rows", [])]


async def _source(acting: Acting, load: Load, it: Into) -> Source:
    """The rows ``load`` writes: a file, a dataset, or the rows typed by hand."""
    batch, mapping = acting.settings.load_batch, Mapping.model_validate(load.mapping)
    if load.how in TYPED:
        typed, fix = typed_of(load), load.how is How.FIX
        _, rows = typed_rows(it.target, typed)

        async def batches() -> AsyncIterator[list[tuple[int, dict[str, Any]]]]:
            for start in range(0, len(rows), batch):
                yield [(start + i, row) for i, row in enumerate(rows[start : start + batch], 1)]

        return Source(None, batches, lambda: TypedChecker(it.target, mapping, fix=fix, typed=typed))
    guarded, dataset = await _rows_from(acting, load)
    return Source(guarded, lambda: _numbered(guarded, dataset, batch), lambda: Checker(it.target, mapping))


def _feature(how: How) -> Feature:
    return HAND_DATA if how in TYPED else LOAD_DATA


async def _numbered(rows: Guarded, dataset: str, batch: int) -> AsyncIterator[list[tuple[int, dict[str, Any]]]]:
    """The rows of ``dataset``, ``batch`` at a time, each with its number in the source from 1."""
    number = 0
    try:
        async for found in rows.iter_rows(dataset, batch=batch):
            yield [(number + i, row) for i, row in enumerate(found, 1)]
            number += len(found)
    except SourceRefused as error:
        raise Unreadable(error.detail) from error


async def _columns(rows: Guarded, dataset: str, batch: int) -> list[str]:
    """The columns of ``dataset``'s first rows, in the order they appear."""
    async for found in _numbered(rows, dataset, batch):
        return list(dict.fromkeys(column for _, row in found for column in row))
    return []


async def _capped(chunks: AsyncIterable[bytes], limit: int) -> AsyncIterator[bytes]:
    size = 0
    async for chunk in chunks:
        size += len(chunk)
        if size > limit:
            raise TooLarge(f"The file is over {limit:,} bytes.")
        yield chunk


def add_step(load: Load, step: str, detail: str) -> None:
    """Note a step in the load's life, with when it happened."""
    load.steps = [*load.steps, {"step": step, "at": utcnow().isoformat(), "detail": detail}]


async def add_load_day(session: AsyncSession, load: Load) -> None:
    """Add a settled load to today's activity of its Graph and model: what it wrote and refused."""
    await add_day(
        session,
        load.graph_id,
        [load.model_id],
        loads=1,
        records_written=load.created + load.updated,
        rows_refused=load.refused,
    )


# ── making and mapping ──


async def create_load(
    acting: Acting,
    graph: Graph,
    *,
    model: str,
    type: str,  # the API's word
    file: tuple[str, AsyncIterable[bytes]] | None = None,
    source: tuple[str, str] | None = None,
    mapping: Mapping | None = None,
) -> Load:
    """A draft load of a file (``(name, chunks)``) or a dataset (``(connection name, dataset)``) into a type.

    The file is kept in storage at ``loads/<load id>/<name>``. The mapping defaults to ``suggest_mapping``;
    one given is checked now.
    """
    if (file is None) == (source is None):
        raise ValidationFailed("A load reads either a file or a dataset.")
    session = acting.session
    found = await get_model(session, graph, model)
    active = await active_version(session, found)
    if active is None:
        raise NoActiveVersion(f"{found.name} has no active version.")
    content = await version_view(session, active)
    type_key = type_named(content, type)
    target = into(content, type_key).target
    load = Load(
        graph_id=graph.id,
        model_id=found.id,
        version_id=active.id,
        type_key=type_key,
        type_kind=target.kind,
        how=How.UPLOAD if file else How.CONNECTION,
        source="",
        created_by=acting.principal.user_id,
        steps=[],
    )
    session.add(load)
    await session.flush()
    files: Guarded | None = None
    if file is not None:
        name = PurePosixPath(file[0].strip()).name
        suffix = name.lower().rsplit(".", 1)[-1] if "." in name else ""
        if suffix not in FileFormat:
            raise Unreadable(f"{name!r} is not a CSV, JSON or JSON Lines file.")
        files = await storage(session, acting.pool, acting.principal, acting.record)
        load.file_path = f"loads/{load.id}/{name}"
        stored = await files.create_file(load.file_path, _capped(file[1], acting.settings.load_max_bytes))
        load.source, load.file_bytes, load.file_format = name, stored.size, FileFormat(suffix)
    else:
        assert source is not None
        connection = await session.scalar(
            select(Connection).where(Connection.name == source[0], Connection.owner_id == acting.principal.user_id)
        )
        if connection is None:
            raise NotFound(f"No connection is named {source[0]!r}.")
        load.connection_id, load.dataset, load.source = connection.id, source[1], f"{connection.name} · {source[1]}"
        pinned = await acting.pool.guarded(connection, acting.principal, acting.record)
        load.read_as = await pinned.pinned(source[1])  # the version it reads, so a newer one never changes it
    try:
        rows, dataset = await _rows_from(acting, load)
        load.columns = await _columns(rows, dataset, acting.settings.load_batch)
        add_step(load, "received", f"{load.source}, {len(load.columns)} columns")
        graph_connection = await get_connection(session, graph.connection_id, graph.owner_id)
        if mapping is not None:
            check_mapping(target, mapping, load.columns, protocol_of(graph_connection))
        chosen = mapping or suggest_mapping(target, load.columns)
        load.mapping, load.warnings = chosen.model_dump(mode="json"), deprecation_warnings(content, type_key, chosen)
        add_step(load, "mapped", "as given" if mapping else "suggested by column name")
        await session.flush()
    except BaseException:
        if files is not None and load.file_path is not None:
            await _forget(files, load.file_path)
        raise
    return load


async def _forget(files: Guarded, path: str) -> None:
    """Remove an upload; one already gone, or a role that may not delete, leaves it."""
    with contextlib.suppress(InvanaError):
        await files.delete_file(path)


def draft_only(load: Load) -> None:
    if load.state is not LoadState.DRAFT:
        raise NotDraft(f"This load is {load.state}; only a draft changes.")


async def map_load(acting: Acting, load: Load, mapping: Mapping) -> Load:
    """Change a draft's mapping, pinning the active version again; its preview is cleared."""
    draft_only(load)
    if load.how in TYPED or load.how is How.MERGE:
        raise MappingInvalid("A fix, an add or a merge has no columns to map; make it again to change it.")
    session = acting.session
    model = await session.get(Model, load.model_id)
    assert model is not None
    active = await active_version(session, model)
    if active is None:
        raise NoActiveVersion(f"{model.name} has no active version.")
    content = await version_view(session, active)
    target = into(content, load.type_key).target
    graph = await session.get(Graph, load.graph_id)
    assert graph is not None
    check_mapping(
        target, mapping, load.columns, protocol_of(await get_connection(session, graph.connection_id, graph.owner_id))
    )
    load.version_id, load.mapping, load.preview = active.id, mapping.model_dump(mode="json"), None
    load.warnings = deprecation_warnings(content, load.type_key, mapping)
    add_step(load, "mapped", f"v{active.number}")
    await session.flush()
    return load


async def discard_load(acting: Acting, load: Load) -> None:
    """Drop a draft, and its upload."""
    draft_only(load)
    if load.file_path is not None:
        files = await storage(acting.session, acting.pool, acting.principal, acting.record)
        with contextlib.suppress(NotFound):
            await files.delete_file(load.file_path)
    await acting.session.delete(load)
    await acting.session.flush()


# ── one batch: checked, matched to the graph, split ──


@dataclass
class Write:
    """One row that writes: the record it names, and each value it changes as (before, after)."""

    checked: CheckedRow
    changes: dict[str, tuple[Any, Any]]
    stamp_before: dict[str, Any] | None  # null: the record is new


@dataclass
class Plan:
    """What one batch would do."""

    creates: list[Write] = field(default_factory=list)
    updates: list[Write] = field(default_factory=list)
    unchanged: int = 0
    refusals: dict[int, list[Refusal]] = field(default_factory=dict)  # row → its refusals


async def _holders(graph: Guarded, it: Into, rows: list[CheckedRow]) -> dict[str, dict[str, str]]:
    """For each single-valued ``unique`` property, the records holding the batch's values: value → record key."""
    holders: dict[str, dict[str, str]] = {}
    assert it.key is not None
    for prop in it.target.properties:
        if not prop.unique or prop.key or prop.multivalued:
            continue
        values = list(
            {unique_key(c.values[prop.name]): c.values[prop.name] for c in rows if c.values.get(prop.name) is not None}
        )
        if not values:
            continue
        held = await graph.values_by_keys(it.name, prop.db_key, values)
        holders[prop.name] = {unique_key(v): str(stored.get(it.key)) for v, stored in held.items()}
    return holders


def _changes(target: Target, values: dict[str, Any], stored: dict[str, Any] | None) -> dict[str, tuple[Any, Any]]:
    """Each value that differs from the stored one, as (before, after); every value for a new record."""
    found = {}
    for name, after in values.items():
        prop = target.property(name)
        assert prop is not None
        before = None if stored is None else stored.get(prop.db_key)
        if before != after:
            found[name] = (before, after)
    return found


def _stamp_of(stored: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in stored.items() if is_provenance(k)}


async def plan_batch(graph: Guarded, it: Into, checker: Checker, rows: list[tuple[int, dict[str, Any]]]) -> Plan:
    """Check a batch, read what the graph holds for it, and split it into created, updated and unchanged rows."""
    plan = Plan()
    target = it.target
    checked = [(checker.check(number, row), row) for number, row in rows]
    for c, _ in checked:
        if c.refusals:
            plan.refusals[c.row] = list(c.refusals)
    ok = [(c, row) for c, row in checked if c.ok]
    stored: dict[Any, dict[str, Any]]
    if target.kind is TypeKind.NODE:
        assert it.key is not None
        stored = await graph.values_by_keys(it.name, it.key, [c.key for c, _ in ok])
        holders = await _holders(graph, it, [c for c, _ in ok])

        def found_for(c: CheckedRow, row: dict[str, Any]) -> tuple[dict[str, Any] | None, list[Refusal]]:
            before = stored.get(c.key)
            judged = checker.judge(c, before)
            if judged:
                return before, judged
            return before, check_held(c, holders, row) + (check_new(target, c, row) if before is None else [])

    else:
        assert it.source is not None and it.to is not None
        sources = await graph.values_by_keys(it.source.label, it.source.key, list({c.source for c, _ in ok}))
        targets = await graph.values_by_keys(it.to.label, it.to.key, list({c.target for c, _ in ok}))
        joined = [(c.source, c.target) for c, _ in ok if c.source in sources and c.target in targets]
        stored_edges = await graph.edges_by_ends(it.name, it.source, it.to, joined)

        def found_for(c: CheckedRow, row: dict[str, Any]) -> tuple[dict[str, Any] | None, list[Refusal]]:
            ends = check_ends(target, c, c.source in sources, c.target in targets, row)
            held = stored_edges.get((c.source, c.target), [])
            before = held[0] if held else None
            return before, ends or (check_single(target, c, len(held), row) if held else check_new(target, c, row))

    for c, row in ok:
        before, refused = found_for(c, row)
        if refused:
            plan.refusals[c.row] = refused
            continue
        changes = _changes(target, c.values, before)
        if before is None:
            plan.creates.append(Write(c, changes, None))
        elif changes:
            plan.updates.append(Write(c, changes, _stamp_of(before)))
        else:
            plan.unchanged += 1
    return plan


# ── the tally a preview and a run keep ──


@dataclass
class Tally:
    """What a load did, or would do, batch by batch."""

    mapping: Mapping
    target: Target
    rows: int = 0
    created: int = 0
    updated: int = 0
    unchanged: int = 0
    values_changed: int = 0
    refused: int = 0
    refusals: list[Refusal] = field(default_factory=list)
    samples: dict[str, list[Any]] = field(default_factory=dict)
    fits: Counter[str] = field(default_factory=Counter)
    refused_by: dict[str, Counter[str]] = field(default_factory=dict)  # column → refusal code → rows
    reasons: Counter[tuple[str, str | None]] = field(default_factory=Counter)  # (code, property) → rows

    def columns_of(self) -> dict[str, str | None]:
        """Source column → the property it feeds; an edge's end columns and unloaded ones feed none."""
        fed = dict(self.mapping.columns)
        for name, pair in self.mapping.points.items():
            fed.update(dict.fromkeys(pair, name))
        for end in (self.mapping.source, self.mapping.target):
            if end is not None:
                fed[end] = None
        return fed

    def read(self, rows: list[tuple[int, dict[str, Any]]], plan: Plan) -> None:
        """Count a batch's rows and the refusals the plan found, column by column."""
        self.rows += len(rows)
        self.refused += len(plan.refusals)
        self.unchanged += plan.unchanged
        for found in plan.refusals.values():
            self.refusals.extend(found[: SHOWN_REFUSALS - len(self.refusals)])
            for reason in {(r.code, r.property) for r in found}:
                self.reasons[reason] += 1
        for number, row in rows:
            faulted = {r.property: r.code for r in plan.refusals.get(number, [])}
            for column, prop in self.columns_of().items():
                raw = row.get(column)
                if raw is None or raw == "":
                    continue
                shown = self.samples.setdefault(column, [])
                if len(shown) < SAMPLES:
                    shown.append(raw)
                if prop is not None and prop in faulted:
                    self.refused_by.setdefault(column, Counter())[faulted[prop]] += 1
                else:
                    self.fits[column] += 1

    def wrote(self, writes: list[Write], created: bool) -> None:
        if created:
            self.created += len(writes)
        else:
            self.updated += len(writes)
            self.values_changed += sum(len(w.changes) for w in writes)

    def preview(self) -> LoadPreview:
        columns = []
        for column, prop in self.columns_of().items():
            found = self.target.property(prop) if prop else None
            columns.append(
                ColumnFit(
                    column=column,
                    property=prop,
                    range=found.range if found else None,
                    sample=self.samples.get(column, []),
                    fits=self.fits[column],
                    refused=dict(self.refused_by.get(column, {})),
                )
            )
        return LoadPreview(
            rows=self.rows,
            created=self.created,
            updated=self.updated,
            written=self.created + self.updated,
            unchanged=self.unchanged,
            values_changed=self.values_changed,
            refused=self.refused,
            refused_by=refused_by(self.reasons),
            columns=columns,
            columns_mapped=len(self.mapping.read()),
            refusals=self.refusals,
        )


def _needed(created: int, updated: int) -> list[Tool]:
    return [t for t, n in ((CREATE_RECORDS, created), (UPDATE_RECORDS, updated)) if n]


# ── preview ──


async def _previewed(acting: Acting, load: Load, it: Into, graph: Guarded, source: Source) -> LoadPreview:
    """The preview, run as the load's feature: its needed tools checked on the graph and on what it reads."""
    return await feature(_feature(load.how))(_preview_pass)(graph, source.rows, it, source)


async def _preview_pass(graph: Guarded, _rows: Guarded | None, it: Into, source: Source) -> LoadPreview:
    checker = source.checker()
    tally = Tally(checker.mapping, checker.target)
    async for batch in source.batches():
        plan = await plan_batch(graph, it, checker, batch)
        tally.read(batch, plan)
        tally.wrote(plan.creates, created=True)
        tally.wrote(plan.updates, created=False)
    preview = tally.preview()
    graph.require(*_needed(preview.created, preview.updated))
    return preview


async def _ready(acting: Acting, load: Load) -> tuple[Into, Guarded, Source]:
    """A draft whose pinned version is still active and whose mapping holds, with what it writes and reads."""
    draft_only(load)
    _, _, it = await pinned(acting.session, load)
    graph = await guarded_graph(acting, load.graph_id)
    check_mapping(
        it.target, Mapping.model_validate(load.mapping), load.columns, graph.connector.manifest.protocol.value
    )
    return it, graph, await _source(acting, load, it)


async def preview_load(acting: Acting, load: Load) -> LoadPreview | MergePreview:
    """What the load would write, every row checked and matched, nothing written; kept on the load.

    The record tools it would call are asked for now, so a role that may not write them is refused here.
    A merge answers its own preview (``merge.preview_merge``).
    """
    if load.how is How.MERGE:
        from invana.backend.graphdata.merge import preview_merge  # noqa: PLC0415 - merge imports this module

        return await preview_merge(acting, load)
    it, graph, source = await _ready(acting, load)
    preview = await _previewed(acting, load, it, graph, source)
    load.preview, load.rows = preview.model_dump(mode="json"), preview.rows
    add_step(load, "checked", f"{preview.rows} rows, {preview.refused} refused")
    await acting.session.flush()
    return preview


# ── run ──


async def _started(acting: Acting, load: Load, it: Into, graph: Guarded, source: Source) -> None:
    preview = load.preview
    if preview is None:
        preview = (await _previewed(acting, load, it, graph, source)).model_dump(mode="json")
        load.preview, load.rows = preview, preview["rows"]
    needed = _needed(preview["created"], preview["updated"])
    await feature(_feature(load.how))(_asked)(graph, source.rows, needed)


async def _asked(graph: Guarded, _rows: Guarded | None, needed: list[Tool]) -> None:
    graph.require(*needed)


async def run_load(acting: Acting, load: Load) -> Load:
    """Start writing a draft, previewing it first if it has no preview; returns at once, ``running``.

    The record tools its preview found are asked for before it starts; a second running load into the same
    type is ``load.busy``. A merge runs as ``merge.run_merge``.
    """
    if load.how is How.MERGE:
        from invana.backend.graphdata.merge import run_merge  # noqa: PLC0415 - merge imports this module

        return await run_merge(acting, load)
    it, graph, source = await _ready(acting, load)
    await _started(acting, load, it, graph, source)
    principal, record, pool, settings = acting.principal, acting.record, acting.pool, acting.settings
    return await start(acting, load, lambda: _run(load.id, principal, record, pool, settings))


async def start(acting: Acting, load: Load, work: Callable[[], Coroutine[Any, Any, None]]) -> Load:
    """Mark ``load`` running and commit, then run ``work`` as a task of this process; ``load.busy`` when another
    load into the same type is running. ``work`` settles the load however it ends."""
    load.state, load.started_at, load.progress = LoadState.RUNNING, utcnow(), 0
    try:
        await acting.session.commit()
    except IntegrityError as error:
        await acting.session.rollback()
        raise LoadBusy("Another load into this type is running; wait for it to settle.") from error
    task = asyncio.create_task(work())
    _tasks[load.id] = task
    task.add_done_callback(lambda _: _tasks.pop(load.id, None))
    return load


async def wait_load(acting: Acting, load: Load) -> Load:
    """The load once it has settled."""
    task = _tasks.get(load.id)
    if task is not None:
        await asyncio.wait({task})
    await acting.session.refresh(load)
    return load


async def _run(
    load_id: uuid.UUID, principal: Principal, record: CallRecord | None, pool: ConnectorPool, settings: Settings
) -> None:
    """Write a running load, then settle it: ``written``, ``partly`` or ``failed``."""
    tally: Tally | None = None
    try:
        async with pool.database.session() as session:
            acting = Acting(session, pool, principal, settings, record)
            load = await session.get(Load, load_id)
            assert load is not None
            model, number, it = await pinned(session, load)
            graph = await guarded_graph(acting, load.graph_id)
            source = await _source(acting, load, it)
            stamp = {
                "_inv_model_id": str(model.id),
                "_inv_version": number,
                "_inv_load_id": str(load.id),
                "_inv_source": STAMPED.get(load.how, load.source),
            }
            tally = Tally(Mapping.model_validate(load.mapping), it.target)
            preview, how = load.preview or {}, load.how
        await feature(_feature(how))(_write)(pool, load_id, it, stamp, tally, graph, source.rows, source, preview)
        await check_conformance(pool, principal, record, settings, load_id)  # before settling, so it reads current
        await _settle(pool, load_id, tally, None)
    except asyncio.CancelledError:
        await _settle(pool, load_id, tally, "interrupted")
        raise
    except Exception as error:  # every failure ends the load, with its reason
        await _settle(pool, load_id, tally, str(error) or type(error).__name__)


async def _write(
    pool: ConnectorPool,
    load_id: uuid.UUID,
    it: Into,
    stamp: dict[str, Any],
    tally: Tally,
    graph: Guarded,
    _rows: Guarded | None,  # seen by the feature mark
    source: Source,
    preview: dict[str, Any],
) -> None:
    graph.require(*_needed(preview.get("created", 0), preview.get("updated", 0)))
    checker = source.checker()
    async for numbered in source.batches():
        plan = await plan_batch(graph, it, checker, numbered)
        lacking = [t for t in _needed(len(plan.creates), len(plan.updates)) if t not in granted.get()]
        if lacking:
            graph.require(*lacking)  # the graph changed since the preview; refused if the role lacks it
        async with pool.database.session() as session:
            load = await session.get(Load, load_id)
            assert load is not None
            session.add_all(
                LoadRefusal(load_id=load_id, **r.model_dump()) for row in plan.refusals.values() for r in row
            )
            for writes, created in ((plan.creates, True), (plan.updates, False)):
                written = await _write_graph(graph, it, stamp, writes, created)
                session.add_all(_logged(load, written, created))
                await session.commit()
                tally.wrote(written, created)
            tally.read(numbered, plan)
            await session.execute(update(Load).where(Load.id == load_id).values(progress=tally.rows))


async def _write_graph(
    graph: Guarded, it: Into, stamp: dict[str, Any], writes: list[Write], created: bool
) -> list[Write]:
    """Write ``writes`` to the graph, each stamped; the ones written (a record gone since it was read is not)."""
    if not writes:
        return []
    at = utcnow().isoformat()

    def values(w: Write) -> dict[str, Any]:
        stamped = {**stamp, "_inv_row": w.checked.row, "_inv_written_at": at}
        return {_db_key(it, name): after for name, (_, after) in w.changes.items() if after is not None} | stamped

    def cleared(w: Write) -> list[str]:
        return [_db_key(it, name) for name, (_, after) in w.changes.items() if after is None]

    if it.target.kind is TypeKind.NODE:
        assert it.key is not None
        if created:
            await graph.create_nodes(it.name, [values(w) for w in writes])
            return writes
        missing = set(
            await graph.update_nodes(
                it.name, it.key, [NodeUpdate(key=w.checked.key, set=values(w), unset=cleared(w)) for w in writes]
            )
        )
        return [w for w in writes if w.checked.key not in missing]
    assert it.source is not None and it.to is not None
    edges = [EdgeRow(source=w.checked.source, target=w.checked.target) for w in writes]
    for edge, w in zip(edges, writes, strict=True):
        if created:
            edge.values = values(w)
        else:
            edge.set, edge.unset = values(w), cleared(w)
    write = graph.create_edges if created else graph.update_edges
    missing_edges = {(e.source, e.target) for e in await write(it.name, it.source, it.to, edges)}
    return [w for w in writes if (w.checked.source, w.checked.target) not in missing_edges]


def _db_key(it: Into, name: str) -> str:
    prop = it.target.property(name)
    assert prop is not None
    return prop.db_key


def _logged(load: Load, writes: Iterable[Write], created: bool) -> Iterable[LoadRecord | LoadChange]:
    kind = RecordKind.CREATED if created else RecordKind.UPDATED
    for w in writes:
        key = w.checked.record_key
        assert key is not None
        common = {"load_id": load.id, "graph_id": load.graph_id, "type_key": load.type_key, "record_key": key}
        typed = w.checked.key if load.type_kind is TypeKind.NODE else [w.checked.source, w.checked.target]
        yield LoadRecord(**common, key=typed, kind=kind, stamp_before=w.stamp_before)
        for name, (before, after) in w.changes.items():
            yield LoadChange(**common, property=name, before=before, after=after)


async def _settle(pool: ConnectorPool, load_id: uuid.UUID, tally: Tally | None, error: str | None) -> None:
    """Store what the load did and end it."""
    async with pool.database.session() as session:
        load = await session.get(Load, load_id)
        if load is None:
            return
        if tally is not None:
            load.rows, load.progress = tally.rows, tally.rows
            load.created, load.updated, load.unchanged = tally.created, tally.updated, tally.unchanged
            load.values_changed, load.refused = tally.values_changed, tally.refused
        if error is not None:
            load.state, load.error = LoadState.FAILED, error
            add_step(load, "written", f"stopped: {error}")
        else:
            load.state = LoadState.PARTLY if load.refused else LoadState.WRITTEN
            add_step(load, "written", f"{load.created} created, {load.updated} updated")
        add_step(load, "counted", f"{load.unchanged} unchanged, {load.refused} refused")
        load.finished_at = utcnow()
        await add_load_day(session, load)
        await add_governance_event(
            session,
            AccessAction.LOAD_SETTLED,
            AccessContext(method="TASK", path=f"/api/loads/{load.id}", request_id=f"load-{load.id}"),
            graph_id=load.graph_id,
            user_id=load.created_by,
            model_id=load.model_id,
            detail={
                "load": str(load.id),
                "model": await model_name(session, load),
                "source": load.source,
                "state": load.state.value,
                "created": load.created,
                "updated": load.updated,
                "refused": load.refused,
            },
        )


async def sweep_interrupted(session: AsyncSession) -> int:
    """End every load left ``running`` by an engine that stopped: ``failed``, ``interrupted``; how many."""
    ended = await session.execute(
        update(Load)
        .where(Load.state == LoadState.RUNNING)
        .values(state=LoadState.FAILED, error="interrupted", finished_at=utcnow())
    )
    return ended.rowcount  # type: ignore[attr-defined]


async def stop_loads() -> None:
    """Stop every load this process is writing; each ends ``failed``, ``interrupted``."""
    running = list(_tasks.values())
    for task in running:
        task.cancel()
    await asyncio.gather(*running, return_exceptions=True)
