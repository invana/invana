"""MCP tool calls: a run offers the tools its job names, calls one switched on through the gateway, and refuses one
the job leaves off, each as a ``tool`` step.

Runs against a real MCP server the test starts (``tests/mcp_server.py``) and the test Postgres; no graph database.
"""

import uuid
from collections.abc import Callable, Iterator

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.ai import mcp_tools
from invana.backend.connectors.connections import Connection
from invana.backend.core.secrets import SecretBox
from invana.backend.policies.errors import ToolOff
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


def test_a_run_calls_the_tool_its_job_switches_on_and_is_refused_the_one_it_leaves_off(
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
        {"connection_id": server, "tool": "find_flight", "on": True},
        {"connection_id": server, "tool": "cancel_flight", "on": False},
    ]
    job = client.post("/api/policies", json={"name": "Booker job", "tools": tools}, headers=owner).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": agent}, headers=owner)
    client.post(f"/api/policies/{job}/attachments", json={"connection_id": server}, headers=owner)
    state = client.app.state  # type: ignore[attr-defined]

    async def run() -> tuple[list[str], str, ToolOff | None]:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            connection = await session.get(Connection, uuid.UUID(server))
        principal = Principal(user.id, user.username, "access_token")
        key = state.settings.encryption_key
        gate = Gateway(state.database, SecretBox(key), key, user_id=user.id, agent_id=uuid.UUID(agent), graph=None)
        await gate.begin()
        offers = await mcp_tools.offered(state.connector_pool, principal, None, await gate.reach(connection))
        answer = await mcp_tools.call(
            gate, state.connector_pool, principal, None, offers["flights__find_flight"], {"code": "BA1"}
        )
        refused = None
        try:
            await mcp_tools.call(
                gate, state.connector_pool, principal, None, offers["flights__cancel_flight"], {"code": "BA1"}
            )
        except ToolOff as error:
            refused = error
        return sorted(offers), answer, refused

    offered, answer, refused = client.portal.call(run)
    steps = client.get("/api/activity/events", params={"kind": "tool"}, headers=owner).json()["events"]

    assert offered == ["flights__cancel_flight", "flights__find_flight"]
    assert "BA1" in answer
    assert refused is not None and refused.extra["side"] == "job"
    assert sorted((s["name"], s["state"], s["refusal"]) for s in steps) == [
        ("cancel_flight", "refused", "access.tool_off"),
        ("find_flight", "sent", None),
    ]
    assert {s["destination"] for s in steps} == {"flights"}
    assert mcp_tools.llm_name("A very long server name " * 4, "find_flight").startswith("a_very_long")
    assert len(mcp_tools.llm_name("A very long server name " * 4, "find_flight")) == 64
