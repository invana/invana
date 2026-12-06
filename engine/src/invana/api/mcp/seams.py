"""Personal MCP's four seams, each with Invana's implementation; an extension replaces one in ``services``, never the
server::

    services.mcp_auth = MyOAuth()          # a request → the person and the agent, and the 401 challenge
    services.exposed_tools = MyCatalog()   # the run → the tools a client sees
    services.ask_handler = my_ask          # an ``ask`` from a client: return to run the call, raise to refuse it
    services.limits = MyQuotas()           # a tool call → allowed, or refused by raising

| Seam | Invana's |
|---|---|
| ``McpAuth`` | ``ApiKeys``: the API key in ``Authorization: Bearer inv_…`` and the agent it acts as |
| ``ExposedTools`` | ``ExposedOfSkills``: the agent's skills' tools marked ``exposed`` |
| ``AskHandler`` | ``refuse_ask``: refused ``access.tool_ask`` |
| ``Limits`` | ``PerMinute``: ``INVANA_MCP_CALLS_PER_MINUTE`` tool calls per key, past it ``mcp.rate_limited`` (429) |
"""

import uuid
from dataclasses import dataclass
from typing import ClassVar, Protocol

from fastapi import Request

from invana.backend.access.auth.api_key import KEY_PREFIX, live_key, principal_of
from invana.backend.access.auth.mcp_calls import take
from invana.backend.access.identity.models import Principal
from invana.backend.ai.tools.registry import REGISTRY, ToolRun, offered
from invana.backend.connectors.sources.llm.base import ToolSpec
from invana.backend.core.db import Database
from invana.backend.core.errors import InvanaError, PermissionDenied

WINDOW_SECONDS = 60


class McpNoAgent(PermissionDenied):
    """The credential acts as no agent, so there is no job to run a call under."""

    code = "mcp.no_agent"
    title = "No agent"


class McpRateLimited(InvanaError):
    """The credential made more tool calls this minute than it may."""

    status = 429
    code = "mcp.rate_limited"
    title = "Too many calls"
    headers: ClassVar[dict[str, str]] = {"Retry-After": str(WINDOW_SECONDS)}


@dataclass(frozen=True)
class Caller:
    """Who an MCP request signs in as: the person, the agent whose job its calls run under (None: none, refused
    ``mcp.no_agent``), and the credential's id, which ``Limits`` counts by."""

    principal: Principal
    agent_id: uuid.UUID | None
    credential: str


class McpAuth(Protocol):
    """A request → the person and the agent; an unsigned request is answered 401 with ``challenge``."""

    async def caller(self, request: Request) -> Caller | None:
        """Who ``request`` signs in as; None when it does not prove anyone."""
        ...

    def challenge(self, request: Request) -> str:
        """The ``WWW-Authenticate`` value a 401 answers with (an OAuth server names its resource metadata here)."""
        ...


class ExposedTools(Protocol):
    """The run → the tools a client sees and may call."""

    def tools(self, run: ToolRun) -> dict[str, ToolSpec]:
        """The tools ``run``'s client sees, by name."""
        ...


class Limits(Protocol):
    """A tool call → allowed, or refused by raising; asked for each ``tools/call``, before the call's own checks."""

    async def allow(self, caller: Caller) -> None:
        """Return when ``caller`` may make this tool call; raise an ``InvanaError`` when not."""
        ...


class ApiKeys:
    """Invana's ``McpAuth``: the person's API key, and the agent it acts as (``api_keys.agent_id``)."""

    def __init__(self, database: Database) -> None:
        self.database = database

    async def caller(self, request: Request) -> Caller | None:
        """The key's person and agent; None for no key, or a wrong, revoked or expired one."""
        scheme, _, credential = request.headers.get("authorization", "").partition(" ")
        if scheme.lower() != "bearer" or not credential.startswith(KEY_PREFIX):
            return None
        async with self.database.session() as session:
            found = await live_key(session, credential)
        if found is None:
            return None
        key, user = found
        return Caller(principal_of(user), key.agent_id, str(key.id))

    def challenge(self, request: Request) -> str:
        """A bearer API key."""
        return 'Bearer realm="invana"'


class ExposedOfSkills:
    """Invana's ``ExposedTools``: the tools of the agent's skills marked ``exposed``, as the run is offered them."""

    def tools(self, run: ToolRun) -> dict[str, ToolSpec]:
        """The run's offered tools that an outside client may call."""
        return {name: spec for name, spec in offered(run).items() if REGISTRY[name].exposed}


class PerMinute:
    """Invana's ``Limits``: at most ``calls`` tool calls per credential in any minute, counted in PostgreSQL
    (``mcp_calls``), so every engine process shares the count."""

    def __init__(self, database: Database, calls: int) -> None:
        self.database = database
        self.calls = calls

    async def allow(self, caller: Caller) -> None:
        """Count the call, or refuse it ``mcp.rate_limited`` when the minute's are spent."""
        async with self.database.session() as session:
            counted = await take(session, caller.credential, calls=self.calls, window_seconds=WINDOW_SECONDS)
        if not counted:
            raise McpRateLimited(f"At most {self.calls} calls a minute; try again in a minute.")
