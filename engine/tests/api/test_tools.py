"""Listing, allowing and calling a tool connection's tools, and recording each call.

Runs against a real MCP server the test starts (``tests/mcp_server.py``).
"""

from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient

from invana.backend.access.identity.models import Role
from tests.api.test_connections import _bearer
from tests.conftest import Account
from tests.mcp_server import MCP_TOKEN, start_mcp_server


@pytest.fixture
def flights(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    url, stop = start_mcp_server()
    yield url
    stop()


def _connect(client: TestClient, admin: dict[str, str], url: str) -> str:
    body = {"name": "flights", "kind": "mcp-server", "config": {"url": url, "token": MCP_TOKEN}}
    return f"/api/connections/{client.post('/api/connections', json=body, headers=admin).json()['id']}/tools"


def test_read_tools_are_allowed_by_default_and_a_call_is_recorded_without_its_values(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    tools = _connect(client, admin, flights)

    listed = client.get(tools, headers=admin).json()
    called = client.post(f"{tools}/find_flight/call", json={"code": "BA1"}, headers=admin)
    [event] = client.get("/api/access/events", params={"action": "tool_called"}, headers=admin).json()["events"]

    assert listed["defaults"] is True
    assert {t["name"]: t["allowed"] for t in listed["tools"]} == {"find_flight": True, "cancel_flight": False}
    assert called.status_code == 200 and called.json()["is_error"] is False
    assert event["detail"] == {"connection": "flights", "tool": "find_flight", "argument_keys": ["code"], "ok": True}
    assert "BA1" not in str(event)


def test_a_tool_not_allowed_is_refused_until_an_admin_allows_it(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    member = _bearer(client, add_user("ada"))
    tools = _connect(client, admin, flights)

    refused = client.post(f"{tools}/cancel_flight/call", json={"code": "BA1"}, headers=admin)
    by_member = client.patch(tools, json={"allowed": ["cancel_flight"]}, headers=member)
    unknown = client.patch(tools, json={"allowed": ["nosuch"]}, headers=admin)
    allowed = client.patch(tools, json={"allowed": ["cancel_flight"]}, headers=admin).json()
    called = client.post(f"{tools}/cancel_flight/call", json={"code": "BA1"}, headers=admin)

    assert (refused.status_code, by_member.status_code, unknown.status_code) == (403, 403, 422)
    assert allowed["defaults"] is False
    assert {t["name"]: t["allowed"] for t in allowed["tools"]} == {"find_flight": False, "cancel_flight": True}
    assert called.status_code == 200
