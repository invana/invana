"""Extensions: a package's routes mount through the ``invana.extensions`` entry point and the seam it sets replaces
Invana's (here the Approver, and the user hooks the API and the CLI both ask); a route it claims that is taken stops
the start.

The Approver test runs against the test Postgres and the local stand-in for Ollama of ``test_tool_modes``.
"""

from collections.abc import Callable
from importlib.metadata import EntryPoint

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from invana.api import extensions
from invana.api.app import create_app
from invana.api.extensions import ENTRY_POINTS, ExtensionClash, load_extensions
from invana.backend.core.config import Settings, get_settings
from invana.cli.main import app as cli
from tests.api.test_connections import _bearer
from tests.api.test_tool_modes import _ask, _session, _setup, _stream, ollama  # noqa: F401 - the fixture
from tests.conftest import Account


def _entry(module: str, function: bool = True) -> EntryPoint:
    """An entry point naming ``module``'s ``register``, or (``function=False``) the module itself."""
    value = f"{module}:register" if function else module
    return EntryPoint(name=module.rsplit(".", 1)[1], value=value, group=ENTRY_POINTS)


def test_a_packages_route_mounts_and_its_approver_decides_who_may_approve(
    ollama: str,  # noqa: F811 - the imported fixture
    settings: Settings,
    add_user: Callable[..., Account],
) -> None:
    app = create_app(settings)
    load_extensions(app, app.state.services, [_entry("tests.api.extension_package")])
    with TestClient(app) as client:
        owner = _bearer(client, add_user("grace"))
        reviewer = _bearer(client, add_user("ada"))
        request = _ask(client, owner, _session(client, owner, _setup(client, owner, ollama, "ask")))["request"][0]

        hello = client.get("/api/extension-test")
        own = client.post(f"/api/assistant/requests/{request['id']}/approve", json={"scope": "once"}, headers=owner)
        approved = _stream(client, f"/api/assistant/requests/{request['id']}/approve", reviewer, {"scope": "once"})

    assert hello.json() == {"from": "the package"}
    assert own.status_code == 404
    assert [s["outcome"] for s in approved["step"]] == ["ok"] and approved["done"][0]["state"] == "answered"


def test_a_package_claiming_a_taken_route_stops_the_start(settings: Settings) -> None:
    app = create_app(settings)

    with pytest.raises(ExtensionClash, match=r"clash_package .* claims GET /health"):
        load_extensions(app, app.state.services, [_entry("tests.api.clash_package", function=False)])


@pytest.mark.parametrize("packages", [["tests.api.refusing_package"], []], ids=["refusing hook", "Invana's hook"])
def test_a_user_hook_that_refuses_keeps_the_user_on_from_the_cli_and_the_api(
    packages: list[str],
    settings: Settings,
    database_url: str,
    add_user: Callable[..., Account],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    found = [_entry(package) for package in packages]
    monkeypatch.setattr(extensions, "entry_points", lambda group: found)  # the installed packages, as the test names
    monkeypatch.setenv("INVANA_DATABASE_URL", database_url)
    get_settings.cache_clear()
    grace, ada = add_user("grace"), add_user("ada")
    with TestClient(create_app(settings)) as client:
        headers = _bearer(client, ada)

        off = CliRunner().invoke(cli, ["users", "set-active", "--username", "grace", "--off"])
        own = client.post("/api/auth/deactivate", json={"username": "ada"}, headers=headers)
        signs_in = {
            account.username: client.post(
                "/api/auth/login", json={"username": account.username, "password": account.password}
            ).status_code
            for account in (grace, ada)
        }
    get_settings.cache_clear()

    if packages:
        assert off.exit_code == 1 and "grace stays on." in off.output
        assert own.status_code == 409 and own.json()["code"] == "test.keep_everyone"
        assert signs_in == {"grace": 200, "ada": 200}
    else:
        assert off.exit_code == 0, off.output
        assert own.status_code == 204
        assert signs_in == {"grace": 401, "ada": 401}
