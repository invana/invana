"""``/api/connectors`` and ``/api/connections``: installed connectors, saved connections, graph reads and use.

Connectors are listed from their manifests, so the list imports no driver; one
connector's settings form (``/api/connectors/{kind}``) loads it. A person
creates, changes, checks and deletes their own connections, and reads a graph's
schema, nodes and neighbours outside any World as a diagnostic; another
person's connection is not found. Every check of a saved connection is stored on it, with what the source holds
(``stats``) when it answers. Secrets are accepted on the way in and never
returned. Every connector is reached through the guard, so each call is checked
against the connection's tool switches and written to the access record as
``tool_called``. The owner lists a connection's tools and switches each on or
off; a tool called by name is called when it is on, its arguments' keys
recorded, never their values. The owner reads how each connection is used (``/usage``); its Overview and Usage boards
(``/board``) are the family's ``board.yml`` filled with both. Coming soon
connectors are listed after the installed ones and cannot be added. A connection
that signs in with OAuth (``sign_in.py`` router) takes its tokens on create or
update from a finished pending sign-in, ``oauth_pending_id``.
"""

import inspect
import uuid
from collections.abc import Callable
from contextlib import suppress
from datetime import date, datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Query, Request, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.auth.deps import CurrentPrincipal
from invana.api.deps import AccessContextDep, DatabaseDep, RecorderDep, call_record
from invana.backend.access.identity.models import Principal, User
from invana.backend.access.record.recorder import AccessAction, AccessContext, AccessRecorder
from invana.backend.connectors.base import ConnectionCheck, secret_fields
from invana.backend.connectors.boards import FAMILY_OF, Family, Tab, fill_board
from invana.backend.connectors.connections import (
    Connection,
    count_by_kind,
    create_connection,
    delete_connection,
    get_connection,
    installed_connector,
    is_read_only,
    list_connections,
    record_check,
    record_stats,
    set_tool_access,
    update_connection,
    validate_values,
)
from invana.backend.connectors.guard import Guarded
from invana.backend.connectors.manifest import Capability, Category, InstalledConnector, Protocol, coming_soon
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.datasets.base import Dataset, DatasetConnector
from invana.backend.connectors.sources.graph.base import (
    MAX_LIMIT,
    GraphConnector,
    GraphSchema,
    IndexInfo,
    Node,
    Subgraph,
)
from invana.backend.connectors.sources.tools.base import ToolConnector, ToolResult
from invana.backend.connectors.sources.tools.sign_in import (
    StaticTokens,
    claim_pending,
    get_pending,
    pending_sign_in,
    read_sign_in,
    seal_sign_in,
)
from invana.backend.connectors.stats import Figure, Stats
from invana.backend.connectors.tools import Kind, Tool, tools_of, used_by
from invana.backend.connectors.usage import Usage, UsageList, usage_by_connection, usage_summary, window
from invana.backend.core.db import utcnow
from invana.backend.core.deleting import DeleteImpact, refuse_blocked
from invana.backend.core.errors import InvanaError, NotFound, SourceUnavailable, ValidationFailed
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.deleting import connection_impact
from invana.backend.graphs.graphs import Graph, connection_category
from invana.backend.ontology.models.store import labels_in_a_model

router = APIRouter(tags=["connections"])

Limit = Annotated[int, Query(ge=1, le=MAX_LIMIT)]
From = Annotated[date | None, Query(alias="from", description="The first UTC day; 29 days before `to` by default.")]
To = Annotated[date | None, Query(alias="to", description="The last UTC day; today by default.")]


class QuickLinkOut(BaseModel):
    """A vendor page listed beside a connector's form."""

    title: str
    url: str


class ConnectorOut(BaseModel):
    """An installed connector, from its manifest, or one Coming soon."""

    kind: str
    title: str
    summary: str
    category: Category
    protocol: Protocol
    publisher: str
    released: date | None  # when the connector last changed; null when Coming soon
    icon: str | None  # a data: URI; draw it through <img>, never inline
    docs_url: str | None
    quick_links: list[QuickLinkOut] = []  # vendor pages listed beside the form
    capabilities: list[Capability]
    version: str | None  # the package's
    connections: int  # how many are saved
    coming_soon: bool = False  # planned, not built: listed, never added


class ConnectorDetailOut(ConnectorOut):
    """An installed connector and the settings it takes."""

    config_schema: dict[str, Any]  # JSON Schema; secret fields have "writeOnly": true
    secret_fields: list[str]
    oauth: bool  # its connections sign in with OAuth
    address_field: str | None  # the setting the manifest names as a connection's address; the form sets it full width


