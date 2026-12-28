"""What Events says of an MCP call whose arguments hold a value the LLM read as Readable and wrote itself, of one with a
stand-in as an argument's name, and of a call that still waits for approval.

Runs against a real MCP server the test starts, the test Postgres and, for the values, the test Neo4j's two airports.
"""

import json
import uuid
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.access.record.recorder import AccessContext, AccessEvent
from invana.backend.ai import mcp_tools
from invana.backend.ai.sessions import Session
from invana.backend.ai.tools.registry import ToolRun, call
from invana.backend.connectors.connections import Connection
from invana.backend.connectors.guard import CallRecord
from invana.backend.core.secrets import SecretBox
from invana.backend.graphs.graphs import Graph
from invana.backend.policies.gateway import Gateway, clear_texts
from tests.api.test_assistant import NEO4J, airports  # noqa: F401 - the fixture
from tests.api.test_connections import _bearer
from tests.api.test_mcp_tool_calls import _flights_server, flights  # noqa: F401 - the fixture
from tests.api.test_tool_modes import _ask, _session, _setup, ollama  # noqa: F401 - the fixture
from tests.conftest import Account


class Booking:
    """An agent whose job and whose server's cap read every airport field, and one conversation of it."""

    def __init__(self, client: TestClient, owner: dict[str, str], url: str) -> None:
        self.client, self.owner = client, owner
        db = client.post("/api/connections", json={"name": "db", "kind": "neo4j", "config": NEO4J}, headers=owner)
        client.post("/api/graphs", json={"name": "airways", "connection_id": db.json()["id"]}, headers=owner)
        drafted = {"name": "Air", "labels": ["airport"]}
        client.post("/api/graphs/airways/models/draft-from-data", json=drafted, headers=owner)
        published = client.post("/api/graphs/airways/models/Air/publish", json={"note": "t"}, headers=owner)
        assert published.status_code == 200
        self.server = _flights_server(client, owner, url)
        self.agent = client.post("/api/agents", json={"name": "Booker"}, headers=owner).json()["id"]
        policy = {
            "name": "Booker job",
            "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}],
            "tools": [
                {"connection_id": self.server, "tool": "find_flight", "mode": "allow"},
                {"connection_id": None, "tool": "find_records", "mode": "allow"},
            ],
        }
        job = client.post("/api/policies", json=policy, headers=owner).json()["id"]
        for attached in ({"agent_id": self.agent}, {"connection_id": self.server}):
            client.post(f"/api/policies/{job}/attachments", json=attached, headers=owner)
        self.session: uuid.UUID = client.portal.call(self._conversation)

    async def _conversation(self) -> uuid.UUID:
        async with self.client.app.state.database.session() as session:  # type: ignore[attr-defined]
            user = await session.scalar(select(User).where(User.username == "grace"))
            row = Session(user_id=user.id, llm="stub", title="")
            session.add(row)
            await session.flush()
            return row.id

    async def run(self) -> tuple[ToolRun, mcp_tools.McpOffer]:
        """A new run of the conversation, as each turn makes its own, and ``find_flight`` as it is offered it."""
        state = self.client.app.state  # type: ignore[attr-defined]
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            server = await session.get(Connection, uuid.UUID(self.server))
            graph = await session.scalar(select(Graph).where(Graph.name == "airways"))
        principal, key = Principal(user.id, user.username, "access_token"), state.settings.encryption_key
        gate = Gateway(
            state.database,
            SecretBox(key),
            key,
            user_id=user.id,
            agent_id=uuid.UUID(self.agent),
            graph=graph,
            session_id=self.session,
        )
        await gate.begin()
        reach = await gate.reach(server)
        run = ToolRun(state.database, state.connector_pool, principal, state.settings, None, graph.id, gate=gate)
        run.reach, run.skills = reach, frozenset({"graph.read"})
        return run, (await mcp_tools.offered(state.connector_pool, principal, None, reach))["flights__find_flight"]

    def calls(self) -> list[dict[str, Any]]:
        """The conversation's MCP calls as Events opens them, oldest first."""
        params = {"kind": "tool", "destination": self.server}
        steps = self.client.get("/api/activity/events", params=params, headers=self.owner).json()["events"]
        return [self.client.get(f"/api/activity/events/{s['id']}", headers=self.owner).json() for s in reversed(steps)]


