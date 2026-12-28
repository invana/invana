"""A World compiled for the database: the Scope every read and plan runs under.

``world_scope`` gathers what a World sees (its Lens), the time and geo fields and
the condition it filters each type on and its neighbourhood, after checking the
caller may use the World (``access.py``), and answers four things:

| Call | Gives |
|---|---|
| ``await scope(connector)`` | the ``Scope``: labels and relationship types with their filters, a virtual subgraph |
| ``shape(subgraph)`` | the result by model names |
| ``require_whole()`` | ``WorldInvalid`` while a property, place, type or edge type it filters on is gone |
| ``snapshot`` | the scope as it is now, its ``hash`` and the versions read; kept with every run |

::

    ws = await world_scope(session, graph, "operations", principal)
    g = connector.within(ws.world.id if ws.world else None)
    found = await g.neighbours(node_id, 25, await ws.scope(g))
    nodes, edges = ws.shape(found)
"""

import hashlib
import json
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.guard import Guarded as GuardedConnector
from invana.backend.connectors.sources.graph.base import (
    MatchCondition,
    MatchFilter,
    Neighbourhood,
    Scope,
    ScopeRule,
    Subgraph,
)
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import WorldInvalid, WorldTooLarge
from invana.backend.ontology.models.base import (
    Content,
    EdgeTypeShape,
    Model,
    ModelVersion,
    NodeTypeShape,
    Property,
    Range,
    VersionState,
)
from invana.backend.ontology.models.hierarchy import ancestors, geo_of
from invana.backend.ontology.models.store import actives
from invana.backend.ontology.scope.conditions import CONDITION, WorldCondition, compiled, read_properties
from invana.backend.ontology.scope.fields import FieldKind, WorldField
from invana.backend.ontology.scope.neighbourhood import CAP, resolved
from invana.backend.ontology.scope.world import (
    Lens,
    LossKind,
    World,
    WorldLoss,
    WorldModel,
    field_group,
    lens,
    world_conditions,
    world_fields,
    world_lens,
    world_losses,
    world_sees,
)


class PlanNode(BaseModel):
    """A node in a result, by its type's model name."""

    id: str
    type: str  # Model.type
    properties: dict[str, Any]  # by model name; only what the type declares


class PlanEdge(BaseModel):
    """An edge in a result."""

    id: str
    type: str  # Model.edge, or a relationship stitch's name
    source: str
    target: str
    properties: dict[str, Any]


class TypeFields(BaseModel):
    """Which property each of a type's filters reads in a World; a filter with none leaves the type unfiltered."""

    type: str  # Model.type or Model.edge
    kind: Literal["node", "edge"]
    fields: dict[FieldKind, str]


@dataclass
class ScopedType:
    """A node type, edge type or relationship stitch inside a World."""

    name: str
    kind: Literal["node", "edge"]
    db: str  # the label or relationship type
    properties: list[Property]
    fields: dict[FieldKind, Property] = field(default_factory=dict)
    geo: tuple[Property, Property] | None = None  # the latitude and longitude its type's geo names
    condition: MatchCondition | None = None  # its own condition, else its nearest ancestor's


def _bound(at: datetime, prop: Property) -> tuple[str, list[Any]]:
    """A window end as ISO 8601 text at ``prop``'s precision, and natively, for a database that stores it so."""
    text = at.date().isoformat() if prop.range is Range.DATE else at.strftime("%Y-%m-%dT%H:%M:%S")
    return text, [at]


@dataclass
class Snapshot:
    """A World's scope as a read had it: what ``world_snapshots`` keeps under ``hash``, and the versions read."""

    hash: str
    scope: dict[str, Any]
    versions: dict[uuid.UUID, uuid.UUID]  # model id → its active version id


