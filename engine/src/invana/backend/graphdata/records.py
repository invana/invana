"""A model's records: a node type's nodes by key, one record with who wrote each value, and its history.

Records are read inside a World, so a record the World leaves out is not found;
every value reads as stored, as the Graph's owner sees them all. ``_inv_*``
provenance is never a value; a record answers it as ``provenance``::

    page = await list_records(acting, graph, model="Air", type="Airport", where={"runways": "2"}, q="BE")
    record = await get_record(acting, graph, model="Air", type="Airport", key="BER")
    events = await record_history(acting, graph, model="Air", type="Airport", key="BER")
    shown = await preview_world(acting, graph, WorldIn(name="ops", models=["Air"], conditions={...}))  # saves nothing

Keys and filter values arrive as text and are read as their property's range.
``q`` is text the key or the type's first string property contains, as written.
Who wrote a value is the newest load that logged it; a record's Source is the
load its ``_inv_load_id`` names.
"""

import uuid
from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import User
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import MatchFilter, Scope, ScopeRule, Search
from invana.backend.connectors.tools import feature
from invana.backend.core.db import utcnow
from invana.backend.core.errors import ValidationFailed
from invana.backend.graphdata.check import ValueRefused, read_value
from invana.backend.graphdata.errors import RecordNotFound
from invana.backend.graphdata.features import RECORDS
from invana.backend.graphdata.loads import How, Load, LoadChange, LoadRecord, RecordKind
from invana.backend.graphdata.run import Acting, guarded_graph
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import WorldTooLarge
from invana.backend.ontology.models.base import Property, Range, is_provenance
from invana.backend.ontology.queryplan.ir import Filter
from invana.backend.ontology.scope.neighbourhood import CAP
from invana.backend.ontology.scope.scope import ScopedType, WorldScope, world_scope
from invana.backend.ontology.scope.world import WorldIn, create_world


class LoadRef(BaseModel):
    """The load behind a value or a record: what it was, who ran it and when."""

    id: uuid.UUID
    how: How
    source: str
    by: str | None  # the username; null when the user is gone
    at: datetime  # when it finished, or was made


class RecordRow(BaseModel):
    """One record in a list: its key, its values by property name, and the load that last stamped it."""

    key: Any
    values: dict[str, Any]
    source: LoadRef | None


class RecordPage(BaseModel):
    """A page of a type's records in key order."""

    records: list[RecordRow]
    total: int  # every record the filters match, counted in the database
    counted_at: datetime
    next: Any | None  # the key to read after; null on the last page
    previous: Any | None  # the key to read before; null on the first page


class TypeCount(BaseModel):
    """How many records a node type holds inside a World."""

    model: str
    type: str
    count: int


class WorldPreview(BaseModel):
    """What a World as drafted would hold, counted in the database; nothing is saved."""

    types: list[TypeCount]  # records per node type it leaves; none when too large
    seeds: int | None  # a neighbourhood's seeds; null without one
    members: int | None  # a neighbourhood's members; null without one, or when too large
    too_large: bool  # the neighbourhood reaches more than CAP nodes


class EdgeTypeCount(BaseModel):
    """How many edges an edge type holds inside a World, its ends by node type name."""

    model: str
    type: str
    source: str
    target: str
    count: int


class RecordValue(BaseModel):
    """One value of a record."""

    property: str
    range: Range
    value: Any
    written_by: LoadRef | None  # null: no load wrote it


class Provenance(BaseModel):
    """The ``_inv_*`` stamp of the load that last wrote the record."""

    model_id: str | None = None
    version: int | None = None
    load_id: str | None = None
    source: str | None = None
    row: int | None = None
    written_at: str | None = None


class RecordEdges(BaseModel):
    """How many edges of one type a record has in one direction, by model names."""

    type: str  # Model.Edge
    direction: str  # out · in
    other: str  # Model.Type at the other end
    count: int


