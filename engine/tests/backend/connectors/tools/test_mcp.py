"""The built-in ``mcp-server`` kind lists, marks and calls a real MCP server's tools."""

import asyncio

import pytest

from invana.backend.access.roles import NOBODY
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.tools import Kind
from invana.backend.core.errors import SourceRefused, SourceUnavailable, ValidationFailed

McpConnector = connector_registry.get("mcp-server").connector()


def test_lists_marks_and_calls_the_tools(mcp_url: str, mcp_token: str) -> None:
    connector = McpConnector.from_values({"url": mcp_url, "token": mcp_token, "headers": '{"X-Team": "core"}'})

    async def run():
        return await connector.check(), await connector.tools(), await connector.call("find_flight", {"code": "BA1"})

    check, tools, result = asyncio.run(run())

    assert check.ok and check.version == "flights 1.0.0"
    assert {t.name: (t.kind, t.default_roles) for t in tools} == {
        "find_flight": (Kind.READ, NOBODY),  # an arbitrary server's marks are not trusted
        "cancel_flight": (Kind.DESTRUCTIVE, NOBODY),
    }
    assert not result.is_error
    assert next(c.data for c in result.content if c.type == "json") == {"code": "BA1", "from": "LHR", "to": "JFK"}


def test_a_refused_token_an_absent_server_and_an_internal_address(
    mcp_url: str, mcp_token: str, absent_url: str
) -> None:
    wrong = McpConnector.from_values({"url": mcp_url, "token": "wrong"})
    absent = McpConnector.from_values({"url": absent_url, "token": mcp_token})
    internal = McpConnector.from_values({"url": "http://169.254.169.254/mcp"})

    with pytest.raises(SourceRefused, match="401"):
        asyncio.run(wrong.tools())
    with pytest.raises(SourceUnavailable):
        asyncio.run(absent.tools())
    with pytest.raises(ValidationFailed, match="INVANA_EGRESS_ALLOW"):
        asyncio.run(internal.tools())