@dataclass
class WorldScope:
    """Everything a read in one World needs."""

    world: World | None
    lens: Lens
    nodes: dict[str, ScopedType]
    edges: dict[str, ScopedType]
    broken: list[str]
    snapshot: Snapshot
    neighbourhood: Neighbourhood | None = None
    members: list[Any] | None = None  # the neighbourhood's, found by the read's first ``scope``

    def require_whole(self) -> None:
        """Refuse every read while a property, place, type or edge type the World filters on is gone."""
        if self.broken and self.world is not None:
            raise WorldInvalid(
                f"World {self.world.name} filters on {', '.join(self.broken)}, which the active versions no longer "
                "have; change the World."
            )

    def _filters(self, t: ScopedType) -> list[MatchFilter]:
        w = self.world
        if w is None:
            return []
        missing = w.include_missing
        found: list[MatchFilter] = []

        def add(prop: Property, op: str, value: Any, any_of: list[Any] | None = None) -> None:
            found.append(
                MatchFilter(
                    key=prop.db_key,
                    op=op,  # type: ignore[arg-type]
                    value=value,
                    any_of=any_of or [],
                    or_missing=missing,
                    text=any_of is not None,
                )
            )

        f = t.fields
        if FieldKind.TIME in f:
            if w.window_from:
                add(f[FieldKind.TIME], "gte", *_bound(w.window_from, f[FieldKind.TIME]))
            if w.window_to:
                add(f[FieldKind.TIME], "lte", *_bound(w.window_to, f[FieldKind.TIME]))
        if FieldKind.TIME_START in f and w.window_to:
            add(f[FieldKind.TIME_START], "lte", *_bound(w.window_to, f[FieldKind.TIME_START]))
        if FieldKind.TIME_END in f and w.window_from:
            add(f[FieldKind.TIME_END], "gte", *_bound(w.window_from, f[FieldKind.TIME_END]))
        if t.geo and w.bbox:
            lat, lon = t.geo
            south, west, north, east = w.bbox
            add(lat, "gte", south)
            add(lat, "lte", north)
            if west <= east:
                add(lon, "gte", west)
                add(lon, "lte", east)
            else:  # across the antimeridian
                add(lon, "outside", [east, west])
        if FieldKind.REGION in f and w.regions:
            add(f[FieldKind.REGION], "in", list(w.regions))
        return found

    def _rule(self, t: ScopedType) -> ScopeRule:
        return ScopeRule(name=t.db, where=[*self._filters(t), *([t.condition] if t.condition else [])])

    def base(self) -> Scope:
        """The Scope without a neighbourhood's members: what its search for them runs inside."""
        return Scope(
            nodes=[self._rule(t) for t in self.nodes.values()],
            edges=[self._rule(t) for t in self.edges.values()],
        )

    async def scope(self, connector: GuardedConnector) -> Scope:
        """The Scope, which a Cypher or Gremlin connector applies in its own way.

        A World with a neighbourhood finds its members through ``connector`` on the first call, inside the rest of
        the Scope, and keeps them for every later call: one set for every query of a read. It keeps only the edges of
        the types it steps along. More than ``CAP`` members is ``WorldTooLarge``.
        """
        found = self.base()
        n = self.neighbourhood
        if n is None:
            return found
        if self.members is None:
            ids = await connector.neighbourhood_ids(n, found, CAP)
            if len(ids) > CAP:
                assert self.world is not None  # the default World has no neighbourhood
                raise WorldTooLarge(
                    f"World {self.world.name} reaches more than {CAP:,} nodes; take fewer hops or a narrower seed."
                )
            self.members = ids
        return Scope(nodes=found.nodes, edges=[r for r in found.edges if r.name in n.via], members=self.members)

    def _named(self, raw: dict[str, Any], t: ScopedType) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for p in t.properties:
            if p.db_key not in raw:
                continue
            out[p.name] = raw[p.db_key]
        return out

    def shape(self, found: Subgraph) -> tuple[list[PlanNode], list[PlanEdge]]:
        """``found`` by model names; an element no type in the World maps is left out."""
        by_label: dict[str, ScopedType] = {}
        for t in self.nodes.values():
            by_label.setdefault(t.db, t)
        by_type: dict[str, ScopedType] = {}
        for t in self.edges.values():
            by_type.setdefault(t.db, t)
        nodes = []
        for node in found.nodes:
            t = next((by_label[label] for label in node.labels if label in by_label), None)
            if t is not None:
                nodes.append(PlanNode(id=node.id, type=t.name, properties=self._named(node.properties, t)))
        kept = {n.id for n in nodes}
        edges = []
        for edge in found.edges:
            t = by_type.get(edge.type)
            if t is not None and edge.source in kept and edge.target in kept:
                edges.append(
                    PlanEdge(
                        id=edge.id,
                        type=t.name,
                        source=edge.source,
                        target=edge.target,
                        properties=self._named(edge.properties, t),
                    )
                )
        return nodes, edges

    def type_fields(self) -> list[TypeFields]:
        """Per type the World sees, which property each filter reads."""
        return [
            TypeFields(type=t.name, kind=t.kind, fields={k: p.name for k, p in t.fields.items()})
            for t in [*self.nodes.values(), *self.edges.values()]
            if "." in t.name  # a relationship stitch has no fields
        ]


