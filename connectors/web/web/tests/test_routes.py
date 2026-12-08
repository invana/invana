"""The page set routes and proposal kinds, through the engine's app with ``invana-web`` installed, as a person.

Runs against the engine's test Postgres (``invana.testing``), the test Neo4j at :7688 (the Graph the model lives in),
the e2e RustFS at :9002 (the owner's storage, which holds the connection's folder) and the fake service of
``test_web``, so no test reaches the internet.
"""

# ruff: noqa: F811 - the fixtures are imported here, not in a conftest, so test_web's tests need no database

import os
from collections.abc import Callable
from typing import Any

import pytest
from fastapi.testclient import TestClient
from invana.backend.access.identity.models import Principal, User
from invana.backend.ai.agents import Agent
from invana.backend.ai.proposals import Proposing
from invana.backend.ai.sessions import Session, Turn
from invana.backend.ai.tools.propose import propose
from invana.backend.graphs.graphs import Graph
from invana.testing import Account, add_user, app, client, database_url, empty_tables, settings  # noqa: F401
from sqlalchemy import select
from test_web import KEY, STORE, bucket, loopback, service  # noqa: F401 - fixtures

from invana_web.sets import KEEP, wait_fetches

NEO4J = {"uri": os.environ.get("INVANA_TEST_NEO4J_URI", "bolt://localhost:7688"), "password": "testpassword"}
SETS = "/api/connections/{}/page-sets"


def _bearer(client: TestClient, account: Account) -> dict[str, str]:
    response = client.post("/api/auth/login", json={"username": account.username, "password": account.password})
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def _landscape(client: TestClient, add_user: Callable[..., Account], service: str) -> tuple[dict, str, str]:
    """grace's headers, her Web pages connection's id, and the Graph ``landscape``: its model ``Landscape`` published
    with company → offers → product, and her storage picked so the connection has a folder."""
    me = _bearer(client, add_user("grace"))
    store = {"name": "storage", "kind": "s3", "config": STORE | {"prefix": "users/grace"}}
    picked = client.post("/api/connections", json=store, headers=me).json()["id"]
    client.put("/api/storage", json={"connection_id": picked}, headers=me)
    db = client.post("/api/connections", json={"name": "landscape-db", "kind": "neo4j", "config": NEO4J}, headers=me)
    client.post("/api/graphs", json={"name": "landscape", "connection_id": db.json()["id"]}, headers=me)
    graph = "/api/graphs/landscape"
    client.post(f"{graph}/models", json={"name": "Landscape"}, headers=me)
    for name, key in (("company", "domain"), ("product", "slug")):
        body = {"name": name, "properties": [{"name": key, "key": True}, {"name": "name"}]}
        client.post(f"{graph}/models/Landscape/draft/node-types", json=body, headers=me)
    since = [{"name": "since", "range": "int"}]
    offers = {"name": "offers", "source": "company", "target": "product", "properties": since}
    client.post(f"{graph}/models/Landscape/draft/edge-types", json=offers, headers=me)
    published = client.post(f"{graph}/models/Landscape/publish", json={"note": "t"}, headers=me)
    assert published.status_code == 200, published.text
    web = {"name": "web", "kind": "web-pages", "config": {"url": service, "api_key": KEY}}
    made = client.post("/api/connections", json=web, headers=me)
    assert made.status_code == 201, made.text
    client.patch(f"/api/connections/{made.json()['id']}/tools", json={"access": {"fetch_pages": True}}, headers=me)
    return me, made.json()["id"], graph


def _fit(**more: Any) -> dict[str, Any]:
    return {"model": "Landscape", "root": "company", "follow": [{"edge": "offers", "source": "company"}]} | more


def _settle(client: TestClient) -> None:
    client.portal.call(wait_fetches)  # type: ignore[union-attr]


@pytest.mark.usefixtures("bucket")
def test_a_person_makes_changes_fetches_and_deletes_a_page_set_through_the_routes(
    client: TestClient, add_user: Callable[..., Account], service: str
) -> None:
    me, web, _ = _landscape(client, add_user, service)
    at = SETS.format(web)
    body = {"name": "competitors", "urls": [f"{service}/acme"], "fit": _fit(graph="landscape")}

    made = client.post(at, json=body, headers=me)
    changed = client.patch(f"{at}/competitors", json={"urls": [f"{service}/acme", f"{service}/beta"]}, headers=me)
    started = client.post(f"{at}/competitors/fetch", json={}, headers=me)
    _settle(client)
    history = client.get(f"{at}/competitors/fetches", headers=me).json()
    listed = client.get(at, headers=me).json()
    datasets = {d["name"] for d in client.get(f"/api/connections/{web}/datasets", headers=me).json()}
    unfit = client.post(at, json=body | {"name": "deep", "fit": _fit(graph="landscape", root="nothing")}, headers=me)
    deleted = client.delete(f"{at}/competitors", headers=me)
    other = client.get(at, headers=_bearer(client, add_user("ada")))

    assert made.status_code == 201, made.text
    assert made.json()["shape"] is not None and made.json()["last_fetch"] is None
    assert changed.json()["urls"] == [f"{service}/acme", f"{service}/beta"]
    assert (started.status_code, started.json()["state"]) == (202, "running")
    assert [f["state"] for f in history["fetches"]] == ["done"]
    assert listed[0]["last_fetch"]["id"] == started.json()["id"]
    assert {"competitors/company", "competitors/product", "competitors/offers"} <= datasets
    assert unfit.status_code == 422  # a fit that names no type of the model is refused
    assert deleted.status_code == 204 and client.get(at, headers=me).json() == []
    assert other.status_code == 404  # another person's connection is not found


