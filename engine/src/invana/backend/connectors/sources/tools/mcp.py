"""``McpConnector``: a remote MCP server's tools, over streamable HTTP; ``McpServerConnector``: the built-in kind.

Needs the ``mcp`` SDK. Invana is the client; it starts no server (no stdio). A
session is opened for each read and closed after it, so nothing is held between
requests. The base a third party's MCP package subclasses, changing only what
differs from a plain server::

    class GitHubSettings(McpSettings):
        url: str = Field(default="https://api.githubcopilot.com/mcp/", title="URL")

    class GitHubConnector(McpConnector):
        config: GitHubSettings

A connection signs in with OAuth (``oauth``; ``sign_in.py``): ``auth_headers``
sends the access token the pool's ``tokens`` gives as ``Authorization: Bearer``,
and a 401 renews it once and tries again. A connector without ``tokens`` is not
signed in and is refused. A preset whose server takes a key sets ``oauth = False``
and sends the key from its own ``auth_headers``. A tool's kind comes from the
server's marks; its default switch from ``default_on``: off for an arbitrary
server, every role for a read tool when a preset sets ``trust_marks``.

``McpServerConnector`` is the built-in ``mcp-server`` kind: any server, signed in
with OAuth or, with ``auth="key"``, with an API key it was given (a self-hosted
server), sent as ``Authorization: Bearer``. An HTTP
error status (a refused token) or a protocol error is ``SourceRefused``, with what
the server said; no answer is ``SourceUnavailable``.
"""

from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager, suppress
from dataclasses import replace
from typing import Any, ClassVar, Literal, Self

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, Implementation, PaginatedRequestParams, TextContent, ToolAnnotations
from pydantic import BaseModel, Field, SecretStr, model_validator

from invana.backend.connectors.sources.tools.base import ToolConnector, ToolContent, ToolResult
from invana.backend.connectors.sources.tools.egress import check_egress, guarded
from invana.backend.connectors.tools import Kind, Tool
from invana.backend.core.errors import InvanaError, SourceRefused, SourceUnavailable

TIMEOUT = 30.0  # seconds, for any one request
SHOWN_BODY = 500  # characters of a refusing answer kept in the error
CLIENT = Implementation(name="invana", version="0")
UNREACHABLE = (httpx2.TransportError, OSError, TimeoutError)


class McpSettings(BaseModel):
    """Where an MCP server is; it signs in with OAuth, so no token is typed."""

    url: str = Field(title="URL", description="The server's streamable HTTP endpoint, e.g. https://example.com/mcp")


class Unauthorized(SourceRefused):
    """The server answered 401: the access token was refused."""


def _leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


def _kind(marks: ToolAnnotations | None) -> tuple[Kind, bool]:
    """A tool's verb, and whether it warns it is destructive, from the server's marks.

    A read-only mark is ``read``; anything else is ``update``, as the server does not say whether it creates,
    changes or deletes. A destructive mark is kept as a warning.
    """
    if marks and marks.read_only_hint:
        return Kind.READ, False
    return Kind.UPDATE, bool(marks and marks.destructive_hint)


def _content(result: CallToolResult) -> list[ToolContent]:
    parts = [
        ToolContent(type="text", text=item.text)
        if isinstance(item, TextContent)
        else ToolContent(type="text", text=f"[{item.type} content not shown]")
        for item in result.content
    ]
    if result.structured_content is not None:
        parts.append(ToolContent(type="json", data=result.structured_content))
    return parts


