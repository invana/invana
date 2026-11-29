"""``/api/graphs``: Graphs, each a named scope over one connection.

A person lists, reads, creates, changes and deletes their own Graphs; another person's is not found.
"""

import uuid
from datetime import datetime

from fastapi import APIRouter, status
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep
from invana.backend.access.record.recorder import AccessAction
from invana.backend.connectors.connections import get_connection
from invana.backend.core.deleting import DeleteImpact, refuse_blocked
from invana.backend.graphdata.loads import Load
from invana.backend.graphs.deleting import graph_impact
from invana.backend.graphs.graphs import Graph, create_graph, delete_graph, get_graph, list_graphs, update_graph
from invana.backend.ontology.models.base import Model, ModelVersion, VersionState
from invana.backend.ontology.models.store import actives, list_models
from invana.backend.ontology.scope.guardrails import Guardrail
from invana.backend.ontology.scope.world import World
from invana.backend.ontology.stitches import Stitch, StitchState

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
    node_types: int  # in the active versions: the types Records lists
    edge_types: int  # in the active versions
    stitches: int  # active stitches across models
    drafts: int  # models with a draft open
    loads: int
    worlds: int  # the stored Worlds
    guardrails: int
    drift: int | None  # findings at the last drift check; null before the first
    drift_checked_at: datetime | None
    breaking: int | None  # nodes breaking a rule at the last conformance check; null before the first
    breaking_checked_at: datetime | None
    created_at: datetime
    updated_at: datetime


async def graph_out(session: AsyncSession, graph: Graph) -> GraphOut:
    """A Graph as the API returns it, with the counts its views column shows."""
    connection = await get_connection(session, graph.connection_id, graph.owner_id)
    worlds = select(func.count()).select_from(World).where(World.graph_id == graph.id)
    active = [content for _, content in await actives(session, graph)]
    drafts = (
        select(func.count())
        .select_from(ModelVersion)
        .join(Model, Model.id == ModelVersion.model_id)
        .where(Model.graph_id == graph.id, ModelVersion.state == VersionState.DRAFT)
    )
    stitches = (
        select(func.count()).select_from(Stitch).where(Stitch.graph_id == graph.id, Stitch.state == StitchState.ACTIVE)
    )
    return GraphOut(
        id=graph.id,
        name=graph.name,
        description=graph.description,
        connection_id=connection.id,
        connection_name=connection.name,
        connection_kind=connection.kind,
        models=len(await list_models(session, graph)),
        node_types=sum(len(content.node_types) for content in active),
        edge_types=sum(len(content.edge_types) for content in active),
        stitches=await session.scalar(stitches) or 0,
        drafts=await session.scalar(drafts) or 0,
        loads=await session.scalar(select(func.count()).select_from(Load).where(Load.graph_id == graph.id)) or 0,
        worlds=await session.scalar(worlds) or 0,
        guardrails=await session.scalar(
            select(func.count()).select_from(Guardrail).where(Guardrail.graph_id == graph.id)
        )
        or 0,
        drift=graph.drift,
        drift_checked_at=graph.drift_checked_at,
        breaking=graph.breaking,
        breaking_checked_at=graph.breaking_checked_at,
        created_at=graph.created_at,
        updated_at=graph.updated_at,
    )


@router.get("/api/graphs")
async def graphs(principal: CurrentPrincipal, database: DatabaseDep) -> list[GraphOut]:
    """The caller's Graphs, by name."""
    async with database.session() as session:
        return [await graph_out(session, g) for g in await list_graphs(session, principal.user_id)]


@router.post("/api/graphs", status_code=status.HTTP_201_CREATED)
async def create(body: GraphIn, principal: CurrentPrincipal, database: DatabaseDep) -> GraphOut:
    """Create a Graph over a saved graph-database connection, which serves one Graph.

    Another kind of connection is refused with 422 ``graph.not_graph_database``.
    """
    async with database.session() as session:
        graph = await create_graph(
            session, principal.user_id, name=body.name, connection_id=body.connection_id, description=body.description
        )
        await session.refresh(graph)
        return await graph_out(session, graph)


@router.get("/api/graphs/{graph}")
async def graph(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> GraphOut:
    """One Graph."""
    async with database.session() as session:
        return await graph_out(session, await get_graph(session, graph, principal.user_id))


@router.patch("/api/graphs/{graph}")
async def update(graph: str, body: GraphPatch, principal: CurrentPrincipal, database: DatabaseDep) -> GraphOut:
    """Rename a Graph or change its description."""
    async with database.session() as session:
        changed = await update_graph(
            session, graph, principal.user_id, new_name=body.name, description=body.description
        )
        await session.refresh(changed)
        return await graph_out(session, changed)


@router.get("/api/graphs/{graph}/delete-impact")
async def delete_impact(graph: str, principal: CurrentPrincipal, database: DatabaseDep) -> DeleteImpact:
    """What deleting the Graph would take; nothing changes."""
    async with database.session() as session:
        return await graph_impact(session, await get_graph(session, graph, principal.user_id))


@router.delete("/api/graphs/{graph}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(
    graph: str, principal: CurrentPrincipal, database: DatabaseDep, recorder: RecorderDep, context: AccessContextDep
) -> None:
    """Delete a Graph and everything in it; the connection and the database's own data stay.

    Its event, kept for ever, names the Graph and the models it held.
    """
    async with database.session() as session:
        g = await get_graph(session, graph, principal.user_id)
        refuse_blocked(await graph_impact(session, g), graph)
        models = [m.name for m in await list_models(session, g)]
        await recorder.record_in(
            session,
            AccessAction.GRAPH_DELETED,
            context,
            graph_id=g.id,
            user_id=principal.user_id,
            username=principal.username,
            via=principal.via,
            detail={"graph": graph, "models": models},
        )
        await delete_graph(session, graph, principal.user_id)
