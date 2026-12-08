"""The Web pages connector against a Firecrawl-compatible fake service and the e2e RustFS (``s3`` at :9002).

The fake serves fixed searches and fixed extracts on 127.0.0.1, so no test reaches the internet; the connector's
folder is a real S3 folder, made here as the pool would make it from the owner's storage.
"""

import json
import os
import socket
import threading
import time
from collections import Counter
from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Any

import boto3
import pytest
import uvicorn
from invana.backend.connectors.sources.datasets.builtin.s3.connector import S3ConnectionSettings, S3Connector
from invana.backend.core.errors import SourceRefused, ValidationFailed
from invana.backend.ontology.models.base import Content, EdgeTypeShape, NodeTypeShape, Property
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from invana_web.pages.connector import WebPagesConnector, WebPagesSettings
from invana_web.sets import FetchRecord, PageSet
from invana_web.shape import PageSetFit, PageSetFollow, Rows, plan

KEY = "crw_test_key"
STORE = {
    "bucket": "web-pages-test",
    "prefix": "users/grace",
    "endpoint_url": os.environ.get("INVANA_TEST_S3_URL", "http://localhost:9002"),
    "access_key_id": "invana-test",
    "secret_access_key": "testpassword",
}
PAGES: dict[str, Any] = {
    "/acme": {
        "domain": "Acme.io",
        "name": "Acme",
        "offers": [{"slug": "Acme Graph", "name": "Acme Graph", "_edge": {"since": 2024}}],
    },
    "/beta": {
        "domain": "beta.dev",
        "name": "Beta",
        "offers": [{"slug": " acme graph ", "name": "AcmeGraph"}, {"name": "no slug"}],
    },
}
asked: Counter[str] = Counter()
extracts = True  # whether the fake has an LLM for extraction


def _key_ok(request: Request) -> bool:
    return request.headers.get("authorization") == f"Bearer {KEY}"


async def _health(_: Request) -> JSONResponse:
    return JSONResponse({"status": "ok", "version": "0.49.2"})


async def _crawl(request: Request) -> JSONResponse:
    if not _key_ok(request):
        return JSONResponse({"success": False, "error": "Missing Authorization header"}, status_code=401)
    return JSONResponse({"success": False, "error": "not found", "errorCode": "not_found"}, status_code=404)


async def _scrape(request: Request) -> JSONResponse:
    if not _key_ok(request):
        return JSONResponse({"success": False, "error": "Missing Authorization header"}, status_code=401)
    body = await request.json()
    path = "/" + body["url"].rsplit("/", 1)[-1]
    asked[path] += 1
    if "jsonSchema" not in body:
        return JSONResponse(
            {"success": False, "error": "needs jsonSchema", "errorCode": "invalid_request"}, status_code=400
        )
    if not extracts:
        return JSONResponse(
            {"success": False, "error": "no LLM configured", "errorCode": "extraction_error"}, status_code=422
        )
    if path not in PAGES:
        return JSONResponse(
            {"success": False, "error": "404 from the site", "errorCode": "fetch_error"}, status_code=502
        )
    return JSONResponse({"success": True, "data": {"json": PAGES[path], "sourceHash": f"h{path}"}})


async def _search(request: Request) -> JSONResponse:
    body = await request.json()
    base = request.url_for("_health").__str__().rsplit("/", 1)[0]
    results = {"graph": ["/acme", "/beta"], "ontology": ["/beta"]}[body["query"]]
    return JSONResponse({"success": True, "data": [{"url": f"{base}{r}", "title": r} for r in results]})


