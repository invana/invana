"""``/api/connectors`` and ``/api/connections``: source kinds, saved connections, and graph reads.

Admins create, change and delete connections; anyone signed in lists, checks and
reads them. Secrets are accepted on the way in and never returned. Every graph
read is written to the access record as ``data_read``.
"""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel

from invana.api.auth.deps import AdminPrincipal, CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep
from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessAction, AccessContext, AccessRecorder
from invana.backend.connectors.base import ConnectionCheck, secret_fields
from invana.backend.connectors.connections import (
    Connection,
    create_connection,
    delete_connection,
    get_connection,
    list_connections,
    update_connection,
    validate_values,
)
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import MAX_LIMIT, GraphConnector, GraphSchema, Node, Subgraph
from invana.backend.core.errors import SourceUnavailable, ValidationFailed
from invana.backend.core.secrets import SecretBox

router = APIRouter(tags=["connections"])

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]


class ConnectorKindOut(BaseModel):
    """An installed connector kind and the settings it takes."""

    kind: str
    title: str
    protocol: str
    config_schema: dict[str, Any]  # JSON Schema; secret fields have "writeOnly": true
    secret_fields: list[str]


class ConnectionIn(BaseModel):
    """A new connection: settings and secrets together in ``config``."""

    name: str
    kind: str
    config: dict[str, Any]


class ConnectionPatch(BaseModel):
    """What to change; a secret left out of ``config`` keeps its stored value."""

    name: str | None = None
    config: dict[str, Any] | None = None


class ConnectionOut(BaseModel):
    """A connection without its secrets."""

    id: uuid.UUID
    name: str
    kind: str
    config: dict[str, Any]
    has_secrets: bool
    created_at: datetime
    updated_at: datetime


def _box(request: Request) -> SecretBox:
    return request.app.state.secret_box


def _pool(request: Request) -> ConnectorPool:
    return request.app.state.connector_pool


def _out(connection: Connection, box: SecretBox) -> ConnectionOut:
    return ConnectionOut(
        id=connection.id,
        name=connection.name,
        kind=connection.kind,
        config=connection.config,
        has_secrets=bool(box.decrypt(connection.secrets)),
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )


async def _record(
    recorder: AccessRecorder,
    action: AccessAction,
    context: AccessContext,
    principal: Principal,
    status_code: int,
    **detail: Any,
) -> None:
    await recorder.record(
        action,
        context,
        status=status_code,
        user_id=principal.user_id,
        username=principal.username,
        via=principal.via,
        detail=detail,
    )


@router.get("/api/connectors")
async def connector_kinds(_: CurrentPrincipal) -> list[ConnectorKindOut]:
    """List the installed connector kinds."""
    return [
        ConnectorKindOut(
            kind=kind,
            title=cls.title,
            protocol=cls.protocol,
            config_schema=cls.Config.model_json_schema(),
            secret_fields=sorted(secret_fields(cls.Config)),
        )
        for kind, cls in connector_registry.items().items()
    ]


@router.post("/api/connectors/{kind}/check")
async def check_settings(kind: str, config: dict[str, Any], _: AdminPrincipal) -> ConnectionCheck:
    """Check unsaved settings, for the form's Test button."""
    connector = validate_values(kind, config)
    try:
        await connector.open()
        return await connector.check()
    except SourceUnavailable as error:
        return ConnectionCheck(ok=False, error=error.detail)
    finally:
        await connector.close()


@router.get("/api/connections")
async def connections(request: Request, _: CurrentPrincipal, database: DatabaseDep) -> list[ConnectionOut]:
    """List every connection, without secrets."""
    async with database.session() as session:
        return [_out(c, _box(request)) for c in await list_connections(session)]


@router.post("/api/connections", status_code=status.HTTP_201_CREATED)
async def create(
    body: ConnectionIn,
    request: Request,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ConnectionOut:
    """Save a connection. It is not contacted, so a source that is down can still be saved."""
    async with database.session() as session:
        connection = await create_connection(
            session, _box(request), name=body.name, kind=body.kind, values=body.config, created_by=principal.user_id
        )
    await _record(
        recorder, AccessAction.CONNECTION_CREATED, context, principal, 201, name=connection.name, kind=connection.kind
    )
    return _out(connection, _box(request))


@router.patch("/api/connections/{connection_id}")
async def update(
    connection_id: uuid.UUID,
    body: ConnectionPatch,
    request: Request,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ConnectionOut:
    """Rename a connection or change its settings."""
    async with database.session() as session:
        connection = await update_connection(session, _box(request), connection_id, name=body.name, values=body.config)
    await _pool(request).drop(connection_id)
    await _record(
        recorder, AccessAction.CONNECTION_UPDATED, context, principal, 200, name=connection.name, kind=connection.kind
    )
    return _out(connection, _box(request))


@router.delete("/api/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(
    connection_id: uuid.UUID,
    request: Request,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Delete a connection and close its driver."""
    async with database.session() as session:
        connection = await delete_connection(session, connection_id)
    await _pool(request).drop(connection_id)
    await _record(
        recorder, AccessAction.CONNECTION_DELETED, context, principal, 204, name=connection.name, kind=connection.kind
    )


async def _connector(request: Request, database: DatabaseDep, connection_id: uuid.UUID) -> tuple[Connection, Any]:
    async with database.session() as session:
        connection = await get_connection(session, connection_id)
    return connection, await _pool(request).get(connection)


async def _graph(
    request: Request, database: DatabaseDep, connection_id: uuid.UUID
) -> tuple[Connection, GraphConnector]:
    connection, connector = await _connector(request, database, connection_id)
    if not isinstance(connector, GraphConnector):
        raise ValidationFailed(f"{connection.name!r} is not a graph database.")
    return connection, connector


@router.post("/api/connections/{connection_id}/check")
async def check(
    connection_id: uuid.UUID, request: Request, _: CurrentPrincipal, database: DatabaseDep
) -> ConnectionCheck:
    """Report whether a saved connection's source answers."""
    try:
        _, connector = await _connector(request, database, connection_id)
    except SourceUnavailable as error:
        return ConnectionCheck(ok=False, error=error.detail)
    return await connector.check()


@router.get("/api/connections/{connection_id}/schema")
async def schema(
    connection_id: uuid.UUID,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> GraphSchema:
    """Every node label and relationship type, with counts and property keys."""
    connection, graph = await _graph(request, database, connection_id)
    result = await graph.schema()
    await _record(recorder, AccessAction.DATA_READ, context, principal, 200, connection=connection.name, read="schema")
    return result


@router.get("/api/connections/{connection_id}/nodes")
async def nodes(
    connection_id: uuid.UUID,
    label: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
    limit: Limit = 25,
) -> list[Node]:
    """Sample nodes with ``label``."""
    connection, graph = await _graph(request, database, connection_id)
    result = await graph.sample(label, limit)
    await _record(
        recorder,
        AccessAction.DATA_READ,
        context,
        principal,
        200,
        connection=connection.name,
        read="sample",
        label=label,
    )
    return result


@router.get("/api/connections/{connection_id}/nodes/{node_id}/neighbours")
async def neighbours(
    connection_id: uuid.UUID,
    node_id: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
    limit: Limit = 25,
) -> Subgraph:
    """A node, its neighbours and the edges joining them."""
    connection, graph = await _graph(request, database, connection_id)
    result = await graph.neighbours(node_id, limit)
    await _record(
        recorder,
        AccessAction.DATA_READ,
        context,
        principal,
        200,
        connection=connection.name,
        read="neighbours",
        node=node_id,
    )
    return result
