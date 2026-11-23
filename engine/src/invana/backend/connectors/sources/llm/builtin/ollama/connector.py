"""The built-in ``ollama`` LLM provider: the LLMs an Ollama server has pulled.

Over ``httpx2``: ``/api/version`` for the check, ``/api/tags`` and ``/api/show``
(each LLM's context) to list, ``/api/chat`` to answer. LLMs are pulled in Ollama
itself; Invana lists what is there.
"""

import asyncio
from typing import Any

from pydantic import BaseModel, Field

from invana.backend.connectors.sources.llm.base import Generated, Llm, LlmProvider, Message, Stop, call_json

STOPS: dict[str, Stop] = {"stop": "end", "length": "max_tokens"}


class OllamaSettings(BaseModel):
    """Where the Ollama server is."""

    url: str = Field(
        default="http://localhost:11434", title="URL", description="The Ollama server, e.g. http://localhost:11434"
    )


def _context(shown: dict[str, Any]) -> int | None:
    info = shown.get("model_info") or {}
    found = next((v for k, v in info.items() if k.endswith(".context_length")), None)
    return int(found) if isinstance(found, int) else None


class OllamaConnector(LlmProvider):
    """An Ollama server."""

    config: OllamaSettings

    def _url(self, path: str) -> str:
        return f"{self.config.url.rstrip('/')}{path}"

    async def version(self) -> str | None:
        answer = await call_json(self.manifest.title, "GET", self._url("/api/version"))
        return f"Ollama {answer.get('version', '')}".strip()

    async def llms(self) -> list[Llm]:
        tags = await call_json(self.manifest.title, "GET", self._url("/api/tags"))
        names = sorted(str(m["name"]) for m in tags.get("models", []) if m.get("name"))
        shown = await asyncio.gather(
            *(call_json(self.manifest.title, "POST", self._url("/api/show"), json={"model": n}) for n in names)
        )
        return [Llm(id=n, title=n, context_tokens=_context(s)) for n, s in zip(names, shown, strict=True)]

    async def generate(self, llm: str, messages: list[Message], max_tokens: int = 1024) -> Generated:
        body = {
            "model": llm,
            "messages": [{"role": m.role, "content": m.text} for m in messages],
            "stream": False,
            "options": {"num_predict": max_tokens},
        }
        answer = await call_json(self.manifest.title, "POST", self._url("/api/chat"), json=body)
        return Generated(
            llm=llm,
            text=(answer.get("message") or {}).get("content") or "",
            tokens_in=int(answer.get("prompt_eval_count") or 0),
            tokens_out=int(answer.get("eval_count") or 0),
            stop=STOPS.get(str(answer.get("done_reason")), "other"),
        )
