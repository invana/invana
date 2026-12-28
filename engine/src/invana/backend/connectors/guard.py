"""The guard: the only way a request reaches a connector.

``ConnectorPool.guarded(connection, principal)`` wraps the open connector in a
``Guarded`` holding an ``Access``: the connection's tool and LLM switches. The
connection must be the caller's own. Each call through it is checked before it runs::

    graph = await pool.guarded(connection, principal)
    await graph.schema()            # read_schema: on, or PermissionDenied
    await graph.run("MATCH ...")    # no tool: PermissionDenied

Calls a connector makes on itself go to the real object and are not checked
again. A feature checks all
its tools before it starts (``require_all``), and while it runs a tool it did
not declare is refused with ``UndeclaredTool``. A ``per_run`` tool is declared
but checked only when the run asks for it, before it is called::

    graph.require(CREATE_RECORDS, UPDATE_RECORDS)   # PermissionDenied naming each, or granted for this run

A tool naming an LLM (``generate``) is also checked against that LLM's own
switches (``connections.llm_access``): it must be in use.

A method that streams (an async generator: ``iter_rows``, ``read_file``) is
checked when the caller starts reading, and recorded once it ends, however it
ends::

    async for batch in files.iter_rows("airports.csv"):   # read_rows, checked before the first batch

A call by name (``by_name``) takes ``before``, run between the check and the call,
for what may be written only of a call that is let through::

    await app.call("find_flight", {"code": "BA1"}, before=write_it)   # refused: write_it never runs

Given a ``CallRecord``, the guard writes every call it lets through or refuses
to the access record as ``tool_called``: the connection, the tool, the World
(``within``), the dataset or LLM it named, how long the source took, whether it
answered ``ok``, and an LLM's tokens::

    graph = await pool.guarded(connection, principal, CallRecord(recorder, context))
    await graph.within(world.id).sample("Airport", 25, scope)   # recorded with the World

A tool called by its name (an app's ``call``) is recorded with its arguments'
names, never their values: of a failure only its kind is kept, as the app's own
words can repeat what it was sent. The caller still gets those words.
"""

import inspect
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterable
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any

from invana.backend.access.identity.models import Principal
from invana.backend.access.record.recorder import AccessAction, AccessContext, AccessRecorder
from invana.backend.connectors.base import Connector
from invana.backend.connectors.tools import Feature, Tool, called_by_name, current_feature, granted, tool_of
from invana.backend.core.errors import InvanaError, NotFound, PermissionDenied

LIFECYCLE = frozenset(
    {"open", "close", "check", "stats", "version", "manifest", "config", "tools", "config_model", "from_values"}
)


@dataclass(frozen=True)
class CallRecord:
    """Where the guard writes the calls of one request."""

    recorder: AccessRecorder
    context: AccessContext


@dataclass(frozen=True)
class Conversation:
    """The assistant conversation, turn and tool step a call is made in; ``step_n`` is null for an LLM's own step."""

    session_id: uuid.UUID
    turn_n: int
    step_n: int | None = None


in_conversation: ContextVar[Conversation | None] = ContextVar("in_conversation", default=None)


def _why(error: BaseException) -> str:
    """What a failed call says, for its record."""
    return f"{error.code}: {error.detail}" if isinstance(error, InvanaError) else f"{type(error).__name__}: {error}"


def _what_failed(error: BaseException) -> str:
    """The kind of a failure without its message, which can repeat the values the call was sent."""
    return f"{error.code}: {error.title}" if isinstance(error, InvanaError) else type(error).__name__


class UndeclaredTool(RuntimeError):
    """A feature called a tool it does not declare: a programming error its tests catch."""