class ConnectionIn(BaseModel):
    """A new connection: settings and secrets together in ``config``, and a finished sign-in for an OAuth kind."""

    name: str
    kind: str
    config: dict[str, Any]
    oauth_pending_id: uuid.UUID | None = None
    read_only: bool = False  # start with every tool that creates, updates or deletes switched off


class ConnectionPatch(BaseModel):
    """What to change; a secret left out of ``config`` keeps its value; a finished sign-in replaces the tokens."""

    name: str | None = None
    config: dict[str, Any] | None = None
    oauth_pending_id: uuid.UUID | None = None


class SignInOut(BaseModel):
    """Who a connection is signed in as; never its tokens."""

    account: str
    scopes: list[str]
    signed_in_at: datetime
    status: Literal["signed_in", "sign_in_again"]


class StoredCheck(ConnectionCheck):
    """A check of a saved connection, and when it ran."""

    checked_at: datetime


class ConnectionOut(BaseModel):
    """A connection without its secrets."""

    id: uuid.UUID
    name: str
    kind: str
    category: Category | None  # its connector's category; null when the connector is not installed
    config: dict[str, Any]
    has_secrets: bool
    read_only: bool  # it has tools that write and every one is off: Invana writes no data or schema through it
    address: str | None  # the setting the connector's manifest names as its address
    last_check: StoredCheck | None  # null until checked
    stats: Stats | None  # what it held when last read; null until read
    sign_in: SignInOut | None  # an OAuth kind's sign-in; null when not signed in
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
        category=connection_category(connection),
        config=connection.config,
        has_secrets=bool(box.decrypt(connection.secrets)),
        read_only=is_read_only(connection),
        address=_address(connection),
        last_check=_last_check(connection),
        stats=Stats.model_validate(connection.last_stats) if connection.last_stats else None,
        sign_in=_sign_in_out(connection, box),
        created_at=connection.created_at,
        updated_at=connection.updated_at,
    )


