"""The guard: the only way a request reaches a connector.

``ConnectorPool.guarded(connection, principal)`` wraps the open connector in a
``Guarded`` holding an ``Access``: the caller's role and the connection's tool
switches. Each call through it is checked before it runs::

    graph = await pool.guarded(connection, principal)
    await graph.schema()            # read_schema: allowed for the caller's role, or PermissionDenied
    await graph.run("MATCH ...")    # no tool: PermissionDenied, even for an admin

Calls a connector makes on itself go to the real object and are not checked
again. A destructive tool is allowed for admins at most. A feature checks all
its tools before it starts (``require_all``), and while it runs a tool it did
not declare is refused with ``UndeclaredTool``.
"""

from collections.abc import Iterable
from typing import Any

from invana.backend.access.roles import Role, allowed_roles
from invana.backend.connectors.base import Connector
from invana.backend.connectors.tools import Feature, Kind, Tool, called_by_name, current_feature, tool_of
from invana.backend.core.errors import NotFound, PermissionDenied

LIFECYCLE = frozenset(
    {"open", "close", "check", "version", "manifest", "config", "tools", "config_model", "from_values"}
)


class UndeclaredTool(RuntimeError):
    """A feature called a tool it does not declare: a programming error its tests catch."""


class Access:
    """A caller's role on one connection, against that connection's tool switches."""

    def __init__(self, connection_name: str, stored: dict[str, list[str]] | None, role: Role) -> None:
        self.connection_name = connection_name
        self.stored = stored or {}
        self.role = role

    def roles_for(self, t: Tool) -> frozenset[Role]:
        """The roles allowed to call ``t``: its stored switches, else its defaults; admins at most if destructive."""
        return allowed_roles(self.stored.get(t.name), t.default_roles, admin_only=t.kind is Kind.DESTRUCTIVE)

    def allows(self, t: Tool) -> bool:
        """Whether the caller's role may call ``t`` here."""
        return self.role in self.roles_for(t)

    def require(self, t: Tool) -> None:
        """Refuse a call to ``t`` the caller's role is not allowed, or one the running feature did not declare."""
        if not self.allows(t):
            raise PermissionDenied(f"{t.title} is not allowed for {self.role} on {self.connection_name!r}.")
        running = current_feature.get()
        if running is not None and t not in running.needs:
            raise UndeclaredTool(f"{running.title} called {t.title} without declaring it.")

    def require_all(self, tools: Iterable[Tool], feature: Feature | None = None) -> None:
        """Refuse at once, naming every missing tool, before anything runs."""
        missing = [t.title for t in tools if not self.allows(t)]
        if missing:
            subject = feature.title if feature else "This"
            raise PermissionDenied(
                f"{subject} needs {', '.join(missing)}, not allowed for {self.role} on {self.connection_name!r}."
            )


class Guarded:
    """A connector seen through an ``Access``: labelled methods are checked, unlabelled ones refused."""

    def __init__(self, connector: Connector, access: Access) -> None:
        self.connector = connector
        self.access = access

    def __getattr__(self, name: str) -> Any:
        member = getattr(self.connector, name)
        if name in LIFECYCLE or not callable(member):
            return member
        cls = type(self.connector)
        if called_by_name(cls, name):
            return self._by_name(member)
        t = tool_of(cls, name)
        if t is None:
            raise PermissionDenied(f"{name} is not a tool of {self.connector.manifest.title}.")

        async def checked(*args: Any, **kwargs: Any) -> Any:
            self.access.require(t)
            return await member(*args, **kwargs)

        return checked

    def _by_name(self, member: Any) -> Any:
        async def checked(name: str, *args: Any, **kwargs: Any) -> Any:
            offered = {t.name: t for t in await self.connector.tools()}
            t = offered.get(name)
            if t is None:
                raise NotFound(f"{self.connector.manifest.title} offers no tool named {name!r}.")
            self.access.require(t)
            return await member(name, *args, **kwargs)

        return checked
