"""A World compiled for the database: the Scope every read and plan runs under.

``world_scope`` gathers what a World sees (its Lens), the time and geo fields it
filters each type on, and the Graph's guardrails, after checking the caller may
use the World (``access.py``), and answers four things:

| Call | Gives |
|---|---|
| ``scope()`` | the ``Scope``: labels and relationship types with their filters, a virtual subgraph |
| ``shape(subgraph)`` | the result by model names, ``never_leaves`` dropped, ``masked`` as ••• |
| ``require_whole()`` | ``WorldInvalid`` while a field's property is gone from its type |
| ``snapshot`` | the scope as it is now, its ``hash`` and the versions read; kept with every run |

::

    ws = await world_scope(session, graph, "operations", principal)
    found = await connector.neighbours(node_id, 25, ws.scope())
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
from invana.backend.connectors.sources.graph.base import MatchFilter, Scope, ScopeRule, Subgraph
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.errors import WorldInvalid
from invana.backend.ontology.models.base import Content, ModelVersion, NodeTypeShape, Property, Range, VersionState
from invana.backend.ontology.models.hierarchy import ancestors, geo_of
from invana.backend.ontology.scope.fields import FieldKind, WorldField
from invana.backend.ontology.scope.guardrails import Guarded, Guardrail, GuardrailRule, guarded
from invana.backend.ontology.scope.world import Lens, World, world_fields, world_lens

MASK = "•••"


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
    guarded: Guarded
    broken: list[str]
    snapshot: Snapshot

    def require_whole(self) -> None:
        """Refuse every read while a field's property is gone from its type."""
        if self.broken and self.world is not None:
            raise WorldInvalid(
                f"World {self.world.name} filters on {', '.join(self.broken)}, which the active versions no longer "
                "have; pick its fields again."
            )

    def geo_guarded(self, t: ScopedType, *rules: GuardrailRule) -> bool:
        """Whether a ``geo`` property of ``t`` carries one of ``rules`` (any guardrail when none are named)."""
        found = {self.guarded.rule(t.name, p.name) for p in t.geo or ()}
        return bool(found & set(rules)) if rules else bool(found - {None})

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
        if t.geo and w.bbox and not self.geo_guarded(t, GuardrailRule.NEVER_LEAVES):
            lat, lon = t.geo  # a geo that never leaves is not filtered on: that would tell its value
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

    def scope(self) -> Scope:
        """The Scope, which a Cypher or Gremlin connector applies in its own way."""
        return Scope(
            nodes=[ScopeRule(name=t.db, where=self._filters(t)) for t in self.nodes.values()],
            edges=[ScopeRule(name=t.db, where=self._filters(t)) for t in self.edges.values()],
        )

    def _named(self, raw: dict[str, Any], t: ScopedType) -> dict[str, Any]:
        out: dict[str, Any] = {}
        for p in t.properties:
            if p.db_key not in raw:
                continue
            rule = self.guarded.rule(t.name, p.name)
            if rule is GuardrailRule.NEVER_LEAVES:
                continue
            out[p.name] = MASK if rule is GuardrailRule.MASKED else raw[p.db_key]
        return out

    def shape(self, found: Subgraph) -> tuple[list[PlanNode], list[PlanEdge]]:
        """``found`` by model names, guarded; an element no type in the World maps is left out."""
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
    session: AsyncSession, graph: Graph, world: World | None, view: Lens, rows: list[WorldField], types: list[str]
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
    rails = await session.scalars(select(Guardrail).where(Guardrail.graph_id == graph.id))
    scope = {
        "graph": str(graph.id),
        "world": world.name if world else "default",
        "models": {m.name: number.get(m.id) for m, _ in view.models},
        "hidden": view.hidden,
        "fields": sorted([str(r.model_id), str(r.type_key), r.field.value, r.property] for r in rows),
        "window": [world.window_from, world.window_to] if world else None,
        "bbox": world.bbox if world else None,
        "regions": sorted(world.regions or []) if world else None,
        "include_missing": world.include_missing if world else None,
        "types": types,
        "guardrails": sorted(({"name": r.name, "rule": r.rule.value, "target": r.target} for r in rails), key=str),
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


async def world_scope(session: AsyncSession, graph: Graph, name: str | None, principal: Principal) -> WorldScope:
    """The Scope of World ``name`` (the default World when none) in ``graph``."""
    world, view = await world_lens(session, graph, name)
    guards = await guarded(session, graph)
    rows = await world_fields(session, world) if world is not None else []
    nodes: dict[str, ScopedType] = {}
    edges: dict[str, ScopedType] = {}
    broken: list[str] = []
    for model, content in view.models:
        for kind, shapes in (("node", content.node_types), ("edge", content.edge_types)):
            for shape in shapes:
                if kind == "node" and shape.abstract:  # type: ignore[union-attr]
                    continue  # no label of its own; its subtypes are scoped each under theirs
                name_ = f"{model.name}.{shape.name}"
                db = shape.db_label if kind == "node" else shape.db_type  # type: ignore[union-attr]
                t = ScopedType(name=name_, kind=kind, db=db, properties=shape.properties)  # type: ignore[arg-type]
                lineage = [shape.key]
                if kind == "node":
                    lineage += [a.key for a in ancestors(content, shape)]  # type: ignore[arg-type]
                    t.geo = _geo(content, shape)  # type: ignore[arg-type]
                t.fields = _fields(rows, model.id, lineage, t, broken)
                (nodes if kind == "node" else edges)[name_] = t
    for stitch in view.stitches:
        if stitch.type and stitch.name and stitch.crossable:
            edges[stitch.name] = ScopedType(name=stitch.name, kind="edge", db=stitch.type, properties=[])
    snapshot = await _snapshot(session, graph, world, view, rows, sorted([*nodes, *edges]))
    return WorldScope(
        world=world,
        lens=view,
        nodes=nodes,
        edges=edges,
        guarded=guards,
        broken=broken,
        snapshot=snapshot,
    )
