"""The built-in ``ollama`` LLM provider: the LLMs an Ollama server has pulled, or Ollama Cloud.

Over ``httpx2``: ``/api/version`` for the check, ``/api/tags`` to list, ``/api/show``
for each LLM's context and ``/api/ps`` for what is loaded, ``/api/chat`` to
answer. ``api_key`` is sent as ``Authorization: Bearer`` when set; Ollama Cloud
(``https://ollama.com``) answers only with one. A detail a server cannot give
(a context, what is loaded) is left null rather than failing the list. LLMs are
pulled in Ollama itself; Invana lists what is there.
"""

import asyncio
from typing import Any

from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.llm.base import Generated, Llm, LlmProvider, Message, Stop, call_json
from invana.backend.core.errors import SourceRefused

STOPS: dict[str, Stop] = {"stop": "end", "length": "max_tokens"}


class OllamaSettings(BaseModel):
    """Where the Ollama server is, and a key for Ollama Cloud."""

    url: str = Field(
        default="http://localhost:11434",
        title="URL",
        description="The Ollama server, e.g. http://127.0.0.1:11434, or https://ollama.com for Ollama Cloud",
    )
    api_key: SecretStr | None = Field(
        default=None, title="API key", description="Sent as Authorization: Bearer; needed for Ollama Cloud."
    )


def _context(shown: dict[str, Any]) -> int | None:
    info = shown.get("model_info") or {}
    found = next((v for k, v in info.items() if k.endswith(".context_length")), None)
    return int(found) if isinstance(found, int) else None


class OllamaConnector(LlmProvider):
    """An Ollama server, or Ollama Cloud."""

    config: OllamaSettings

    def _url(self, path: str) -> str:
        return f"{self.config.url.rstrip('/')}{path}"

    def _headers(self) -> dict[str, str]:
        key = self.config.api_key.get_secret_value() if self.config.api_key else ""
        return {"Authorization": f"Bearer {key}"} if key else {}

    async def _call(self, method: str, path: str, body: Any = None) -> Any:
        return await call_json(self.manifest.title, method, self._url(path), headers=self._headers(), json=body)

    async def _optional(self, method: str, path: str, body: Any = None) -> dict[str, Any]:
        """A detail the server may not give; an empty answer when it refuses."""
        try:
            return await self._call(method, path, body)
        except SourceRefused:
            return {}

    async def version(self) -> str | None:
        answer = await self._call("GET", "/api/version")
        return f"Ollama {answer.get('version', '')}".strip()

    async def llms(self) -> list[Llm]:
        tags = await self._call("GET", "/api/tags")
        names = sorted(str(m["name"]) for m in tags.get("models", []) if m.get("name"))
        running, *shown = await asyncio.gather(
            self._optional("GET", "/api/ps"), *(self._optional("POST", "/api/show", {"model": n}) for n in names)
        )
        loaded = {str(m.get("name")) for m in running.get("models", [])} if "models" in running else None
        return [
            Llm(id=n, title=n, context_tokens=_context(s), loaded=(n in loaded) if loaded is not None else None)
            for n, s in zip(names, shown, strict=True)
        ]

    async def generate(self, llm: str, messages: list[Message], max_tokens: int = 1024) -> Generated:
        body = {
            "model": llm,
            "messages": [{"role": m.role, "content": m.text} for m in messages],
            "stream": False,
            "options": {"num_predict": max_tokens},
        }
        answer = await self._call("POST", "/api/chat", body)
        return Generated(
            llm=llm,
            text=(answer.get("message") or {}).get("content") or "",
            tokens_in=int(answer.get("prompt_eval_count") or 0),
            tokens_out=int(answer.get("eval_count") or 0),
            stop=STOPS.get(str(answer.get("done_reason")), "other"),
        )
