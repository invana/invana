"""The built-in ``mcp-server`` kind lists, marks and calls a real MCP server's tools, signed in with OAuth or a key."""

import asyncio

import pydantic
import pytest

from invana.backend.access.roles import NOBODY
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.tools.sign_in import StaticTokens
from invana.backend.connectors.tools import Kind
from invana.backend.core.errors import SourceRefused, SourceUnavailable, ValidationFailed
from tests.mcp_server import McpTestServer

McpConnector = connector_registry.get("mcp-server").connector()


def _signed_in(url: str, token: str) -> McpConnector:
    connector = McpConnector.from_values({"url": url})
    connector.tokens = StaticTokens(token)
    return connector


def test_lists_marks_and_calls_the_tools(mcp_server: McpTestServer) -> None:
    assert mcp_server.approver is not None
    connector = _signed_in(mcp_server.url, mcp_server.approver.mint())

    async def run():
        return await connector.check(), await connector.tools(), await connector.call("find_flight", {"code": "BA1"})

    check, tools, result = asyncio.run(run())

    assert check.ok and check.version == "flights 1.0.0"
    assert {t.name: (t.kind, t.destructive, t.default_roles) for t in tools} == {
        "find_flight": (Kind.READ, False, NOBODY),  # an arbitrary server's marks are not trusted
        "cancel_flight": (Kind.UPDATE, True, NOBODY),  # destructive: a warning
    }
    assert not result.is_error
    assert next(c.data for c in result.content if c.type == "json") == {"code": "BA1", "from": "LHR", "to": "JFK"}


def test_not_signed_in_a_refused_token_an_absent_server_and_an_internal_address(
    mcp_server: McpTestServer, absent_url: str
) -> None:
    unsigned = McpConnector.from_values({"url": mcp_server.url})
    wrong = _signed_in(mcp_server.url, "wrong")
    absent = _signed_in(absent_url, "any")
    internal = _signed_in("http://169.254.169.254/mcp", "any")

    with pytest.raises(SourceRefused, match="not signed in"):
        asyncio.run(unsigned.tools())
    with pytest.raises(SourceRefused, match="sign in again"):  # a 401, and nothing renews a static token
        asyncio.run(wrong.tools())
    with pytest.raises(SourceUnavailable):
        asyncio.run(absent.tools())
    with pytest.raises(ValidationFailed, match="INVANA_EGRESS_ALLOW"):
        asyncio.run(internal.tools())


def test_a_key_lists_the_tools_without_signing_in(mcp_server: McpTestServer) -> None:
    assert mcp_server.approver is not None
    connector = McpConnector.from_values({"url": mcp_server.url, "auth": "key", "api_key": mcp_server.approver.mint()})

    assert {t.name for t in asyncio.run(connector.tools())} == {"find_flight", "cancel_flight"}


def test_a_wrong_key_is_refused_and_key_without_one_is_invalid(mcp_server: McpTestServer) -> None:
    wrong = McpConnector.from_values({"url": mcp_server.url, "auth": "key", "api_key": "wrong"})

    with pytest.raises(SourceRefused, match="401"):  # a key is never renewed
        asyncio.run(wrong.tools())
    with pytest.raises(pydantic.ValidationError, match="API key is required"):
        McpConnector.from_values({"url": mcp_server.url, "auth": "key"})
