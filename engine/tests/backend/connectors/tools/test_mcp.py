"""The built-in ``mcp-server`` kind lists, marks and calls a real MCP server's tools, signed in with OAuth or a key."""

import asyncio
import threading
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx2
import pydantic
import pytest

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
    assert {t.name: (t.kind, t.destructive, t.default_on) for t in tools} == {
        "find_flight": (Kind.READ, False, False),  # an arbitrary server's marks are not trusted
        "cancel_flight": (Kind.UPDATE, True, False),  # destructive: a warning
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


@pytest.fixture
def over_quota() -> Iterator[str]:
    """A server that turns every request away with a reason in plain text."""

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            self.rfile.read(int(self.headers["Content-Length"]))
            body = b"Your plan has no calls left this month."
            self.send_response(403)
            self.send_header("Content-Type", "text/plain")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_: object) -> None:
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}/mcp"
    server.shutdown()


def test_a_refusal_shows_the_status_and_what_the_server_said(mcp_server: McpTestServer, over_quota: str) -> None:
    said = httpx2.post(mcp_server.url, json={}, headers={"Authorization": "Bearer wrong"}).json()["error_description"]
    wrong = McpConnector.from_values({"url": mcp_server.url, "auth": "key", "api_key": "wrong"})
    spent = McpConnector.from_values({"url": over_quota, "auth": "key", "api_key": "any"})

    with pytest.raises(SourceRefused) as refused_key:
        asyncio.run(wrong.call("find_flight", {"code": "BA1"}))
    with pytest.raises(SourceRefused) as refused_call:
        asyncio.run(spent.call("find_flight", {"code": "BA1"}))

    assert "401" in str(refused_key.value) and said in str(refused_key.value)
    assert "403" in str(refused_call.value) and "Your plan has no calls left this month." in str(refused_call.value)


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
