"""A platform admin manages people, never what they own; the last one cannot be removed."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import User
from invana.backend.access.record.recorder import UsageDaily
from tests.api.test_auth import _bearer, _sign_in
from tests.conftest import Account

NEO4J = {"uri": "bolt://localhost:1", "username": "neo4j", "password": "x"}  # saved, never contacted


def _headers(client: TestClient, account: Account) -> dict[str, str]:
    return _bearer(_sign_in(client, account))


def test_a_user_who_is_not_a_platform_admin_is_refused_the_user_routes(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    ada = _headers(client, add_user("ada"))

    listed = client.get("/api/users", headers=ada)
    created = client.post(
        "/api/users",
        json={"username": "bob", "email": "bob@example.com", "password": "bob-password-123"},
        headers=ada,
    )

    assert (listed.status_code, created.status_code) == (403, 403)
    assert listed.json()["code"] == "permission_denied"


def test_a_platform_admin_lists_adds_and_changes_people(client: TestClient, add_user: Callable[..., Account]) -> None:
    grace = _headers(client, add_user("grace", admin=True))
    add_user("ada")

    everyone = client.get("/api/users", headers=grace).json()
    found = client.get("/api/users", params={"search": "AD", "admin": False}, headers=grace).json()
    admins = client.get("/api/users", params={"admin": True}, headers=grace).json()
    made = client.post(
        "/api/users",
        json={"username": "Bob", "email": "bob@example.com", "password": "bob-password-123", "is_platform_admin": True},
        headers=grace,
    )
    again = client.post(
        "/api/users",
        json={"username": "bob", "email": "bob2@example.com", "password": "bob-password-123"},
        headers=grace,
    )
    bob = made.json()
    changed = client.patch(
        f"/api/users/{bob['id']}", json={"display_name": "Bob B.", "is_platform_admin": False}, headers=grace
    )
    reset = client.patch(f"/api/users/{bob['id']}", json={"password": "a-new-start-password-1"}, headers=grace)
    login = client.post("/api/auth/login", json={"username": "bob", "password": "a-new-start-password-1"})
    events = client.get("/api/access/events", params={"action": "user_changed"}, headers=grace).json()["events"]

    assert everyone["total"] == 2 and [u["username"] for u in everyone["users"]] == ["ada", "grace"]
    assert [u["username"] for u in found["users"]] == ["ada"] and [u["username"] for u in admins["users"]] == ["grace"]
    assert made.status_code == 201 and bob["username"] == "bob" and bob["must_change_password"] is True
    assert bob["is_platform_admin"] is True and bob["is_active"] is True
    assert again.status_code == 409
    assert changed.status_code == 200 and changed.json()["is_platform_admin"] is False
    assert reset.status_code == 200 and login.json()["user"]["must_change_password"] is True
    assert events[0]["detail"]["password_set"] is True
    assert events[1]["detail"]["before"]["is_platform_admin"] is True and events[1]["detail"]["after"] == {
        "display_name": "Bob B.",
        "is_platform_admin": False,
    }


def test_a_taken_username_is_refused_to_a_new_user(client: TestClient, add_user: Callable[..., Account]) -> None:
    grace = _headers(client, add_user("grace", admin=True))
    ada = add_user("ada")
    me = _headers(client, ada)
    client.patch("/api/auth/me", json={"username": "ada-l", "current_password": ada.password}, headers=me)

    reserved = client.post(
        "/api/users",
        json={"username": "ada", "email": "new@example.com", "password": "new-password-1234"},
        headers=grace,
    )

    assert reserved.status_code == 409 and reserved.json()["code"] == "username_taken"


def test_the_last_active_platform_admin_can_be_neither_demoted_nor_switched_off(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    grace = add_user("grace", admin=True)
    headers = _headers(client, grace)
    me = client.get("/api/auth/me", headers=headers).json()

    demoted = client.patch(f"/api/users/{me['id']}", json={"is_platform_admin": False}, headers=headers)
    off = client.patch(f"/api/users/{me['id']}", json={"is_active": False}, headers=headers)
    deactivated = client.post("/api/auth/deactivate", json={"username": "grace"}, headers=headers)
    other = client.post(
        "/api/users",
        json={
            "username": "lin",
            "email": "lin@example.com",
            "password": "lin-password-1234",
            "is_platform_admin": True,
        },
        headers=headers,
    ).json()
    before = client.get("/api/auth/me", headers=headers).json()
    later = client.patch(f"/api/users/{me['id']}", json={"is_platform_admin": False}, headers=headers)

    assert me["last_admin"] is True and before["last_admin"] is False
    assert [r.status_code for r in (demoted, off, deactivated)] == [409, 409, 409]
    assert {r.json()["code"] for r in (demoted, off, deactivated)} == {"last_admin"}
    assert other["is_platform_admin"] is True and later.status_code == 200


def test_a_platform_admin_neither_sees_nor_changes_what_another_user_owns(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    grace = _headers(client, add_user("grace", admin=True))
    ada = _headers(client, add_user("ada"))
    body = {"name": "people", "kind": "neo4j", "config": NEO4J}
    connection = client.post("/api/connections", json=body, headers=ada).json()
    client.post("/api/graphs", json={"name": "people", "connection_id": connection["id"]}, headers=ada)

    seen = [
        client.get("/api/connections", headers=grace).json(),
        client.get("/api/graphs", headers=grace).json(),
    ]
    reads = [
        client.get("/api/graphs/people", headers=grace),
        client.patch(f"/api/connections/{connection['id']}", json={"name": "mine"}, headers=grace),
        client.delete(f"/api/connections/{connection['id']}", headers=grace),
        client.get("/api/graphs/people/models", headers=grace),
    ]

    assert seen == [[], []]
    assert [r.status_code for r in reads] == [404, 404, 404, 404]
    assert client.get("/api/graphs/people", headers=ada).status_code == 200


def test_the_list_carries_each_persons_calls_over_the_window_and_only_theirs(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    grace = _headers(client, add_user("grace", admin=True))
    ada = _headers(client, add_user("ada"))
    add_user("bob")
    made = client.post("/api/connections", json={"name": "people", "kind": "neo4j", "config": NEO4J}, headers=ada)
    today = datetime.now(UTC).date()

    async def seed() -> None:
        state = client.app.state
        async with state.database.session() as session:
            ids = {u.username: u.id for u in await session.scalars(select(User))}
            rows = (  # (person, days ago, tool, calls, refused, failed, tokens in, tokens out)
                ("ada", 0, "read_schema", 5, 1, 2, 10, 20),
                ("ada", 3, "generate", 4, 0, 1, 100, 200),
                ("ada", 40, "read_schema", 99, 9, 9, 999, 999),  # past the window
                ("grace", 0, "read_schema", 7, 0, 0, 0, 0),
            )
            for who, ago, tool, calls, refused, failed, tokens_in, tokens_out in rows:
                session.add(
                    UsageDaily(
                        day=today - timedelta(days=ago),
                        connection_id=made.json()["id"],
                        tool=tool,
                        user_id=ids[who],
                        calls=calls,
                        refused=refused,
                        failed=failed,
                        duration_buckets=[0] * 15,
                        tokens_in=tokens_in,
                        tokens_out=tokens_out,
                    )
                )

    client.portal.call(seed)

    listed = client.get("/api/users", headers=grace).json()["users"]
    by_name = {u["username"]: u["usage"] for u in listed}
    short = client.get("/api/users", params={"days": 2}, headers=grace).json()["users"]

    assert by_name["ada"] == {"days": 30, "calls": 9, "refused": 1, "failed": 3, "tokens_in": 110, "tokens_out": 220}
    assert by_name["grace"]["calls"] == 7
    assert by_name["bob"] == {"days": 30, "calls": 0, "refused": 0, "failed": 0, "tokens_in": 0, "tokens_out": 0}
    assert {u["username"]: u["usage"]["calls"] for u in short}["ada"] == 5  # 3 days ago is outside 2 days


def test_usage_days_must_be_between_1_and_90_and_is_refused_to_a_user_who_is_not_a_platform_admin(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    grace = _headers(client, add_user("grace", admin=True))
    ada = _headers(client, add_user("ada"))

    zero = client.get("/api/users", params={"days": 0}, headers=grace)
    over = client.get("/api/users", params={"days": 91}, headers=grace)
    refused = client.get("/api/users", params={"days": 30}, headers=ada)

    assert (zero.status_code, over.status_code, refused.status_code) == (422, 422, 403)