def _sign_in_out(connection: Connection, box: SecretBox) -> SignInOut | None:
    sign_in = read_sign_in(connection, box)
    if sign_in is None:
        return None
    return SignInOut(
        account=sign_in.account,
        scopes=sign_in.scopes,
        signed_in_at=sign_in.signed_in_at,
        status="sign_in_again" if sign_in.failed else "signed_in",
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
        "released": manifest.released,
        "icon": installed.icon,
        "docs_url": str(manifest.links.docs) if manifest.links.docs else None,
        "quick_links": [QuickLinkOut(title=link.title, url=str(link.url)) for link in manifest.links.quick],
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
async def connectors(principal: CurrentPrincipal, database: DatabaseDep) -> list[ConnectorOut]:
    """List the installed connectors from their manifests, with their connection counts, then those Coming soon."""
    async with database.session() as session:
        counts = await count_by_kind(session, principal.user_id)
    installed = connector_registry.items()
    return [ConnectorOut(**_connector_out(one, counts.get(kind, 0))) for kind, one in installed.items()] + [
        ConnectorOut(
            **soon.model_dump(),
            publisher="Invana",
            released=None,
            icon=None,
            docs_url=None,
            capabilities=[],
            version=None,
            connections=0,
            coming_soon=True,
        )
        for soon in coming_soon()
        if soon.kind not in installed
    ]


@router.get("/api/connectors/{kind}")
async def connector(kind: str, principal: CurrentPrincipal, database: DatabaseDep) -> ConnectorDetailOut:
    """One installed connector and the settings it takes, for the new-connection form."""
    installed = installed_connector(kind)
    config = installed.connector().config_model()
    async with database.session() as session:
        counts = await count_by_kind(session, principal.user_id)
    return ConnectorDetailOut(
        **_connector_out(installed, counts.get(kind, 0)),
        config_schema=config.model_json_schema(),
        secret_fields=sorted(secret_fields(config)),
        oauth=installed.connector().oauth,
        address_field=installed.manifest.address,
    )


@router.post("/api/connectors/{kind}/check")
async def check_settings(
    kind: str,
    config: dict[str, Any],
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    oauth_pending_id: uuid.UUID | None = None,
) -> ConnectionCheck:
    """Check unsaved settings, for the form's Test button; an OAuth kind with the tokens of a finished sign-in."""
    connector = validate_values(kind, config)
    if oauth_pending_id is not None:
        async with database.session() as session:
            pending = await get_pending(session, oauth_pending_id, principal.user_id)
        url = str(connector.config.model_dump().get("url") or "")
        connector.tokens = StaticTokens(pending_sign_in(pending, _box(request), kind=kind, url=url).access_token)
    try:
        await connector.open()
        return await connector.check()
    except SourceUnavailable as error:
        return ConnectionCheck(ok=False, error=error.detail)
    finally:
        await connector.close()


@router.get("/api/connections")
async def connections(
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    category: Annotated[Category | None, Query(description="Only connections of this category.")] = None,
    free: Annotated[bool, Query(description="Only connections no Graph is over.")] = False,
) -> list[ConnectionOut]:
    """List every connection, without secrets; ``category`` and ``free`` narrow the list."""
    async with database.session() as session:
        taken = (
            set(await session.scalars(select(Graph.connection_id).where(Graph.owner_id == principal.user_id)))
            if free
            else set()
        )
        return [
            _out(c, _box(request))
            for c in await list_connections(session, principal.user_id)
            if (category is None or connection_category(c) is category) and c.id not in taken
        ]


@router.post("/api/connections", status_code=status.HTTP_201_CREATED)
async def create(
    body: ConnectionIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ConnectionOut:
    """Save a connection. It is not contacted, so a source that is down can still be saved."""
    async with database.session() as session:
        connection = await create_connection(
            session,
            _box(request),
            name=body.name,
            kind=body.kind,
            values=body.config,
            owner_id=principal.user_id,
            read_only=body.read_only,
        )
        signed_in = await _take_sign_in(session, request, connection, principal, body.oauth_pending_id)
    await _record(
        recorder,
        AccessAction.CONNECTION_CREATED,
        context,
        principal,
        201,
        name=connection.name,
        kind=connection.kind,
        **signed_in,
    )
    return _out(connection, _box(request))


async def _take_sign_in(
    session: AsyncSession, request: Request, connection: Connection, principal: Principal, pending_id: uuid.UUID | None
) -> dict[str, Any]:
    """Move a finished sign-in's tokens onto ``connection``; the record's ``sign_in`` detail, or nothing."""
    if pending_id is None:
        return {}
    sign_in = await claim_pending(
        session,
        _box(request),
        pending_id,
        started_by=principal.user_id,
        kind=connection.kind,
        url=str(connection.config.get("url") or ""),
    )
    connection.oauth = seal_sign_in(_box(request), sign_in)
    return {"sign_in": {"account": sign_in.account}}


@router.patch("/api/connections/{connection_id}")
async def update(
    connection_id: uuid.UUID,
    body: ConnectionPatch,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ConnectionOut:
    """Rename a connection or change its settings."""
    async with database.session() as session:
        connection = await update_connection(
            session, _box(request), connection_id, principal.user_id, name=body.name, values=body.config
        )
        signed_in = await _take_sign_in(session, request, connection, principal, body.oauth_pending_id)
    await _pool(request).drop(connection_id)
    await _record(
        recorder,
        AccessAction.CONNECTION_UPDATED,
        context,
        principal,
        200,
        name=connection.name,
        kind=connection.kind,
        **signed_in,
    )
    return _out(connection, _box(request))


@router.get("/api/connections/{connection_id}/delete-impact")
async def delete_impact(connection_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep) -> DeleteImpact:
    """The Graphs and LLM defaults that stop the connection's delete, and what goes with it; nothing changes."""
    async with database.session() as session:
        return await connection_impact(session, await get_connection(session, connection_id, principal.user_id))


@router.delete("/api/connections/{connection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete(
    connection_id: uuid.UUID,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> None:
    """Delete a connection and close its driver; refused while a Graph or an LLM default uses it."""
    async with database.session() as session:
        found = await get_connection(session, connection_id, principal.user_id)
        refuse_blocked(await connection_impact(session, found), f"The connection {found.name}")
        connection = await delete_connection(session, connection_id, principal.user_id)
    await _pool(request).drop(connection_id)
    await _record(
        recorder, AccessAction.CONNECTION_DELETED, context, principal, 204, name=connection.name, kind=connection.kind
    )


async def _connector(
    request: Request, database: DatabaseDep, connection_id: uuid.UUID, principal: Principal
) -> tuple[Connection, Guarded]:
    async with database.session() as session:
        connection = await get_connection(session, connection_id, principal.user_id)
    return connection, await _pool(request).guarded(connection, principal, call_record(request))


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
    """Report whether a saved connection's source answers, and store the answer on it, with what it holds."""
    source = None
    try:
        connection, source = await _connector(request, database, connection_id, principal)
        result = await source.check()
    except SourceUnavailable as error:
        result = ConnectionCheck(ok=False, error=error.detail)
    async with database.session() as session:
        connection = await record_check(session, connection_id, principal.user_id, result)
        checked_at = connection.last_checked_at or utcnow()
    if result.ok and source is not None:
        with suppress(InvanaError):  # the check answered; the figures stay as last read
            await _read_stats(database, connection, source)
    return StoredCheck(**result.model_dump(), checked_at=checked_at)


@router.get("/api/connections/{connection_id}/schema")
async def schema(
    connection_id: uuid.UUID,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
) -> GraphSchema:
    """Every node label and relationship type, outside any World: a diagnostic."""
    _, graph = await _graph(request, database, connection_id, principal)
    return await graph.schema()


@router.get("/api/connections/{connection_id}/nodes")
async def nodes(
    connection_id: uuid.UUID,
    label: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    limit: Limit = 25,
) -> list[Node]:
    """Sample nodes with ``label``, outside any World: a diagnostic; data is read through a World."""
    _, graph = await _graph(request, database, connection_id, principal)
    return await graph.sample(label, limit)


@router.get("/api/connections/{connection_id}/nodes/{node_id}/neighbours")
async def neighbours(
    connection_id: uuid.UUID,
    node_id: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    limit: Limit = 25,
) -> Subgraph:
    """A node, its neighbours and the edges joining them."""
    _, graph = await _graph(request, database, connection_id, principal)
    return await graph.neighbours(node_id, limit)


@router.get("/api/connections/{connection_id}/indexes")
async def indexes(
    connection_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> list[IndexInfo]:
    """Every index and uniqueness constraint on the graph's node labels: a diagnostic."""
    _, graph = await _graph(request, database, connection_id, principal)
    return await graph.indexes()


class RowsOut(BaseModel):
    """The first rows of one dataset, as plain JSON values."""

    dataset: str
    rows: list[dict[str, Any]]


async def _dataset_source(
    request: Request, database: DatabaseDep, connection_id: uuid.UUID, principal: Principal
) -> Guarded:
    connection, guarded = await _connector(request, database, connection_id, principal)
    if not isinstance(guarded.connector, DatasetConnector):
        raise ValidationFailed(f"{connection.name!r} holds no datasets.")
    return guarded


@router.get("/api/connections/{connection_id}/datasets")
async def datasets(
    connection_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> list[Dataset]:
    """Every dataset the source holds, with its kind, count and fields."""
    source = await _dataset_source(request, database, connection_id, principal)
    return await source.datasets()


@router.get("/api/connections/{connection_id}/rows")
async def rows(
    connection_id: uuid.UUID,
    dataset: str,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    limit: Limit = 25,
) -> RowsOut:
    """The first ``limit`` rows of ``dataset``; it is a query parameter, as file paths hold ``/``."""
    source = await _dataset_source(request, database, connection_id, principal)
    return RowsOut(dataset=dataset, rows=await source.rows(dataset, limit))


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
    """A tool, whether it is on for this connection, what it covers and what uses it."""

    name: str
    title: str
    description: str
    kind: Kind  # the verb: read, create, update or delete
    destructive: bool  # says it cannot be put back: a warning, not a limit
    on: bool  # the switch
    defaults: bool  # no stored switch: it is at its default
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
    """On or off per tool; a tool given null returns to its default, and ``access: null`` resets every tool."""

    access: dict[str, bool | None] | None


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
    cls = type(guarded.connector)
    return ToolOut(
        name=t.name,
        title=t.title,
        description=t.description,
        kind=t.kind,
        destructive=t.destructive,
        on=guarded.access.allows(t),
        defaults=t.name not in guarded.access.stored,
        by_name=by_name,
        input_schema=t.input_schema,
        covers=[ToolCovers(method=m, summary=_summary(cls, m)) for m in methods],
        used_by=[
            ToolUsedBy(feature=f.name, title=f.title, also_needs=[n.name for n in (*f.needs, *f.per_run) if n != t])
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
    """Every tool the connection offers, with its switch, what it covers and the features using it."""
    connection, guarded = await _connector(request, database, connection_id, principal)
    return await _tools_out(database, connection, guarded, await _offered(guarded))


@router.patch("/api/connections/{connection_id}/tools")
async def set_tools(
    connection_id: uuid.UUID,
    body: ToolAccessIn,
    request: Request,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    recorder: RecorderDep,
    context: AccessContextDep,
) -> ToolsOut:
    """Switch tools on or off, or return tools to their defaults."""
    _, guarded = await _connector(request, database, connection_id, principal)
    offered = await _offered(guarded)
    unknown = sorted(set(body.access or {}) - {t.name for t, _, _ in offered})
    if unknown:
        raise ValidationFailed(f"The connection offers no tool named {', '.join(map(repr, unknown))}.")
    async with database.session() as session:
        connection = await set_tool_access(session, connection_id, principal.user_id, body.access)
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
) -> ToolResult:
    """Call a tool by name with JSON arguments, if it is on; a service's refusal has ``is_error``."""
    connection, guarded = await _connector(request, database, connection_id, principal)
    if not isinstance(guarded.connector, ToolConnector):
        raise ValidationFailed(f"{connection.name!r} offers no tools.")
    return await guarded.call(name, arguments)


async def _read_stats(database: DatabaseDep, connection: Connection, guarded: Guarded) -> Stats:
    """Read what the connection holds, add the figures only the engine knows, and store them on it."""
    stats = await guarded.stats()
    category = guarded.connector.manifest.category
    if category is Category.GRAPH_DATABASE:
        async with database.session() as session:
            covered = await labels_in_a_model(session, connection.id)
        stats = stats.with_figures(Figure(key="in_a_model", label="In a model", value=covered, caption="labels"))
    if category is Category.LLM_PROVIDER:
        switched = sum(1 for s in (connection.llm_access or {}).values() if s.get("in_use"))
        stats = stats.with_figures(Figure(key="in_use", label="In use", value=switched))
    if category is Category.TOOLS:
        offered = [t for t, _, _ in await _offered(guarded)]

        def count(of: Callable[[Tool], bool]) -> int:
            return sum(1 for t in offered if of(t))

        stats = stats.with_figures(
            Figure(key="tools", label="Tools", value=len(offered)),
            Figure(key="switched_on", label="Switched on", value=count(guarded.access.allows)),
            Figure(key="create", label="Create", value=count(lambda t: t.kind is Kind.CREATE)),
            Figure(key="update", label="Update", value=count(lambda t: t.kind is Kind.UPDATE)),
            Figure(key="delete", label="Delete", value=count(lambda t: t.kind is Kind.DELETE)),
            Figure(key="destructive", label="Destructive", value=count(lambda t: t.destructive)),
        )
    async with database.session() as session:
        await record_stats(session, connection.id, connection.owner_id, stats)
    return stats


@router.get("/api/connections/usage")
async def connections_usage(
    principal: CurrentPrincipal, database: DatabaseDep, start: From = None, end: To = None
) -> UsageList:
    """How the caller used each connection between ``from`` and ``to``, and the totals, for the Connections list."""
    start, end = window(start, end)
    async with database.session() as session:
        return await usage_by_connection(session, principal.user_id, start=start, end=end)


@router.get("/api/connections/{connection_id}/stats")
async def stats(
    connection_id: uuid.UUID, request: Request, principal: CurrentPrincipal, database: DatabaseDep
) -> Stats:
    """Read what the connection holds from its source, store it, and return it."""
    connection, guarded = await _connector(request, database, connection_id, principal)
    return await _read_stats(database, connection, guarded)


async def _usage(
    database: DatabaseDep, principal: Principal, connection: Connection, start: date | None, end: date | None
) -> Usage:
    start, end = window(start, end)
    family = FAMILY_OF[installed_connector(connection.kind).manifest.category]
    async with database.session() as session:
        return await usage_summary(
            session,
            principal.user_id,
            connection.id,
            start=start,
            end=end,
            datasets=family is Family.DATASETS,
            llm=family is Family.LLM,
        )


@router.get("/api/connections/{connection_id}/usage")
async def usage(
    connection_id: uuid.UUID, principal: CurrentPrincipal, database: DatabaseDep, start: From = None, end: To = None
) -> Usage:
    """How the caller used the connection between ``from`` and ``to``, counted from the access record."""
    async with database.session() as session:
        connection = await get_connection(session, connection_id, principal.user_id)
    return await _usage(database, principal, connection, start, end)


@router.get("/api/connections/{connection_id}/board")
async def board(
    connection_id: uuid.UUID,
    principal: CurrentPrincipal,
    database: DatabaseDep,
    tab: Tab = "overview",
    start: From = None,
    end: To = None,
) -> dict[str, Any]:
    """The connection's Overview or Usage board as a ``BoardSpec``."""
    async with database.session() as session:
        connection = await get_connection(session, connection_id, principal.user_id)
    family = FAMILY_OF[installed_connector(connection.kind).manifest.category]
    stored = Stats.model_validate(connection.last_stats) if connection.last_stats else None
    used = await _usage(database, principal, connection, start, end)
    return fill_board(family, tab, stats=stored, usage=used)
