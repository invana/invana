"""``/api/connectors`` and ``/api/connections``: installed connectors, saved connections, and graph reads.

Connectors are listed from their manifests, so the list imports no driver; one
connector's settings form (``/api/connectors/{kind}``) loads it. Admins create,
change and delete connections, and read a graph's schema, nodes and neighbours
outside any World as a diagnostic; anyone signed in lists and checks them, and
every check of a saved connection is stored on it. Secrets are accepted on
the way in and never returned. Every graph read is written to the access record
as ``data_read``. Every connector is reached through the guard, so each call is
checked against the caller's role and the connection's tool switches. Anyone
signed in lists a connection's tools; admins set which roles may call each; a
tool called by name is called by the roles it allows, and every call is written
as ``tool_called`` with its arguments' keys, never their values.
"""

import inspect
import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel

from invana.api.auth.deps import AdminPrincipal, CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep
from invana.backend.access.identity.models import Principal, User
from invana.backend.access.record.recorder import AccessAction, AccessContext, AccessRecorder
from invana.backend.access.roles import Role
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
    set_tool_access,
    update_connection,
    validate_values,
)
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.manifest import Capability, Category, InstalledConnector, Protocol
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.graph.base import MAX_LIMIT, GraphConnector, GraphSchema, Node, Subgraph
from invana.backend.connectors.sources.tools.base import ToolConnector, ToolResult
from invana.backend.connectors.tools import Kind, Tool, tools_of, used_by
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


async def _connector(
    request: Request, database: DatabaseDep, connection_id: uuid.UUID, principal: Principal
) -> tuple[Connection, Guarded]:
    async with database.session() as session:
        connection = await get_connection(session, connection_id)
    return connection, await _pool(request).guarded(connection, principal)


async def _graph(
    request: Request, database: DatabaseDep, connection_id: uuid.UUID, principal: Principal
) -> tuple[Connection, Guarded]:
    connection, guarded = await _connector(request, database, connection_id, principal)
    if not isinstance(guarded.connector, GraphConnector):
        raise ValidationFailed(f"{connection.name!r} is not a graph database.")
    return connection, guarded