@pytest.mark.usefixtures("bucket")
def test_page_set_create_then_fetch_accepted_save_the_page_set_and_start_its_fetch_as_the_person(
    client: TestClient, add_user: Callable[..., Account], service: str
) -> None:
    me, web, _ = _landscape(client, add_user, service)
    client.get("/api/agents", headers=me)  # the person's built-ins are made when first listed
    state = client.app.state  # type: ignore[attr-defined]
    create = {
        "kind": "page_set.create",
        "args": {"connection": "web", "name": "competitors", "urls": [f"{service}/acme"], "fit": _fit()},
    }
    fetch = {"kind": "page_set.fetch", "args": {"connection": "web", "page_set": "competitors"}}

    async def proposed() -> str:
        async with state.database.session() as session:
            user = await session.scalar(select(User).where(User.username == "grace"))
            graph = await session.scalar(select(Graph).where(Graph.name == "landscape"))
            model = await session.scalar(select(Agent).where(Agent.user_id == user.id, Agent.builtin_key == "model"))
            row = Session(user_id=user.id, graph_id=graph.id, agent_id=model.id, llm="none", title="Watch competitors")
            session.add(row)
            await session.flush()
            turn = Turn(session_id=row.id, n=1, question="Watch competitors")
            session.add(turn)
            await session.flush()
            principal = Principal(user.id, user.username, "access_token")
            p = Proposing(session, principal, graph, model.id, pool=state.connector_pool, settings=state.settings)
            kinds = ["page_set.create", "page_set.fetch"]
            out = await propose(p, row.id, turn.id, "Watch competitors", [create, fetch], kinds)
        return str(out.id)

    proposal = client.portal.call(proposed)  # type: ignore[union-attr]
    accept = "/api/assistant/proposals/{}/steps/{}/accept"
    fetch_too_soon = client.post(accept.format(proposal, 2), headers=me)
    made = client.post(accept.format(proposal, 1), headers=me)
    started = client.post(accept.format(proposal, 2), headers=me)
    _settle(client)
    history = client.get(f"{SETS.format(web)}/competitors/fetches", headers=me).json()["fetches"]

    assert fetch_too_soon.status_code == 422  # the fetch waits for the step that makes its page set
    assert made.status_code == 200, made.text
    assert started.status_code == 200, started.text
    assert started.json()["steps"][1]["result"]["fetch"] == history[0]["id"]
    assert history[0]["state"] == "done" and history[0]["started_by"] == str(made.json()["steps"][0]["decided_by"])


@pytest.mark.usefixtures("bucket")
def test_a_fetch_a_load_read_is_kept_past_the_last_ten_and_an_unread_one_is_not(
    client: TestClient, add_user: Callable[..., Account], service: str
) -> None:
    me, web, graph = _landscape(client, add_user, service)
    at = SETS.format(web)
    body = {"name": "competitors", "urls": [f"{service}/acme"], "fit": _fit(graph="landscape")}
    client.post(at, json=body, headers=me)

    def fetch() -> str:
        started = client.post(f"{at}/competitors/fetch", json={}, headers=me).json()["id"]
        _settle(client)
        return started

    first, second = fetch(), fetch()  # a load is made after the second: it reads that one
    source = {"connection": "web", "dataset": "competitors/company"}
    loaded = client.post(f"{graph}/loads", json={"model": "Landscape", "type": "company", "source": source}, headers=me)
    for _ in range(KEEP):
        fetch()
    kept = {f["id"] for f in client.get(f"{at}/competitors/fetches", headers=me).json()["fetches"]}
    rows = client.get(f"/api/connections/{web}/rows", params={"dataset": f"competitors@{first}/company"}, headers=me)

    assert loaded.status_code == 201, loaded.text
    assert loaded.json()["read_as"] == f"competitors@{second}/company"  # the latest fetch when it was made
    assert second in kept and first not in kept  # the second is the load's, kept; the first, unread, is gone
    assert len(kept) == KEEP + 1
    assert rows.status_code == 404
