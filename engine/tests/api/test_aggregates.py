"""Explore's aggregates through boards: groups and measures, date buckets, narrative references, and their refusals.

The Ports and Hubs graph of ``test_queryplan`` is loaded into each of the five databases: two ports opened
1946-05-31 and 1948-07-01 with a route between them, and two hubs, LHR (lat 51.47) and JFK (lat 40.64), LHR's
serving the port LHR. What the aggregates answer is counted by hand here, and must be the same on every database.
"""

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest
from fastapi.testclient import TestClient

from invana.backend.access.roles import Role
from invana.backend.connectors.sources.graph.base import MatchAggregate, MatchMeasure
from invana.backend.ontology.queryplan.aggregate import combine
from invana.backend.ontology.queryplan.ir import Aggregate, GroupBy, Measure, QueryPlan, Start
from tests.api.test_ontology import _bearer
from tests.api.test_queryplan import DATABASES, _stitched
from tests.conftest import Account

HUBS = {"start": {"type": "Hubs.Hub"}}
SERVED = {"start": {"type": "Ports.Port"}, "steps": [{"via": "SERVES", "to": "Hubs.Hub"}]}
LAT = {"name": "total", "fn": "sum", "property": "lat"}


def _panel(id: str, kind: str, plan: dict[str, Any], **source: Any) -> dict[str, Any]:
    return {"id": id, "kind": kind, "title": id, "source": {"kind": "aggregate", "plan": plan, **source}}


SPEC = {
    "rows": [
        {
            "panels": [
                _panel(
                    "hubs",
                    "metric",
                    HUBS,
                    measures=[
                        {"name": "n", "fn": "count"},
                        LAT,
                        {"name": "mean", "fn": "avg", "property": "lat"},
                        {"name": "top", "fn": "max", "property": "lat"},
                    ],
                ),
                _panel("rank", "ranked", HUBS, group_by={"property": "iata"}, measures=[LAT], order={"by": "total"}),
                _panel("across", "bars", SERVED, group_by={"property": "code"}, measures=[{**LAT, "at": 1}]),
                _panel(
                    "years",
                    "timeseries",
                    {"start": {"type": "Ports.Port"}},
                    group_by={"property": "opened", "bucket": "year"},
                    measures=[{"name": "ports", "fn": "count"}],
                ),
                {
                    "id": "story",
                    "kind": "narrative",
                    "title": "Story",
                    "options": {
                        "text": "{rank#1.group} leads at {rank#1.total} of {hubs.n} hubs, then {rank#2.group}."
                    },
                },
            ]
        }
    ]
}


