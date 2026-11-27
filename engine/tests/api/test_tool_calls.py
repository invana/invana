"""A person's own tool calls: listed with filters, read in full, never another's, and pruned past their keep days.

Runs against the Neo4j from the compose ``test`` profile, through a connection whose tool switch is closed on
purpose, so one call is refused and one is allowed.
"""

from collections.abc import Callable
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from invana.backend.access.record.recorder import AccessEvent, UsageDaily, delete_expired_events
from invana.backend.access.roles import Role
from invana.backend.core.db import utcnow
from tests.api.test_connections import NEO4J, _bearer, neo4j_graph  # noqa: F401 - fixture
from tests.conftest import Account


@pytest.mark.usefixtures("neo4j_graph")
def test_a_person_lists_filters_and_opens_only_their_own_calls(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    other = _bearer(client, add_user("ada", role=Role.ADMIN))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=admin)
    url = f"/api/connections/{created.json()['id']}"
    client.patch(f"{url}/tools", json={"access": {"read_schema": ["admin"], "read_records": []}}, headers=admin)
    client.get(f"{url}/schema", headers=admin)
    client.get(f"{url}/nodes", params={"label": "Person"}, headers=admin)  # refused: its switch is closed
    client.get(f"{url}/schema", headers=other)

    everything = client.get("/api/access/tool-calls", headers=admin).json()
    refused = client.get("/api/access/tool-calls", params={"outcome": "refused"}, headers=admin).json()
    by_tool = client.get("/api/access/tool-calls", params={"q": "SCHEMA"}, headers=admin).json()
    slow = client.get("/api/access/tool-calls", params={"min_ms": 3_600_000}, headers=admin).json()
    detail = client.get(f"/api/access/tool-calls/{refused['calls'][0]['id']}", headers=admin).json()
    theirs = client.get(f"/api/access/tool-calls/{refused['calls'][0]['id']}", headers=other)
    usage = client.get("/api/connections/usage", headers=other).json()

    assert everything["total"] == 2 and [c["tool"] for c in everything["calls"]] == ["read_records", "read_schema"]
    assert everything["calls"][0]["connection"]["name"] == "people"
    assert everything["calls"][0]["connection"]["kind"] == "neo4j"
    assert [c["outcome"] for c in everything["calls"]] == ["refused", "ok"] and everything["calls"][0]["error"]
    assert refused["total"] == 1 and by_tool["total"] == 1 and slow["total"] == 0
    assert detail["rule"] == {"kind": "tool_switch", "name": "read_records"} and detail["session_id"] is None
    assert theirs.status_code == 404  # another person's call is not found
    assert usage["calls"] == 1  # a connection's figures count the caller's own calls


def test_the_sweep_deletes_events_past_the_keep_days_and_leaves_usage_whole(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=admin)
    client.get(f"/api/connections/{created.json()['id']}/schema", headers=admin)
    database = client.app.state.database

    async def sweep() -> tuple[tuple[int, int], tuple[int, int], int]:
        async with database.session() as session:
            await session.execute(update(AccessEvent).values(occurred_at=utcnow() - timedelta(days=400)))
        async with database.session() as session:
            kept = await delete_expired_events(session, -1)
        async with database.session() as session:
            left = await session.scalar(select(func.count()).select_from(AccessEvent))
        async with database.session() as session:
            gone = await delete_expired_events(session, 365)
        async with database.session() as session:
            after = await session.scalar(select(func.count()).select_from(AccessEvent))
            usage = await session.scalar(select(func.coalesce(func.sum(UsageDaily.calls), 0)))
        return (kept, left or 0), (gone, after or 0), int(usage or 0)

    forever, pruned, usage = client.portal.call(sweep)

    assert forever[0] == 0 and forever[1] > 0  # -1 keeps every event
    assert pruned[0] > 0 and pruned[1] == 0  # past 365 days, every event goes
    assert usage == 1  # the day's figures stay
