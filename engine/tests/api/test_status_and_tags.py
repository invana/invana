"""Status and tags: a policy's ``tag:`` target reaches a tagged property whatever its name, and a deprecated type is
warned of on a read and a load, never refused.

Runs against ``neo4j``, ``s3`` and ``postgres``, on the ``Air`` model of the Graph Data tests.
"""

from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.api.test_connections import _bearer
from tests.api.test_graphdata import AIRPORT, GRAPH, _settled
from tests.api.test_storage import bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import AIRPORTS, _model, air  # noqa: F401 - the fixture
from tests.conftest import Account


def _airport(client: TestClient, owner: dict[str, str]) -> dict[str, Any]:
    client.post(f"{GRAPH}/models/Air/draft", headers=owner)
    types = client.get(f"{GRAPH}/models/Air", headers=owner).json()["draft_version"]["node_types"]
    return next(t for t in types if t["name"] == "Airport")


@pytest.mark.usefixtures("bucket", "air")
def test_a_tag_target_seals_a_tagged_property_whatever_its_name_and_a_deprecated_type_is_warned_of(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    airport = _airport(client, owner)
    tagged = [p | {"tags": ["pii"]} if p["name"] == "name" else p for p in airport["properties"]]
    patch = {"status": "deprecated", "properties": tagged}
    edited = client.patch(f"{GRAPH}/models/Air/draft/node-types/{airport['key']}", json=patch, headers=owner)
    assert edited.status_code == 200, edited.text
    assert client.post(f"{GRAPH}/models/Air/publish", json={"note": "pii"}, headers=owner).status_code == 200
    load = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=owner).json()
    client.post(f"{GRAPH}/loads/{load['id']}/run", headers=owner)
    _settled(client, load["id"], owner)

    tabs = {
        "name": "Personal data",
        "models": [{"graph": "air", "model": "Air", "default_level": "readable"}],
        "fields": [{"graph": "air", "target": "tag:pii", "level": "sealed"}],
    }
    preview = client.post(
        "/api/policies/preview", json={"tabs": tabs, "graph": "air", "type": "Air.Airport"}, headers=owner
    )
    ran = client.post(f"{GRAPH}/query", json={"start": {"type": "Air.Airport"}}, headers=owner).json()
    detail = client.get(f"{GRAPH}/runs/{ran['run_id']}", headers=owner).json()

    assert {f["field"]: f["level"] for f in preview.json()["fields"]}["name"] == "sealed", preview.text
    assert client.get(f"{GRAPH}/tags", headers=owner).json() == [{"tag": "pii", "properties": 1}]
    assert load["warnings"] == ["Airport is deprecated."]
    assert "•••" not in {n["properties"]["name"] for n in ran["nodes"]}  # the owner sees every value
    assert ran["deprecated"] == detail["deprecated"] == ["Air.Airport"]


@pytest.mark.usefixtures("bucket", "air")
def test_a_tag_nothing_carries_and_a_tag_that_is_not_one_are_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    airport = _airport(client, owner)

    money = {"graph": "air", "target": "tag:financial", "level": "sealed"}
    rail = client.post("/api/policies", json={"name": "Money", "fields": [money]}, headers=owner)
    bad = client.patch(
        f"{GRAPH}/models/Air/draft/node-types/{airport['key']}", json={"tags": ["Personal Data"]}, headers=owner
    )

    assert rail.status_code == 422 and rail.json()["code"] == "policy.invalid"
    assert bad.status_code == 422
