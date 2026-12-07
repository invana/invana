"""Extensions: a package's routes, middleware and seams, through the ``invana.extensions`` entry point.

``create_app`` builds ``Services`` with Invana's implementation of every seam; ``load_extensions`` registers Invana's
own extension (Personal MCP) as it does a package's, then calls each package's ``register(app, services)`` in turn,
after Invana's routes. A package adds routes and middleware to ``app`` and replaces a seam by setting it on
``services``, which the routes read per request::

    # [project.entry-points."invana.extensions"]
    # audit = "invana_audit:register"    # the function, or
    # audit = "invana_audit.extension"   # a module, whose ``register`` is called

    def register(app: FastAPI, services: Services) -> None:
        app.include_router(router)
        services.approver = TeamApprover(services.database)

A route a package claims that is already taken (its path and method) stops the start, naming the package.
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from importlib.metadata import EntryPoint, entry_points

from fastapi import FastAPI
from fastapi.routing import iter_route_contexts
from starlette.routing import BaseRoute

from invana.api.mcp.seams import ExposedTools, Limits, McpAuth
from invana.backend.access.identity.users import UserHooks
from invana.backend.ai.tools.registry import AskHandler, Tool
from invana.backend.ai.tools.requests import Approver
from invana.backend.connectors.pool import ConnectorPool
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.ontology.models.schema import SchemaService

ENTRY_POINTS = "invana.extensions"
OWN = (EntryPoint(name="mcp", value="invana.api.mcp:register", group=ENTRY_POINTS),)  # Invana's, loaded first


class ExtensionClash(Exception):
    """A package claims a route already taken: the engine does not start."""


@dataclass
class Services:
    """What an extension reaches, and the seams it may replace, each set to Invana's own."""

    database: Database
    pool: ConnectorPool
    settings: Settings
    registry: dict[str, Tool]  # the tool registry, by name
    approver: Approver
    mcp_auth: McpAuth
    exposed_tools: ExposedTools
    ask_handler: AskHandler
    limits: Limits
    user_hooks: UserHooks  # told before a user is switched off; may refuse it
    schema: SchemaService  # changes a database's schema for a model; Invana's own manages nothing


def _claimed(routes: Sequence[BaseRoute]) -> list[tuple[str, str]]:
    """Each route's path and method, an included router's routes each on their own; a mount, which takes every
    method, as ``*``."""
    return [
        (route.path, method)
        for route in iter_route_contexts(routes)
        if route.path is not None
        for method in sorted(route.methods or {"*"})
    ]


def load_extensions(app: FastAPI, services: Services, found: Iterable[EntryPoint] | None = None) -> None:
    """Call Invana's own extensions' ``register(app, services)``, then every ``invana.extensions`` package's (or
    ``found``'s), after Invana's routes; an entry point names the function or a module that has one. One that
    claims a route already taken stops the start."""
    taken = set(_claimed(app.router.routes))
    packages = entry_points(group=ENTRY_POINTS) if found is None else found
    for entry_point in (*OWN, *packages):
        before = len(app.router.routes)
        loaded = entry_point.load()
        getattr(loaded, "register", loaded)(app, services)  # a module's register, or the function named
        for path, method in _claimed(app.router.routes[before:]):
            if (path, method) in taken:
                raise ExtensionClash(f"The extension {entry_point.name} ({entry_point.value}) claims {method} {path}.")
            taken.add((path, method))
