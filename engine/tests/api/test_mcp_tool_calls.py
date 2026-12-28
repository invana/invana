"""MCP tool calls: a run offers the tools its job names, calls one it allows through the gateway, and refuses one the
job denies and one off in Settings, each as a ``tool`` step. A step keeps what left for the server, with each field it
carried and its level; a refused one keeps nothing as sent.

Runs against a real MCP server the test starts (``tests/mcp_server.py``) and the test Postgres. The test of the fields
a call carries also reads the test Neo4j's two airports.
"""

import json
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
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.errors import ToolDenied
from invana.backend.policies.gateway import Gateway
from invana.backend.policies.models import StepKind
from tests.api.sign_in import sign_in
from tests.api.test_assistant import NEO4J, airports  # noqa: F401 - the fixture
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


def _flights_server(client: TestClient, owner: dict[str, str], url: str) -> str:
    """The test MCP server as the person's connection, with both tools switched on; its id."""
    pending = sign_in(client, owner, {"kind": "mcp-server", "url": url})
    body = {"name": "flights", "kind": "mcp-server", "config": {"url": url}, "oauth_pending_id": pending}
    server = client.post("/api/connections", json=body, headers=owner).json()["id"]
    access = {"access": {"find_flight": True, "cancel_flight": True}}
    client.patch(f"/api/connections/{server}/tools", json=access, headers=owner)
    return server


async def _gate(client: TestClient, agent: str, server: str, graph: str | None) -> tuple[ToolRun, mcp_tools.McpOffer]:
    """A run of ``agent`` on ``graph``, and the server's ``find_flight`` as it is offered it."""
    state = client.app.state  # type: ignore[attr-defined]
    async with state.database.session() as session:
        user = await session.scalar(select(User).where(User.username == "grace"))
        connection = await session.get(Connection, uuid.UUID(server))
        on = await session.scalar(select(Graph).where(Graph.name == graph)) if graph else None
    principal = Principal(user.id, user.username, "access_token")
    key = state.settings.encryption_key
    gate = Gateway(state.database, SecretBox(key), key, user_id=user.id, agent_id=uuid.UUID(agent), graph=on)
    await gate.begin()
    run = ToolRun(state.database, state.connector_pool, principal, state.settings, None, gate=gate)
    found = await mcp_tools.offered(state.connector_pool, principal, None, await gate.reach(connection))
    return run, found["flights__find_flight"]


def test_a_refused_call_shows_nothing_as_sent_and_an_allowed_one_shows_its_arguments(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    server = _flights_server(client, owner, flights)
    agent = client.post("/api/agents", json={"name": "Booker"}, headers=owner).json()["id"]
    tools = [{"connection_id": server, "tool": "find_flight", "mode": "allow"}]
    job = client.post("/api/policies", json={"name": "Booker job", "tools": tools}, headers=owner).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": agent}, headers=owner)
    client.post(f"/api/policies/{job}/attachments", json={"connection_id": server}, headers=owner)

    async def call() -> None:
        run, offer = await _gate(client, agent, server, None)
        await mcp_tools.call(run, offer, {"code": "BA1"})

    client.portal.call(call)
    client.patch(f"/api/connections/{server}/tools", json={"access": {"find_flight": False}}, headers=owner)

    async def call_switched_off() -> None:
        run, offer = await _gate(client, agent, server, None)
        with pytest.raises(ToolDenied):
            await mcp_tools.call(run, offer, {"code": "ZZ999"})

    client.portal.call(call_switched_off)
    steps = client.get("/api/activity/events", params={"kind": "tool"}, headers=owner).json()["events"]
    details = {s["state"]: client.get(f"/api/activity/events/{s['id']}", headers=owner).json() for s in steps}

    assert sorted(details) == ["refused", "sent"]
    assert "BA1" in details["sent"]["sent"]
    assert details["refused"]["refusal"] == "access.tool_denied"
    assert details["refused"]["sent"] is None  # the arguments never left


@pytest.mark.usefixtures("airports")
def test_a_call_that_sent_a_real_value_shows_it_with_each_field_and_level_and_never_in_the_export(
    flights: str, client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    db = client.post("/api/connections", json={"name": "db", "kind": "neo4j", "config": NEO4J}, headers=owner).json()
    client.post("/api/graphs", json={"name": "airways", "connection_id": db["id"]}, headers=owner)
    client.post(
        "/api/graphs/airways/models/draft-from-data", json={"name": "Air", "labels": ["airport"]}, headers=owner
    )
    assert client.post("/api/graphs/airways/models/Air/publish", json={"note": "t"}, headers=owner).status_code == 200
    server = _flights_server(client, owner, flights)
    agent = client.post("/api/agents", json={"name": "Booker"}, headers=owner).json()["id"]
    readable = [{"graph": "airways", "model": "Air", "default_level": "readable"}]
    tools = [{"connection_id": server, "tool": "find_flight", "mode": "allow"}]
    job = client.post(
        "/api/policies", json={"name": "Booker job", "models": readable, "tools": tools}, headers=owner
    ).json()["id"]
    cap = client.post(  # the server reads names, and gets only a stand-in for a code
        "/api/policies",
        json={
            "name": "Flights cap",
            "models": readable,
            "fields": [{"graph": "airways", "target": "Air.airport.code", "level": "masked"}],
        },
        headers=owner,
    ).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": agent}, headers=owner)
    client.post(f"/api/policies/{cap}/attachments", json={"connection_id": server}, headers=owner)
    key = client.post("/api/auth/api-keys", json={"name": "script"}, headers=owner).json()["key"]

    async def calls() -> list[str]:
        """One call as the run makes it, and one the person approved, whose step was opened before."""
        run, offer = await _gate(client, agent, server, "airways")
        name = run.gate.stand_ins.token("Air.airport.name", "Dublin")
        code = run.gate.stand_ins.token("Air.airport.code", "DUB")
        arguments = {"code": f"{name} {code}"}
        direct = await mcp_tools.call(run, offer, arguments)
        step = await run.gate.open(StepKind.TOOL, offer.connection, offer.tool, sent=json.dumps(arguments))
        return [direct, await mcp_tools.call(run, offer, arguments, step=step)]

    answers = client.portal.call(calls)
    steps = client.get("/api/activity/events", params={"kind": "tool"}, headers=owner).json()["events"]
    stale = client.get(f"/api/activity/events/{steps[0]['id']}", headers={"Authorization": f"Bearer {key}"})
    details = [client.get(f"/api/activity/events/{s['id']}", headers=owner).json() for s in steps]
    export = client.get("/api/activity/events/export", params={"kind": "tool"}, headers=owner).text

    assert all("Dublin AIRPORT_CODE_1" in a for a in answers)  # the server got the name and the code's stand-in
    assert (stale.status_code, stale.json()["code"]) == (401, "auth.reauth_required")
    assert [(s["state"], s["destination"], s["carried"]) for s in steps] == [
        ("sent", "flights", ["Air.airport.code", "Air.airport.name"])
    ] * 2
    for detail in details:
        assert "Dublin AIRPORT_CODE_1" in detail["sent"]
        assert "AIRPORT_NAME_1" not in detail["sent"] and "DUB " not in detail["sent"]
        assert [(f["target"], f["level"]) for f in detail["fields"]] == [
            ("Air.airport.code", "masked"),
            ("Air.airport.name", "readable"),
        ]
        assert detail["fields"][0]["stand_ins"] == 1
    assert "Air.airport.name" in export
    assert "Dublin" not in export and "AIRPORT_CODE_1" not in export
