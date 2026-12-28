"""A World whose area lost a place: saving it without another area keeps it refusing, another area ends it."""

from fastapi.testclient import TestClient

from tests.api.test_queryplan import EUROPE, _change_type, _draft_type, _publish, _read, _stitched, owner  # noqa: F401


def test_saving_a_world_with_the_area_that_lost_its_place_keeps_it_refusing_until_the_area_is_another(
    client: TestClient,
    owner: dict[str, str],  # noqa: F811 — the fixture
) -> None:
    for graph in _stitched(client, owner, "neo4j"):
        europe = {"name": "europe", "models": ["Ports", "Hubs"], "bbox": EUROPE}
        assert client.post(f"{graph}/worlds", json=europe, headers=owner).status_code == 201
        hub = _draft_type(client, graph, owner, "Hubs", "Hub")
        _change_type(client, graph, owner, "Hubs", hub["key"], {"geo": None})
        _publish(client, graph, owner, "Hubs")

        same = {"description": "Ports of Europe", "set_bbox": True, "bbox": EUROPE}
        saved = client.patch(f"{graph}/worlds/europe", json=same, headers=owner)
        refused = _read(client, graph, owner, "Ports.Port", "europe")
        another = {"set_bbox": True, "bbox": [30, -15, 60, 30]}
        changed = client.patch(f"{graph}/worlds/europe", json=another, headers=owner)

        assert (saved.status_code, saved.json()["broken"]) == (200, ["the place of Hubs.Hub"]), saved.text
        assert (refused.status_code, refused.json()["code"]) == (422, "world.invalid"), refused.text
        assert (changed.status_code, changed.json()["broken"]) == (200, []), changed.text
        assert _read(client, graph, owner, "Ports.Port", "europe").status_code == 200
