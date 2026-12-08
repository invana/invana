"""``WebPagesConnector``: public web pages, extracted by a Firecrawl-compatible service, read as datasets.

A connection is the service: its URL, its dialect (``crw`` or ``firecrawl``) and a key. The connector keeps files of
its own (``keeps_files``): the pool gives it a folder in its owner's storage, where ``sets.py`` keeps the page sets
and each fetch's datasets. ``fetch_pages`` (the ``fetch_pages`` tool) has the service read a page set's pages into
its fit's shape, splits them into node and edge rows (``shape.py``) and writes one ``.jsonl`` per type::

    await guarded.fetch_pages(page_set, plan, record)   # settles record: done, partly or failed
    await connector.datasets()                          # competitors/company, competitors/offers, … with fit, earlier
    await connector.rows("competitors/company", 25)

Pages are fetched by the service, never by Invana; a page that fails is counted with its reason and the rest kept.
"""

import asyncio
import json
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Any, ClassVar, Literal

from invana.backend.connectors.sources.datasets.base import (
    BATCH,
    Dataset,
    DatasetConnector,
    DatasetField,
    DatasetFit,
    EarlierDataset,
)
from invana.backend.connectors.sources.datasets.files import FileConnector
from invana.backend.connectors.sources.datasets.tools import LIST_DATASETS
from invana.backend.connectors.storage import StorageNotSet
from invana.backend.connectors.tools import Kind, Tool, tool
from invana.backend.core.errors import NotFound, SourceRefused, SourceUnavailable
from pydantic import BaseModel, Field, SecretStr

from invana_web.service import Service, ServiceError
from invana_web.sets import DatasetRecord, FetchRecord, PageSet, fetches, fields_of, put, read_sets, save_fetch
from invana_web.shape import Plan, Rows, schema

FETCH_PAGES = Tool(
    "fetch_pages",
    "Fetch pages",
    "Have the service search, crawl and extract a page set's pages, and keep what it read as datasets.",
    Kind.UPDATE,
    True,
)
AT_ONCE = 4  # pages the service is asked for at the same time
MAX_BYTES = 50 * 1024 * 1024  # a fetch's datasets, in all
MAX_FAILURES = 500


class WebPagesSettings(BaseModel):
    """The service: where it is, which dialect it speaks, and its key."""

    url: str = Field(
        title="URL", description="The service's base URL, e.g. http://crw.lan or https://api.firecrawl.dev"
    )
    service: Literal["crw", "firecrawl"] = Field(
        default="crw", title="Service", description="Where the extract shape goes: CRW's jsonSchema or Firecrawl's"
    )
    api_key: SecretStr | None = Field(
        default=None, title="API key", description="A key the service takes; a self-hosted CRW lists its own"
    )
    timeout: int = Field(default=60, ge=5, le=120, title="Timeout", description="Seconds a page may take")