@pytest.fixture
def admin(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace", role=Role.ADMIN))


@pytest.mark.parametrize("kind", list(DATABASES))
def test_an_aggregate_answers_the_same_numbers_everywhere_counted_by_hand(
    client: TestClient, admin: dict[str, str], kind: str
) -> None:
    for graph in _stitched(client, admin, kind):
        created = client.post(f"{graph}/boards", json={"title": "Figures", "spec": SPEC}, headers=admin)
        assert created.status_code == 201, created.text
        read = client.post(f"{graph}/boards/{created.json()['id']}/read", headers=admin).json()
        panels = {p["panel"]: p for p in read["panels"]}
        log = client.get(f"{graph}/query-runs", headers=admin).json()

        assert {p["status"] for p in panels.values()} == {"ok"}, [p["issue"] for p in panels.values() if p["issue"]]
        (only,) = panels["hubs"]["rows"]
        assert only["group"] is None and only["measures"] == pytest.approx(
            {"n": 2, "total": 92.11, "mean": 46.055, "top": 51.47}
        )
        assert [(r["group"], r["measures"]["total"]) for r in panels["rank"]["rows"]] == [
            ("LHR", pytest.approx(51.47)),
            ("JFK", pytest.approx(40.64)),
        ]
        assert [(r["group"], r["measures"]["total"]) for r in panels["across"]["rows"]] == [
            ("LHR", pytest.approx(51.47))
        ]
        assert [(r["group"], r["measures"]["ports"]) for r in panels["years"]["rows"]] == [
            ("1946-01-01", 1),
            ("1947-01-01", 0),
            ("1948-01-01", 1),
        ]  # a year with no port is filled
        assert panels["years"]["groups"] == 3 and panels["rank"]["groups"] == 2
        refs = {r["ref"]: (r["status"], r["value"], r["group"]) for r in panels["story"]["refs"]}
        assert refs == {
            "rank#1.group": ("ok", "LHR", "LHR"),
            "rank#1.total": ("ok", pytest.approx(51.47), "LHR"),
            "hubs.n": ("ok", 2, None),
            "rank#2.group": ("ok", "JFK", "JFK"),
        }
        runs = {r["id"]: r for r in log["runs"]}
        assert all(runs[p["run_id"]]["status"] == "ok" for p in panels.values() if p["panel"] != "story")
        assert runs[panels["rank"]["run_id"]]["rows"] == 2


def test_an_aggregate_a_figure_panel_or_a_narrative_cannot_hold_is_refused_with_every_issue(
    client: TestClient, admin: dict[str, str]
) -> None:
    for graph in _stitched(client, admin, "neo4j"):
        guarded = client.post(
            f"{graph}/guardrails", json={"name": "iata", "rule": "masked", "target": "Hubs.Hub.iata"}, headers=admin
        )
        bad = {
            "rows": [
                {
                    "panels": [
                        _panel(
                            "m", "metric", HUBS, group_by={"property": "iata"}, measures=[{"name": "n", "fn": "count"}]
                        ),
                        _panel(
                            "r",
                            "ranked",
                            HUBS,
                            group_by={"property": "lat"},
                            measures=[LAT],
                            order={"by": "total", "desc": False},
                        ),
                        _panel("t", "timeseries", HUBS, group_by={"property": "lat"}, measures=[LAT]),
                        _panel(
                            "s",
                            "bars",
                            {"start": {"type": "Ports.Port"}},
                            group_by={"property": "code"},
                            measures=[{"name": "x", "fn": "sum", "property": "code"}],
                        ),
                        _panel(
                            "g", "bars", HUBS, group_by={"property": "iata"}, measures=[{"name": "n", "fn": "count"}]
                        ),
                        _panel(
                            "o",
                            "bars",
                            HUBS,
                            group_by={"property": "lat", "bucket": "week"},
                            measures=[{"name": "n", "fn": "count"}],
                            order={"by": "nope"},
                        ),
                        {
                            "id": "lit",
                            "kind": "narrative",
                            "options": {"text": "412 hubs in 2024, but H1 and A380 pass."},
                        },
                        {
                            "id": "ref",
                            "kind": "narrative",
                            "options": {"text": "{nope.n} {m.zzz} {r#99.total} {lit.n}"},
                        },
                    ]
                }
            ]
        }
        refused = client.post(f"{graph}/boards", json={"title": "Bad", "spec": bad}, headers=admin)

        assert guarded.status_code == 201, guarded.text
        assert refused.status_code == 422, refused.text
        issues = [
            (i["code"], i["where"].split(".")[-1] if "source" not in i["where"] else i["where"])
            for i in refused.json()["issues"]
        ]
        codes = sorted(c for c, _ in issues)
        assert codes.count("board.literal_number") == 2  # 412 and 2024, never H1 or A380
        assert codes.count("board.bad_reference") == 4
        assert (
            codes.count("board.bad_source") == 3
        )  # a grouped metric, a ranked ascending, a timeseries without a bucket
        assert {"plan.guarded", "plan.bad_measure", "plan.bad_group", "plan.bad_order"} <= set(codes)
        assert client.get(f"{graph}/boards", headers=admin).json() == []


def test_a_week_month_and_year_roll_up_and_an_average_is_the_sum_over_the_values_counted() -> None:
    plan = QueryPlan(start=Start(type="Ports.Port"))
    avg = Measure(name="mean", fn="avg", property="x")
    matched = MatchAggregate(measures=[MatchMeasure(name="mean", fn="avg", at=0, key="x")])
    # three days of one ISO week (Mon 2026-11-23 .. Wed 2026-11-25), and the next Monday
    partials = [
        {"group": "2026-11-23", "mean": 10.0, "mean#n": 1},
        {"group": "2026-11-25", "mean": 30.0, "mean#n": 3},
        {"group": date(2026, 11, 29), "mean": 4.0, "mean#n": 1},  # Sunday: still that week
        {"group": "2026-12-01T09:00:00+00:00", "mean": None, "mean#n": 0},
    ]
    for bucket, expected in (
        ("week", [("2026-11-23", pytest.approx(44 / 5)), ("2026-11-30", None)]),
        ("month", [("2026-11-01", pytest.approx(44 / 5)), ("2026-12-01", None)]),
        ("year", [("2026-01-01", pytest.approx(44 / 5))]),
    ):
        aggregate = Aggregate(plan=plan, group_by=GroupBy(property="d", bucket=bucket), measures=[avg])
        rows, groups = combine(partials, aggregate, matched)
        assert [(r.group, r.measures["mean"]) for r in rows] == expected
        assert groups == len(expected)