class Access:
    """One connection's tool and LLM switches, which its owner keeps."""

    def __init__(
        self,
        connection_name: str,
        stored: dict[str, bool] | None,
        llm_access: dict[str, dict[str, Any]] | None = None,
        connection_id: uuid.UUID | None = None,
    ) -> None:
        self.connection_name = connection_name
        self.connection_id = connection_id
        self.stored = stored or {}
        self.llm_access = llm_access or {}

    def _off(self, detail: str, switch: str, tab: str = "tools") -> PermissionDenied:
        """A refusal for a switch that is off, naming the connection, its tab (``tools`` · ``llms``) and the switch, so
        a page can open it."""
        error = PermissionDenied(detail)
        if self.connection_id is not None:
            error.extra = {"connection_id": str(self.connection_id), "tab": tab, "switch": switch}
        return error

    def require_llm(self, llm: str) -> None:
        """Refuse an LLM that is not in use here."""
        switches = self.llm_access.get(llm)
        if not switches or not switches.get("in_use"):
            raise self._off(f"{llm} is not in use on {self.connection_name!r}; switch it on first.", llm, "llms")

    def allows(self, t: Tool) -> bool:
        """Whether ``t`` is on here: its stored switch, else its default."""
        return self.stored.get(t.name, t.default_on)

    def require(self, t: Tool) -> None:
        """Refuse a call to ``t`` that is off, or one the running feature did not declare."""
        if not self.allows(t):
            raise self._off(f"{t.title} is off on {self.connection_name!r}.", t.name)
        running = current_feature.get()
        if running is not None and t not in running.needs and t not in granted.get():
            asked = "without asking for it first" if t in running.per_run else "without declaring it"
            raise UndeclaredTool(f"{running.title} called {t.title} {asked}.")

    def require_all(self, tools: Iterable[Tool], feature: Feature | None = None) -> None:
        """Refuse at once, naming every missing tool, before anything runs."""
        missing = [t for t in tools if not self.allows(t)]
        if missing:
            subject = feature.title if feature else "This"
            titles = ", ".join(t.title for t in missing)
            raise self._off(f"{subject} needs {titles}, switched off on {self.connection_name!r}.", missing[0].name)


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

    def require(self, *tools: Tool) -> None:
        """Grant the running feature's ``per_run`` tools for this run, or refuse at once, naming each one lacking.

        Called as soon as the run knows which it will call, before it changes anything. A tool the feature
        did not declare ``per_run`` is ``UndeclaredTool``.
        """
        running = current_feature.get()
        if running is None:
            raise UndeclaredTool("require() is for a running feature's per_run tools.")
        stray = [t.title for t in tools if t not in running.per_run]
        if stray:
            raise UndeclaredTool(f"{running.title} asked for {', '.join(stray)} without declaring it per run.")
        self.access.require_all(tools, feature=running)
        granted.set(granted.get() | frozenset(tools))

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

        def named(*args: Any, **kwargs: Any) -> dict[str, str | None]:
            bound = inspect.signature(member).bind(*args, **kwargs).arguments
            return {
                "dataset": bound.get(t.dataset_arg) if t.dataset_arg else None,
                "llm": bound.get(t.llm_arg) if t.llm_arg else None,
            }

        if inspect.isasyncgenfunction(member):

            async def streamed(*args: Any, **kwargs: Any) -> AsyncIterator[Any]:
                found = named(*args, **kwargs)
                await self._check(t, {"method": name}, found)
                started, failed = time.perf_counter(), None
                try:
                    async for item in member(*args, **kwargs):
                        yield item
                except Exception as error:
                    failed = error
                    raise
                finally:
                    status = 200 if failed is None else failed.status if isinstance(failed, InvanaError) else 500
                    await self._record(
                        t,
                        {"method": name},
                        found,
                        status=status,
                        started=started,
                        ok=failed is None,
                        error=_why(failed) if failed else None,
                    )

            return streamed

        async def checked(*args: Any, **kwargs: Any) -> Any:
            return await self._call(t, {"method": name}, named(*args, **kwargs), _why, None, member, *args, **kwargs)

        return checked

    def _by_name(self, member: Any) -> Any:
        async def checked(
            name: str,
            arguments: dict[str, Any],
            *args: Any,
            before: Callable[[], Awaitable[None]] | None = None,
            **kwargs: Any,
        ) -> Any:
            offered = {t.name: t for t in await self.connector.tools()}
            t = offered.get(name)
            if t is None:
                raise NotFound(f"{self.connector.manifest.title} offers no tool named {name!r}.")
            return await self._call(
                t,
                {"argument_keys": sorted(arguments)},
                {},
                _what_failed,
                before,
                member,
                name,
                arguments,
                *args,
                **kwargs,
            )

        return checked

    async def _call(
        self,
        t: Tool,
        detail: dict[str, Any],
        named: dict[str, str | None],
        why: Callable[[BaseException], str],
        before: Callable[[], Awaitable[None]] | None,
        member: Any,
        /,
        *args: Any,
        **kwargs: Any,
    ) -> Any:
        """Check ``t`` (and the LLM it names), run the call, and record it with what it named; ``why`` says what is
        recorded of a failure. ``before`` runs once the check has let the call through and before it is made; what it
        raises stops the call. Its own parameters are positional only: ``kwargs`` are the connector's, which may use the
        same names."""
        await self._check(t, detail, named)
        if before is not None:
            await before()
        started = time.perf_counter()
        try:
            result = await member(*args, **kwargs)
        except Exception as error:
            status = error.status if isinstance(error, InvanaError) else 500
            await self._record(t, detail, named, status=status, started=started, ok=False, error=why(error))
            raise
        await self._record(
            t,
            detail,
            named,
            status=200,
            started=started,
            ok=not getattr(result, "is_error", False),
            tokens=(getattr(result, "tokens_in", None), getattr(result, "tokens_out", None)),
        )
        return result

    async def _check(self, t: Tool, detail: dict[str, Any], named: dict[str, str | None]) -> None:
        """Refuse ``t`` (or the LLM it names) when the caller may not call it, recording the refusal."""
        rule = {"kind": "tool_switch", "name": t.name}
        try:
            self.access.require(t)
            if named.get("llm") is not None:
                rule = {"kind": "llm_access", "name": str(named["llm"])}
                self.access.require_llm(str(named["llm"]))
        except PermissionDenied as error:
            await self._record(
                t,
                {**detail, "why": error.detail, "rule": rule},
                named,
                status=error.status,
                refused=True,
                error=error.detail,
            )
            error.recorded = True
            raise

    async def _record(
        self,
        t: Tool,
        detail: dict[str, Any],
        named: dict[str, str | None],
        *,
        status: int,
        refused: bool = False,
        started: float | None = None,
        ok: bool | None = None,
        tokens: tuple[int | None, int | None] = (None, None),
        error: str | None = None,
    ) -> None:
        if self.record is None:
            return
        principal = self.principal
        conversation = in_conversation.get()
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
            dataset=named.get("dataset"),
            llm=named.get("llm"),
            world_id=self.world_id,
            duration_ms=round((time.perf_counter() - started) * 1000) if started is not None else None,
            ok=ok,
            tokens_in=tokens[0],
            tokens_out=tokens[1],
            error=error,
            session_id=conversation.session_id if conversation else None,
            turn_n=conversation.turn_n if conversation else None,
            step_n=conversation.step_n if conversation else None,
        )
