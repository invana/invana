"""The built-in ``openai-compatible`` LLM provider: OpenAI's chat completions API, or any server that copies it.

Over ``httpx2``: ``GET {url}/models`` lists the LLMs, ``POST {url}/chat/completions``
answers, with ``tools`` when offered. The key is optional, as a local server
(LM Studio, vLLM, Ollama's ``/v1``) often takes none. The API does not say an
LLM's context, so it is null, nor whether it takes tools: every LLM is listed as
taking them, and a server that refuses them is ``LlmTakesNoTools`` on first use.
"""

import json
from typing import Any

from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.llm.base import (
    Conversed,
    ConverseStop,
    Llm,
    LlmProvider,
    Message,
    ToolCall,
    ToolSpec,
    call_json,
    tools_refused,
)
from invana.backend.core.errors import SourceRefused

STOPS: dict[str, ConverseStop] = {
    "stop": "end",
    "length": "max_tokens",
    "content_filter": "refusal",
    "tool_calls": "tool_calls",
}


class OpenAiCompatibleSettings(BaseModel):
    """Where the API is, and its key when it takes one."""

    url: str = Field(
        default="https://api.openai.com/v1",
        title="URL",
        description="The API's base, ending before /chat/completions, e.g. http://localhost:1234/v1",
    )
    api_key: SecretStr | None = Field(
        default=None, title="API key", description="Sent as Authorization: Bearer; empty for a local server."
    )


class OpenAiCompatibleConnector(LlmProvider):
    """An OpenAI-compatible chat completions API."""

    config: OpenAiCompatibleSettings

    def _url(self, path: str) -> str:
        return f"{self.config.url.rstrip('/')}{path}"

    def _chat_url(self) -> str:
        return self._url("/chat/completions")

    def _headers(self) -> dict[str, str]:
        key = self.config.api_key.get_secret_value() if self.config.api_key else ""
        return {"Authorization": f"Bearer {key}"} if key else {}

    async def version(self) -> str | None:
        """The API says no version; listing its LLMs proves it answers and takes the key."""
        await self.llms()
        return None

    async def llms(self) -> list[Llm]:
        listed = await call_json(self.manifest.title, "GET", self._url("/models"), headers=self._headers())
        ids = sorted(str(m["id"]) for m in listed.get("data", []) if m.get("id"))
        return [Llm(id=i, title=i, tools=True) for i in ids]

    async def converse(
        self, llm: str, messages: list[Message], tools: list[ToolSpec], max_tokens: int = 1024
    ) -> Conversed:
        body: dict[str, Any] = {"model": llm, "messages": [_message(m) for m in messages], "max_tokens": max_tokens}
        if tools:
            body["tools"] = [t.as_function() for t in tools]
        try:
            answer = await call_json(self.manifest.title, "POST", self._chat_url(), headers=self._headers(), json=body)
        except SourceRefused as error:
            raise tools_refused(error, self.manifest.title, llm, tools) from error
        choice = (answer.get("choices") or [{}])[0]
        message = choice.get("message") or {}
        usage = answer.get("usage") or {}
        calls = [_call(c, self.manifest.title) for c in message.get("tool_calls") or []]
        return Conversed(
            llm=llm,
            text=message.get("content") or "",
            tool_calls=calls,
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            stop="tool_calls" if calls else STOPS.get(str(choice.get("finish_reason")), "other"),
        )


def _message(m: Message) -> dict[str, Any]:
    """A chat completions message: tool calls carry their arguments as JSON text."""
    if m.role == "tool":
        return {"role": "tool", "tool_call_id": m.tool_call_id, "content": m.text}
    one: dict[str, Any] = {"role": m.role, "content": m.text or None}
    if m.tool_calls:
        one["tool_calls"] = [
            {"id": c.id, "type": "function", "function": {"name": c.name, "arguments": json.dumps(c.arguments)}}
            for c in m.tool_calls
        ]
    return one


def _call(called: dict[str, Any], title: str) -> ToolCall:
    """A tool call read back; arguments that are not a JSON object are the server's error."""
    function = called.get("function") or {}
    raw = function.get("arguments") or "{}"
    try:
        arguments = json.loads(raw) if isinstance(raw, str) else raw
    except ValueError as error:
        raise SourceRefused(f"{title} called {function.get('name')} with arguments that are not JSON.") from error
    if not isinstance(arguments, dict):
        raise SourceRefused(f"{title} called {function.get('name')} with arguments that are not an object.")
    name = str(function.get("name"))
    return ToolCall(id=str(called.get("id") or name), name=name, arguments=arguments)
