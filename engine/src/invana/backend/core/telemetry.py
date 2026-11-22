"""OpenTelemetry traces for the API and the database.

With ``INVANA_TELEMETRY_ENABLED`` off, ``configure_telemetry`` does nothing and no
OpenTelemetry code runs per request. With it on, every request and every SQL
statement becomes a span, exported over OTLP gRPC to
``INVANA_TELEMETRY_OTLP_ENDPOINT``.
"""

from fastapi import FastAPI
from opentelemetry.exporter.otlp.proto.grpc.trace_exporter import OTLPSpanExporter
from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
from opentelemetry.instrumentation.sqlalchemy import SQLAlchemyInstrumentor
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor
from sqlalchemy.ext.asyncio import AsyncEngine

from invana import __version__
from invana.backend.core.config import Settings


def configure_telemetry(settings: Settings, app: FastAPI, engine: AsyncEngine) -> TracerProvider | None:
    """Instrument ``app`` and ``engine``; return the provider to shut down, or None when off."""
    if not settings.telemetry_enabled:
        return None
    provider = TracerProvider(
        resource=Resource.create(
            {
                "service.name": settings.telemetry_service_name,
                "service.version": __version__,
                "deployment.environment": settings.env.value,
            }
        )
    )
    exporter = OTLPSpanExporter(
        endpoint=settings.telemetry_otlp_endpoint,
        insecure=settings.telemetry_otlp_endpoint.startswith("http://"),
    )
    provider.add_span_processor(BatchSpanProcessor(exporter))
    FastAPIInstrumentor.instrument_app(app, tracer_provider=provider)
    SQLAlchemyInstrumentor().instrument(engine=engine.sync_engine, tracer_provider=provider)
    return provider
