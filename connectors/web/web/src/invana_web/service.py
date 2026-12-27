"""The extraction service's v1 API, as CRW and Firecrawl both speak it: health, scrape with a schema, search, crawl.

The extract shape goes where the service takes it: CRW (0.49) a top-level ``jsonSchema``, Firecrawl
``jsonOptions.schema``. The key goes as ``Authorization: Bearer``. Every request checks the service's address against
the install's egress rules first. A service's error comes back as ``ServiceError``, its code kept and its words the
person's (``REASONS``), never its raw answer::

    service = Service(url, "crw", key, timeout=60)
    found, page_hash = await service.scrape("https://acme.io/", schema)
    urls = await service.search("ontology platform", 10)
    urls = await service.crawl("https://acme.io/", depth=1, limit=50)
"""

import asyncio
import contextlib
import time
from typing import Any, Literal

import httpx2
from invana.backend.connectors.sources.tools.egress import check_egress, guarded
from invana.backend.core.errors import SourceRefused, SourceUnavailable

REASONS = {
    "extraction_error": "The service has no LLM for extraction.",
    "search_degraded": "The service's search backend did not answer.",
    "invalid_request": "The service could not read the request.",
}
CRAWL_WAIT = 300.0  # seconds a crawl may take before it is given up


class ServiceError(Exception):
    """The service answered, and refused: its code and the person's words for it."""

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail)
        self.code = code
        self.detail = REASONS.get(code, detail)


class Service:
    """One service, its key and its dialect."""

    def __init__(self, url: str, dialect: Literal["crw", "firecrawl"], key: str | None, *, timeout: float) -> None:
        self.url = url.rstrip("/")
        self.dialect = dialect
        self.key = key
        self.timeout = timeout

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.key}"} if self.key else {}

    async def _call(self, method: str, path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        await check_egress(self.url)
        try:
            async with guarded(httpx2.AsyncClient(timeout=self.timeout, follow_redirects=False)) as client:
                answer = await client.request(method, f"{self.url}{path}", json=body, headers=self._headers())
        except httpx2.TransportError as error:
            raise SourceUnavailable(f"{self.url} can't be reached: {error}") from None
        if answer.status_code in (401, 403):
            raise SourceRefused("The service refused the key.")
        try:
            found: dict[str, Any] = answer.json()
        except ValueError:
            raise SourceRefused(f"The service answered {answer.status_code} with no JSON.") from None
        if answer.status_code >= 400 or found.get("success") is False:
            raise ServiceError(
                str(found.get("errorCode") or answer.status_code), str(found.get("error") or answer.reason_phrase)
            )
        return found

    async def health(self) -> str | None:
        """The service's version when it says (CRW's ``/health``), checking the key with a call that needs it."""
        version = None
        try:
            found = await self._call("GET", "/health")
            version = found.get("version")
        except ServiceError:
            pass
        with contextlib.suppress(ServiceError):  # any refusal but the key's: the key was taken
            await self._call("GET", "/v1/crawl/00000000-0000-0000-0000-000000000000")
        return f"{self.dialect} {version}" if version else self.dialect

    async def scrape(self, url: str, shape: dict[str, Any]) -> tuple[Any, str | None]:
        """One page extracted into ``shape``, and the service's hash of the page when it gives one."""
        body: dict[str, Any] = {"url": url, "formats": ["json"]}
        if self.dialect == "crw":
            body["jsonSchema"] = shape
        else:
            body["jsonOptions"] = {"schema": shape}
        data = (await self._call("POST", "/v1/scrape", body)).get("data") or {}
        return data.get("json") or data.get("extract"), data.get("sourceHash")

    async def search(self, query: str, limit: int) -> list[str]:
        """The result pages of one query, at most ``limit``; Firecrawl's list or Tavily's ``web`` list alike."""
        data = (await self._call("POST", "/v1/search", {"query": query, "limit": limit})).get("data") or []
        if isinstance(data, dict):
            data = data.get("web") or data.get("results") or []
        return [str(r["url"]) for r in data if isinstance(r, dict) and r.get("url")][:limit]

    async def crawl(self, root: str, *, depth: int, limit: int) -> list[str]:
        """The pages a crawl from ``root`` reaches, at most ``limit``."""
        started = await self._call("POST", "/v1/crawl", {"url": root, "maxDepth": depth, "limit": limit})
        job = started.get("id")
        if not job:
            raise ServiceError("invalid_request", "The service started no crawl.")
        ends = time.monotonic() + CRAWL_WAIT
        while True:
            found = await self._call("GET", f"/v1/crawl/{job}")
            if found.get("status") in ("completed", "failed", "cancelled"):
                break
            if time.monotonic() > ends:
                raise ServiceError("timeout", f"The crawl from {root} took longer than {int(CRAWL_WAIT)} s.")
            await asyncio.sleep(2)
        pages = found.get("data") or []
        urls = [(p.get("metadata") or {}).get("sourceURL") or p.get("url") for p in pages if isinstance(p, dict)]
        return list(dict.fromkeys(u for u in urls if u))[:limit] or [root]
