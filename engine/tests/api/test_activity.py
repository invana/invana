"""A Graph's days: a query, a load and a drift check each add to today's row, on the model's and the Graph's.

Runs against ``neo4j-test``, ``s3-test`` and ``postgres-test``, on the ``Air`` model of the Graph Data tests.
"""

from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient

from tests.api.test_connections import _bearer
from tests.api.test_graphdata import AIRPORT, GRAPH, _settled
from tests.api.test_storage import bucket  # noqa: F401 - the fixture
from tests.backend.graphdata.test_loads import AIRPORTS, _model, air  # noqa: F401 - the fixture
from tests.conftest import Account


@pytest.mark.usefixtures("bucket", "air")
def test_a_query_a_load_and_a_drift_check_add_to_today_on_the_model_and_the_graph(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)
    load = client.post(f"{GRAPH}/loads/upload", params=AIRPORT, content=AIRPORTS, headers=owner).json()
    client.post(f"{GRAPH}/loads/{load['id']}/run", headers=owner)
    _settled(client, load["id"], owner)
    _settled(client, client.post(f"{GRAPH}/loads/{load['id']}/undo", headers=owner).json()["id"], owner)
    ran = client.post(f"{GRAPH}/query", json={"start": {"type": "Air.Airport"}}, headers=owner)
    checked = client.get(f"{GRAPH}/database", headers=owner)

    answer = client.get(f"{GRAPH}/activity", headers=owner).json()
    graph, totals = answer["days"], answer["totals"]
    model = client.get(f"{GRAPH}/activity", params={"model": "Air", "days": 7}, headers=owner).json()["days"]
    events = client.get("/api/access/activity", params={"limit": 200}, headers=owner).json()["events"]
    today = graph[-1]

    findings = checked.json()["findings"]

    assert ran.status_code == 200, ran.text
    assert checked.status_code == 200, checked.text
    assert len(graph) == 371 and len(model) == 7 and graph[0]["queries"] == 0 and graph[0]["drift"] is None
    assert (today["queries"], today["refused"], today["failed"], sum(today["duration_buckets"])) == (1, 0, 0, 1)
    assert today["p95_ms"] is not None
    assert (today["loads"], today["records_written"], today["rows_refused"]) == (1, 2, 1)  # the undo is not a load
    assert today["events"] == sum(1 for e in events if e["graph_id"])
    # the Graph's drift counts every finding, the model's only its own: a label no model declares is the Graph's alone
    assert (today["drift"], model[-1]["drift"]) == (len(findings), sum(1 for f in findings if f["model"] == "Air"))
    assert {k: model[-1][k] for k in ("queries", "loads", "records_written", "rows_refused")} == {
        k: today[k] for k in ("queries", "loads", "records_written", "rows_refused")
    }
    assert 0 < model[-1]["events"] <= today["events"]
    assert (totals["queries"], totals["loads"], totals["rows_refused"], totals["rows_refused_days"]) == (1, 1, 1, 1)
    assert totals["p95_ms"] == today["p95_ms"] and totals["refused_days"] == 0


@pytest.mark.usefixtures("bucket", "air")
def test_activity_out_of_range_or_for_a_missing_model_is_refused(
    client: TestClient, add_user: Callable[..., Account]
) -> None:
    owner = _bearer(client, add_user("grace"))
    _model(client, owner)

    short = client.get(f"{GRAPH}/activity", params={"days": 6}, headers=owner)
    long = client.get(f"{GRAPH}/activity", params={"days": 731}, headers=owner)
    missing = client.get(f"{GRAPH}/activity", params={"model": "Nope"}, headers=owner)

    assert (short.status_code, long.status_code, missing.status_code) == (422, 422, 404)
