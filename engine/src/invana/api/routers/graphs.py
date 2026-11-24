"""``/api/graphs``: Graphs, each a named scope over one connection.

Anyone signed in lists and reads them; admins create, change and delete them.
"""

import uuid
from datetime import datetime

from fastapi import APIRouter, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.auth.deps import AdminPrincipal, CurrentPrincipal
from invana.api.deps import DatabaseDep
from invana.backend.connectors.connections import get_connection
from invana.backend.graphs.graphs import Graph, create_graph, delete_graph, get_graph, list_graphs, update_graph
from invana.backend.ontology.models.store import list_models
from invana.backend.ontology.scope.access import grant_default

router = APIRouter(tags=["graphs"])


class GraphIn(BaseModel):
    """A new Graph over a saved connection."""

    name: str
    connection_id: uuid.UUID
    description: str = ""


class GraphPatch(BaseModel):
    """What to change; a field left out stays."""

    name: str | None = None
    description: str | None = None


class GraphOut(BaseModel):
    """A Graph, its connection and how many models it has."""

    id: uuid.UUID
    name: str
    description: str
    connection_id: uuid.UUID
    connection_name: str
    connection_kind: str
    models: int
    drift: int | None  # findings at the last drift check; null before the first
    drift_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime


async def graph_out(session: AsyncSession, graph: Graph) -> GraphOut:
    """A Graph as the API returns it."""
    connection = await get_connection(session, graph.connection_id)
    return GraphOut(
        id=graph.id,
        name=graph.name,
        description=graph.description,
        connection_id=connection.id,
        connection_name=connection.name,
        connection_kind=connection.kind,
        models=len(await list_models(session, graph)),
        drift=graph.drift,
        drift_checked_at=graph.drift_checked_at,
        created_at=graph.created_at,
        updated_at=graph.updated_at,
    )


@router.get("/api/graphs")
async def graphs(_: CurrentPrincipal, database: DatabaseDep) -> list[GraphOut]:
    """Every Graph, by name."""
    async with database.session() as session:
        return [await graph_out(session, g) for g in await list_graphs(session)]


@router.post("/api/graphs", status_code=status.HTTP_201_CREATED)
async def create(body: GraphIn, _: AdminPrincipal, database: DatabaseDep) -> GraphOut:
    """Create a Graph over a saved connection, which serves one Graph; analysts and modellers use its default World."""
    async with database.session() as session:
        graph = await create_graph(
            session, name=body.name, connection_id=body.connection_id, description=body.description
        )
        await grant_default(session, graph)
        await session.refresh(graph)
        return await graph_out(session, graph)


@router.get("/api/graphs/{graph}")
async def graph(graph: str, _: CurrentPrincipal, database: DatabaseDep) -> GraphOut:
    """One Graph."""
    async with database.session() as session:
        return await graph_out(session, await get_graph(session, graph))


@router.patch("/api/graphs/{graph}")
async def update(graph: str, body: GraphPatch, _: AdminPrincipal, database: DatabaseDep) -> GraphOut:
    """Rename a Graph or change its description."""
    async with database.session() as session:
        changed = await update_graph(session, graph, new_name=body.name, description=body.description)
        await session.refresh(changed)
        return await graph_out(session, changed)


@router.delete("/api/graphs/{graph}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(graph: str, _: AdminPrincipal, database: DatabaseDep) -> None:
    """Delete a Graph and its models; the connection stays."""
    async with database.session() as session:
        await delete_graph(session, graph)
