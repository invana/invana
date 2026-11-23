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

Given a ``CallRecord``, the guard writes every call it lets through or refuses
to the access record as ``tool_called``: the connection, the tool, the World
(``within``), how long the source took and whether it answered ``ok``::

    graph = await pool.guarded(connection, principal, CallRecord(recorder, context))
    await graph.within(world.id).sample("Airport", 25, scope)   # recorded with the World
"""

import inspect
import time
import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from typing import Any

from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessAction, AccessContext, AccessRecorder
from invana.backend.access.roles import Role, allowed_roles
from invana.backend.connectors.base import Connector
from invana.backend.connectors.tools import Feature, Kind, Tool, called_by_name, current_feature, tool_of
from invana.backend.core.errors import InvanaError, NotFound, PermissionDenied

LIFECYCLE = frozenset(
    {"open", "close", "check", "stats", "version", "manifest", "config", "tools", "config_model", "from_values"}
)


@dataclass(frozen=True)
class CallRecord:
    """Where the guard writes the calls of one request."""

    recorder: AccessRecorder
    context: AccessContext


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

    def __init__(
        self,
        connector: Connector,
        access: Access,
        *,
        connection_id: uuid.UUID | None = None,
        principal: Principal | None = None,
        record: CallRecord | None = None,
        world_id: uuid.UUID | None = None,
    ) -> None:
        self.connector = connector
        self.access = access
        self.connection_id = connection_id
        self.principal = principal
        self.record = record
        self.world_id = world_id

    def within(self, world_id: uuid.UUID | None) -> Guarded:
        """The same connector, its calls recorded as made inside the World ``world_id``."""
        return Guarded(
            self.connector,
            self.access,
            connection_id=self.connection_id,
            principal=self.principal,
            record=self.record,
            world_id=world_id,
        )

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
            dataset = None
            if t.dataset_arg is not None:
                dataset = inspect.signature(member).bind(*args, **kwargs).arguments.get(t.dataset_arg)
            return await self._call(t, {"method": name}, member, *args, dataset=dataset, **kwargs)

        return checked

    def _by_name(self, member: Any) -> Any:
        async def checked(name: str, arguments: dict[str, Any], *args: Any, **kwargs: Any) -> Any:
            offered = {t.name: t for t in await self.connector.tools()}
            t = offered.get(name)
            if t is None:
                raise NotFound(f"{self.connector.manifest.title} offers no tool named {name!r}.")
            return await self._call(t, {"argument_keys": sorted(arguments)}, member, name, arguments, *args, **kwargs)

        return checked

    async def _call(
        self, t: Tool, detail: dict[str, Any], member: Any, *args: Any, dataset: str | None = None, **kwargs: Any
    ) -> Any:
        """Check ``t``, run the call, and record it, with the dataset it reads: refused, failed or settled."""
        try:
            self.access.require(t)
        except PermissionDenied as error:
            await self._record(t, {**detail, "why": error.detail}, dataset, status=error.status, refused=True)
            error.recorded = True
            raise
        started = time.perf_counter()
        try:
            result = await member(*args, **kwargs)
        except Exception as error:
            status = error.status if isinstance(error, InvanaError) else 500
            await self._record(t, detail, dataset, status=status, started=started, ok=False)
            raise
        await self._record(t, detail, dataset, status=200, started=started, ok=not getattr(result, "is_error", False))
        return result

    async def _record(
        self,
        t: Tool,
        detail: dict[str, Any],
        dataset: str | None,
        *,
        status: int,
        refused: bool = False,
        started: float | None = None,
        ok: bool | None = None,
    ) -> None:
        if self.record is None:
            return
        principal = self.principal
        await self.record.recorder.record(
            AccessAction.TOOL_CALLED,
            self.record.context,
            status=status,
            user_id=principal.user_id if principal else None,
            username=principal.username if principal else None,
            via=principal.via if principal else None,
            detail={"connection": self.access.connection_name, **detail},
            refused=refused,
            connection_id=self.connection_id,
            tool=t.name,
            dataset=dataset,
            world_id=self.world_id,
            duration_ms=round((time.perf_counter() - started) * 1000) if started is not None else None,
            ok=ok,
        )
