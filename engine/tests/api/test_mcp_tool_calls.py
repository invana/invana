"""MCP tool calls: a run offers the tools its job names, calls one it allows through the gateway, and refuses one the
job denies and one off in Settings, each as a ``tool`` step.

Runs against a real MCP server the test starts (``tests/mcp_server.py``) and the test Postgres; no graph database.
"""

import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai import mcp_tools
from invana.backend.ai.tools.registry import ToolRun
from invana.backend.connectors.connections import Connection
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.errors import ToolDenied
from invana.backend.policies.gateway import Gateway
from tests.api.sign_in import sign_in
from tests.api.test_connections import _bearer
from tests.conftest import Account
from tests.mcp_server import start_mcp_server


@pytest.fixture
def flights(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    server = start_mcp_server()
    yield server.url
    server.stop()


def test_a_run_calls_the_tool_its_job_allows_and_is_refused_one_it_denies_and_one_off_in_settings(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    pending = sign_in(client, owner, {"kind": "mcp-server", "url": flights})
    body = {"name": "flights", "kind": "mcp-server", "config": {"url": flights}, "oauth_pending_id": pending}
    server = client.post("/api/connections", json=body, headers=owner).json()["id"]
    client.patch(
        f"/api/connections/{server}/tools",
        json={"access": {"find_flight": True, "cancel_flight": True}},
        headers=owner,
    )
    agent = client.post("/api/agents", json={"name": "Booker"}, headers=owner).json()["id"]
    tools = [
        {"connection_id": server, "tool": "find_flight", "mode": "allow"},
        {"connection_id": server, "tool": "cancel_flight", "mode": "deny"},
    ]
    job = client.post("/api/policies", json={"name": "Booker job", "tools": tools}, headers=owner).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": agent}, headers=owner)
    client.post(f"/api/policies/{job}/attachments", json={"connection_id": server}, headers=owner)
    state = client.app.state  # type: ignore[attr-defined]

    async def offers() -> tuple[ToolRun, dict[str, mcp_tools.McpOffer]]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            connection = await session.get(Connection, uuid.UUID(server))
        principal = Principal(user.id, user.username, "access_token")
        key = state.settings.encryption_key
        gate = Gateway(state.database, SecretBox(key), key, user_id=user.id, agent_id=uuid.UUID(agent), graph=None)
        await gate.begin()
        run = ToolRun(state.database, state.connector_pool, principal, state.settings, None, gate=gate)
        return run, await mcp_tools.offered(state.connector_pool, principal, None, await gate.reach(connection))

    async def refused(name: str) -> ToolDenied | None:
        run, found = await offers()
        try:
            await mcp_tools.call(run, found[name], {"code": "BA1"})
        except ToolDenied as error:
            return error
        return None

    async def calls() -> tuple[list[str], str, ToolDenied | None]:
        run, found = await offers()
        answer = await mcp_tools.call(run, found["flights__find_flight"], {"code": "BA1"})
        return sorted(found), answer, await refused("flights__cancel_flight")

    offered, answer, denied = client.portal.call(calls)
    client.patch(f"/api/connections/{server}/tools", json={"access": {"find_flight": False}}, headers=owner)
    off = client.portal.call(refused, "flights__find_flight")
    steps = client.get("/api/activity/events", params={"kind": "tool"}, headers=owner).json()["events"]

    assert offered == ["flights__cancel_flight", "flights__find_flight"]
    assert "BA1" in answer
    assert denied is not None and denied.extra["side"] == "job"
    assert off is not None and off.extra["side"] == "settings"
    assert sorted((s["name"], s["state"], s["refusal"]) for s in steps) == [
        ("cancel_flight", "refused", "access.tool_denied"),
        ("find_flight", "refused", "access.tool_denied"),
        ("find_flight", "sent", None),
    ]
    assert {s["destination"] for s in steps} == {"flights"}
    assert mcp_tools.llm_name("A very long server name " * 4, "find_flight").startswith("a_very_long")
    assert len(mcp_tools.llm_name("A very long server name " * 4, "find_flight")) == 64