async def _snapshot(
    session: AsyncSession,
    graph: Graph,
    world: World | None,
    view: Lens,
    rows: tuple[list[WorldField], list[WorldCondition]],
    types: list[str],
) -> Snapshot:
    """The scope a read runs under, hashed with its Graph, so the same scope in two Graphs is two snapshots."""
    ids = [m.id for m, _ in view.models]
    active = (
        await session.execute(
            select(ModelVersion.model_id, ModelVersion.id, ModelVersion.number).where(
                ModelVersion.model_id.in_(ids), ModelVersion.state == VersionState.ACTIVE
            )
        )
    ).all()
    number = {model_id: n for model_id, _, n in active}
    fields, conditions = rows
    scope = {
        "graph": str(graph.id),
        "world": world.name if world else "default",
        "models": {m.name: number.get(m.id) for m, _ in view.models},
        "hidden": view.hidden,
        "fields": sorted([str(r.model_id), str(r.type_key), r.field.value, r.property] for r in fields),
        "conditions": sorted([str(r.model_id), str(r.type_key), r.condition] for r in conditions),
        "neighbourhood": world.neighbourhood if world else None,
        "window": [world.window_from, world.window_to] if world else None,
        "bbox": world.bbox if world else None,
        "regions": sorted(world.regions or []) if world else None,
        "include_missing": world.include_missing if world else None,
        "types": types,
    }
    encoded = json.dumps(scope, sort_keys=True, default=str)
    return Snapshot(
        hash=hashlib.sha256(encoded.encode()).hexdigest()[:16],
        scope=json.loads(encoded),
        versions={model_id: version_id for model_id, version_id, _ in active},
    )


def _fields(
    rows: list[WorldField], model_id: Any, lineage: list[Any], t: ScopedType, broken: list[str]
) -> dict[FieldKind, Property]:
    """A type's fields: its own win, else the nearest ancestor's; a field of its own whose property is gone breaks."""
    found: dict[FieldKind, Property] = {}
    for key in reversed(lineage):  # topmost ancestor first, so nearer ones overwrite
        for row in rows:
            if row.model_id != model_id or row.type_key != key:
                continue
            prop = next((p for p in t.properties if p.name == row.property), None)
            if prop is not None:
                found[row.field] = prop
            elif key == lineage[0]:
                broken.append(f"{t.name}.{row.property}")
    return found


def _geo(content: Content, shape: NodeTypeShape) -> tuple[Property, Property] | None:
    """The latitude and longitude properties a node type's ``geo`` (own or inherited) names, if both are there."""
    geo = geo_of(content, shape)
    if geo is None:
        return None
    props = {p.name: p for t in (*reversed(ancestors(content, shape)), shape) for p in t.properties}
    lat, lon = props.get(geo.lat or ""), props.get(geo.lon or "")
    return (lat, lon) if lat and lon else None


def _successor(content: Content, was: NodeTypeShape) -> NodeTypeShape | None:
    """The type of ``content`` that holds ``was``'s records: itself, or one added under its label in its place."""
    return content.node_type(was.key) or next((t for t in content.node_types if t.db_label == was.db_label), None)


