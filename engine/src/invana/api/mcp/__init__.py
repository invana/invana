"""Personal MCP: ``/mcp``, mounted through Invana's extensions like any package's routes, and only when
``INVANA_MCP_ENABLED``; off, ``/mcp`` is 404. Its seams are in ``seams``, the server in ``server``."""

from typing import TYPE_CHECKING

from fastapi import FastAPI

from invana.api.mcp import server

if TYPE_CHECKING:
    from invana.api.extensions import Services


def register(app: FastAPI, services: Services) -> None:
    """Mount ``/mcp`` when the settings turn it on."""
    if services.settings.mcp_enabled:
        app.include_router(server.router)
