"""Which session a request belongs to, read from its access token."""

from collections.abc import Callable

from fastapi.testclient import TestClient

from invana.testing import Account


def test_a_new_password_keeps_the_session_that_changed_it_without_its_refresh_cookie(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    account = add_user("ada")

    def sign_in() -> dict[str, str]:
        login = client.post("/api/auth/login", json={"username": "ada", "password": account.password})
        client.cookies.clear()
        return {"Authorization": f"Bearer {login.json()['access_token']}"}

    there, here = sign_in(), sign_in()

    changed = client.post(
        "/api/auth/password",
        json={"current_password": account.password, "new_password": "a-new-password-1"},
        headers=here,
    )

    assert changed.status_code == 204
    assert client.get("/api/auth/me", headers=here).status_code == 200
    assert client.get("/api/auth/me", headers=there).status_code == 401