async def places_dropped(session: AsyncSession, model: Model, content: Content) -> list[tuple[World, NodeTypeShape]]:
    """Each World and node type of ``model`` whose place its area is read from now, and ``content`` has none for."""
    graph = await session.get_one(Graph, model.graph_id)
    boxed = (
        select(World)
        .join(WorldModel, WorldModel.world_id == World.id)
        .where(WorldModel.model_id == model.id, World.bbox.is_not(None))
        .order_by(World.name)
    )
    found = []
    for world in list(await session.scalars(boxed)):
        shown = next((c for m, c in (await lens(session, graph, world)).models if m.id == model.id), Content())
        for before in shown.node_types:
            after = _successor(content, before)
            if after is None or before.abstract or after.abstract:
                continue
            if _geo(shown, before) is not None and _geo(content, after) is None:
                found.append((world, after))
    return found


@dataclass(frozen=True)
class Loss:
    """A filter a type would stop inheriting: the World, the type, the parent it came from and what to name."""

    world: World
    type_: NodeTypeShape
    kind: LossKind
    source: uuid.UUID
    name: str


def _named_loss(model: Model, content: Content, type_: NodeTypeShape, source: NodeTypeShape, what: str) -> str:
    """``what`` of ``source``, naming the type that loses it too when the parent stays for others."""
    stays = content.node_type(source.key) is not None
    return f"{model.name}.{what} on {model.name}.{type_.name}" if stays else f"{model.name}.{what}"


def _lost(losses: list[WorldLoss], world: World, type_: ScopedType, key: tuple[Any, Any], chain: set[Any]) -> list[str]:
    """What ``world`` still refuses reads for on a shown type: a place it has none for, or a parent it is not under."""
    found = []
    for row in losses:
        if (row.model_id, row.type_key) != key:
            continue
        if row.kind is LossKind.PLACE:
            if world.bbox and type_.geo is None:
                found.append(f"the place of {type_.name}")
        elif row.source_key not in chain:
            found.append(row.name)
    return found


def _carried_over(before: Content, content: Content) -> list[tuple[Any, Any, list[Any], set[Any]]]:
    """Each concrete node type and edge type whose records ``content`` still reads: as it was, as it is, its chain
    then and its keys now. One removed and added again under its label carries over."""
    kept: list[tuple[Any, Any, list[Any], set[Any]]] = []  # as it was, as it is, its chain then, its keys now
    for node in content.node_types:
        if node.abstract:
            continue
        was = before.node_type(node.key) or next(
            (t for t in before.node_types if t.db_label == node.db_label and content.node_type(t.key) is None), None
        )
        if was is not None and not was.abstract:
            after = {node.key, *(a.key for a in ancestors(content, node))}
            kept.append((was, node, [was, *ancestors(before, was)], after))
    keys = {e.key for e in content.edge_types}
    for edge in content.edge_types:
        old = next((e for e in before.edge_types if e.key == edge.key), None) or next(
            (e for e in before.edge_types if e.db_type == edge.db_type and e.key not in keys), None
        )
        if old is not None:
            kept.append((old, edge, [old], {edge.key}))
    return kept


async def inherited_dropped(session: AsyncSession, model: Model, content: Content) -> list[Loss]:
    """What each World would stop applying to a node type of ``model`` when ``content`` replaces the active version:
    a condition, a field or the hiding the type inherits from a parent that ``content`` removes, or moves it from
    under. A type's own, or a nearer parent's, wins over a farther one, so losing the farther one changes nothing."""
    graph = await session.get_one(Graph, model.graph_id)
    before = next((c for m, c in await actives(session, graph) if m.id == model.id), Content())
    seeing = (
        select(World)
        .join(WorldModel, WorldModel.world_id == World.id)
        .where(WorldModel.model_id == model.id)
        .order_by(World.name)
    )
    kept = _carried_over(before, content)
    found: list[Loss] = []
    for world in list(await session.scalars(seeing)):
        hidden = {k for m, k in (await world_sees(session, world))[1] if m == model.id}
        rows = [r for r in await world_fields(session, world) if r.model_id == model.id]
        held = {c.type_key: c for c in await world_conditions(session, world) if c.model_id == model.id}
        for type_, now, chain, after in kept:
            if any(s.key in hidden for s in chain):
                if not after & hidden:
                    source = next(s for s in chain if s.key in hidden)
                    found.append(
                        Loss(
                            world,
                            now,
                            LossKind.HIDDEN,
                            source.key,
                            _named_loss(model, content, type_, source, source.name),
                        )
                    )
                continue  # hidden, or newly shown: nothing else of it was read
            source = next((s for s in chain if s.key in held), None)
            if source is not None and source.key not in after:
                for name in sorted(read_properties(CONDITION.validate_python(held[source.key].condition))):
                    what = _named_loss(model, content, type_, source, f"{source.name}.{name}")
                    found.append(Loss(world, now, LossKind.CONDITION, source.key, what))
            for kind in FieldKind:
                ruled = {r.type_key: r for r in rows if r.field == kind}
                source = next((s for s in chain if s.key in ruled), None)
                if source is not None and source.key not in after:
                    what = _named_loss(model, content, type_, source, f"{source.name}.{ruled[source.key].property}")
                    found.append(Loss(world, now, field_group(kind), source.key, what))
    return found


