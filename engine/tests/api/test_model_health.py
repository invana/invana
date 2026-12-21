"""A model's Usage and Performance, counted from recorded runs.

No graph database is read: the Graph's connection points nowhere, the AirRoutes starter is published without a
connector, and runs are resolved by the validator and recorded as ``run_plan`` records them. A draft that stages
nothing against the active version is not published, which needs no connector either.
"""

import asyncio
from collections.abc import Callable

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from invana.backend.access.identity.models import Principal, User
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.graphs.graphs import get_graph
from invana.backend.ontology.actors import Caller, CallerKind
from invana.backend.ontology.errors import VersionNothingStaged
from invana.backend.ontology.models.publish import check_draft, publish
from invana.backend.ontology.models.store import get_model, start_draft
from invana.backend.ontology.queryplan.ir import Filter, QueryPlan, Start
from invana.backend.ontology.queryplan.log import RunStatus, record_run
from invana.backend.ontology.queryplan.validator import Touched, validate
from tests.api.test_connections import _bearer
from tests.conftest import Account

NOWHERE = {"url": "ws://127.0.0.1:1/gremlin"}
BY_CITY = QueryPlan(start=Start(type="AirRoutes.airport", where=[Filter(property="city", op="eq", value="London")]))
BY_CODE = QueryPlan(start=Start(type="AirRoutes.country", where=[Filter(property="code", op="eq", value="UK")]))


def _airroutes(client: TestClient, settings: Settings, owner: dict[str, str], username: str) -> str:
    """A Graph with AirRoutes active, over a connection that never answers."""
    connection = client.post(
        "/api/connections", json={"name": "nowhere", "kind": "tinkergraph", "config": NOWHERE}, headers=owner
    ).json()
    created = client.post("/api/graphs", json={"name": "airways", "connection_id": connection["id"]}, headers=owner)
    assert created.status_code == 201, created.text
    assert client.post("/api/graphs/airways/models/from-starter/airroutes", headers=owner).status_code < 300

    async def run() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                user = await session.scalar(select(User).where(User.username == username))
                model = await get_model(session, await get_graph(session, "airways", user.id), "AirRoutes")
                await publish(session, model, None, publisher_id=user.id)
                await session.commit()
        finally:
            await database.dispose()

    asyncio.run(run())
    return "/api/graphs/airways/models/AirRoutes"


def _record(settings: Settings, username: str, runs: list[tuple[QueryPlan, RunStatus, float]]) -> None:
    """Resolve each plan as its caller would and record it, with ``status`` and ``took_ms``."""

    async def run() -> None:
        database = Database(settings)
        try:
            async with database.session() as session:
                user = await session.scalar(select(User).where(User.username == username))
                principal = Principal(user.id, user.username, "access_token")
                graph = await get_graph(session, "airways", user.id)
                for plan, status, took in runs:
                    touched = Touched()
                    resolved, issues = await validate(session, graph, plan, principal, touched)
                    assert resolved is not None, issues
                    await record_run(
                        session,
                        graph,
                        plan,
                        world_id=None,
                        caller=Caller(kind=CallerKind.USER, id=user.id),
                        protocol="gremlin",
                        status=status,
                        error_code="plan.timeout" if status is RunStatus.FAILED else None,
                        rows=3,
                        took_ms=took,
                        touched=touched,
                    )
                await session.commit()
        finally:
            await database.dispose()

    asyncio.run(run())


@pytest.fixture
def owner(client: TestClient, add_user: Callable[..., Account]) -> dict[str, str]:
    return _bearer(client, add_user("grace"))


