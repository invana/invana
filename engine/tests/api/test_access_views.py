"""The views behind the Access and Agents boards: what sees nothing, the map, what limits a policy, who gains from
a change, each LLM with its cap, and how each policy fits an agent's job.

Runs on the test Postgres and the e2e ``ollama``; the tabs used are Tools (a webhook server), so no graph database
is touched.
"""

import os
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tests.api.test_connections import _bearer
from tests.conftest import Account

OLLAMA = os.environ.get("INVANA_TEST_OLLAMA_URL", "http://127.0.0.1:11435")
LLM = "qwen2.5:0.5b"


@pytest.fixture(autouse=True)
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")


def _world(client: TestClient, admin: dict[str, str]) -> dict[str, str]:
    """An LLM in use and set as the default, a webhook server, an agent whose job switches the webhook's send on."""
    llm = client.post(
        "/api/connections", json={"name": "lab", "kind": "ollama", "config": {"url": OLLAMA}}, headers=admin
    ).json()["id"]
    client.patch(f"/api/connections/{llm}/llms", json={"llms": {LLM: {"in_use": True}}}, headers=admin)
    client.put("/api/llm-defaults", json={"assistant": {"connection_id": llm, "llm": LLM}}, headers=admin)
    hook = client.post(
        "/api/connections",
        json={"name": "alerts", "kind": "webhook", "config": {"url": "https://example.com/hook"}},
        headers=admin,
    ).json()["id"]
    agent = client.post("/api/agents", json={"name": "Pager", "instructions": "Send an alert."}, headers=admin).json()
    return {"llm": llm, "hook": hook, "agent": agent["id"]}


def test_what_sees_nothing_and_the_map_follow_what_is_attached(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))
    w = _world(client, admin)

    before = client.get("/api/policies/sees-nothing", headers=admin).json()
    job = client.post(
        "/api/policies",
        json={"name": "Pager job", "tools": [{"connection_id": w["hook"], "tool": "send", "on": True}]},
        headers=admin,
    ).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": w["agent"]}, headers=admin)
    after = client.get("/api/policies/sees-nothing", headers=admin).json()
    the_map = client.get("/api/policies/overview", headers=admin).json()

    assert sorted((s["kind"], s["name"]) for s in before) == [("agent", "Pager"), ("llm", "lab"), ("mcp", "alerts")]
    assert sorted((s["kind"], s["name"]) for s in after) == [("llm", "lab"), ("mcp", "alerts")]
    pager = next(a for a in the_map["agents"] if a["name"] == "Pager")
    assert (pager["status"], pager["job_id"], sorted(pager["sends_to"])) == ("ok", job, sorted([w["llm"], w["hook"]]))
    assert pager["to_cloud"] is True  # the webhook is outside the network
    assert {d["name"]: (d["kind"], d["private"], d["cap_id"]) for d in the_map["destinations"]} == {
        "lab": ("llm", True, None),
        "alerts": ("mcp", False, None),
    }
    assert next(p for p in the_map["policies"] if p["id"] == job)["used_as"] == ["job"]


def test_limits_name_each_destination_and_impact_names_who_gains_a_tool(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))
    w = _world(client, admin)
    tabs = {"name": "Pager job", "tools": [{"connection_id": w["hook"], "tool": "send", "on": False}]}
    job = client.post("/api/policies", json=tabs, headers=admin).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": w["agent"]}, headers=admin)
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": w["llm"]}, headers=admin)

    held = client.get(f"/api/policies/{job}/limits", headers=admin).json()
    gains = client.post(
        f"/api/policies/{job}/impact",
        json={**tabs, "tools": [{"connection_id": w["hook"], "tool": "send", "on": True}]},
        headers=admin,
    ).json()

    assert {(h["destination"], h["cap"]) for h in held} == {("lab", "Metadata only"), ("alerts", None)}
    assert [(g["agent"], g["destination"], g["tools"]) for g in gains] == [
        ("Pager", "lab", ["send"]),
        ("Pager", "alerts", ["send"]),
    ]


def test_each_llm_shows_its_cap_and_what_the_agent_would_get_there(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))
    w = _world(client, admin)
    job = client.post("/api/policies", json={"name": "Pager job"}, headers=admin).json()["id"]
    client.post(f"/api/policies/{job}/attachments", json={"agent_id": w["agent"]}, headers=admin)

    new_agent = client.get("/api/agents/llms", headers=admin).json()
    uncapped = client.get(f"/api/agents/{w['agent']}/llms", headers=admin).json()
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": w["llm"]}, headers=admin)
    capped = client.get(f"/api/agents/{w['agent']}/llms", headers=admin).json()

    assert [(c["llm"], c["cap"], c["gets"], c["private"]) for c in new_agent] == [(LLM, None, None, True)]
    assert [(c["cap"], c["gets"]) for c in uncapped] == [(None, "nothing")]
    assert [(c["cap"], c["gets"]) for c in capped] == [("Metadata only", "all")]


def test_a_policy_that_leaves_a_needed_tool_off_is_short_and_one_that_switches_it_on_fits(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))
    w = _world(client, admin)
    on = {"name": "Pager on", "tools": [{"connection_id": w["hook"], "tool": "send", "on": True}]}
    client.post("/api/policies", json=on, headers=admin)

    fits = client.post("/api/policies/fit", json={"agent_id": w["agent"]}, headers=admin).json()

    by_name = {f["policy"]: (f["verdict"], f["refused"]) for f in fits}
    assert by_name["Pager on"] == ("fits", [])
    assert by_name["Metadata only"] == ("short", ["alerts/send"])
    assert fits[0]["policy"] == "Pager on"


def test_drafting_by_an_llm_sends_nothing_to_one_without_a_cap(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin = _bearer(client, add_user("grace", admin=True))
    w = _world(client, admin)
    ask = {"agent_id": w["agent"]}

    uncapped = client.post("/api/policies/suggest", json=ask, headers=admin).json()
    steps_before = client.get("/api/activity/events", headers=admin).json()["total"]
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    client.post(f"/api/policies/{starter}/attachments", json={"connection_id": w["llm"]}, headers=admin)
    capped = client.post("/api/policies/suggest", json=ask, headers=admin).json()
    steps = client.get("/api/activity/events", params={"kind": "llm"}, headers=admin).json()

    assert uncapped["source"] == "names"
    assert steps_before == 0  # nothing was sent to the uncapped LLM
    assert capped["source"] in ("llm", "names")  # a 0.5B LLM may answer with no JSON; then the names it spells out
    assert steps["total"] == 1
    assert all(t["on"] is False for t in capped["tools"])