class Record(BaseModel):
    """One record: its values with who wrote each, its provenance, and its edges counted."""

    key: Any
    values: list[RecordValue]
    provenance: Provenance | None
    edges: list[RecordEdges]


class RecordChange(BaseModel):
    """One value a load changed on the record."""

    property: str
    before: Any
    after: Any


class RecordEvent(BaseModel):
    """One load's write to the record."""

    id: int  # the cursor to read older events after
    load: LoadRef
    kind: RecordKind
    changes: list[RecordChange]


@dataclass(frozen=True)
class _Type:
    scoped: ScopedType
    key: Property
    type_key: uuid.UUID  # the type's lineage key, as the load log carries it


def _node_type(ws: WorldScope, model: str, type_: str) -> _Type:
    """The node type ``model.type_`` as the World sees it, or ``record.not_found``."""
    scoped = ws.nodes.get(f"{model}.{type_}")
    type_key = next(
        (s.key for m, content in ws.lens.models if m.name == model for s in content.node_types if s.name == type_),
        None,
    )
    if scoped is None or type_key is None:
        raise RecordNotFound(f"No node type {model}.{type_} in this World.")
    return _Type(scoped, next(p for p in scoped.properties if p.key), type_key)


def _read(prop: Property, raw: Any) -> Any:
    """``raw`` read as ``prop``'s value, or ``ValidationFailed``."""
    try:
        value = read_value(prop, raw)
    except ValueRefused as refused:
        raise ValidationFailed(refused.message) from refused
    if value is None:
        raise ValidationFailed(f"{prop.name} needs a value.")
    return value


def _values(t: _Type, raw: dict[str, Any]) -> dict[str, Any]:
    """A node's stored values by property name; undeclared keys and ``_inv_*`` left out."""
    return {p.name: raw[p.db_key] for p in t.scoped.properties if p.db_key in raw}


async def load_refs(session: AsyncSession, ids: set[uuid.UUID]) -> dict[uuid.UUID, LoadRef]:
    """The loads ``ids`` names, with who ran each."""
    if not ids:
        return {}
    rows = await session.execute(
        select(Load, User.username).outerjoin(User, User.id == Load.created_by).where(Load.id.in_(ids))
    )
    return {
        load.id: LoadRef(id=load.id, how=load.how, source=load.source, by=by, at=load.finished_at or load.created_at)
        for load, by in rows
    }


def _uuid(value: Any) -> uuid.UUID | None:
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


def _search(t: _Type, q: str | None) -> Search | None:
    """The key and the first string property, when they are text."""
    if not q:
        return None
    keys = [p.db_key for p in t.scoped.properties if p.range is Range.STRING and not p.multivalued]
    picked = [k for k in keys if k == t.key.db_key][:1] + [k for k in keys if k != t.key.db_key][:1]
    return Search(keys=picked, text=q)


def _narrowed(scope: Scope, t: _Type, within: list[Filter] | None) -> Scope:
    """``scope`` with ``within`` added to ``t``'s rule, so the database keeps only the records they hold for."""
    if not within:
        return scope
    extra = []
    for f in within:
        prop = next((p for p in t.scoped.properties if p.name == f.property), None)
        if prop is None:
            raise ValidationFailed(f"{t.scoped.name} has no property {f.property}.")
        extra.append(MatchFilter(key=prop.db_key, op=f.op, value=f.value))
    nodes = [ScopeRule(name=r.name, where=[*r.where, *extra]) if r.name == t.scoped.db else r for r in scope.nodes]
    if not any(r.name == t.scoped.db for r in scope.nodes):
        nodes.append(ScopeRule(name=t.scoped.db, where=extra))
    return Scope(nodes=nodes, edges=scope.edges)


def _where(t: _Type, where: dict[str, str] | None) -> dict[str, Any] | None:
    """Filters by property name, read as their ranges and keyed by database key."""
    found: dict[str, Any] = {}
    for name, raw in (where or {}).items():
        prop = next((p for p in t.scoped.properties if p.name == name), None)
        if prop is None:
            raise ValidationFailed(f"{t.scoped.name} has no property {name}.")
        found[prop.db_key] = _read(prop, raw)
    return found or None