class McpConnector(ToolConnector):
    """A remote MCP server, reached over streamable HTTP."""

    config: McpSettings
    oauth: ClassVar[bool] = True  # a preset whose server takes a key sets False
    trust_marks: ClassVar[bool] = False  # a preset trusts its server's read-only marks

    async def open(self) -> None:
        """Nothing to start: a session is opened per read."""

    async def close(self) -> None:
        """Nothing held between reads."""

    async def auth_headers(self) -> dict[str, str]:
        """The headers that sign in: the access token as ``Authorization: Bearer``; refused when not signed in."""
        if self.tokens is None:
            raise SourceRefused(f"{self.manifest.title} is not signed in; sign in on the connection's Settings.")
        return {"Authorization": f"Bearer {await self.tokens.token()}"}

    async def _run[T](self, work: Callable[[ClientSession, Implementation], Awaitable[T]]) -> T:
        """Run ``work`` in a session; after a 401, renew a signed-in connection's token once and run it again."""
        headers = await self.auth_headers()
        try:
            async with self.session(headers) as (session, server):
                return await work(session, server)
        except Unauthorized:
            if not (self.oauth and self.tokens):
                raise
            spent = headers["Authorization"].removeprefix("Bearer ")
            renewed = {"Authorization": f"Bearer {await self.tokens.refresh(spent)}"}
        async with self.session(renewed) as (session, server):
            return await work(session, server)

    @asynccontextmanager
    async def session(self, headers: dict[str, str]) -> AsyncIterator[tuple[ClientSession, Implementation]]:
        """An initialised MCP session sending ``headers``, and the server's name and version, closed on exit."""
        await check_egress(self.config.url)
        failures: list[tuple[httpx2.Response, str]] = []

        async def keep_failure(response: httpx2.Response) -> None:
            # Messages are POSTed; a server may answer 405 to the GET and DELETE around them, which refuses no call.
            if response.status_code >= 400 and response.request.method == "POST":
                said = ""
                with suppress(httpx2.RequestError):  # cut off or not decodable: the status still says it
                    await response.aread()
                    said = response.text.strip()[:SHOWN_BODY]
                failures.append((response, said))

        try:
            client = guarded(create_mcp_http_client(headers=headers, timeout=httpx2.Timeout(TIMEOUT)))
            client.event_hooks["response"].append(keep_failure)
            async with (
                client,
                streamable_http_client(self.config.url, http_client=client) as streams,
                ClientSession(streams[0], streams[1], read_timeout_seconds=TIMEOUT, client_info=CLIENT) as session,
            ):
                initialized = await session.initialize()
                yield session, initialized.server_info
        except Exception as error:
            mapped = self._source_error(error, failures)
            if mapped is error:
                raise
            raise mapped from error

    def _source_error(self, error: Exception, failures: list[tuple[httpx2.Response, str]]) -> Exception:
        """What an SDK failure means: unreachable, refused, or one of Invana's own errors passed through.

        ``failures`` are the messages answered with an error status, each with what its body said.
        """
        leaves = _leaves(error)
        title = self.manifest.title
        if own := next((leaf for leaf in leaves if isinstance(leaf, InvanaError)), None):
            return own
        if failures:
            response, said = failures[-1]
            refused = Unauthorized if response.status_code == 401 else SourceRefused
            status = f"{response.status_code} {response.reason_phrase}".strip()
            return refused(f"{title} answered {status}: {said}" if said else f"{title} answered {status}.")
        if unreachable := next((leaf for leaf in leaves if isinstance(leaf, UNREACHABLE)), None):
            return SourceUnavailable(f"{title} did not answer: {unreachable or type(unreachable).__name__}")
        if refused := next((leaf for leaf in leaves if isinstance(leaf, MCPError)), None):
            return SourceRefused(f"{title} refused the request: {refused}")
        return error

    def default_on(self, tool: Tool) -> bool:
        """Whether a tool starts on: a read tool when ``trust_marks``, else off."""
        return self.trust_marks and tool.kind is Kind.READ

    async def version(self) -> str | None:
        async def named(_: ClientSession, server: Implementation) -> str:
            return f"{server.name} {server.version}".strip()

        return await self._run(named)

    async def tools(self) -> list[Tool]:
        async def listed(session: ClientSession, _: Implementation) -> list[Tool]:
            found: list[Tool] = []
            cursor: str | None = None
            while True:
                page = await session.list_tools(params=PaginatedRequestParams(cursor=cursor) if cursor else None)
                for tool in page.tools:
                    marks = tool.annotations
                    kind, destructive = _kind(marks)
                    offered = Tool(
                        name=tool.name,
                        title=tool.title or (marks.title if marks else None) or tool.name,
                        description=tool.description or "",
                        kind=kind,
                        destructive=destructive,
                        input_schema=tool.input_schema,
                    )
                    found.append(replace(offered, default_on=self.default_on(offered)))
                cursor = page.next_cursor
                if not cursor:
                    return found

        return await self._run(listed)

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        async def called(session: ClientSession, _: Implementation) -> Any:
            return await session.call_tool(name, arguments)

        result = await self._run(called)
        if not isinstance(result, CallToolResult):
            raise SourceRefused(f"{self.manifest.title} asked for input Invana cannot give ({type(result).__name__}).")
        return ToolResult(content=_content(result), is_error=result.is_error)


class McpServerSettings(McpSettings):
    """Any MCP server, and how it signs in: OAuth, or an API key it was given."""

    auth: Literal["oauth", "key"] = Field(
        default="oauth", title="Sign-in", description="oauth signs in below; key sends the API key."
    )
    api_key: SecretStr | None = Field(
        default=None, title="API key", description="Sent as Authorization: Bearer; only with key."
    )

    @model_validator(mode="after")
    def _key_given(self) -> Self:
        if self.auth == "key" and not (self.api_key and self.api_key.get_secret_value()):
            raise ValueError("an API key is required when Sign-in is key")
        return self


class McpServerConnector(McpConnector):
    """The built-in ``mcp-server`` kind: any MCP server, signed in with OAuth or an API key."""

    config: McpServerSettings

    async def auth_headers(self) -> dict[str, str]:
        """The API key as ``Authorization: Bearer`` with ``auth="key"``; else the OAuth access token."""
        if self.config.api_key is not None and self.config.auth == "key":
            return {"Authorization": f"Bearer {self.config.api_key.get_secret_value()}"}
        return await super().auth_headers()
