"""``McpConnector``: a remote MCP server's tools, over streamable HTTP.

Needs the ``mcp`` SDK. Invana is the client; it starts no server (no stdio). A
session is opened for each read and closed after it, so nothing is held between
requests. The base a third party's MCP package subclasses, changing only what
differs from a plain server::

    class GitHubSettings(McpSettings):
        url: str = Field(default="https://api.githubcopilot.com/mcp/", title="URL")

    class GitHubConnector(McpConnector):
        config: GitHubSettings

``auth_headers`` sends the token as ``Authorization: Bearer``. A tool's kind comes
from the server's marks; its default roles from ``default_roles``: none for an
arbitrary server, every role for a read tool when a preset sets ``trust_marks``. An HTTP error status (a refused
token) or a protocol error is ``SourceRefused``; no answer is ``SourceUnavailable``.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import replace
from typing import Any, ClassVar

import httpx2
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client
from mcp.shared.exceptions import MCPError
from mcp.types import CallToolResult, Implementation, PaginatedRequestParams, TextContent, ToolAnnotations
from pydantic import BaseModel, Field, SecretStr, field_validator

from invana.backend.access.roles import EVERYONE, NOBODY, Role
from invana.backend.connectors.sources.tools.base import ToolConnector, ToolContent, ToolResult, extra_headers
from invana.backend.connectors.sources.tools.egress import check_egress
from invana.backend.connectors.tools import Kind, Tool
from invana.backend.core.errors import InvanaError, SourceRefused, SourceUnavailable

TIMEOUT = 30.0  # seconds, for any one request
CLIENT = Implementation(name="invana", version="0")
UNREACHABLE = (httpx2.TransportError, OSError, TimeoutError)


class McpSettings(BaseModel):
    """Where an MCP server is, and what to send it."""

    url: str = Field(title="URL", description="The server's streamable HTTP endpoint, e.g. https://example.com/mcp")
    token: SecretStr | None = Field(default=None, title="Token", description="Sent as Authorization: Bearer.")
    headers: SecretStr | None = Field(
        default=None, title="Extra headers", description='A JSON object, e.g. {"X-Team": "core"}'
    )

    @field_validator("headers")
    @classmethod
    def _json_object(cls, value: SecretStr | None) -> SecretStr | None:
        extra_headers(value)
        return value


def _leaves(error: BaseException) -> list[BaseException]:
    if isinstance(error, BaseExceptionGroup):
        return [leaf for inner in error.exceptions for leaf in _leaves(inner)]
    return [error]


def _kind(marks: ToolAnnotations | None) -> Kind:
    """A tool's kind from the server's marks: destructive, read, or else a write."""
    if marks and marks.destructive_hint:
        return Kind.DESTRUCTIVE
    return Kind.READ if marks and marks.read_only_hint else Kind.WRITE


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
    trust_marks: ClassVar[bool] = False  # a preset trusts its server's read-only marks

    async def open(self) -> None:
        """Nothing to start: a session is opened per read."""

    async def close(self) -> None:
        """Nothing held between reads."""

    def auth_headers(self) -> dict[str, str]:
        """The headers that sign in; ``Authorization: Bearer <token>`` when a token is set."""
        token = self.config.token.get_secret_value() if self.config.token else ""
        return {"Authorization": f"Bearer {token}"} if token else {}

    def _headers(self) -> dict[str, str]:
        return {**extra_headers(self.config.headers), **self.auth_headers()}

    @asynccontextmanager
    async def session(self) -> AsyncIterator[tuple[ClientSession, Implementation]]:
        """An initialised MCP session and the server's name and version, closed on exit."""
        await check_egress(self.config.url)
        statuses: list[httpx2.Response] = []

        async def keep_failure(response: httpx2.Response) -> None:
            if response.status_code >= 400:
                statuses.append(response)

        try:
            client = create_mcp_http_client(headers=self._headers(), timeout=httpx2.Timeout(TIMEOUT))
            client.event_hooks["response"].append(keep_failure)
            async with (
                client,
                streamable_http_client(self.config.url, http_client=client) as streams,
                ClientSession(streams[0], streams[1], read_timeout_seconds=TIMEOUT, client_info=CLIENT) as session,
            ):
                initialized = await session.initialize()
                yield session, initialized.server_info
        except Exception as error:
            mapped = self._source_error(error, statuses)
            if mapped is error:
                raise
            raise mapped from error

    def _source_error(self, error: Exception, statuses: list[httpx2.Response]) -> Exception:
        """What an SDK failure means: unreachable, refused, or one of Invana's own errors passed through."""
        leaves = _leaves(error)
        title = self.manifest.title
        if own := next((leaf for leaf in leaves if isinstance(leaf, InvanaError)), None):
            return own
        if statuses:
            response = statuses[-1]
            return SourceRefused(f"{title} answered {response.status_code} {response.reason_phrase}.")
        if unreachable := next((leaf for leaf in leaves if isinstance(leaf, UNREACHABLE)), None):
            return SourceUnavailable(f"{title} did not answer: {unreachable or type(unreachable).__name__}")
        if refused := next((leaf for leaf in leaves if isinstance(leaf, MCPError)), None):
            return SourceRefused(f"{title} refused the request: {refused}")
        return error

    def default_roles(self, tool: Tool) -> frozenset[Role]:
        """The roles a tool starts with: every role for a read tool when ``trust_marks``, else none."""
        return EVERYONE if self.trust_marks and tool.kind is Kind.READ else NOBODY

    async def version(self) -> str | None:
        async with self.session() as (_, server):
            return f"{server.name} {server.version}".strip()

    async def tools(self) -> list[Tool]:
        found: list[Tool] = []
        async with self.session() as (session, _):
            cursor: str | None = None
            while True:
                page = await session.list_tools(params=PaginatedRequestParams(cursor=cursor) if cursor else None)
                for tool in page.tools:
                    marks = tool.annotations
                    offered = Tool(
                        name=tool.name,
                        title=tool.title or (marks.title if marks else None) or tool.name,
                        description=tool.description or "",
                        kind=_kind(marks),
                        input_schema=tool.input_schema,
                    )
                    found.append(replace(offered, default_roles=self.default_roles(offered)))
                cursor = page.next_cursor
                if not cursor:
                    return found

    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        async with self.session() as (session, _):
            result = await session.call_tool(name, arguments)
        if not isinstance(result, CallToolResult):
            raise SourceRefused(f"{self.manifest.title} asked for input Invana cannot give ({type(result).__name__}).")
        return ToolResult(content=_content(result), is_error=result.is_error)
