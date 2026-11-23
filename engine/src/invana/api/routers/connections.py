"""``/api/connectors`` and ``/api/connections``: installed connectors, saved connections, and graph reads.

Connectors are listed from their manifests, so the list imports no driver; one
connector's settings form (``/api/connectors/{kind}``) loads it. Admins create,
change and delete connections; anyone signed in lists, checks and reads them,
and every check of a saved connection is stored on it. Secrets are accepted on
the way in and never returned. Every graph read is written to the access record
as ``data_read``. A tool connection lists its tools to anyone signed in; only
admins choose which may be called and call them, and every call is written as
``tool_called`` with its arguments' keys, never their values.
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
    count_by_kind,
    create_connection,
    delete_connection,
    get_connection,
    installed_connector,
    list_connections,
    record_check,
    set_allowed_tools,
    update_connection,
    validate_values,
)
from invana.backend.connectors.manifest import Capability, Category, InstalledConnector, Protocol
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import MAX_LIMIT, GraphConnector, GraphSchema, Node, Subgraph
from invana.backend.connectors.sources.tools.base import Tool, ToolConnector, ToolResult
from invana.backend.core.db import utcnow
from invana.backend.core.errors import InvanaError, NotFound, PermissionDenied, SourceUnavailable, ValidationFailed
from invana.backend.core.secrets import SecretBox

router = APIRouter(tags=["connections"])

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]


class ConnectorOut(BaseModel):
    """An installed connector, from its manifest."""

    kind: str
    title: str
    summary: str
    category: Category
    protocol: Protocol
    publisher: str
    icon: str | None  # a data: URI; draw it through <img>, never inline
    docs_url: str | None
    capabilities: list[Capability]
    version: str | None  # the package's
    connections: int  # how many are saved


class ConnectorDetailOut(ConnectorOut):
    """An installed connector and the settings it takes."""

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


class StoredCheck(ConnectionCheck):
    """A check of a saved connection, and when it ran."""

    checked_at: datetime


class ConnectionOut(BaseModel):
    """A connection without its secrets."""

    id: uuid.UUID
    name: str
    kind: str
    config: dict[str, Any]
    has_secrets: bool
    address: str | None  # the setting the connector's manifest names as its address
    last_check: StoredCheck | None  # null until checked
    created_at: datetime
    updated_at: datetime


def _box(request: Request) -> SecretBox:
    return request.app.state.secret_box


def _pool(request: Request) -> ConnectorPool:
    return request.app.state.connector_pool


def _address(connection: Connection) -> str | None:
    try:
        field = connector_registry.get(connection.kind).manifest.address
    except NotFound:
        return None
    value = connection.config.get(field) if field else None
    return str(value) if value is not None else None


def _last_check(connection: Connection) -> StoredCheck | None:
    if connection.last_checked_at is None or connection.last_check_ok is None:
        return None
    return StoredCheck(
        ok=connection.last_check_ok,
        version=connection.last_check_version,
        latency_ms=connection.last_check_latency_ms,
        error=connection.last_check_error,
        checked_at=connection.last_checked_at,
    )


def _out(connection: Connection, box: SecretBox) -> ConnectionOut:
    return ConnectionOut(
        id=connection.id,
        name=connection.name,
        kind=connection.kind,
        config=connection.config,
        has_secrets=bool(box.decrypt(connection.secrets)),
        address=_address(connection),
        last_check=_last_check(connection),
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )


def _connector_out(installed: InstalledConnector, connections: int) -> dict[str, Any]:
    manifest = installed.manifest
    return {
        "kind": manifest.kind,
        "title": manifest.title,
        "summary": manifest.summary,
        "category": manifest.category,
        "protocol": manifest.protocol,
        "publisher": manifest.publisher,
        "icon": installed.icon,
        "docs_url": str(manifest.links.docs) if manifest.links.docs else None,
        "capabilities": manifest.capabilities,
        "version": installed.version,
        "connections": connections,
    }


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
async def connectors(_: CurrentPrincipal, database: DatabaseDep) -> list[ConnectorOut]:
    """List the installed connectors from their manifests, with how many connections each has."""
    async with database.session() as session:
        counts = await count_by_kind(session)
    return [
        ConnectorOut(**_connector_out(installed, counts.get(kind, 0)))
        for kind, installed in connector_registry.items().items()
    ]


@router.get("/api/connectors/{kind}")
async def connector(kind: str, _: AdminPrincipal, database: DatabaseDep) -> ConnectorDetailOut:
    """One installed connector and the settings it takes, for the new-connection form."""
    installed = installed_connector(kind)
    config = installed.connector().config_model()
    async with database.session() as session:
        counts = await count_by_kind(session)
    return ConnectorDetailOut(
        **_connector_out(installed, counts.get(kind, 0)),
        config_schema=config.model_json_schema(),
        secret_fields=sorted(secret_fields(config)),
    )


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
async def check(connection_id: uuid.UUID, request: Request, _: CurrentPrincipal, database: DatabaseDep) -> StoredCheck:
    """Report whether a saved connection's source answers, and store the answer on it."""
    try:
        _, source = await _connector(request, database, connection_id)
        result = await source.check()
    except SourceUnavailable as error:
        result = ConnectionCheck(ok=False, error=error.detail)
    async with database.session() as session:
        connection = await record_check(session, connection_id, result)
        checked_at = connection.last_checked_at or utcnow()
    return StoredCheck(**result.model_dump(), checked_at=checked_at)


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
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
    limit: Limit = 25,
) -> list[Node]:
    """Sample nodes with ``label``, outside any World: an admin's diagnostic; data is read through a World."""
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
    principal: AdminPrincipal,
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


