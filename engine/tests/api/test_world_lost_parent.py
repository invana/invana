"""A World that filters or hides through a parent type, or grows from a type, that a publish takes away."""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from neo4j import GraphDatabase

from tests.api.test_queryplan import (
    NEO4J,
    _change_type,
    _draft_type,
    _graph,
    _keys,
    _load,
    _publish,
    _read,
    owner,  # noqa: F401 — the fixture
)

CONDITION = {"property": "zone", "op": "eq", "value": "eu"}
READS: dict[str, tuple[dict[str, Any], str]] = {  # what a World reads of Place, and the property
    "condition": ({"conditions": {"Places.Place": CONDITION}}, "zone"),
    "field": (
        {
            "fields": [{"model": "Places", "type": "Place", "field": "time", "property": "opened"}],
            "window_to": "1947-12-31T23:59:59Z",
        },
        "opened",
    ),
}


@pytest.fixture
def places(client: TestClient, owner: dict[str, str]) -> Iterator[str]:  # noqa: F811 — the fixture
    """A Graph whose published model Places has Port and Hub, both extending the abstract Place."""
    _load("neo4j", NEO4J)
    with GraphDatabase.driver(NEO4J["uri"], auth=(NEO4J.get("username") or "neo4j", NEO4J["password"])) as driver:
        driver.execute_query("MATCH (n) SET n.zone = CASE coalesce(n.code, n.iata) WHEN 'LHR' THEN 'eu' ELSE 'us' END")
    try:
        graph = _graph(client, owner, "neo4j", NEO4J, name="parent-gone")
        draft = f"{graph}/models/Places/draft/node-types"
        client.post(f"{graph}/models", json={"name": "Places"}, headers=owner)
        properties = [{"name": "opened", "range": "date"}, {"name": "zone"}]
        for typed in (
            {"name": "Place", "abstract": True, "properties": properties},
            {"name": "Port", "extends": "Place", "properties": [{"name": "code", "key": True}]},
            {"name": "Hub", "extends": "Place", "properties": [{"name": "iata", "key": True}]},
        ):
            assert client.post(draft, json=typed, headers=owner).status_code == 201
        _publish(client, graph, owner, "Places")
        yield graph
    finally:
        _load("neo4j", NEO4J, wipe_only=True)


def _remove(client: TestClient, graph: str, owner: dict[str, str], name: str) -> None:  # noqa: F811
    key = _draft_type(client, graph, owner, "Places", name)["key"]
    removed = client.delete(f"{graph}/models/Places/draft/node-types/{key}", headers=owner)
    assert removed.status_code == 200, removed.text


def _warned(client: TestClient, graph: str, owner: dict[str, str]) -> list[str]:  # noqa: F811
    checked = client.get(f"{graph}/models/Places/draft/check", headers=owner).json()
    return [p["message"] for p in checked["prechecks"] if p["rule"] == "world"]


@pytest.mark.parametrize("read", list(READS))
def test_removing_a_parent_type_a_world_reads_is_warned_of_and_the_world_refuses_until_it_is_changed(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811
    places: str,
    read: str,
) -> None:
    filters, gone = READS[read]
    narrow = {"name": "narrow", "models": ["Places"]} | filters
    assert client.post(f"{places}/worlds", json=narrow, headers=owner).status_code == 201
    assert _keys(_read(client, places, owner, "Places.Port", "narrow")) == ["LHR"]

    for name in ("Port", "Hub"):
        shape = _draft_type(client, places, owner, "Places", name)
        _change_type(client, places, owner, "Places", shape["key"], {"extends": None})
    _remove(client, places, owner, "Place")
    warned = _warned(client, places, owner)
    _publish(client, places, owner, "Places")

    assert len(warned) == 1 and "narrow" in warned[0] and f"Places.Place.{gone}" in warned[0], warned

    port = _draft_type(client, places, owner, "Places", "Port")  # a later version does not end it
    _change_type(client, places, owner, "Places", port["key"], {"properties": [*port["properties"], {"name": "city"}]})
    _publish(client, places, owner, "Places")
    for type_ in ("Places.Port", "Places.Hub"):
        refused = _read(client, places, owner, type_, "narrow")
        assert (refused.status_code, refused.json().get("code")) == (422, "world.invalid"), refused.text
        assert "narrow" in refused.json()["detail"] and f"Places.Place.{gone}" in refused.json()["detail"]

    unchanged = {"fields": [], "conditions": {}, "set_window": True}  # what a form that cannot hold it sends
    for elsewise in ({"description": "renamed"}, {"hidden": []}, unchanged):
        assert client.patch(f"{places}/worlds/narrow", json=elsewise, headers=owner).status_code == 200
        assert _read(client, places, owner, "Places.Port", "narrow").status_code == 422, elsewise
    stored = client.get(f"{places}/worlds/narrow", headers=owner).json()
    assert bool(stored["window_to"]) == (read == "field"), stored  # emptied by a form, not by the person
    changed = client.patch(f"{places}/worlds/narrow", json={"drop_gone": True}, headers=owner)
    assert (changed.status_code, changed.json()["broken"]) == (200, []), changed.text
    assert _keys(_read(client, places, owner, "Places.Port", "narrow")) == ["JFK", "LHR"]


