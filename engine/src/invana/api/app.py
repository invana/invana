"""The FastAPI application factory.

``create_app`` wires settings, logging, the database, the auth chain, the access recorder, the connector pool, error
handling, the request-context and CORS middleware, telemetry and the routers, then the extensions: Invana's own
(Personal MCP) and every ``invana.extensions`` package, given ``services`` (``app.state.services``). uvicorn runs it as
a factory (``invana serve``); tests call it with their own ``Settings``::

    app = create_app(Settings(database_url=...))
"""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.exc import SQLAlchemyError

from invana import __version__
from invana.api.auth import routes as auth_routes
from invana.api.errors import install_error_handlers
from invana.api.extensions import Services, load_extensions
from invana.api.mcp.seams import ApiKeys, ExposedOfSkills, PerMinute
from invana.api.middleware import REQUEST_ID_HEADER, RequestContextMiddleware
from invana.api.routers import (
    access,
    activity,
    agents,
    assistant,
    boards,
    connections,
    graphdata,
    graphs,
    health,
    home,
    llms,
    ontology,
    policies,
    sign_in,
    storage,
)
from invana.backend.access.auth.api_key import ApiKeyAuth
from invana.backend.access.auth.chain import AuthChain
from invana.backend.access.auth.jwt import JWTAuth
from invana.backend.access.identity.users import NO_USER_HOOKS
from invana.backend.access.record.recorder import AccessRecorder, delete_expired_events
from invana.backend.ai.preferences import delete_expired
from invana.backend.ai.sessions import fail_stale_turns
from invana.backend.ai.tools import registry
from invana.backend.ai.tools.files import drop_old_undo
from invana.backend.ai.tools.requests import RunsPerson, expire
from invana.backend.boards.boards import prune_versions
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.connectors.storage import claim_install_storage
from invana.backend.core.config import Environment, Settings, get_settings
from invana.backend.core.db import Database
from invana.backend.core.logging import configure_logging, get_logger
from invana.backend.core.secrets import SecretBox
from invana.backend.core.telemetry import configure_telemetry
from invana.backend.graphdata.run import stop_loads, sweep_interrupted
from invana.backend.ontology.models.schema import NO_SCHEMA
from invana.backend.policies.gateway import drop_old_partitions, ensure_partitions

log = get_logger(__name__)


async def _sweep_loads(database: Database) -> None:
    """End the loads a stopped engine left running; a database not up yet is reported by readiness instead."""
    try:
        async with database.session() as session:
            ended = await sweep_interrupted(session)
        if ended:
            log.warning("loads_interrupted", loads=ended)
    except (SQLAlchemyError, OSError) as error:
        log.warning("loads_not_swept", error=str(error))


async def _claim_install_storage(database: Database, box: SecretBox, settings: Settings) -> None:
    """Mark, once, the default storage connections made before the install kept their settings itself.

    Until that is done, no ``s3`` connection from before opens.
    """
    try:
        async with database.session() as session:
            claimed = await claim_install_storage(session, box, settings)
        if claimed:
            log.info("install_storage_claimed", connections=claimed)
    except (SQLAlchemyError, OSError) as error:
        log.warning("install_storage_not_claimed", error=str(error))


SWEEP_EVERY_SECONDS = 24 * 3600


async def _sweep_sessions(database: Database, settings: Settings) -> None:
    """Settle stale turns, expire tool requests past their hours (their turns stopped), delete sessions and access
    events past their keep days, prune board versions, and keep the step log's day partitions: the coming days made,
    the days past the access events' keep dropped.

    At start, then daily.
    """
    while True:
        try:
            async with database.session() as session:
                failed = await fail_stale_turns(session)
                expired = await expire(session)
                gone = await delete_expired(session, settings)
                await prune_versions(session)  # the board versions no fork can take
                old = await delete_expired_events(session, settings.access_events_keep_days)
                await ensure_partitions(session)  # the step log's coming days
                await drop_old_partitions(session, settings.access_events_keep_days)
                await drop_old_undo(session)  # what agents' writes replaced, past its keep
            if failed:
                log.warning("turns_interrupted", turns=failed)
            if expired:
                log.info("tool_requests_expired", requests=expired)
            if gone:
                log.info("sessions_expired", sessions=gone)
            if old:
                log.info("access_events_expired", events=old)
        except (SQLAlchemyError, OSError) as error:
            log.warning("sessions_not_swept", error=str(error))
        await asyncio.sleep(SWEEP_EVERY_SECONDS)