@pytest.fixture(scope="module")
def service() -> Iterator[str]:
    """The fake service on a free port of 127.0.0.1."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    app = Starlette(
        routes=[
            Route("/health", _health, name="_health"),
            Route("/v1/crawl/{job}", _crawl),
            Route("/v1/scrape", _scrape, methods=["POST"]),
            Route("/v1/search", _search, methods=["POST"]),
        ]
    )
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    while not server.started:
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True


@pytest.fixture(autouse=True)
def loopback(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("INVANA_EGRESS_ALLOW", "127.0.0.1")
    asked.clear()


@pytest.fixture
def bucket() -> Iterator[None]:
    s3 = boto3.client(
        "s3",
        endpoint_url=STORE["endpoint_url"],
        aws_access_key_id=STORE["access_key_id"],
        aws_secret_access_key=STORE["secret_access_key"],
        region_name="us-east-1",
    )
    s3.create_bucket(Bucket=STORE["bucket"])
    yield
    for item in s3.list_objects_v2(Bucket=STORE["bucket"]).get("Contents", []):
        s3.delete_object(Bucket=STORE["bucket"], Key=item["Key"])
    s3.delete_bucket(Bucket=STORE["bucket"])


class _Folder:
    """The connection's folder in its owner's storage, as ``Folder.files`` opens it."""

    def __init__(self) -> None:
        self.store = S3Connector(S3ConnectionSettings(**STORE | {"prefix": "users/grace/connectors/web-1"}))

    async def files(self) -> S3Connector:
        await self.store.open()
        return self.store


async def _connector(url: str, key: str = KEY) -> WebPagesConnector:
    connector = WebPagesConnector(WebPagesSettings(url=url, api_key=key))
    connector.folder = _Folder()  # type: ignore[assignment] - the pool's Folder, made without a database
    return connector


def _model() -> Content:
    company = NodeTypeShape(name="company", properties=[Property(name="domain", key=True), Property(name="name")])
    product = NodeTypeShape(name="product", properties=[Property(name="slug", key=True), Property(name="name")])
    capability = NodeTypeShape(name="capability", properties=[Property(name="name", key=True)])
    offers = EdgeTypeShape(
        name="offers", source_key=company.key, target_key=product.key, properties=[Property(name="since", range="int")]
    )
    has = EdgeTypeShape(name="has_capability", source_key=product.key, target_key=capability.key)
    return Content(node_types=[company, product, capability], edge_types=[offers, has])


FIT = PageSetFit(
    graph="landscape", model="Landscape", root="company", follow=[PageSetFollow(edge="offers", source="company")]
)


def _set(**source: Any) -> PageSet:
    now = datetime.now(UTC)
    return PageSet(
        name="competitors",
        fit=FIT,
        created_by="00000000-0000-0000-0000-000000000001",
        created_at=now,
        updated_at=now,
        **source,
    )


def _record() -> FetchRecord:
    return FetchRecord(
        id="f1",
        page_set="competitors",
        model="Landscape",
        state="running",
        started_by="00000000-0000-0000-0000-000000000001",
        started_at=datetime.now(UTC),
    )


@pytest.mark.usefixtures("bucket")
async def test_a_fetch_writes_one_dataset_per_type_linked_by_keys_and_keeps_the_pages_it_read(service: str) -> None:
    connector = await _connector(service)
    p = plan(_model(), "Landscape", FIT)
    store = await connector.folder_files()
    await store.create_file(
        "page-sets.json",
        _one(
            json.dumps([_set(urls=[f"{service}/acme", f"{service}/beta", f"{service}/gone"]).model_dump(mode="json")])
        ),
    )

    record = await connector.fetch_pages(
        _set(urls=[f"{service}/acme", f"{service}/beta", f"{service}/gone"]), p, _record()
    )
    datasets = {d.name: d for d in await connector.datasets()}
    companies = await connector.rows("competitors/company", 25)
    products = await connector.rows("competitors/product", 25)
    offers = await connector.rows("competitors/offers", 25)

    assert (record.state, record.pages_read, record.pages_failed) == ("partly", 2, 1)
    assert record.failures[0]["url"].endswith("/gone")
    assert sorted(datasets) == ["competitors/company", "competitors/offers", "competitors/product"]
    assert datasets["competitors/offers"].fit.kind == "edge" and datasets["competitors/company"].fit.type == "company"
    assert sorted(c["domain"] for c in companies) == ["acme.io", "beta.dev"]
    assert [p["slug"] for p in products] == ["acme graph"]  # one row a key, across pages and cases
    assert {r.type: (r.no_key, r.conflicts) for r in record.datasets}["product"] == (1, 1)
    keys = {c["domain"] for c in companies} | {p["slug"] for p in products}
    assert {(o["_from"], o["_to"]) for o in offers} == {("acme.io", "acme graph"), ("beta.dev", "acme graph")}
    assert all(o["_from"] in keys and o["_to"] in keys for o in offers)
    assert next(o for o in offers if o["_from"] == "acme.io")["since"] == 2024


@pytest.mark.usefixtures("bucket")
async def test_a_page_set_by_queries_scrapes_each_result_once_and_its_rows_carry_their_query(service: str) -> None:
    connector = await _connector(service)
    p = plan(_model(), "Landscape", FIT)

    record = await connector.fetch_pages(_set(queries=["graph", "ontology"]), p, _record())
    store = await connector.folder_files()
    rows = [
        json.loads(line)
        for line in b"".join([c async for c in store.read_file("competitors/f1/company.jsonl")]).splitlines()
    ]

    assert record.state == "done"
    assert asked == Counter({"/acme": 1, "/beta": 1})
    assert {r["domain"]: r["_query"] for r in rows} == {"acme.io": "graph", "beta.dev": "graph"}


@pytest.mark.usefixtures("bucket")
async def test_a_service_without_an_extraction_llm_fails_the_fetch_with_its_reason(service: str) -> None:
    global extracts  # noqa: PLW0603 - the fake's one switch
    connector = await _connector(service)
    extracts = False
    try:
        record = await connector.fetch_pages(
            _set(urls=[f"{service}/acme"]), plan(_model(), "Landscape", FIT), _record()
        )
    finally:
        extracts = True

    assert (record.state, record.reason) == ("failed", "The service has no LLM for extraction.")


async def test_a_wrong_key_is_refused_and_a_third_hop_is_too_far(service: str) -> None:
    connector = await _connector(service, key="wrong")
    deep = PageSetFit(
        model="Landscape",
        root="company",
        follow=[
            PageSetFollow(edge="offers", source="company"),
            PageSetFollow(edge="has_capability", source="product"),
            PageSetFollow(edge="offers", source="capability", direction="in"),
        ],
    )

    with pytest.raises(SourceRefused):
        await connector.version()
    with pytest.raises(ValidationFailed):
        plan(_model(), "Landscape", deep)
    assert (
        "offers"
        in plan(
            _model(),
            "Landscape",
            PageSetFit(model="Landscape", root="company", follow=[PageSetFollow(edge="offers", source="company")]),
        ).edges
    )


def test_an_item_without_its_key_is_dropped_with_the_edges_through_it() -> None:
    rows = Rows(plan(_model(), "Landscape", FIT))

    rows.add({"name": "No domain", "offers": [{"slug": "x"}]}, url="u", at="t")

    assert (dict(rows.nodes), dict(rows.edges), rows.no_key["company"]) == ({}, {}, 1)


async def _one(data: str):
    yield data.encode()