def test_removing_a_parent_type_whose_filter_reached_no_type_left_in_the_world_refuses_nothing(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811
    places: str,
) -> None:
    hub_opened = {"property": "opened", "op": "gte", "value": "1940-01-01"}
    worlds = (
        {"name": "hidden", "hidden": [{"model": "Places", "type": "Hub"}], "conditions": {"Places.Place": CONDITION}},
        {"name": "own", "conditions": {"Places.Place": CONDITION, "Places.Hub": hub_opened}},
    )
    for world in worlds:
        created = client.post(f"{places}/worlds", json={"models": ["Places"]} | world, headers=owner)
        assert created.status_code == 201, created.text

    hub = _draft_type(client, places, owner, "Places", "Hub")
    kept = [*hub["properties"], {"name": "opened", "range": "date"}]
    _change_type(client, places, owner, "Places", hub["key"], {"extends": None, "properties": kept})
    _remove(client, places, owner, "Port")
    _remove(client, places, owner, "Place")
    warned = _warned(client, places, owner)
    _publish(client, places, owner, "Places")

    assert warned == []
    for name in ("hidden", "own"):
        world = client.get(f"{places}/worlds/{name}", headers=owner)
        assert (world.status_code, world.json()["broken"]) == (200, []), world.text


@pytest.mark.parametrize(
    ("filters", "named", "of_the_parent"),
    [
        (
            {"conditions": {"Places.Place": CONDITION}},
            "Places.Place.zone",
            {"conditions": {"Places.Place": CONDITION | {"value": "us"}}},
        ),
        ({"hidden": [{"model": "Places", "type": "Place"}]}, "Places.Place", {"hidden": []}),
    ],
    ids=["condition", "hidden"],
)
def test_a_type_moved_from_under_a_parent_that_stays_refuses_until_it_is_chosen_for_that_type(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811
    places: str,
    filters: dict[str, Any],
    named: str,
    of_the_parent: dict[str, Any],
) -> None:
    narrow = {"name": "narrow", "models": ["Places"]} | filters
    assert client.post(f"{places}/worlds", json=narrow, headers=owner).status_code == 201

    port = _draft_type(client, places, owner, "Places", "Port")
    _change_type(client, places, owner, "Places", port["key"], {"extends": None})
    warned = _warned(client, places, owner)
    _publish(client, places, owner, "Places")

    assert len(warned) == 1 and "narrow" in warned[0] and f"{named} on Places.Port" in warned[0], warned
    same = {"conditions": {}, "hidden": []} | filters
    for save in (same, of_the_parent):  # neither chooses anything for Port
        assert client.patch(f"{places}/worlds/narrow", json=save, headers=owner).status_code == 200
        refused = _read(client, places, owner, "Places.Port", "narrow")
        assert (refused.status_code, refused.json().get("code")) == (422, "world.invalid"), save
    assert client.patch(f"{places}/worlds/narrow", json={"drop_gone": True}, headers=owner).status_code == 200
    assert _keys(_read(client, places, owner, "Places.Port", "narrow")) == ["JFK", "LHR"]


def test_drop_gone_removes_the_filter_that_is_gone_and_no_other(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811
    places: str,
) -> None:
    opened = {"model": "Places", "type": "Place", "field": "time", "property": "opened"}
    zone = {"model": "Places", "type": "Place", "field": "region", "property": "zone"}
    world = {"name": "narrow", "models": ["Places"], "window_to": "1947-12-31T23:59:59Z"}
    created = client.post(f"{places}/worlds", json=world | {"fields": [opened]}, headers=owner)
    assert created.status_code == 201, created.text
    place = _draft_type(client, places, owner, "Places", "Place")
    kept = [p for p in place["properties"] if p["name"] != "opened"]
    _change_type(client, places, owner, "Places", place["key"], {"properties": kept})
    _publish(client, places, owner, "Places")

    region = {"fields": [zone], "regions": ["eu"]}  # another filter, so the time one is still gone
    chosen = client.patch(f"{places}/worlds/narrow", json=region, headers=owner)
    assert chosen.status_code == 200 and chosen.json()["broken"], chosen.text
    dropped = client.patch(f"{places}/worlds/narrow", json={"drop_gone": True}, headers=owner)

    assert (dropped.status_code, dropped.json()["broken"]) == (200, []), dropped.text
    assert [f["field"] for f in dropped.json()["fields"]] == ["region"], dropped.text
    assert _keys(_read(client, places, owner, "Places.Port", "narrow")) == ["LHR"]