def _services(database: Database, pool: ConnectorPool, settings: Settings) -> Services:
    """What extensions reach, every seam set to Invana's own."""
    return Services(
        database,
        pool,
        settings,
        registry.REGISTRY,
        RunsPerson(),
        ApiKeys(database),
        ExposedOfSkills(),
        registry.refuse_ask,
        PerMinute(database, settings.mcp_calls_per_minute),
        NO_USER_HOOKS,
        NO_SCHEMA,
    )


def extended_services(settings: Settings, database: Database) -> Services:
    """The seams as Invana's extensions and every installed package leave them, for a command that serves no app.

    The CLI acts on the database directly, yet an extension's seam (such as ``user_hooks``) must hold there too::

        hooks = extended_services(settings, database).user_hooks

    Each package's ``register`` runs against a bare ``FastAPI`` that is then dropped, so only the seams it sets on
    ``services`` count; its routes and middleware are never served.
    """
    services = _services(database, ConnectorPool(SecretBox(settings.encryption_key), database, settings), settings)
    load_extensions(FastAPI(), services)
    return services


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build the app for ``settings``, or for the process settings when None."""
    settings = settings or get_settings()
    configure_logging(settings)
    registry.load_packages()  # a package's tools, after Invana's; a name taken twice stops the start
    database = Database(settings)
    secret_box = SecretBox(settings.encryption_key)
    connector_pool = ConnectorPool(secret_box, database, settings)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        log.info("started", version=__version__, env=settings.env.value)
        await _sweep_loads(database)
        await _claim_install_storage(database, secret_box, settings)
        sweeping = (
            None if settings.env is Environment.TEST else asyncio.create_task(_sweep_sessions(database, settings))
        )
        yield
        if sweeping is not None:
            sweeping.cancel()
        await stop_loads()
        await connector_pool.close_all()
        await database.dispose()
        if tracer_provider is not None:
            tracer_provider.shutdown()
        log.info("stopped")

    app = FastAPI(
        title="Invana",
        version=__version__,
        lifespan=lifespan,
        openapi_url="/api/openapi.json",
        docs_url="/api/docs",
        redoc_url=None,
    )
    app.state.settings = settings
    app.state.database = database
    app.state.auth_chain = AuthChain([ApiKeyAuth(), JWTAuth(settings)])
    app.state.access_recorder = AccessRecorder(database)
    app.state.secret_box = secret_box
    app.state.connector_pool = connector_pool
    app.state.services = services = _services(database, connector_pool, settings)
    install_error_handlers(app)
    app.add_middleware(RequestContextMiddleware)
    # Added last, so it is outermost: even a last-resort 500 carries CORS headers.
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", REQUEST_ID_HEADER],
        expose_headers=[REQUEST_ID_HEADER, "Content-Disposition"],  # a download's file name
    )
    app.include_router(health.router)
    app.include_router(auth_routes.router)
    app.include_router(access.router)
    app.include_router(sign_in.router)
    app.include_router(connections.router)
    app.include_router(llms.router)
    app.include_router(storage.router)
    app.include_router(graphs.router)
    app.include_router(ontology.router)
    app.include_router(graphdata.router)
    app.include_router(assistant.router)
    app.include_router(boards.router)
    app.include_router(home.router)
    app.include_router(policies.router)
    app.include_router(agents.router)
    app.include_router(activity.router)
    load_extensions(app, services)  # a package's routes and seams, after Invana's; a route taken twice stops the start
    tracer_provider = configure_telemetry(settings, app, database.engine)
    return app
