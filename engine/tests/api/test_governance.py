"""A Graph's history: each governance change leaves its event, with its Graph, in its own transaction, kept for ever.

Model work runs over the test TinkerGraph (``gremlin-test`` from ``docker compose --profile test up -d``).
"""

import asyncio
from collections.abc import Callable
from datetime import timedelta

from fastapi.testclient import TestClient
from sqlalchemy import update

from invana.backend.access.record.recorder import AccessEvent, delete_expired_events
from invana.backend.core.config import Settings
from invana.backend.core.db import Database, utcnow
from tests.api.test_ontology import GREMLIN, _bearer, _graph
from tests.conftest import Account


def _history(client: TestClient, owner: dict[str, str]) -> list[dict]:
    """The caller's own events, oldest first."""
    response = client.get("/api/access/activity", params={"limit": 200}, headers=owner)
    assert response.status_code == 200, response.text
    return list(reversed(response.json()["events"]))


def test_a_model_s_life_leaves_its_events_with_the_graph_and_a_delete_keeps_its_linkml(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    client.post(f"{graph}/models/from-starter/airroutes", headers=owner)
    client.post(f"{graph}/models/AirRoutes/publish", json={"note": "the first routes"}, headers=owner)
    draft = client.post(f"{graph}/models/AirRoutes/draft", headers=owner).json()["draft_version"]
    airport = next(t for t in draft["node_types"] if t["name"] == "airport")
    client.patch(
        f"{graph}/models/AirRoutes/draft/node-types/{airport['key']}",
        json={"properties": [*airport["properties"], {"name": "opened", "range": "date"}]},
        headers=owner,
    )
    client.delete(f"{graph}/models/AirRoutes/draft", headers=owner)
    assert client.delete(f"{graph}/models/AirRoutes", headers=owner).status_code == 204

    events = [e for e in _history(client, owner) if e["graph_id"]]
    by_action = {e["action"]: e["detail"] for e in events}

    assert [e["action"] for e in events] == [
        "model_created",
        "model_published",
        "draft_started",
        "draft_discarded",
        "model_deleted",
    ]
    assert len({e["graph_id"] for e in events}) == 1
    assert by_action["model_created"]["how"] == "starter airroutes"
    assert (by_action["model_published"]["number"], by_action["model_published"]["note"]) == (1, "the first routes")
    assert by_action["draft_discarded"]["changes"] == [{"op": "added", "target": "airport.opened"}]
    assert by_action["model_deleted"]["version"] == 1 and "airport" in by_action["model_deleted"]["linkml"]


def test_a_publish_with_no_note_is_refused_and_leaves_the_draft_and_no_event(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    client.post(f"{graph}/models/from-starter/airroutes", headers=owner)

    blank = client.post(f"{graph}/models/AirRoutes/publish", json={"note": "  "}, headers=owner)
    missing = client.post(f"{graph}/models/AirRoutes/publish", json={}, headers=owner)
    model = client.get(f"{graph}/models/AirRoutes", headers=owner).json()

    assert blank.status_code == 422 and missing.status_code == 422
    assert (model["active"], model["draft"]) == (None, 1)
    assert "model_published" not in [e["action"] for e in _history(client, owner)]


def test_the_sweep_keeps_governance_events_and_prunes_the_rest(
    client: TestClient, add_user: Callable[..., Account], settings: Settings
) -> None:
    owner = _bearer(client, add_user("grace"))
    graph = _graph(client, owner, "tinkergraph", GREMLIN)
    client.post(f"{graph}/models/from-starter/airroutes", headers=owner)

    async def a_year_passes() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                await session.execute(update(AccessEvent).values(occurred_at=utcnow() - timedelta(days=400)))
                await delete_expired_events(session, keep_days=365)
        finally:
            await database.dispose()

    asyncio.run(a_year_passes())
    left = [e["action"] for e in _history(client, owner)]

    assert left == ["model_created"]  # the sign-in and the connection's events went; the model's history stays
