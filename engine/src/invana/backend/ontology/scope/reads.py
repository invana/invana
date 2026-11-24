"""Raw reads of a Graph's data, inside a World: a type's nodes, a node's neighbours.

The same Scope a QueryPlan runs under bounds them, so a node outside the World is
not found (``NotFound``, never a refusal that would say it exists), and every
result is named by the model and guarded::

    read = await scoped_nodes(session, graph, connector, principal, type_name="Ports.Port", world="ops", limit=25)
    read = await scoped_neighbours(session, graph, connector, principal, node_id="4:…:12", world=None, limit=25)
"""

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
    found = await connector.within(ws.world.id if ws.world else None).sample(t.db, limit, ws.scope())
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
    limit: int,
) -> ScopedRead:
    """A node inside ``world``, up to ``limit`` neighbours and the edges joining them, all inside it too."""
    ws = await world_scope(session, graph, world, principal)
    ws.require_whole()
    found = await connector.within(ws.world.id if ws.world else None).neighbours(node_id, limit, ws.scope())
    nodes, edges = ws.shape(found)
    if not any(n.id == node_id for n in nodes):
        raise NotFound("No such node in this World.")
    return ScopedRead(nodes=nodes, edges=edges)