def test_usage_and_performance_count_seeded_runs_with_signals_and_advice(
    client: TestClient, settings: Settings, owner: dict[str, str]
) -> None:
    model = _airroutes(client, settings, owner, "grace")
    _record(
        settings,
        "grace",
        [(BY_CITY, RunStatus.OK, 600.0)] * 50
        + [(BY_CODE, RunStatus.OK, 10.0)] * 10
        + [(BY_CITY, RunStatus.FAILED, 30_000.0)] * 2,
    )

    usage = client.get(f"{model}/usage", headers=owner).json()
    performance = client.get(f"{model}/performance", params={"days": 7}, headers=owner).json()
    by_model = client.get("/api/graphs/airways/usage", headers=owner).json()

    types = {t["name"]: t for t in usage["types"]}
    props = {(p["type"], p["property"]): p for p in usage["properties"]}
    assert (usage["runs"], usage["graph_runs"], usage["signals"], usage["callers"]) == (60, 60, True, 1)
    assert usage["caller_kinds"] == {"user": 1}
    assert by_model == {"days": 30, "runs": 60, "slow": 1, "models": [{"model": "AirRoutes", "runs": 60}]}
    assert (types["airport"]["runs"], types["airport"]["share"], types["airport"]["signal"]) == (50, 0.8333, "hot")
    assert types["airport"]["callers"] == {
        "top": [{"kind": "user", "id": types["airport"]["callers"]["top"][0]["id"], "name": "grace", "runs": 50}],
        "more": 0,
    }
    assert (types["country"]["runs"], types["country"]["signal"]) == (10, None)
    assert usage["hot"] == ["airport"]
    assert usage["unused"] == ["contains", "continent", "route"]
    assert (props[("airport", "city")]["runs"], props[("airport", "city")]["signal"]) == (50, None)
    assert (props[("airport", "elev")]["runs"], props[("airport", "elev")]["signal"]) == (0, "cold")
    assert (usage["stitches_crossed"], usage["stitches_total"]) == (0, 0)

    assert (performance["days"], performance["runs"], performance["failed"], performance["slow"]) == (7, 62, 2, 1)
    assert performance["errors"] == [{"code": "plan.timeout", "runs": 2}]
    assert performance["p50_ms"] == 600.0
    slow = performance["shapes"][0]
    assert (slow["summary"], slow["runs"], slow["failed"], slow["slow"], slow["avg_rows"]) == (
        "airport (city eq ?)",
        52,
        2,
        True,
        3.0,
    )
    assert performance["advice"] == [{"model": "AirRoutes", "type": "airport", "property": "city", "index": "range"}]
    assert performance["shapes"][1]["advice"] == []  # country.code is its key
    assert (slow["filters"], performance["shapes"][1]["filters"]) == (1, 1)


def test_under_fifty_runs_nothing_is_signalled_and_another_users_graph_and_a_bad_window_are_refused(
    client: TestClient, settings: Settings, owner: dict[str, str], add_user: Callable[..., Account]
) -> None:
    model = _airroutes(client, settings, owner, "grace")
    _record(settings, "grace", [(BY_CITY, RunStatus.OK, 5.0)] * 3)
    other = _bearer(client, add_user("ada"))

    usage = client.get(f"{model}/usage", headers=owner).json()

    assert (usage["runs"], usage["signals"], usage["hot"], usage["unused"]) == (3, False, [], [])
    assert all(p["signal"] is None for p in usage["properties"])
    assert client.get(f"{model}/usage", headers=other).status_code == 404
    assert client.get(f"{model}/performance", params={"days": 0}, headers=owner).status_code == 422
    assert client.get(f"{model}/performance", params={"days": 91}, headers=owner).status_code == 422


def test_a_draft_that_stages_nothing_is_not_published(
    client: TestClient, settings: Settings, owner: dict[str, str]
) -> None:
    _airroutes(client, settings, owner, "grace")

    async def run() -> str:
        database = Database(settings)
        try:
            async with database.session() as session:
                user = await session.scalar(select(User).where(User.username == "grace"))
                model = await get_model(session, await get_graph(session, "airways", user.id), "AirRoutes")
                await start_draft(session, model)
                staged = (await check_draft(session, model, None)).staged  # the check answers; only publish refuses
                assert staged == []
                try:
                    await publish(session, model, None, publisher_id=user.id)
                except VersionNothingStaged as error:
                    return error.code
                return "published"
        finally:
            await database.dispose()

    assert asyncio.run(run()) == "version.nothing_staged"


def test_the_whole_graph_counts_ok_runs_once_and_slow_shapes_from_every_timed_run(
    client: TestClient, settings: Settings, owner: dict[str, str]
) -> None:
    _airroutes(client, settings, owner, "grace")
    empty = client.get("/api/graphs/airways/usage", headers=owner).json()
    _record(
        settings,
        "grace",
        [(BY_CODE, RunStatus.OK, 10.0)] * 3 + [(BY_CITY, RunStatus.FAILED, 100.0)],  # fast: nothing is slow
    )
    fast = client.get("/api/graphs/airways/usage", headers=owner).json()
    _record(settings, "grace", [(BY_CITY, RunStatus.FAILED, 30_000.0)] * 3)  # a failed run still times a shape
    slow = client.get("/api/graphs/airways/usage", headers=owner).json()

    assert (empty["runs"], empty["slow"], empty["models"]) == (0, 0, [{"model": "AirRoutes", "runs": 0}])
    assert (fast["runs"], fast["slow"]) == (3, 0)  # the failed run is not an ok run
    assert (slow["runs"], slow["slow"]) == (3, 1)
