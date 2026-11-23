"""Fixtures for the built-in tool connectors: a real MCP server, and no app database.

These tests call services, never the engine's own tables, so ``empty_tables``
is replaced here: they do not create or empty the shared ``invana_test``
database. Loopback is allowed for the local servers they start.
"""

from collections.abc import Iterator

import pytest

from tests.mcp_server import MCP_TOKEN, free_port, start_mcp_server


@pytest.fixture(autouse=True)
def empty_tables() -> None:
    """Touch no database: these tests reach only the servers they start."""


@pytest.fixture(autouse=True)
def egress_allows_loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1,localhost")


@pytest.fixture
def mcp_token() -> str:
    return MCP_TOKEN


@pytest.fixture
def absent_url() -> str:
    """A local URL nothing listens on."""
    return f"http://127.0.0.1:{free_port()}/mcp"


@pytest.fixture(scope="session")
def mcp_url() -> Iterator[str]:
    """A real MCP server over streamable HTTP that refuses requests without the token."""
    url, stop = start_mcp_server()
    yield url
    stop()