class WebPagesConnector(DatasetConnector):
    """A Firecrawl-compatible service, its page sets and what their fetches read."""

    config: WebPagesSettings
    keeps_files: ClassVar[bool] = True

    def service(self) -> Service:
        key = self.config.api_key.get_secret_value() if self.config.api_key else None
        return Service(self.config.url, self.config.service, key, timeout=float(self.config.timeout))

    async def folder_files(self) -> FileConnector:
        """The connection's own folder; ``StorageNotSet`` when its owner has picked no storage."""
        if self.folder is None:
            raise StorageNotSet("This connection has no folder to keep what it fetches.")
        return await self.folder.files()

    async def open(self) -> None:
        """Nothing to open: each call is its own request."""

    async def close(self) -> None:
        """Nothing to close."""

    async def version(self) -> str | None:
        """The service's dialect and version, the key checked with a call that needs it."""
        return await self.service().health()

    # ── datasets ──

    async def datasets(self) -> list[Dataset]:
        """Each type of each page set's last settled fetch, with its fit and its earlier fetches."""
        store = await self.folder_files()
        found: list[Dataset] = []
        for name, page_set in (await read_sets(store)).items():
            settled = [r for r in await fetches(store, name) if r.settled]
            if not settled:
                continue
            last, earlier = settled[0], settled[1:]
            for d in last.datasets:
                found.append(
                    Dataset(
                        name=f"{name}/{d.type}",
                        kind="file",
                        count=d.rows,
                        fields=[DatasetField(name=f["name"], type=f["type"]) for f in d.fields],
                        fit=DatasetFit(model=page_set.fit.model, type=d.type, kind=d.kind),
                        earlier=[
                            EarlierDataset(
                                name=f"{name}@{r.id}/{d.type}", at=r.settled_at or r.started_at, count=e.rows
                            )
                            for r in earlier
                            for e in r.datasets
                            if e.type == d.type
                        ],
                    )
                )
        return found

    async def _resolve(self, dataset: str) -> tuple[FileConnector, str, str, str]:
        """The folder, page set, fetch and type a dataset name reads: ``<set>/<type>`` the last settled fetch's,
        ``<set>@<fetch>/<type>`` that fetch's."""
        store = await self.folder_files()
        head, _, type_name = dataset.partition("/")
        name, _, fetch_id = head.partition("@")
        if not type_name or not name:
            raise NotFound(f"There is no dataset {dataset}.")
        if not fetch_id:
            settled = [r for r in await fetches(store, name) if r.settled]
            if not settled:
                raise NotFound(f"{name} has not been fetched yet.")
            fetch_id = settled[0].id
        return store, name, fetch_id, type_name

    async def _path(self, dataset: str) -> tuple[FileConnector, str]:
        """The file a dataset name reads."""
        store, name, fetch_id, type_name = await self._resolve(dataset)
        return store, f"{name}/{fetch_id}/{type_name}.jsonl"

    @tool(LIST_DATASETS)
    async def pinned(self, dataset: str) -> str:
        """The fetch a dataset name reads now, by name: ``competitors/company`` → ``competitors@<fetch>/company``; a
        load records it, so the fetch it read is the one it runs on and retention keeps it."""
        _, name, fetch_id, type_name = await self._resolve(dataset)
        return f"{name}@{fetch_id}/{type_name}"

    async def rows(self, dataset: str, limit: int) -> list[dict[str, Any]]:
        """The first ``limit`` rows of a dataset."""
        store, path = await self._path(dataset)
        return await store.rows(path, limit)

    async def iter_rows(self, dataset: str, batch: int = BATCH) -> AsyncIterator[list[dict[str, Any]]]:
        """Every row of a dataset, ``batch`` at a time; a load reads its source through it."""
        store, path = await self._path(dataset)
        async for found in store.iter_rows(path, batch):
            yield found

    # ── fetching ──

    async def _pages(self, service: Service, page_set: PageSet) -> tuple[list[str], dict[str, str]]:
        """The pages to read, at most the page set's limit, and the query each came from."""
        if page_set.urls:
            return list(dict.fromkeys(page_set.urls))[: page_set.page_limit], {}
        if page_set.crawl_root:
            return await service.crawl(page_set.crawl_root, depth=page_set.crawl_depth, limit=page_set.page_limit), {}
        queried: dict[str, str] = {}
        for query in page_set.queries:
            for url in await service.search(query, page_set.results_per_query):
                queried.setdefault(url, query)
        return list(queried)[: page_set.page_limit], queried

    @tool(FETCH_PAGES)
    async def fetch_pages(self, page_set: PageSet, plan: Plan, record: FetchRecord) -> FetchRecord:
        """Read ``page_set``'s pages into ``plan``'s shape, write one dataset per type, and settle ``record``."""
        store = await self.folder_files()
        service = self.service()
        shape = schema(plan)
        try:
            urls, queried = await self._pages(service, page_set)
        except ServiceError as error:
            return await self._settle(store, record, state="failed", reason=error.detail)
        rows = Rows(plan)
        at = datetime.now(UTC).isoformat()
        failures: list[dict[str, str]] = []
        hashes: dict[str, str] = {}
        gate = asyncio.Semaphore(AT_ONCE)

        async def read(url: str) -> None:
            async with gate:
                try:
                    found, page_hash = await service.scrape(url, shape)
                except (ServiceError, SourceUnavailable, SourceRefused) as error:
                    failures.append({"url": url, "reason": getattr(error, "detail", str(error))})
                    return
            if found is None:
                failures.append({"url": url, "reason": "The service extracted nothing from it."})
                return
            if page_hash:
                hashes[url] = page_hash
            rows.add(found, url=url, at=at, query=queried.get(url))

        await asyncio.gather(*(read(u) for u in urls))
        datasets, size = [], 0
        for kind, held in (("node", rows.nodes), ("edge", rows.edges)):
            for type_name, by_key in held.items():
                found = list(by_key.values())
                data = "".join(json.dumps(r, ensure_ascii=False, default=str) + "\n" for r in found).encode()
                size += len(data)
                if size > MAX_BYTES:
                    failures.append({"url": "", "reason": "The fetch's datasets passed 50 MB; the rest were not kept."})
                    break
                await put(store, f"{record.page_set}/{record.id}/{type_name}.jsonl", data)
                datasets.append(
                    DatasetRecord(
                        type=type_name,
                        kind=kind,
                        rows=len(found),
                        no_key=rows.no_key[type_name],
                        conflicts=rows.conflicts[type_name],
                        fields=fields_of(found),
                    )
                )
        read_ok = len(urls) - len({f["url"] for f in failures if f["url"]})
        state = "failed" if read_ok == 0 else "partly" if failures else "done"
        reason = (
            failures[0]["reason"] if state == "failed" and failures else ("No pages were found." if not urls else None)
        )
        return await self._settle(
            store,
            record,
            state=state,
            reason=reason,
            pages_read=read_ok,
            pages_failed=len(urls) - read_ok,
            datasets=datasets,
            failures=failures[:MAX_FAILURES],
            hashes=hashes,
        )

    async def _settle(self, store: FileConnector, record: FetchRecord, **changes: Any) -> FetchRecord:
        settled = record.model_copy(update=changes | {"settled_at": datetime.now(UTC)})
        await save_fetch(store, settled)
        return settled
