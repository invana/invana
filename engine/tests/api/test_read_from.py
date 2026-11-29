"""What a run read: the model versions and the World's scope it ran under, still named after a later publish.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of the Graph Data tests.
"""

import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tests.api.test_connections import _bearer
from tests.api.test_storage import bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import _model, air  # noqa: F401 - the fixture
from tests.conftest import Account

GRAPH = "/api/graphs/air"


@pytest.mark.usefixtures("bucket", "air")
def test_a_run_names_the_versions_and_guardrails_it_read_after_a_later_publish(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)  # Air v1, published with the note "test"
    rail = {"name": "Runway counts", "rule": "masked", "target": "Air.Airport.runways"}
    assert client.post(f"{GRAPH}/guardrails", json=rail, headers=owner).status_code == 201
    ran = client.post(f"{GRAPH}/query", json={"start": {"type": "Air.Airport"}}, headers=owner)
    assert ran.status_code == 200, ran.text
    client.post(f"{GRAPH}/models/Air/draft", headers=owner)
    airport = next(t for t in client.get(f"{GRAPH}/models/Air", headers=owner).json()["draft_version"]["node_types"])
    opened = {"properties": [*airport["properties"], {"name": "opened", "range": "date"}]}
    client.patch(f"{GRAPH}/models/Air/draft/node-types/{airport['key']}", json=opened, headers=owner)
    assert client.post(f"{GRAPH}/models/Air/publish", json={"note": "opened"}, headers=owner).status_code == 200

    detail = client.get(f"{GRAPH}/runs/{ran.json()['run_id']}", headers=owner).json()

    assert [(v["model"], v["number"], v["published_by"], v["note"]) for v in detail["versions"]] == [
        ("Air", 1, "grace", "test")
    ]
    assert (detail["scope"]["world"], detail["scope"]["models"]) == ("default", {"Air": 1})
    assert detail["scope"]["guardrails"] == [rail]
    assert detail["run"]["world_hash"] is not None and detail["shape"]["start"]["type"] == "Air.Airport"


@pytest.mark.usefixtures("bucket", "air")
def test_a_run_that_is_not_there_or_another_persons_is_not_found(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    ran = client.post(f"{GRAPH}/query", json={"start": {"type": "Air.Airport"}}, headers=owner).json()
    stranger = _bearer(client, add_user("ada"))

    assert client.get(f"{GRAPH}/runs/{uuid.uuid4()}", headers=owner).status_code == 404
    assert client.get(f"{GRAPH}/runs/{ran['run_id']}", headers=stranger).status_code == 404