@router.post("/api/connections/{connection_id}/check")
async def check(
    connection_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> StoredCheck:
    """Report whether a saved connection's source answers, and store the answer on it."""
    try:
        _, source = await _connector(request, database, connection_id, principal)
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
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> GraphSchema:
    """Every node label and relationship type, outside any World: an admin's diagnostic."""
    connection, graph = await _graph(request, database, connection_id, principal)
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
    connection, graph = await _graph(request, database, connection_id, principal)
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
    connection, graph = await _graph(request, database, connection_id, principal)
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


class ToolRoles(BaseModel):
    """Whether each role may call a tool on this connection."""

    analyst: bool
    modeller: bool
    admin: bool


class ToolCovers(BaseModel):
    """A connector method a tool covers, and the first line of its docstring."""

    method: str
    summary: str


class ToolUsedBy(BaseModel):
    """A feature that needs a tool, and the other tools it needs."""

    feature: str
    title: str
    also_needs: list[str]


class ToolOut(BaseModel):
    """A tool, who may call it on this connection, what it covers and what uses it."""

    name: str
    title: str
    description: str
    kind: Kind
    roles: ToolRoles
    defaults: bool  # no stored switches: its roles are its defaults
    by_name: bool  # called through POST …/tools/{name}/call
    input_schema: dict[str, Any] | None  # for a tool called by name
    covers: list[ToolCovers]  # empty for a tool called by name
    used_by: list[ToolUsedBy]


class ToolsChanged(BaseModel):
    """Who last changed the connection's tool switches, and when."""

    by: str | None  # their username; null once the user is deleted
    at: datetime


class ToolsOut(BaseModel):
    """A connection's tools, and who last changed their switches."""

    tools: list[ToolOut]
    changed: ToolsChanged | None  # null while every tool is at its defaults


class ToolAccessIn(BaseModel):
    """Roles per tool; a tool given null returns to its defaults, and ``access: null`` resets every tool."""

    access: dict[str, list[Role] | None] | None


def _summary(cls: type, method: str) -> str:
    doc = inspect.getdoc(getattr(cls, method)) or ""
    return doc.splitlines()[0] if doc else ""


async def _offered(guarded: Guarded) -> list[tuple[Tool, list[str], bool]]:
    """Every tool the connection offers: its own operations' tools with the methods they cover, then tools by name."""
    connector = guarded.connector
    cls = type(connector)
    found: list[tuple[Tool, list[str], bool]] = [
        (t, methods, False) for t, methods in tools_of(cls, set(connector.manifest.capabilities)).items()
    ]
    if isinstance(connector, ToolConnector):
        found += [(t, [], True) for t in await connector.tools()]
    return found


def _tool_out(guarded: Guarded, t: Tool, methods: list[str], by_name: bool) -> ToolOut:
    roles = guarded.access.roles_for(t)
    cls = type(guarded.connector)
    return ToolOut(
        name=t.name,
        title=t.title,
        description=t.description,
        kind=t.kind,
        roles=ToolRoles(**{role.value: role in roles for role in Role}),
        defaults=t.name not in guarded.access.stored,
        by_name=by_name,
        input_schema=t.input_schema,
        covers=[ToolCovers(method=m, summary=_summary(cls, m)) for m in methods],
        used_by=[
            ToolUsedBy(feature=f.name, title=f.title, also_needs=[n.name for n in f.needs if n != t])
            for f in used_by(t)
        ],
    )


async def _tools_out(
    database: DatabaseDep, connection: Connection, guarded: Guarded, offered: list[tuple[Tool, list[str], bool]]
) -> ToolsOut:
    changed = None
    if connection.tool_access_changed_at is not None:
        by = None
        if connection.tool_access_changed_by is not None:
            async with database.session() as session:
                user = await session.get(User, connection.tool_access_changed_by)
                by = user.username if user else None
        changed = ToolsChanged(by=by, at=connection.tool_access_changed_at)
    return ToolsOut(tools=[_tool_out(guarded, *one) for one in offered], changed=changed)


@router.get("/api/connections/{connection_id}/tools")
async def tools(
    connection_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> ToolsOut:
    """Every tool the connection offers, with the roles allowed, what it covers and the features using it."""
    connection, guarded = await _connector(request, database, connection_id, principal)
    return await _tools_out(database, connection, guarded, await _offered(guarded))


@router.patch("/api/connections/{connection_id}/tools")
async def set_tools(
    connection_id: uuid.UUID,
    body: ToolAccessIn,
    request: Request,
    principal: AdminPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ToolsOut:
    """Set which roles may call each tool, or return tools to their defaults."""
    _, guarded = await _connector(request, database, connection_id, principal)
    offered = await _offered(guarded)
    unknown = sorted(set(body.access or {}) - {t.name for t, _, _ in offered})
    if unknown:
        raise ValidationFailed(f"The connection offers no tool named {', '.join(map(repr, unknown))}.")
    async with database.session() as session:
        connection = await set_tool_access(session, connection_id, body.access, changed_by=principal.user_id)
    await _record(
        recorder,
        AccessAction.CONNECTION_UPDATED,
        context,
        principal,
        200,
        name=connection.name,
        kind=connection.kind,
        tool_access=body.access,
    )
    guarded = await _pool(request).guarded(connection, principal)
    return await _tools_out(database, connection, guarded, offered)


@router.post("/api/connections/{connection_id}/tools/{name}/call")
async def call_tool(
    connection_id: uuid.UUID,
    name: str,
    arguments: dict[str, Any],
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ToolResult:
    """Call a tool by name with JSON arguments, if the caller's role may; a service's refusal has ``is_error``."""
    connection, guarded = await _connector(request, database, connection_id, principal)
    if not isinstance(guarded.connector, ToolConnector):
        raise ValidationFailed(f"{connection.name!r} offers no tools.")
    detail = {"connection": connection.name, "tool": name, "argument_keys": sorted(arguments)}
    try:
        result = await guarded.call(name, arguments)
    except PermissionDenied, NotFound:
        raise
    except Exception as error:
        status_code = error.status if isinstance(error, InvanaError) else 500
        await _record(recorder, AccessAction.TOOL_CALLED, context, principal, status_code, **detail, ok=False)
        raise
    await _record(recorder, AccessAction.TOOL_CALLED, context, principal, 200, **detail, ok=not result.is_error)
    return result