class ToolOut(Tool):
    """A tool, and whether this connection may call it."""

    allowed: bool


class ToolsOut(BaseModel):
    """A connection's tools, and whether its allowed list is still its connector's defaults."""

    tools: list[ToolOut]
    defaults: bool


class AllowedToolsIn(BaseModel):
    """The tools a connection may call; null returns it to its connector's defaults."""

    allowed: list[str] | None


async def _tool_connection(
    request: Request, database: DatabaseDep, connection_id: uuid.UUID
) -> tuple[Connection, ToolConnector]:
    connection, connector = await _connector(request, database, connection_id)
    if not isinstance(connector, ToolConnector):
        raise ValidationFailed(f"{connection.name!r} offers no tools.")
    return connection, connector


def _allowed(connection: Connection, connector: ToolConnector, tools: list[Tool]) -> set[str]:
    if connection.allowed_tools is not None:
        return set(connection.allowed_tools)
    return set(connector.default_allowed(tools))


def _tools_out(connection: Connection, connector: ToolConnector, tools: list[Tool]) -> ToolsOut:
    allowed = _allowed(connection, connector, tools)
    return ToolsOut(
        tools=[ToolOut(**tool.model_dump(), allowed=tool.name in allowed) for tool in tools],
        defaults=connection.allowed_tools is None,
    )


@router.get("/api/connections/{connection_id}/tools")
async def tools(connection_id: uuid.UUID, request: Request, _: CurrentPrincipal, database: DatabaseDep) -> ToolsOut:
    """The connection's tools, each marked allowed or not."""
    connection, connector = await _tool_connection(request, database, connection_id)
    return _tools_out(connection, connector, await connector.tools())


@router.patch("/api/connections/{connection_id}/tools")
async def allow_tools(
    connection_id: uuid.UUID,
    body: AllowedToolsIn,
    request: Request,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ToolsOut:
    """Choose the tools the connection may call, or return to its connector's defaults."""
    _, connector = await _tool_connection(request, database, connection_id)
    offered = await connector.tools()
    unknown = sorted(set(body.allowed or ()) - {tool.name for tool in offered})
    if unknown:
        raise ValidationFailed(f"The connection offers no tool named {', '.join(map(repr, unknown))}.")
    async with database.session() as session:
        connection = await set_allowed_tools(session, connection_id, body.allowed)
    await _record(
        recorder,
        AccessAction.CONNECTION_UPDATED,
        context,
        principal,
        200,
        name=connection.name,
        kind=connection.kind,
        allowed_tools=connection.allowed_tools,
    )
    return _tools_out(connection, connector, offered)


@router.post("/api/connections/{connection_id}/tools/{name}/call")
async def call_tool(
    connection_id: uuid.UUID,
    name: str,
    arguments: dict[str, Any],
    request: Request,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ToolResult:
    """Call an allowed tool with JSON arguments; what the service refuses comes back with ``is_error``."""
    connection, connector = await _tool_connection(request, database, connection_id)
    if name not in _allowed(connection, connector, await connector.tools()):
        raise PermissionDenied(f"{name!r} is not allowed on {connection.name!r}.")
    detail = {"connection": connection.name, "tool": name, "argument_keys": sorted(arguments)}
    try:
        result = await connector.call(name, arguments)
    except Exception as error:
        status_code = error.status if isinstance(error, InvanaError) else 500
        await _record(recorder, AccessAction.TOOL_CALLED, context, principal, status_code, **detail, ok=False)
        raise
    await _record(recorder, AccessAction.TOOL_CALLED, context, principal, 200, **detail, ok=not result.is_error)
    return result
