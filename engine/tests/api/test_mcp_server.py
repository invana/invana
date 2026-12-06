"""Personal MCP: ``/mcp`` is off by default; a client signs in with an API key acting as one of the person's agents,
sees only the agent's exposed tools, and each call runs under the agent's job, as a step of the session's run.

Runs against the test Postgres; the ``find_records`` test reads the test Neo4j's two airports.
"""

from collections.abc import Callable, Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from httpx2 import Response

from invana.api.app import create_app
from invana.backend.core.config import Settings
from tests.api.test_assistant import NEO4J, airports  # noqa: F401 - the fixture
from tests.api.test_connections import _bearer
from tests.conftest import Account

EXPOSED = ["list_graphs", "read_global_model", "read_model", "read_type", "find_records"]


@pytest.fixture
def mcp(settings: Settings) -> Iterator[TestClient]:
    """The app with Personal MCP on."""
    with TestClient(create_app(settings.model_copy(update={"mcp_enabled": True}))) as client:
        yield client


def _agent(client: TestClient, owner: dict[str, str], skills: list[str], policy: dict[str, Any] | None) -> str:
    """An agent of ``skills`` with ``policy`` as its job (None: none); its id."""
    agent = client.post("/api/agents", json={"name": "Reader", "skills": skills}, headers=owner).json()["id"]
    if policy is not None:
        job = client.post("/api/policies", json=policy, headers=owner).json()["id"]
        client.post(f"/api/policies/{job}/attachments", json={"agent_id": agent}, headers=owner)
    return agent


def _key(client: TestClient, owner: dict[str, str], agent: str | None) -> dict[str, Any]:
    return client.post("/api/auth/api-keys", json={"name": "desktop", "agent_id": agent}, headers=owner).json()


def _rpc(
    client: TestClient, key: str, method: str, params: dict[str, Any] | None = None, session: str | None = None
) -> Response:
    headers = {"Authorization": f"Bearer {key}"} | ({"Mcp-Session-Id": session} if session else {})
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    return client.post("/mcp", json=body, headers=headers)


def _start(client: TestClient, key: str) -> str:
    started = _rpc(client, key, "initialize", {"protocolVersion": "2025-06-18", "clientInfo": {"name": "Desktop"}})
    assert started.status_code == 200, started.text
    return started.headers["Mcp-Session-Id"]


def _call(client: TestClient, key: str, session: str, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    return _rpc(client, key, "tools/call", {"name": name, "arguments": arguments}, session).json()["result"]


def test_off_by_default_mcp_is_not_found(client: TestClient) -> None:
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"}).status_code == 404


@pytest.mark.usefixtures("airports")
def test_a_key_acting_as_an_agent_lists_its_exposed_tools_and_finds_records_at_its_jobs_levels_as_a_run_step(
    mcp: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(mcp, add_user("grace", admin=True))
    db = mcp.post("/api/connections", json={"name": "db", "kind": "neo4j", "config": NEO4J}, headers=owner).json()
    mcp.post("/api/graphs", json={"name": "airways", "connection_id": db["id"]}, headers=owner)
    mcp.post("/api/graphs/airways/models/draft-from-data", json={"name": "Air", "labels": ["airport"]}, headers=owner)
    assert mcp.post("/api/graphs/airways/models/Air/publish", json={"note": "t"}, headers=owner).status_code == 200
    job = {
        "name": "Names masked",
        "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}],
        "fields": [{"graph": "airways", "target": "Air.airport.name", "level": "masked"}],
    }
    key = _key(mcp, owner, _agent(mcp, owner, ["graph.read", "boards", "model.propose"], job))["key"]
    session = _start(mcp, key)

    listed = _rpc(mcp, key, "tools/list", session=session).json()["result"]["tools"]
    board = _call(mcp, key, session, "create_board", {"title": "x"})
    found = _call(mcp, key, session, "find_records", {"graph": "airways", "model": "Air", "type": "airport"})
    runs = mcp.get("/api/agents/runs", params={"source": "mcp"}, headers=owner).json()["runs"]
    run = mcp.get(f"/api/agents/runs/{runs[0]['id']}", headers=owner).json()

    assert [t["name"] for t in listed] == EXPOSED
    assert board["isError"] and board["content"][0]["text"].startswith("not_found: There is no tool create_board")
    text = found["content"][0]["text"]
    assert not found["isError"] and "AIRPORT_NAME_1" in text and "Dublin" not in text and "DUB" in text
    assert [(r["id"], r["title"], r["graph"]) for r in runs] == [(session, "Desktop", None)]
    assert [(s["kind"], s["name"], s["state"], s["private"]) for s in run["run_steps"]] == [
        ("tool", "find_records", "sent", False),
        ("query", "find_records", "sent", False),
    ]


def test_a_key_with_no_agent_is_refused_until_it_acts_as_one_and_a_revoked_key_is_not_signed_in(
    mcp: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(mcp, add_user("grace"))
    other = _bearer(mcp, add_user("ada"))
    key = _key(mcp, owner, None)

    no_agent = _rpc(mcp, key["key"], "initialize")
    theirs = _agent(mcp, other, ["graph.read"], None)
    refused = mcp.patch(f"/api/auth/api-keys/{key['id']}", json={"agent_id": theirs}, headers=owner)
    acts = mcp.patch(
        f"/api/auth/api-keys/{key['id']}", json={"agent_id": _agent(mcp, owner, ["graph.read"], None)}, headers=owner
    )
    started = _rpc(mcp, key["key"], "initialize")
    mcp.delete(f"/api/auth/api-keys/{key['id']}", headers=owner)
    revoked = _rpc(mcp, key["key"], "initialize")

    assert (no_agent.status_code, no_agent.json()["code"]) == (403, "mcp.no_agent")
    assert refused.status_code == 404
    assert acts.status_code == 200 and acts.json()["agent_id"] is not None
    assert started.status_code == 200 and started.json()["result"]["serverInfo"]["name"] == "invana"
    assert (revoked.status_code, revoked.headers["www-authenticate"]) == (401, 'Bearer realm="invana"')


def test_a_tool_the_job_asks_about_is_refused_for_a_client(mcp: TestClient, add_user: Callable[..., Account]) -> None:
    owner = _bearer(mcp, add_user("grace"))
    job = {"name": "Asks", "tools": [{"connection_id": None, "tool": "list_graphs", "mode": "ask"}]}
    key = _key(mcp, owner, _agent(mcp, owner, ["graph.read"], job))["key"]
    session = _start(mcp, key)

    asked = _call(mcp, key, session, "list_graphs", {})

    assert asked["isError"] and asked["content"][0]["text"].startswith("access.tool_ask")


def test_only_tool_calls_count_against_the_per_minute_limit_shared_by_every_engine_process(
    settings: Settings, add_user: Callable[..., Account]
) -> None:
    limited = settings.model_copy(update={"mcp_enabled": True, "mcp_calls_per_minute": 2})
    with TestClient(create_app(limited)) as mcp, TestClient(create_app(limited)) as other_process:
        owner = _bearer(mcp, add_user("grace"))
        key = _key(mcp, owner, _agent(mcp, owner, ["graph.read"], None))["key"]
        session = _start(mcp, key)

        listed = [_rpc(mcp, key, "tools/list", session=session).status_code for _ in range(3)]
        called = [_rpc(mcp, key, "tools/call", {"name": "list_graphs"}, session).status_code for _ in range(2)]
        past = _rpc(other_process, key, "tools/call", {"name": "list_graphs"}, session)

    assert listed == [200, 200, 200] and called == [200, 200]
    assert (past.status_code, past.json()["code"]) == (429, "mcp.rate_limited")
