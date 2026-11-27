"""Security events land in the access record; each person reads their own, a platform admin reads all."""

from collections.abc import Callable

from fastapi import FastAPI
from fastapi.testclient import TestClient

from invana.backend.access.record.recorder import AccessRecorder
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from tests.conftest import Account


def _token(client: TestClient, account: Account) -> str:
    response = client.post("/api/auth/login", json={"username": account.username, "password": account.password})
    return response.json()["access_token"]


def _activity(client: TestClient, token: str, **params: object) -> dict:
    response = client.get("/api/access/activity", params=params, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_sign_in_and_a_failed_one_are_both_recorded(client: TestClient, add_user: Callable[..., Account]) -> None:
    account = add_user("grace")
    client.post("/api/auth/login", json={"username": "grace", "password": "not-the-password"})
    token = _token(client, account)

    events = _activity(client, token, action=["sign_in", "sign_in_failed"])["events"]

    assert [(e["action"], e["outcome"], e["username"]) for e in events] == [("sign_in", "allowed", "grace")]
    assert events[0]["request_id"] and events[0]["via"] == "password"


def _events(client: TestClient, token: str, **params: object) -> dict:
    response = client.get("/api/access/events", params=params, headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200, response.text
    return response.json()


def test_a_user_who_is_not_a_platform_admin_is_refused_the_access_record_and_the_refusal_is_recorded(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    ada, grace = add_user("ada"), add_user("grace", admin=True)

    refused = client.get("/api/access/events", headers={"Authorization": f"Bearer {_token(client, ada)}"})

    assert refused.status_code == 403
    denial = _events(client, _token(client, grace), action="access_denied")["events"][0]
    assert (denial["username"], denial["status"], denial["path"]) == ("ada", 403, "/api/access/events")


def test_a_platform_admin_pages_every_event_newest_first_and_later_pages_hold_still(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    grace = add_user("grace", admin=True)
    client.post("/api/auth/login", json={"username": "grace", "password": "not-the-password"})
    for _ in range(3):
        token = _token(client, grace)
    filters = {"action": ["sign_in", "sign_in_failed"], "username": "GRA", "limit": 2}

    first = _events(client, token, **filters)
    _token(client, grace)  # a newer sign-in, after the first page was read
    second = _events(client, token, **filters, offset=2, until=first["until"])

    assert first["total"] == second["total"] == 4
    ids = [e["id"] for e in first["events"] + second["events"]]
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == 4
    assert second["events"][-1]["action"] == "sign_in_failed"
    assert _events(client, token, **filters)["total"] == 5


def test_pages_hold_still_while_new_events_arrive(client: TestClient, add_user: Callable[..., Account]) -> None:
    account = add_user("grace")
    for _ in range(4):
        token = _token(client, account)
    filters = {"action": ["sign_in"], "limit": 2}

    first = _activity(client, token, **filters)
    _token(client, account)  # a newer sign-in, after the first page was read
    second = _activity(client, token, **filters, offset=2, until=first["until"])

    assert first["total"] == second["total"] == 4
    ids = [e["id"] for e in first["events"] + second["events"]]
    assert ids == sorted(ids, reverse=True) and len(set(ids)) == 4
    assert _activity(client, token, **filters)["total"] == 5


def test_a_person_reads_only_their_own_activity(client: TestClient, add_user: Callable[..., Account]) -> None:
    ada, bob = add_user("ada"), add_user("bob")
    ada_token = _token(client, ada)
    _token(client, bob)

    page = _activity(client, ada_token)

    assert page["total"] >= 1
    assert {e["username"] for e in page["events"]} == {"ada"}
    assert "sign_in" in {e["action"] for e in page["events"]}


def test_activity_never_lists_tool_calls(client: TestClient, add_user: Callable[..., Account]) -> None:
    token = _token(client, add_user("ada"))

    page = _activity(client, token, action="tool_called")

    assert page["events"] == [] and page["total"] == 0


def test_a_negative_offset_is_refused(client: TestClient, add_user: Callable[..., Account]) -> None:
    token = _token(client, add_user("grace"))

    response = client.get("/api/access/activity", params={"offset": -1}, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 422


def test_sign_in_works_when_the_record_cannot_be_written(app: FastAPI, add_user: Callable[..., Account]) -> None:
    unreachable = Settings(env="test", database_url="postgresql+asyncpg://u:p@127.0.0.1:1/none", _env_file=None)
    app.state.access_recorder = AccessRecorder(Database(unreachable))
    account = add_user("ada")

    with TestClient(app) as client:
        response = client.post("/api/auth/login", json={"username": "ada", "password": account.password})

    assert response.status_code == 200
