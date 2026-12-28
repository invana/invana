"""What Events says of an MCP call that carries a Readable value the LLM was sent with a stand-in inside it.

The LLM reads an airport's ``desc``, "Dublin Airport", but not its ``name``, "Dublin", so it is sent
"AIRPORT_NAME_1 Airport" and writes that. Runs against a real MCP server the test starts, a local stand-in for Ollama's
API that is never asked anything, the test Postgres and the test Neo4j's two airports.
"""

import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase

from invana.backend.ai import mcp_tools
from invana.backend.ai.tools.registry import call
from invana.backend.connectors.connections import Connection
from tests.api.test_assistant import NEO4J, airports  # noqa: F401 - the fixture
from tests.api.test_connections import _bearer
from tests.api.test_mcp_tool_calls import flights  # noqa: F401 - the fixture
from tests.api.test_tool_modes import ollama  # noqa: F401 - the fixture
from tests.api.test_values_the_llm_wrote import Booking
from tests.conftest import Account


@pytest.mark.usefixtures("airports")
@pytest.mark.parametrize(
    ("server_reads_names", "left", "name_level"),
    [(True, "Dublin Airport", "readable"), (False, "AIRPORT_NAME_1 Airport", "masked")],
)
def test_a_readable_value_sent_with_a_stand_in_inside_it_names_its_own_field_too(
    flights: str,  # noqa: F811 - the fixture
    ollama: str,  # noqa: F811 - the fixture
    client: TestClient,
    add_user: Callable[..., Account],
    server_reads_names: bool,
    left: str,
    name_level: str,
) -> None:
    owner = _bearer(client, add_user("grace"))
    with GraphDatabase.driver(NEO4J["uri"], auth=("neo4j", NEO4J["password"])) as driver:
        driver.execute_query("MATCH (a:airport) SET a.desc = a.name + ' Airport'")
    booking = Booking(client, owner, flights)
    body = {"name": "ollama", "kind": "ollama", "config": {"url": ollama}}
    llm = client.post("/api/connections", json=body, headers=owner).json()["id"]
    masked = {
        "name": "Names masked",
        "models": [{"graph": "airways", "model": "Air", "default_level": "readable"}],
        "fields": [{"graph": "airways", "target": "Air.airport.name", "level": "masked"}],
    }
    cap = client.post("/api/policies", json=masked, headers=owner).json()["id"]
    for connection in [llm] if server_reads_names else [llm, booking.server]:
        attached = client.post(f"/api/policies/{cap}/attachments", json={"connection_id": connection}, headers=owner)
        assert attached.is_success, attached.text

    async def turns() -> str:
        run, offer = await booking.run()
        async with run.database.session() as session:
            provider = await session.get(Connection, uuid.UUID(llm))
        run.reach = await run.gate.reach(provider)  # the query's rows go to the LLM, at its levels
        found = await call(run, "find_records", {"model": "Air", "type": "airport", "where": {"code": "DUB"}})
        saw = run.gate.stand_ins.swap_out(found.text)  # as the turn sends it
        await mcp_tools.call(run, offer, {"code": "to AIRPORT_NAME_1 Airport"})
        run, offer = await booking.run()  # the next turn
        await mcp_tools.call(run, offer, {"code": "to AIRPORT_NAME_1 Airport"})
        await mcp_tools.call(run, offer, {"code": "AIRPORT_NAME_1"})  # the name alone
        return saw

    saw = client.portal.call(turns)
    same_turn, next_turn, name_alone = booking.calls()
    params = {"kind": "tool", "field": "Air.airport.desc"}
    named = client.get("/api/activity/events", params=params, headers=owner).json()

    assert "AIRPORT_NAME_1 Airport" in saw and "Dublin" not in saw
    for detail in (same_turn, next_turn):
        assert f"to {left}" in detail["sent"]
        assert [(f["target"], f["level"]) for f in detail["fields"]] == [
            ("Air.airport.desc", "readable"),
            ("Air.airport.name", name_level),
        ]
    assert name_alone["carried"] == ["Air.airport.name"]
    assert named["total"] == 2
