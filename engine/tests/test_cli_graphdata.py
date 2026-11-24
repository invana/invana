"""The command line as the signed-in user: login, a folder loaded end to end, records read, and logout refusing.

Runs against the test database, ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of the
Graph Data tests. The saved login goes to a temporary config directory.
"""

import json
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from typer.testing import CliRunner

from invana.backend.access.roles import Role
from invana.cli.main import app
from tests.api.test_connections import _bearer
from tests.api.test_storage import bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import AIRPORTS, COUNTRIES, _model, air  # noqa: F401 - the fixture
from tests.conftest import Account
from tests.test_cli import on_test_database  # noqa: F401 - the fixture

runner = CliRunner()
ROUTES = b"from,to,since\nBER,DE,1990\nCDG,FR,1974\n"


@pytest.fixture
def folder(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """``Airport.csv``, ``Country.csv`` and ``In.csv``, and a config directory of the test's own."""
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.delenv("INVANA_TOKEN", raising=False)
    data = tmp_path / "air"
    data.mkdir()
    (data / "In.csv").write_bytes(ROUTES)
    (data / "Airport.csv").write_bytes(AIRPORTS)
    (data / "Country.csv").write_bytes(COUNTRIES)
    (data / "notes.csv").write_bytes(b"a\n1\n")
    return data


@pytest.mark.usefixtures("on_test_database", "bucket", "air")
def test_a_signed_in_user_loads_a_folder_end_to_end_and_is_refused_once_logged_out(
    client: TestClient, add_user: Callable[..., Account], folder: Path
) -> None:
    admin = _bearer(client, add_user("grace", role=Role.ADMIN))
    sam = add_user("sam", role=Role.MODELLER)
    _model(client, admin)

    first = runner.invoke(app, ["login", "--username", "sam"], input=f"{sam.password}\n")
    login = runner.invoke(app, ["login", "--username", "sam"], input=f"{sam.password}\n")
    who = runner.invoke(app, ["whoami"])
    loaded = runner.invoke(app, ["loads", "create", "air", str(folder), "--model", "Air", "--run", "--yes"])
    listed = runner.invoke(app, ["loads", "list", "air", "--json"])
    airports = runner.invoke(app, ["records", "list", "air", "--model", "Air", "--type", "Airport", "--json"])
    keys = client.get("/api/auth/api-keys", headers=_bearer(client, sam)).json()
    out = runner.invoke(app, ["logout"])
    refused = runner.invoke(app, ["loads", "list", "air"])
    wrong = runner.invoke(app, ["loads", "list", "air", "--token", "inv_not-a-key"])

    assert first.exit_code == 0 and login.exit_code == 0, login.output
    assert who.exit_code == 0 and who.stdout.startswith("sam (modeller) · api_key inv_")
    assert loaded.exit_code == 0, loaded.output
    assert "skipped notes.csv" in loaded.output
    loads = json.loads(listed.stdout)
    assert [(x["type"], x["state"], x["by"]) for x in loads] == [
        ("In", "written", "sam"),
        ("Country", "written", "sam"),
        ("Airport", "partly", "sam"),
    ]
    assert [r["key"] for r in json.loads(airports.stdout)["records"]] == ["BER", "CDG"]
    assert [k["name"].startswith("cli · ") for k in keys] == [True]  # the second login replaced the first key
    assert out.exit_code == 0 and "Signed out sam." in out.stdout
    assert refused.exit_code == 1 and "invana login" in refused.output
    assert wrong.exit_code == 1
