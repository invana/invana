"""A connection's tools: who may call each, what it covers and uses it, and recording each call.

Runs against a real MCP server the test starts (``tests/mcp_server.py``) and Neo4j from the compose ``test`` profile.
"""

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

from invana.backend.access.roles import Role
from tests.api.sign_in import sign_in
from tests.api.test_connections import NEO4J, _bearer
from tests.conftest import Account
from tests.mcp_server import start_mcp_server


@pytest.fixture
def flights(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    server = start_mcp_server()
    yield server.url
    server.stop()


def _connect(client: TestClient, admin: dict[str, str], url: str) -> str:
    pending = sign_in(client, admin, {"kind": "mcp-server", "url": url})
    body = {"name": "flights", "kind": "mcp-server", "config": {"url": url}, "oauth_pending_id": pending}
    return f"/api/connections/{client.post('/api/connections', json=body, headers=admin).json()['id']}/tools"


def _roles(listed: list[dict[str, Any]]) -> dict[str, list[str]]:
    return {t["name"]: sorted(r for r, on in t["roles"].items() if on) for t in listed}


def test_an_analyst_calls_a_tool_once_their_role_is_switched_on_and_the_call_is_recorded_without_its_values(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    tools = _connect(client, admin, flights)

    listed = client.get(tools, headers=analyst).json()["tools"]
    refused = client.post(f"{tools}/find_flight/call", json={"code": "BA1"}, headers=analyst)
    by_analyst = client.patch(tools, json={"access": {"find_flight": ["analyst"]}}, headers=analyst)
    changed = client.patch(tools, json={"access": {"find_flight": ["analyst"]}}, headers=admin).json()["changed"]
    called = client.post(f"{tools}/find_flight/call", json={"code": "BA1"}, headers=analyst)
    events = client.get("/api/access/events", params={"action": "tool_called"}, headers=admin).json()["events"]

    assert _roles(listed) == {"find_flight": [], "cancel_flight": []}  # an arbitrary server: no role by default
    assert (refused.status_code, by_analyst.status_code, called.status_code) == (403, 403, 200)
    allowed, denied = events  # newest first
    assert (allowed["outcome"], allowed["tool"], allowed["ok"]) == ("allowed", "find_flight", True)
    assert allowed["detail"] == {"connection": "flights", "argument_keys": ["code"]}
    assert (denied["outcome"], denied["status"], denied["ok"], denied["duration_ms"]) == ("denied", 403, None, None)
    assert "BA1" not in str(events)
    assert changed["by"] == "grace"


def test_a_destructive_tool_is_switched_like_any_other_and_switches_return_to_their_defaults(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    analyst = _bearer(client, add_user("ada"))
    tools = _connect(client, admin, flights)

    unknown = client.patch(tools, json={"access": {"nosuch": ["admin"]}}, headers=admin)
    switched = client.patch(tools, json={"access": {"cancel_flight": ["analyst", "admin"]}}, headers=admin).json()[
        "tools"
    ]
    by_analyst = client.post(f"{tools}/cancel_flight/call", json={"code": "BA1"}, headers=analyst)
    by_admin = client.post(f"{tools}/cancel_flight/call", json={"code": "BA1"}, headers=admin)
    reset = client.patch(tools, json={"access": None}, headers=admin).json()["tools"]

    assert unknown.status_code == 422
    assert next(t for t in switched if t["name"] == "cancel_flight")["destructive"] is True
    assert _roles(switched)["cancel_flight"] == ["admin", "analyst"]
    assert (by_analyst.status_code, by_admin.status_code) == (200, 200)
    assert all(t["defaults"] for t in reset) and _roles(reset)["cancel_flight"] == []


def test_a_graph_lists_its_tools_with_what_each_covers_and_the_features_using_it(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=admin)

    tools = client.get(f"/api/connections/{created.json()['id']}/tools", headers=admin).json()
    listed = {t["name"]: t for t in tools["tools"]}
    schema = listed["read_schema"]
    drift = next(u for u in schema["used_by"] if u["feature"] == "drift")

    assert _roles(list(listed.values()))["profile_data"] == ["admin", "modeller"]
    assert schema["covers"] == [
        {"method": "schema", "summary": "Every node label and relationship type, with counts and property keys."}
    ]
    assert sorted(drift["also_needs"]) == ["list_indexes", "profile_data"]