@feature(RECORDS)
async def _list(
    acting: Acting,
    graph: Graph,
    connector: Guarded,
    *,
    model: str,
    type_: str,
    world: str | None,
    where: dict[str, str] | None,
    q: str | None,
    after: str | None,
    before: str | None,
    limit: int,
    within: list[Filter] | None = None,
) -> RecordPage:
    ws = await world_scope(acting.session, graph, world, acting.principal)
    ws.require_whole()
    t = _node_type(ws, model, type_)
    g = connector.within(ws.world.id if ws.world else None)
    filters, search, scope = _where(t, where), _search(t, q), _narrowed(await ws.scope(g), t, within)
    found = await g.list_records(
        t.scoped.db,
        t.key.db_key,
        filters,
        after=_read(t.key, after) if after is not None else None,
        before=_read(t.key, before) if before is not None and after is None else None,
        limit=limit + 1,
        scope=scope,
        search=search,
    )
    more = len(found) > limit
    backward = before is not None and after is None
    page = (found[-limit:] if more else found) if backward else found[:limit]
    total = await g.count_records(t.scoped.db, t.key.db_key, filters, scope=scope, search=search)
    sources = await load_refs(
        acting.session, {u for n in page if (u := _uuid(n.properties.get("_inv_load_id"))) is not None}
    )
    rows = [
        RecordRow(
            key=n.properties.get(t.key.db_key),
            values=_values(t, n.properties),
            source=sources.get(u) if (u := _uuid(n.properties.get("_inv_load_id"))) else None,
        )
        for n in page
    ]
    has_next = backward or more
    has_previous = (backward and more) or (not backward and after is not None)
    return RecordPage(
        records=rows,
        total=total,
        counted_at=utcnow(),
        next=rows[-1].key if rows and has_next else None,
        previous=rows[0].key if rows and has_previous else None,
    )


async def list_records(
    acting: Acting,
    graph: Graph,
    *,
    model: str,
    type: str,  # the API's word
    world: str | None = None,
    where: dict[str, str] | None = None,
    q: str | None = None,
    after: str | None = None,
    before: str | None = None,
    limit: int = 50,
    within: list[Filter] | None = None,
) -> RecordPage:
    """A page of ``model.type``'s records inside ``world``, in key order, after or before a key, with the total.

    ``where`` is property name → value, all equal; ``q`` is text the key or the first string property contains;
    ``within`` are a policy's Which records filters, added to the World's scope for the type.
    """
    connector = await guarded_graph(acting, graph.id)
    return await _list(
        acting,
        graph,
        connector,
        model=model,
        type_=type,
        world=world,
        where=where,
        q=q,
        after=after,
        before=before,
        limit=limit,
        within=within,
    )


async def _written_by(session: AsyncSession, graph: Graph, t: _Type, record_key: str) -> dict[str, LoadRef]:
    """Property → the newest load that logged a value of it on this record."""
    rows = await session.execute(
        select(LoadChange.property, LoadChange.load_id)
        .where(LoadChange.graph_id == graph.id, LoadChange.type_key == t.type_key, LoadChange.record_key == record_key)
        .ext(distinct_on(LoadChange.property))
        .order_by(LoadChange.property, LoadChange.id.desc())
    )
    last: dict[str, uuid.UUID] = dict(rows.all())
    loads = await load_refs(session, set(last.values()))
    return {name: loads[load_id] for name, load_id in last.items() if load_id in loads}


