"""Raw reads of a Graph's data, inside a World: a type's nodes, a node's neighbours and what it expands to.

The same Scope a QueryPlan runs under bounds them, so a node outside the World is
not found (``NotFound``, never a refusal that would say it exists), and every
result is named by the model and guarded::

    read = await scoped_nodes(session, graph, connector, principal, type_name="Ports.Port", world="ops", limit=25)
    rows = await expand_counts(session, graph, connector, principal, node_id="4:…:12", world=None)
    read = await scoped_neighbours(session, graph, connector, principal, node_id="4:…:12", world=None,
                                   via="Ports.ROUTE", direction="out", after=25, limit=25)
    read.next                       # 50, or None at the end
"""

from typing import Literal

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.sources.graph.base import Subgraph
from invana.backend.connectors.sources.graph.tools import READ_RECORDS
from invana.backend.connectors.tools import Feature, feature
from invana.backend.core.errors import NotFound
from invana.backend.graphs.graphs import Graph
from invana.backend.ontology.scope.scope import PlanEdge, PlanNode, world_scope

BROWSE_WORLD = Feature("browse_world", "Browse a World", (READ_RECORDS,))


class ScopedRead(BaseModel):
    """Nodes and the edges among them, by model names, inside a World."""

    nodes: list[PlanNode]
    edges: list[PlanEdge] = []
    next: int | None = None  # the offset of the next page of neighbours; None at the end


class ExpandRow(BaseModel):
    """What a node expands to along one edge type or stitch, in one direction, inside the World."""

    via: str  # Model.edge, or the relationship stitch's name
    direction: Literal["out", "in"]
    to: str  # Model.type at the other end
    stitch: bool
    count: int


@feature(BROWSE_WORLD)
async def scoped_nodes(
    session: AsyncSession,
    graph: Graph,
    connector: Guarded,
    principal: Principal,
    *,
    type_name: str,
    world: str | None,
    limit: int,
) -> ScopedRead:
    """Up to ``limit`` nodes of ``type_name`` (``Model.type``) inside ``world``."""
    ws = await world_scope(session, graph, world, principal)
    ws.require_whole()
    t = ws.nodes.get(type_name)
    if t is None:
        raise NotFound(f"No node type {type_name} in this World.")
    g = connector.within(ws.world.id if ws.world else None)
    found = await g.sample(t.db, limit, await ws.scope(g))
    nodes, _ = ws.shape(Subgraph(nodes=found, edges=[]))
    return ScopedRead(nodes=nodes)


@feature(BROWSE_WORLD)
async def scoped_neighbours(
    session: AsyncSession,
    graph: Graph,
    connector: Guarded,
    principal: Principal,
    *,
    node_id: str,
    world: str | None,
    via: str | None = None,
    direction: Literal["out", "in", "both"] = "both",
    after: int = 0,
    limit: int = 25,
) -> ScopedRead:
    """A node inside ``world``, its neighbours along up to ``limit`` edges after the first ``after``, all inside it.

    ``via`` (``Model.edge`` or a stitch's name) keeps one edge type, ``direction`` one way along it.
    """
    ws = await world_scope(session, graph, world, principal)
    ws.require_whole()
    db_type = None
    if via is not None:
        if via not in ws.edges:
            raise NotFound(f"No edge type or stitch {via} in this World.")
        db_type = ws.edges[via].db
    g = connector.within(ws.world.id if ws.world else None)
    found = await g.neighbours(node_id, limit + 1, await ws.scope(g), via=db_type, direction=direction, skip=after)
    more = len(found.edges) > limit
    if more:  # one edge past the page says there is a next one; keep only what the page's edges reach
        found.edges.pop()
        reached = {node_id} | {e.source for e in found.edges} | {e.target for e in found.edges}
        found.nodes = [n for n in found.nodes if n.id in reached]
    nodes, edges = ws.shape(found)
    if not any(n.id == node_id for n in nodes):
        raise NotFound("No such node in this World.")
    return ScopedRead(nodes=nodes, edges=edges, next=after + limit if more else None)


@feature(BROWSE_WORLD)
async def expand_counts(
    session: AsyncSession,
    graph: Graph,
    connector: Guarded,
    principal: Principal,
    *,
    node_id: str,
    world: str | None,
) -> list[ExpandRow]:
    """What a node inside ``world`` expands to: per edge type or stitch and direction, its count inside the World."""
    ws = await world_scope(session, graph, world, principal)
    ws.require_whole()
    g = connector.within(ws.world.id if ws.world else None)
    counts = await g.neighbour_counts(node_id, await ws.scope(g))
    if counts is None:
        raise NotFound("No such node in this World.")
    by_label: dict[str, str] = {}
    for t in ws.nodes.values():
        by_label.setdefault(t.db, t.name)
    by_type: dict[str, str] = {}
    for t in ws.edges.values():
        by_type.setdefault(t.db, t.name)
    rows: dict[tuple[str, Literal["out", "in"], str], int] = {}
    for c in counts:
        if c.type in by_type and c.other in by_label:
            key = (by_type[c.type], c.direction, by_label[c.other])
            rows[key] = rows.get(key, 0) + c.count
    return [
        ExpandRow(via=via, direction=d, to=to, stitch="." not in via, count=n)
        for (via, d, to), n in sorted(rows.items())
    ]