def test_removing_a_hidden_parent_type_is_warned_of_and_its_subtypes_stay_unread(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811
    places: str,
) -> None:
    narrow = {"name": "narrow", "models": ["Places"], "hidden": [{"model": "Places", "type": "Place"}]}
    assert client.post(f"{places}/worlds", json=narrow, headers=owner).status_code == 201

    for name in ("Port", "Hub"):
        shape = _draft_type(client, places, owner, "Places", name)
        _change_type(client, places, owner, "Places", shape["key"], {"extends": None})
    _remove(client, places, owner, "Place")
    warned = _warned(client, places, owner)
    _publish(client, places, owner, "Places")
    client.patch(f"{places}/worlds/narrow", json={"description": "renamed"}, headers=owner)
    refused = _read(client, places, owner, "Places.Port", "narrow")

    assert len(warned) == 1 and "Places.Place" in warned[0] and "what it hides" in warned[0], warned
    assert (refused.status_code, refused.json().get("code")) == (422, "world.invalid"), refused.text


def test_removing_the_type_a_neighbourhood_grows_from_is_warned_of(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811
    places: str,
) -> None:
    client.post(f"{places}/models/Places/draft", headers=owner)
    edge = {"name": "FEEDS", "source": "Port", "target": "Hub"}
    created = client.post(f"{places}/models/Places/draft/edge-types", json=edge, headers=owner)
    assert created.status_code == 201, created.text
    _publish(client, places, owner, "Places")
    grown = {"seed": {"type": "Places.Port"}, "via": ["Places.FEEDS"]}
    world = {"name": "around", "models": ["Places"], "neighbourhood": grown}
    created = client.post(f"{places}/worlds", json=world, headers=owner)
    assert created.status_code == 201, created.text

    client.post(f"{places}/models/Places/draft", headers=owner)
    feeds = client.get(f"{places}/models/Places", headers=owner).json()["draft_version"]["edge_types"][0]["key"]
    assert client.delete(f"{places}/models/Places/draft/edge-types/{feeds}", headers=owner).status_code == 200
    _remove(client, places, owner, "Port")
    warned = _warned(client, places, owner)

    assert sorted(w.split(" filters on ")[1].split(",")[0] for w in warned) == ["Places.FEEDS", "Places.Port"], warned


@pytest.mark.parametrize(
    ("filters", "named"),
    [
        ({"conditions": {"Places.Port": CONDITION}}, "Places.Port.zone"),
        ({"hidden": [{"model": "Places", "type": "Port"}]}, "Places.Port"),
    ],
    ids=["condition", "hidden"],
)
def test_a_type_removed_and_added_again_is_warned_of_and_the_world_refuses_until_it_is_chosen(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811
    places: str,
    filters: dict[str, Any],
    named: str,
) -> None:
    narrow = {"name": "narrow", "models": ["Places"]} | filters
    assert client.post(f"{places}/worlds", json=narrow, headers=owner).status_code == 201

    _remove(client, places, owner, "Port")
    port = {"name": "Port", "extends": "Place", "properties": [{"name": "code", "key": True}]}
    added = client.post(f"{places}/models/Places/draft/node-types", json=port, headers=owner)
    assert added.status_code == 201, added.text
    warned = _warned(client, places, owner)
    _publish(client, places, owner, "Places")
    refused = _read(client, places, owner, "Places.Port", "narrow")

    assert len(warned) == 1 and named in warned[0], warned
    assert (refused.status_code, refused.json().get("code")) == (422, "world.invalid"), refused.text
    again = client.patch(f"{places}/worlds/narrow", json=filters, headers=owner)  # chosen on the new type
    assert (again.status_code, again.json()["broken"]) == (200, []), again.text


def test_publishing_the_older_version_again_brings_back_the_filter_a_later_save_did_not_name(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811
    places: str,
) -> None:
    narrow = {"name": "narrow", "models": ["Places"], "conditions": {"Places.Place": CONDITION}}
    assert client.post(f"{places}/worlds", json=narrow, headers=owner).status_code == 201
    for name in ("Port", "Hub"):
        shape = _draft_type(client, places, owner, "Places", name)
        _change_type(client, places, owner, "Places", shape["key"], {"extends": None})
    _remove(client, places, owner, "Place")
    _publish(client, places, owner, "Places")
    assert client.patch(f"{places}/worlds/narrow", json={"hidden": []}, headers=owner).status_code == 200

    restored = client.post(f"{places}/models/Places/draft", params={"from": 1}, headers=owner)
    assert restored.status_code == 201, restored.text
    _publish(client, places, owner, "Places")

    assert _keys(_read(client, places, owner, "Places.Port", "narrow")) == ["LHR"]
