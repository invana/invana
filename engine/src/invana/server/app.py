"""FastAPI application factory."""

from __future__ import annotations

from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.middleware.sessions import SessionMiddleware

from invana.core.db import create_db_engine, create_session_factory, create_sync_engine
from invana.core.settings import settings
from invana.server.middleware import CatchAllExceptionMiddleware


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manage DB engine lifecycle: migrate on startup, dispose on shutdown."""
    engine = await create_db_engine()
    app.state.db_engine = engine
    session_factory = create_session_factory(engine)
    app.state.db_session_factory = session_factory

    if settings.telemetry_enabled:
        from invana.core.telemetry import instrument_app

        instrument_app(app, engine)

    from invana.apps.graphs.manager import GraphConnectionManager

    manager = GraphConnectionManager(
        session_factory=session_factory,
        encryption_key=settings.encryption_key,
    )
    app.state.graph_connection_manager = manager
    await manager.startup()

    # docs/for-developers/modules/operate/features/audit-and-activity.md — per-worker LISTEN events daemon for SSE live
    # tail. Started
    # here so its lifecycle tracks the app's; subscribers (SSE handlers) hold
    # references into this broadcaster's queues.
    from invana.core.events.notify import broadcaster as event_broadcaster

    app.state.event_broadcaster = event_broadcaster
    await event_broadcaster.start()

    # docs/for-developers/modules/ask/features/projections.md — the result templates
    # shipped with the distribution. Ordinary rows with `graph_id = NULL`, seeded
    # once, so a Graph's own template competes with them on the same terms.
    from invana.thinking.projections import ensure_builtins

    async with session_factory() as db:
        created = await ensure_builtins(db)
        if created:
            await db.commit()

    # docs/for-developers/modules/ask/features/streaming-and-the-workflow.md — the inline thinking runtime: one asyncio
    # task per session ask.
    # Startup fails whatever a previous process left mid-flight.
    from invana.thinking.runtime import ThinkingRuntime

    thinking_runtime = ThinkingRuntime(
        session_factory=session_factory, manager=manager, encryption_key=settings.encryption_key
    )
    app.state.thinking_runtime = thinking_runtime
    await thinking_runtime.startup()

    yield

    await thinking_runtime.shutdown()
    await event_broadcaster.stop()
    await manager.shutdown()
    await engine.dispose()
    app.state.sync_engine.dispose()


def create_app() -> FastAPI:
    """Build and return the Invana FastAPI application."""
    from invana.apps.agents.routes import agents_router, atlas_agent_router
    from invana.apps.canvases.routes import canvases_router
    from invana.apps.datasets.routes import datasets_router, imports_router
    from invana.apps.explorer.routes import explorer_router
    from invana.apps.graphs.routes import graph_router, graphs_collection_router
    from invana.apps.llm_providers.routes import llm_providers_router
    from invana.apps.projects.routes import projects_router
    from invana.apps.sessions.routes import sessions_router
    from invana.apps.skills.routes import skills_router
    from invana.apps.work.routes import tasks_router
    from invana.apps.workflows.routes import workflows_router
    from invana.server.admin.views import mount_admin
    from invana.server.health import health_router
    from invana.server.routes.auth import auth_router
    from invana.server.routes.events import events_router, graph_events_router
    from invana.server.routes.model_links import model_links_router
    from invana.server.routes.models import models_router
    from invana.server.routes.schemas import schemas_router
    from invana.thinking.routes import thinkings_router
    from invana.thinking.template_routes import templates_router

    app = FastAPI(
        title=settings.app_name,
        version=settings.app_version,
        debug=settings.debug,
        lifespan=lifespan,
    )

    # Sync engine created eagerly — starlette-admin needs it at mount time.
    app.state.sync_engine = create_sync_engine()

    if settings.telemetry_enabled:
        from invana.core.telemetry import TelemetryMiddleware

        app.add_middleware(TelemetryMiddleware)

    # Session cookies for starlette-admin's auth flow. Signed with the
    # same secret as the JWT — separate cookie domain isn't needed.
    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key or "invana-dev-session-fallback",
        session_cookie="invana_admin_session",
        same_site="lax",
    )

    # Catch-all sits directly beneath CORS so unhandled 500s become real
    # responses that CORS can decorate — otherwise Starlette's outermost
    # ServerErrorMiddleware emits the 500 above CORS, the headers are missing,
    # and the browser reports a misleading CORS error instead of the 500.
    app.add_middleware(CatchAllExceptionMiddleware, debug=settings.debug)

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(health_router)
    app.include_router(auth_router)
    app.include_router(graphs_collection_router)
    app.include_router(graph_router)
    app.include_router(llm_providers_router)
    app.include_router(skills_router)
    app.include_router(agents_router)
    app.include_router(atlas_agent_router)
    app.include_router(projects_router)
    app.include_router(tasks_router)
    app.include_router(workflows_router)
    app.include_router(datasets_router)
    app.include_router(imports_router)
    app.include_router(models_router)
    app.include_router(model_links_router)
    app.include_router(schemas_router)
    app.include_router(sessions_router)
    app.include_router(thinkings_router)
    app.include_router(templates_router)
    app.include_router(canvases_router)
    app.include_router(explorer_router)
    app.include_router(events_router)
    app.include_router(graph_events_router)

    # docs/for-developers/modules/platform/features/telemetry.md — proxy the studio's browser OTLP/HTTP span export to
    # the collector.
    # Always mounted (TE6): the studio exports on its own gate, so a route that
    # disappears when the engine's telemetry is off answers every batch with a
    # 404 the browser console reports as an error. With telemetry off the route
    # accepts the batch and drops it. Excluded from auto-instrumentation in
    # telemetry/setup.py so the proxy never traces itself.
    from invana.server.routes.telemetry import telemetry_router

    app.include_router(telemetry_router)

    mount_admin(app)
    return app
