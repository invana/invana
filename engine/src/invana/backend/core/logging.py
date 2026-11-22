"""Structured logging for the whole process.

``configure_logging`` routes structlog and the standard library through one
formatter, so Invana's own logs, uvicorn, SQLAlchemy and Alembic share a format.
Every line carries ``timestamp``, ``level``, ``logger`` and ``event``; inside a
request it also carries ``request_id``, and with telemetry on ``trace_id`` and
``span_id``::

    from invana.backend.core.logging import get_logger

    log = get_logger(__name__)
    log.info("graph_connected", graph="airways")
"""

import logging

import structlog
from opentelemetry import trace
from structlog.typing import EventDict, Processor, WrappedLogger

from invana.backend.core.config import LogFormat, Settings

_THIRD_PARTY = ("uvicorn", "uvicorn.error", "uvicorn.access", "sqlalchemy", "alembic")


def _add_trace_context(_: WrappedLogger, __: str, event: EventDict) -> EventDict:
    """Add the current span's ids, so a log line links to its trace."""
    context = trace.get_current_span().get_span_context()
    if context.is_valid:
        event["trace_id"] = format(context.trace_id, "032x")
        event["span_id"] = format(context.span_id, "016x")
    return event


def configure_logging(settings: Settings) -> None:
    """Install one handler on the root logger, rendering as ``settings.log_format``.

    Safe to call more than once: each call replaces the previous configuration.
    """
    shared: list[Processor] = [
        structlog.contextvars.merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
    ]
    if settings.telemetry_enabled:
        shared.append(_add_trace_context)

    rendering: list[Processor]
    if settings.log_format is LogFormat.JSON:
        rendering = [structlog.processors.format_exc_info, structlog.processors.JSONRenderer()]
    else:
        rendering = [structlog.dev.ConsoleRenderer()]

    structlog.configure(
        processors=[*shared, structlog.stdlib.ProcessorFormatter.wrap_for_formatter],
        logger_factory=structlog.stdlib.LoggerFactory(),
        wrapper_class=structlog.stdlib.BoundLogger,
        cache_logger_on_first_use=True,
    )
    handler = logging.StreamHandler()
    handler.setFormatter(
        structlog.stdlib.ProcessorFormatter(
            foreign_pre_chain=shared,
            processors=[structlog.stdlib.ProcessorFormatter.remove_processors_meta, *rendering],
        )
    )
    root = logging.getLogger()
    root.handlers = [handler]
    root.setLevel(settings.log_level)
    for name in _THIRD_PARTY:
        logger = logging.getLogger(name)
        logger.handlers = []
        logger.propagate = True


def get_logger(name: str) -> structlog.stdlib.BoundLogger:
    """Return a structured logger named after its module."""
    return structlog.stdlib.get_logger(name)
