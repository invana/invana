"""A person's own tool calls: listed with filters, read in full, never another's, and pruned past their keep days.

Runs against the Neo4j from the e2e databases, through a connection whose tool switch is closed on
purpose, so one call is refused and one is allowed.
"""

from collections.abc import Callable
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select, update

from invana.backend.access.record.recorder import AccessEvent, UsageDaily, delete_expired_events
from invana.backend.core.db import utcnow
from tests.api.test_connections import NEO4J, _bearer, neo4j_graph  # noqa: F401 - fixture
from tests.conftest import Account


@pytest.mark.usefixtures("neo4j_graph")
def test_a_person_lists_filters_and_opens_only_their_own_calls(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    other = _bearer(client, add_user("ada"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner)
    url = f"/api/connections/{created.json()['id']}"
    client.patch(f"{url}/tools", json={"access": {"read_records": False}}, headers=owner)
    client.get(f"{url}/schema", headers=owner)
    client.get(f"{url}/nodes", params={"label": "Person"}, headers=owner)  # refused: its switch is closed
    unseen = client.get(f"{url}/schema", headers=other)  # not found: it is not theirs

    everything = client.get("/api/access/tool-calls", headers=owner).json()
    refused = client.get("/api/access/tool-calls", params={"outcome": "refused"}, headers=owner).json()
    by_tool = client.get("/api/access/tool-calls", params={"q": "SCHEMA"}, headers=owner).json()
    slow = client.get("/api/access/tool-calls", params={"min_ms": 3_600_000}, headers=owner).json()
    detail = client.get(f"/api/access/tool-calls/{refused['calls'][0]['id']}", headers=owner).json()
    theirs = client.get(f"/api/access/tool-calls/{refused['calls'][0]['id']}", headers=other)
    usage = client.get("/api/connections/usage", headers=other).json()

    assert everything["total"] == 2 and [c["tool"] for c in everything["calls"]] == ["read_records", "read_schema"]
    assert everything["calls"][0]["connection"]["name"] == "people"
    assert everything["calls"][0]["connection"]["kind"] == "neo4j"
    assert [c["outcome"] for c in everything["calls"]] == ["refused", "ok"] and everything["calls"][0]["error"]
    assert refused["total"] == 1 and by_tool["total"] == 1 and slow["total"] == 0
    assert detail["rule"] == {"kind": "tool_switch", "name": "read_records"} and detail["session_id"] is None
    assert theirs.status_code == 404  # another person's call is not found
    assert unseen.status_code == 404 and usage["calls"] == 0  # figures count the caller's own calls


def test_the_sweep_deletes_events_past_the_keep_days_and_leaves_usage_whole(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner)
    client.get(f"/api/connections/{created.json()['id']}/schema", headers=owner)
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


@pytest.mark.usefixtures("neo4j_graph")
def test_events_lists_sign_ins_and_tool_calls_together_newest_first(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner)
    client.get(f"/api/connections/{created.json()['id']}/schema", headers=owner)

    page = client.get("/api/access/events", params={"limit": 2}, headers=owner).json()
    later = client.get("/api/access/events", params={"offset": 2, "until": page["until"]}, headers=owner).json()
    calls_only = client.get("/api/access/events", params={"action": "tool_called"}, headers=owner).json()
    audit = client.get("/api/access/audit", headers=owner).json()

    actions = [e["action"] for e in page["events"] + later["events"]]
    ids = [e["id"] for e in page["events"] + later["events"]]
    assert "tool_called" in actions and "sign_in" in actions and ids == sorted(ids, reverse=True)
    assert page["total"] == len(ids) and page["until"] == later["until"]
    assert calls_only["total"] == 1 and "tool_called" not in {e["action"] for e in audit["events"]}


@pytest.mark.usefixtures("neo4j_graph")
def test_events_never_lists_another_persons_events(client: TestClient, add_user: Callable[..., Account]) -> None:
    owner = _bearer(client, add_user("grace"))
    other = _bearer(client, add_user("ada"))
    created = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=owner)
    client.get(f"/api/connections/{created.json()['id']}/schema", headers=owner)

    theirs = client.get("/api/access/events", headers=other).json()

    assert theirs["events"] and {e["username"] for e in theirs["events"]} == {"ada"}
    assert "tool_called" not in {e["action"] for e in theirs["events"]}
