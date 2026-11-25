"""FastAPI dependencies shared by every router."""

from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessContext, AccessRecorder
from invana.backend.connectors.guard import CallRecord, Guarded
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import GraphConnector
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.core.errors import NotFound, ValidationFailed
from invana.backend.graphs.graphs import Graph, graph_connection


def get_database(request: Request) -> Database:
    """Return the app's ``Database``, created by ``create_app``."""
    return request.app.state.database


def get_app_settings(request: Request) -> Settings:
    """Return the settings the app was built with."""
    return request.app.state.settings


def get_recorder(request: Request) -> AccessRecorder:
    """Return the app's ``AccessRecorder``."""
    return request.app.state.access_recorder


def access_context(request: Request) -> AccessContext:
    """Describe the request for the access record."""
    return AccessContext(
        method=request.method,
        path=request.url.path,
        request_id=request.state.request_id,
        ip=request.client.host if request.client else None,
        user_agent=request.headers.get("user-agent"),
    )


def call_record(request: Request) -> CallRecord:
    """Where the guard writes this request's tool calls."""
    return CallRecord(get_recorder(request), access_context(request))


def mark_recorded(request: Request) -> None:
    """Tell the error handler this request's event is already in the access record."""
    request.state.access_recorded = True


async def graph_connector(
    request: Request, session: AsyncSession, graph: Graph, principal: Principal
) -> Guarded | None:
    """The Graph's connector, guarded for ``principal``; ``None`` when its kind is not installed."""
    connection = await graph_connection(session, graph)
    try:
        connector_registry.get(connection.kind)
    except NotFound:
        return None
    pool: ConnectorPool = request.app.state.connector_pool
    guarded = await pool.guarded(connection, principal, call_record(request))
    return guarded if isinstance(guarded.connector, GraphConnector) else None


async def require_graph_connector(
    request: Request, session: AsyncSession, graph: Graph, principal: Principal
) -> Guarded:
    """The Graph's connector, guarded for ``principal``; ``ValidationFailed`` when its kind is not installed."""
    connector = await graph_connector(request, session, graph, principal)
    if connector is None:
        raise ValidationFailed(f"The connector of {graph.name} is not installed.")
    return connector


DatabaseDep = Annotated[Database, Depends(get_database)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
RecorderDep = Annotated[AccessRecorder, Depends(get_recorder)]
AccessContextDep = Annotated[AccessContext, Depends(access_context)]
