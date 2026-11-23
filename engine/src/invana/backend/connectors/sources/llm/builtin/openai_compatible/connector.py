"""The built-in ``openai-compatible`` LLM provider: OpenAI's chat completions API, or any server that copies it.

Over ``httpx2``: ``GET {url}/models`` lists the LLMs, ``POST {url}/chat/completions``
answers. The key is optional, as a local server (LM Studio, vLLM, Ollama's
``/v1``) often takes none. The API does not say an LLM's context, so it is null.
"""

from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.llm.base import Generated, Llm, LlmProvider, Message, Stop, call_json

STOPS: dict[str, Stop] = {"stop": "end", "length": "max_tokens", "content_filter": "refusal"}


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
        return [Llm(id=i, title=i) for i in ids]

    async def generate(self, llm: str, messages: list[Message], max_tokens: int = 1024) -> Generated:
        body = {
            "model": llm,
            "messages": [{"role": m.role, "content": m.text} for m in messages],
            "max_tokens": max_tokens,
        }
        answer = await call_json(self.manifest.title, "POST", self._chat_url(), headers=self._headers(), json=body)
        choice = (answer.get("choices") or [{}])[0]
        usage = answer.get("usage") or {}
        return Generated(
            llm=llm,
            text=(choice.get("message") or {}).get("content") or "",
            tokens_in=int(usage.get("prompt_tokens") or 0),
            tokens_out=int(usage.get("completion_tokens") or 0),
            stop=STOPS.get(str(choice.get("finish_reason")), "other"),
        )