def _condition(
    rows: list[WorldCondition],
    model_id: Any,
    lineage: list[tuple[Any, NodeTypeShape | EdgeTypeShape]],
    name: str,
    broken: list[str],
) -> MatchCondition | None:
    """A type's condition: its own, else its nearest ancestor's, in database keys; one whose property is gone
    breaks."""
    for key, shape in lineage:  # the type itself first
        row = next((r for r in rows if r.model_id == model_id and r.type_key == key), None)
        if row is None:
            continue
        condition = CONDITION.validate_python(row.condition)
        tree = compiled(condition, shape)
        if tree is None and key == lineage[0][0]:
            held = {p.name for p in shape.properties}
            broken += [f"{name}.{p}" for p in sorted(read_properties(condition) - held)]
        return tree
    return None


async def world_scope(session: AsyncSession, graph: Graph, name: str | None, principal: Principal) -> WorldScope:
    """The Scope of World ``name`` (the default World when none) in ``graph``."""
    world, view = await world_lens(session, graph, name)
    rows = await world_fields(session, world) if world is not None else []
    conditions = await world_conditions(session, world) if world is not None else []
    losses = await world_losses(session, world) if world is not None else []
    nodes: dict[str, ScopedType] = {}
    edges: dict[str, ScopedType] = {}
    broken: list[str] = []
    for model, content in view.models:
        for kind, shapes in (("node", content.node_types), ("edge", content.edge_types)):
            for shape in shapes:
                name_ = f"{model.name}.{shape.name}"
                db = shape.db_label if kind == "node" else shape.db_type  # type: ignore[union-attr]
                t = ScopedType(name=name_, kind=kind, db=db, properties=shape.properties)  # type: ignore[arg-type]
                chain = [shape, *(ancestors(content, shape) if kind == "node" else [])]  # type: ignore[arg-type]
                t.fields = _fields(rows, model.id, [s.key for s in chain], t, broken)
                t.condition = _condition(conditions, model.id, [(s.key, s) for s in chain], name_, broken)
                if kind == "node":
                    if shape.abstract:  # type: ignore[union-attr]
                        continue  # no label of its own; its subtypes are scoped each under theirs
                    t.geo = _geo(content, shape)  # type: ignore[arg-type]
                if world is not None:
                    broken += _lost(losses, world, t, (model.id, shape.key), {s.key for s in chain})
                (nodes if kind == "node" else edges)[name_] = t
    for stitch in view.stitches:
        if stitch.type and stitch.name and stitch.crossable:
            edges[stitch.name] = ScopedType(name=stitch.name, kind="edge", db=stitch.type, properties=[])
    neighbourhood = None
    if world is not None and world.neighbourhood is not None:
        neighbourhood, gone = resolved(world.neighbourhood, view.models)
        broken += gone
    broken = list(dict.fromkeys(broken))  # several types losing one parent's filter name it once
    snapshot = await _snapshot(session, graph, world, view, (rows, conditions), sorted([*nodes, *edges]))
    return WorldScope(
        world=world,
        lens=view,
        nodes=nodes,
        edges=edges,
        broken=broken,
        snapshot=snapshot,
        neighbourhood=neighbourhood,
    )