@feature(RECORDS)
async def _get(
    acting: Acting, graph: Graph, connector: Guarded, *, model: str, type_: str, key: str, world: str | None
) -> Record:
    ws = await world_scope(acting.session, graph, world, acting.principal)
    ws.require_whole()
    t = _node_type(ws, model, type_)
    value = _read(t.key, key)
    g = connector.within(ws.world.id if ws.world else None)
    found = await g.list_records(t.scoped.db, t.key.db_key, {t.key.db_key: value}, limit=1, scope=await ws.scope(g))
    if not found:
        raise RecordNotFound(f"{t.scoped.name} has no record {key}.")
    raw = found[0].properties
    shown = _values(t, raw)
    written = await _written_by(acting.session, graph, t, str(value))
    values = [
        RecordValue(property=p.name, range=p.range, value=shown[p.name], written_by=written.get(p.name))
        for p in t.scoped.properties
        if p.name in shown
    ]
    stamp = {k.removeprefix("_inv_"): v for k, v in raw.items() if is_provenance(k)}
    by_type = {s.db: s.name for s in ws.edges.values()}
    by_label = {s.db: s.name for s in ws.nodes.values()}
    edges = [
        RecordEdges(type=by_type[c.type], direction=c.direction, other=by_label[c.other], count=c.count)
        for c in await g.edge_counts(t.scoped.db, t.key.db_key, value)
        if c.type in by_type and c.other in by_label
    ]
    return Record(
        key=raw.get(t.key.db_key),
        values=values,
        provenance=Provenance.model_validate(stamp) if stamp else None,
        edges=edges,
    )


async def get_record(
    acting: Acting,
    graph: Graph,
    *,
    model: str,
    type: str,  # the API's word
    key: str,
    world: str | None = None,
) -> Record:
    """One record of ``model.type`` by its key, inside ``world``; ``record.not_found`` when the World has none."""
    connector = await guarded_graph(acting, graph.id)
    return await _get(acting, graph, connector, model=model, type_=type, key=key, world=world)


async def record_history(
    acting: Acting,
    graph: Graph,
    *,
    model: str,
    type: str,  # the API's word
    key: str,
    after: int | None = None,
    limit: int = 50,
) -> list[RecordEvent]:
    """Every load's write to the record, newest first, after the event ``after``; guarded like its values.

    Read from the load log alone, it still needs ``read_records`` on the Graph's connection.
    """
    connector = await guarded_graph(acting, graph.id)
    return await _history(acting, graph, connector, model=model, type_=type, key=key, after=after, limit=limit)


@feature(RECORDS)
async def _history(
    acting: Acting,
    graph: Graph,
    connector: Guarded,  # checked for read_records by the mark; the log is in Postgres
    *,
    model: str,
    type_: str,
    key: str,
    after: int | None,
    limit: int,
) -> list[RecordEvent]:
    del connector
    session = acting.session
    ws = await world_scope(session, graph, None, acting.principal)
    t = _node_type(ws, model, type_)
    record_key = str(_read(t.key, key))
    query = select(LoadRecord).where(
        LoadRecord.graph_id == graph.id, LoadRecord.type_key == t.type_key, LoadRecord.record_key == record_key
    )
    if after is not None:
        query = query.where(LoadRecord.id < after)
    records = list(await session.scalars(query.order_by(LoadRecord.id.desc()).limit(limit)))
    changes: dict[uuid.UUID, list[RecordChange]] = defaultdict(list)
    for c in await session.scalars(
        select(LoadChange)
        .where(LoadChange.load_id.in_([r.load_id for r in records]), LoadChange.record_key == record_key)
        .order_by(LoadChange.id)
    ):
        changes[c.load_id].append(RecordChange(property=c.property, before=c.before, after=c.after))
    loads = await load_refs(session, {r.load_id for r in records})
    return [
        RecordEvent(id=r.id, load=loads[r.load_id], kind=r.kind, changes=changes[r.load_id])
        for r in records
        if r.load_id in loads
    ]


async def record_counts(acting: Acting, graph: Graph, *, world: str | None = None) -> list[TypeCount]:
    """How many records each node type the World sees holds, counted in the database, by model then type."""
    connector = await guarded_graph(acting, graph.id)
    return await _counts(acting, graph, connector, world=world)


