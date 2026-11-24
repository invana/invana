"""The built-in ``ollama`` LLM provider: the LLMs an Ollama server has pulled, or Ollama Cloud.

Over ``httpx2``: ``/api/version`` for the check, ``/api/tags`` to list, ``/api/show``
for each LLM's context and whether it takes tools (its ``capabilities``),
``/api/ps`` for what is loaded, ``/api/chat`` to answer, with tools when
offered. Ollama gives a tool call no id, so one is made for it; a tool's answer
is sent with the name of the call it answers. ``api_key`` is sent as ``Authorization: Bearer`` when set; Ollama Cloud
(``https://ollama.com``) answers only with one. A detail a server cannot give
(a context, what is loaded) is left null rather than failing the list. LLMs are
pulled in Ollama itself; Invana lists what is there.
"""

import asyncio
import uuid
from typing import Any

from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.llm.base import (
    Conversed,
    Llm,
    LlmProvider,
    Message,
    Stop,
    ToolCall,
    ToolSpec,
    call_json,
    tools_refused,
)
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
            Llm(
                id=n,
                title=n,
                context_tokens=_context(s),
                loaded=(n in loaded) if loaded is not None else None,
                tools="tools" in (s.get("capabilities") or []),
            )
            for n, s in zip(names, shown, strict=True)
        ]

    async def converse(
        self, llm: str, messages: list[Message], tools: list[ToolSpec], max_tokens: int = 1024
    ) -> Conversed:
        body: dict[str, Any] = {
            "model": llm,
            "messages": _messages(messages),
            "stream": False,
            "options": {"num_predict": max_tokens},
        }
        if tools:
            body["tools"] = [t.as_function() for t in tools]
        try:
            answer = await self._call("POST", "/api/chat", body)
        except SourceRefused as error:
            raise tools_refused(error, self.manifest.title, llm, tools) from error
        message = answer.get("message") or {}
        calls = [
            ToolCall(
                id=str(c.get("id") or f"call_{uuid.uuid4().hex[:12]}"),
                name=str(c["function"]["name"]),
                arguments=c["function"].get("arguments") or {},
            )
            for c in message.get("tool_calls") or []
        ]
        return Conversed(
            llm=llm,
            text=message.get("content") or "",
            tool_calls=calls,
            tokens_in=int(answer.get("prompt_eval_count") or 0),
            tokens_out=int(answer.get("eval_count") or 0),
            stop="tool_calls" if calls else STOPS.get(str(answer.get("done_reason")), "other"),
        )


def _messages(messages: list[Message]) -> list[dict[str, Any]]:
    """Ollama's chat messages; a tool's answer carries the name of the call it answers."""
    names = {c.id: c.name for m in messages for c in m.tool_calls}
    sent: list[dict[str, Any]] = []
    for m in messages:
        one: dict[str, Any] = {"role": m.role, "content": m.text}
        if m.tool_calls:
            one["tool_calls"] = [
                {"id": c.id, "function": {"name": c.name, "arguments": c.arguments}} for c in m.tool_calls
            ]
        if m.tool_call_id:
            one["tool_call_id"] = m.tool_call_id
            one["tool_name"] = names.get(m.tool_call_id, "")
        sent.append(one)
    return sent
