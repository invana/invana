"""Extensions: a package's routes mount through the ``invana.extensions`` entry point and the seam it sets replaces
Invana's (here the Approver); a route it claims that is taken stops the start.

The Approver test runs against the test Postgres and the local stand-in for Ollama of ``test_tool_modes``.
"""

from collections.abc import Callable
from importlib.metadata import EntryPoint

import pytest
from fastapi.testclient import TestClient

from invana.api.app import create_app
from invana.api.extensions import ENTRY_POINTS, ExtensionClash, load_extensions
from invana.backend.core.config import Settings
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
        admin = _bearer(client, add_user("ada", admin=True))
        request = _ask(client, owner, _session(client, owner, _setup(client, owner, ollama, "ask")))["request"][0]

        hello = client.get("/api/extension-test")
        own = client.post(f"/api/assistant/requests/{request['id']}/approve", json={"scope": "once"}, headers=owner)
        approved = _stream(client, f"/api/assistant/requests/{request['id']}/approve", admin, {"scope": "once"})

    assert hello.json() == {"from": "the package"}
    assert own.status_code == 404
    assert [s["outcome"] for s in approved["step"]] == ["ok"] and approved["done"][0]["state"] == "answered"


def test_a_package_claiming_a_taken_route_stops_the_start(settings: Settings) -> None:
    app = create_app(settings)

    with pytest.raises(ExtensionClash, match=r"clash_package .* claims GET /health"):
        load_extensions(app, app.state.services, [_entry("tests.api.clash_package", function=False)])