@feature(RECORDS)
async def _counts(acting: Acting, graph: Graph, connector: Guarded, *, world: str | None) -> list[TypeCount]:
    ws = await world_scope(acting.session, graph, world, acting.principal)
    ws.require_whole()
    g = connector.within(ws.world.id if ws.world else None)
    return await _type_counts(ws, g, await ws.scope(g))


async def _type_counts(ws: WorldScope, g: Guarded, scope: Scope) -> list[TypeCount]:
    """Per node type ``ws`` sees that has a key, its records inside ``scope``."""
    found = []
    for model, content in ws.lens.models:
        for shape in content.node_types:
            scoped = ws.nodes.get(f"{model.name}.{shape.name}")
            key = next((p for p in shape.properties if p.key), None)
            if scoped is None or key is None:
                continue
            count = await g.count_records(scoped.db, key.db_key, scope=scope)
            found.append(TypeCount(model=model.name, type=shape.name, count=count))
    return found


async def preview_world(acting: Acting, graph: Graph, draft: WorldIn) -> WorldPreview:
    """What ``draft`` would hold: its records per type and its neighbourhood's seeds and members, as the World
    dialog counts them while it is edited. The draft is checked as a save checks it, then rolled back."""
    connector = await guarded_graph(acting, graph.id)
    return await _preview(acting, graph, connector, draft=draft)


@feature(RECORDS)
async def _preview(acting: Acting, graph: Graph, connector: Guarded, *, draft: WorldIn) -> WorldPreview:
    unsaved = await acting.session.begin_nested()
    try:
        name = f"preview-{uuid.uuid4().hex[:12]}"  # any name the draft has may be taken, or not yet valid
        await create_world(acting.session, graph, draft.model_copy(update={"name": name}))
        ws = await world_scope(acting.session, graph, name, acting.principal)
        g = connector.within(None)  # the World is never saved, so its reads are the Graph's
        n = ws.neighbourhood
        seeds = None if n is None else len(await g.neighbourhood_ids(n.model_copy(update={"hops": 0}), ws.base(), CAP))
        try:
            scope = await ws.scope(g)
        except WorldTooLarge:
            return WorldPreview(types=[], seeds=seeds, members=None, too_large=True)
        members = None if ws.members is None else len(ws.members)
        return WorldPreview(types=await _type_counts(ws, g, scope), seeds=seeds, members=members, too_large=False)
    finally:
        await unsaved.rollback()


async def edge_type_counts(acting: Acting, graph: Graph, *, world: str | None = None) -> list[EdgeTypeCount]:
    """How many edges each edge type the World sees holds, both ends inside it, counted in the database, by model."""
    connector = await guarded_graph(acting, graph.id)
    return await _edge_counts(acting, graph, connector, world=world)


@feature(RECORDS)
async def _edge_counts(acting: Acting, graph: Graph, connector: Guarded, *, world: str | None) -> list[EdgeTypeCount]:
    ws = await world_scope(acting.session, graph, world, acting.principal)
    ws.require_whole()
    g = connector.within(ws.world.id if ws.world else None)
    scope = await ws.scope(g)
    found = []
    for model, content in ws.lens.models:
        names = {n.key: n.name for n in content.node_types}
        for shape in content.edge_types:
            source, target = names.get(shape.source_key), names.get(shape.target_key)
            scoped = ws.edges.get(f"{model.name}.{shape.name}")
            ends = [ws.nodes.get(f"{model.name}.{n}") for n in (source, target)]
            if scoped is None or source is None or target is None or None in ends:
                continue  # outside the World, or an end with no label of its own (abstract)
            count = await g.count_edge_type(scoped.db, ends[0].db, ends[1].db, scope=scope)  # type: ignore[union-attr]
            found.append(EdgeTypeCount(model=model.name, type=shape.name, source=source, target=target, count=count))
    return found
