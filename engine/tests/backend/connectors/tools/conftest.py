"""Fixtures for the built-in tool connectors: a real MCP server, and no app database.

These tests call services, never the engine's own tables, so ``empty_tables``
is replaced here: they do not create or empty the shared ``invana_test``
database. Loopback is allowed for the local servers they start.
"""

import socket
import threading
import time
from collections.abc import Iterator

import pytest
import uvicorn
from mcp.server.mcpserver import MCPServer
from mcp.types import ToolAnnotations

MCP_TOKEN = "test-token"


@pytest.fixture(autouse=True)
def empty_tables() -> None:
    """Touch no database: these tests reach only the servers they start."""


@pytest.fixture(autouse=True)
def egress_allows_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1,localhost")


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def mcp_token() -> str:
    return MCP_TOKEN


@pytest.fixture
def absent_url() -> str:
    """A local URL nothing listens on."""
    return f"http://127.0.0.1:{_free_port()}/mcp"


def _flights() -> MCPServer:
    server = MCPServer("flights", version="1.0.0")

    @server.tool(annotations=ToolAnnotations(read_only_hint=True), structured_output=True)
    def find_flight(code: str) -> dict[str, str]:
        """Find a flight by its code."""
        return {"code": code, "from": "LHR", "to": "JFK"}

    @server.tool(annotations=ToolAnnotations(destructive_hint=True))
    def cancel_flight(code: str) -> str:
        """Cancel a flight."""
        return f"cancelled {code}"

    return server


@pytest.fixture(scope="session")
def mcp_url() -> Iterator[str]:
    """A real MCP server over streamable HTTP that refuses requests without ``MCP_TOKEN``."""
    app = _flights().streamable_http_app(stateless_http=True, json_response=True)

    async def guarded(scope, receive, send) -> None:
        if scope["type"] == "http" and dict(scope["headers"]).get(b"authorization") != f"Bearer {MCP_TOKEN}".encode():
            await send({"type": "http.response.start", "status": 401, "headers": [(b"content-type", b"text/plain")]})
            await send({"type": "http.response.body", "body": b"unauthorized"})
            return
        await app(scope, receive, send)

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(guarded, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    while not server.started:
        time.sleep(0.05)
    yield f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(5)
