"""Attach a cap: an LLM with no cap names its connection, Fix writes Invana's step attaching Metadata only, accepting
it attaches it; and a switch that is off names its connection and the switch, so a page can open it.

Runs against ``neo4j`` and Postgres, as the other assistant tests; the step is written without asking the LLM.
"""

import uuid
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from invana.backend.connectors.guard import Access
from invana.backend.connectors.sources.graph.tools import PROFILE_DATA
from invana.backend.core.errors import PermissionDenied
from tests.api.test_assistant import SESSIONS, _builtin, _setup, _start, airports, loopback  # noqa: F401 — fixtures
from tests.conftest import Account

pytestmark = pytest.mark.usefixtures("loopback", "airports")


def _uncapped(client: TestClient, add_user: Callable[..., Account]) -> tuple[dict, str, str, str]:
    """Ollama's connection with its cap taken off, and a Model session on it: the person's headers, the model
    assistant's id, the session's id and the connection's."""
    _, admin, _ = _setup(client, add_user)
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    ollama = next(c["id"] for c in client.get("/api/connections", headers=admin).json() if c["name"] == "ollama")
    assert client.delete(
        f"/api/policies/{starter}/attachments", params={"connection_id": ollama}, headers=admin
    ).is_success
    model = _builtin(client, admin, "model")
    session = _start(client, admin, model).json()["id"]
    return admin, model, session, ollama


def test_fix_on_an_llm_with_no_cap_writes_invanas_step_and_accepting_it_attaches_metadata_only(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin, model, session_id, ollama = _uncapped(client, add_user)

    problem = next(
        p
        for p in client.get("/api/assistant/ready", params={"agent": model}, headers=admin).json()["problems"]
        if p["code"] == "access.no_cap"
    )
    fix = client.post(f"{SESSIONS}/{session_id}/cap/fix", json={"connection_id": ollama}, headers=admin).json()
    again = client.post(f"{SESSIONS}/{session_id}/cap/fix", json={"connection_id": ollama}, headers=admin).json()
    turns = client.get(f"{SESSIONS}/{session_id}", headers=admin).json()["turns"]
    accepted = client.post(f"/api/assistant/proposals/{fix['id']}/steps/1/accept", headers=admin)
    after = client.get("/api/assistant/ready", params={"agent": model}, headers=admin).json()["problems"]
    stale = client.post(f"{SESSIONS}/{session_id}/cap/fix", json={"connection_id": ollama}, headers=admin)

    assert problem["connection_id"] == ollama  # the banner needs it to ask for the Fix
    assert (fix["author"], fix["turn_id"], turns) == ("invana", None, [])  # no LLM was asked: no turn
    [step] = fix["steps"]
    assert (step["kind"], step["target"]["policy"], step["target"]["connection"], step["state"]) == (
        "cap.attach",
        "Metadata only",
        "ollama",
        "open",
    )
    assert again["id"] == fix["id"]  # one open Fix per connection
    assert accepted.status_code == 200 and [p["code"] for p in after if p["code"] == "access.no_cap"] == []
    assert stale.status_code == 409  # it has a cap now


def test_fix_on_no_such_connection_is_not_found_and_a_step_capped_meanwhile_goes_stale(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    admin, _, session_id, ollama = _uncapped(client, add_user)
    nobody = client.post(f"{SESSIONS}/{session_id}/cap/fix", json={"connection_id": str(uuid.uuid4())}, headers=admin)
    fix = client.post(f"{SESSIONS}/{session_id}/cap/fix", json={"connection_id": ollama}, headers=admin).json()
    starter = client.get("/api/policies", headers=admin).json()[0]["id"]
    client.post(
        f"/api/policies/{starter}/attachments", json={"connection_id": ollama}, headers=admin
    )  # capped meanwhile
    accepted = client.post(f"/api/assistant/proposals/{fix['id']}/steps/1/accept", headers=admin)

    assert nobody.status_code == 404
    assert accepted.status_code == 409 and "has a cap now" in accepted.json()["detail"]


def test_a_switch_that_is_off_names_its_connection_and_the_switch() -> None:
    connection = uuid.uuid4()
    access = Access("airways-db", {PROFILE_DATA.name: False}, None, connection)

    with pytest.raises(PermissionDenied) as refused:
        access.require(PROFILE_DATA)

    assert refused.value.extra == {"connection_id": str(connection), "tab": "tools", "switch": PROFILE_DATA.name}
    with pytest.raises(PermissionDenied) as nameless:
        Access("airways-db", {PROFILE_DATA.name: False}).require(PROFILE_DATA)
    assert nameless.value.extra == {}  # no connection known, nothing to open
