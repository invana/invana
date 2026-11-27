"""A connection's tools: whether each is on, what it covers and uses it, and recording each call.

Runs against a real MCP server the test starts (``tests/mcp_server.py``) and Neo4j from the compose ``test`` profile.
"""

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient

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


def _connect(client: TestClient, owner: dict[str, str], url: str) -> str:
    pending = sign_in(client, owner, {"kind": "mcp-server", "url": url})
    body = {"name": "flights", "kind": "mcp-server", "config": {"url": url}, "oauth_pending_id": pending}
    return f"/api/connections/{client.post('/api/connections', json=body, headers=owner).json()['id']}/tools"


def _switches(listed: list[dict[str, Any]]) -> dict[str, bool]:
    return {t["name"]: t["on"] for t in listed}


def test_a_tool_is_called_once_it_is_switched_on_and_the_call_is_recorded_without_its_values(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    other = _bearer(client, add_user("ada"))
    tools = _connect(client, owner, flights)

    listed = client.get(tools, headers=owner).json()["tools"]
    refused = client.post(f"{tools}/find_flight/call", json={"code": "BA1"}, headers=owner)
    by_other = client.patch(tools, json={"access": {"find_flight": True}}, headers=other)
    changed = client.patch(tools, json={"access": {"find_flight": True}}, headers=owner).json()["changed"]
    called = client.post(f"{tools}/find_flight/call", json={"code": "BA1"}, headers=owner)
    calls = client.get("/api/access/tool-calls", headers=owner).json()["calls"]

    assert _switches(listed) == {"find_flight": False, "cancel_flight": False}  # an arbitrary server: off by default
    assert (refused.status_code, by_other.status_code, called.status_code) == (403, 404, 200)
    assert {(c["tool"], c["outcome"]) for c in calls} >= {("find_flight", "ok"), ("find_flight", "refused")}
    assert "BA1" not in str(calls)
    assert changed["by"] == "grace"


def test_a_destructive_tool_is_switched_like_any_other_and_switches_return_to_their_defaults(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    tools = _connect(client, owner, flights)

    unknown = client.patch(tools, json={"access": {"nosuch": True}}, headers=owner)
    switched = client.patch(tools, json={"access": {"cancel_flight": True}}, headers=owner).json()["tools"]
    called = client.post(f"{tools}/cancel_flight/call", json={"code": "BA1"}, headers=owner)
    reset = client.patch(tools, json={"access": None}, headers=owner).json()["tools"]

    assert unknown.status_code == 422
    assert next(t for t in switched if t["name"] == "cancel_flight")["destructive"] is True
    assert _switches(switched)["cancel_flight"] is True
    assert called.status_code == 200
    assert all(t["defaults"] for t in reset) and _switches(reset)["cancel_flight"] is False


def test_a_graph_lists_its_tools_with_what_each_covers_and_the_features_using_it(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner)

    tools = client.get(f"/api/connections/{created.json()['id']}/tools", headers=owner).json()
    listed = {t["name"]: t for t in tools["tools"]}
    schema = listed["read_schema"]
    drift = next(u for u in schema["used_by"] if u["feature"] == "drift")

    assert _switches(list(listed.values()))["profile_data"] is True and listed["read_schema"]["on"] is True
    assert schema["covers"] == [
        {"method": "schema", "summary": "Every node label and relationship type, with counts and property keys."}
    ]
    assert sorted(drift["also_needs"]) == ["list_indexes", "profile_data"]