@pytest.fixture
def booking(
    airports: None,  # noqa: F811 - the fixture
    flights: str,  # noqa: F811 - the fixture
    client: TestClient,
    add_user: Callable[..., Account],
) -> Booking:
    return Booking(client, _bearer(client, add_user("grace")), flights)


def test_a_readable_value_the_llm_wrote_itself_names_its_field_in_this_turn_and_the_next(booking: Booking) -> None:
    async def turns() -> None:
        run, offer = await booking.run()
        await mcp_tools.call(run, offer, {"code": "Dublin"})  # before the conversation read it: the person's own word
        found = await call(run, "find_records", {"model": "Air", "type": "airport"})
        assert "Dublin" in found.text
        await mcp_tools.call(run, offer, {"code": "from Dublin"})
        run, offer = await booking.run()
        await mcp_tools.call(run, offer, {"code": "to Shannon"})
        await mcp_tools.call(run, offer, {"code": "Dubliners"})  # another word

    booking.client.portal.call(turns)
    before, same_turn, next_turn, other = booking.calls()
    named = booking.client.get(
        "/api/activity/events",
        params={"kind": "tool", "field": "Air.airport.name"},
        headers=booking.owner,
    ).json()

    for detail, value in ((same_turn, "Dublin"), (next_turn, "Shannon")):
        assert detail["carried"] == ["Air.airport.name"]
        assert [(f["target"], f["level"]) for f in detail["fields"]] == [("Air.airport.name", "readable")]
        assert value in detail["sent"]
    assert before["carried"] == other["carried"] == []
    assert named["total"] == 2


def test_the_readable_values_a_conversation_was_sent_are_cleared_with_its_text(booking: Booking) -> None:
    async def turns() -> tuple[dict[str, set[str]], dict[str, set[str]]]:
        run, _ = await booking.run()
        await call(run, "find_records", {"model": "Air", "type": "airport"})
        kept = (await booking.run())[0].gate.readable
        async with run.database.session() as session:
            await clear_texts(session, [booking.session])
        return kept, (await booking.run())[0].gate.readable

    kept, cleared = booking.client.portal.call(turns)

    assert kept["Air.airport.name"] == {"Dublin", "Shannon"}
    assert cleared == {}


def test_a_stand_in_as_an_arguments_name_leaves_as_it_is_and_no_value_reaches_the_access_record(
    booking: Booking,
) -> None:
    async def turn() -> list[str]:
        run, offer = await booking.run()
        state = booking.client.app.state  # type: ignore[attr-defined]
        run.record = CallRecord(state.access_recorder, AccessContext("POST", "/assistant", "test"))
        token = run.gate.stand_ins.token("Air.airport.name", "Dublin")
        await mcp_tools.call(run, offer, {"code": "BA1", token: "x"})
        async with run.database.session() as session:
            events = await session.scalars(select(AccessEvent).where(AccessEvent.tool == offer.tool))
            return [json.dumps(e.detail) for e in events]

    recorded = booking.client.portal.call(turn)
    [detail] = booking.calls()

    assert [(f["target"], f["level"]) for f in detail["fields"]] == [("Air.airport.name", "masked")]
    assert "AIRPORT_NAME_1" in detail["sent"] and "Dublin" not in detail["sent"]
    assert any("AIRPORT_NAME_1" in d for d in recorded)
    assert not any("Dublin" in d for d in recorded)


def test_a_call_that_waits_for_approval_shows_nothing_as_sent_until_it_is_approved(
    ollama: str,  # noqa: F811 - the fixture
    client: TestClient,
    add_user: Callable[..., Account],
) -> None:
    owner = _bearer(client, add_user("grace"))
    request = _ask(client, owner, _session(client, owner, _setup(client, owner, ollama, "ask")))["request"][0]
    step = client.get("/api/activity/events", params={"kind": "tool"}, headers=owner).json()["events"][0]["id"]

    waiting = client.get(f"/api/activity/events/{step}", headers=owner).json()
    client.post(f"/api/assistant/requests/{request['id']}/approve", json={"scope": "once"}, headers=owner)
    approved = client.get(f"/api/activity/events/{step}", headers=owner).json()

    assert (waiting["state"], waiting["waiting"], waiting["sent"]) == ("open", True, None)
    assert (approved["state"], approved["waiting"], approved["sent"]) == ("sent", False, "{}")
