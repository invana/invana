"""``LlmProvider`` and the shapes an LLM provider answers with.

An LLM provider offers **LLMs**, each pinned to an exact version, and answers
with one of them; Invana never calls an LLM a "model", which is an ontology
model. Two reads, both tools::

    for llm in await provider.llms():            # Llm: id, title, context_tokens
        ...
    answer = await provider.generate("qwen2.5:0.5b", [Message(role="user", text="Hi")], max_tokens=64)
    answer.text, answer.tokens_in, answer.tokens_out

``system`` messages become the provider's system prompt (``split_system``). A
provider that does not answer is ``SourceUnavailable``; one that refuses the
request (a bad key, an unknown LLM) is ``SourceRefused``. Whether an LLM may be
called at all is the guard's concern: ``connections.llm_access``. ``stats()``
counts the LLMs offered; the engine adds how many are in use. The HTTP helper
``call_json`` serves the kinds that speak plain HTTP.
"""

from abc import abstractmethod
from typing import Any, Literal

import httpx2
from pydantic import BaseModel, Field

from invana.backend.connectors.base import Connector
from invana.backend.connectors.sources.llm.tools import GENERATE, LIST_LLMS
from invana.backend.connectors.sources.tools.egress import check_egress
from invana.backend.connectors.stats import Figure, Stats
from invana.backend.connectors.tools import tool
from invana.backend.core.errors import SourceRefused, SourceUnavailable

MAX_TOKENS = 32_000
DEFAULT_MAX_TOKENS = 1024
TIMEOUT = 120.0  # seconds; an answer can take a while

type Stop = Literal["end", "max_tokens", "refusal", "other"]


class Llm(BaseModel):
    """One LLM, pinned to its exact version."""

    id: str  # the exact version, e.g. claude-opus-5-5
    title: str
    context_tokens: int | None = None  # null when the provider does not say
    loaded: bool | None = None  # in memory now; null when the provider does not say
    retired: bool = False  # pinned here, but the provider no longer offers it


class Message(BaseModel):
    """One turn of a conversation."""

    role: Literal["system", "user", "assistant"]
    text: str = Field(min_length=1)


class Generated(BaseModel):
    """An LLM's answer and the tokens it took."""

    llm: str
    text: str
    tokens_in: int
    tokens_out: int
    stop: Stop


def split_system(messages: list[Message]) -> tuple[str | None, list[Message]]:
    """The system prompt (the ``system`` messages joined), and the other messages in order."""
    system = "\n\n".join(m.text for m in messages if m.role == "system")
    return system or None, [m for m in messages if m.role != "system"]


async def call_json(
    title: str, method: str, url: str, *, headers: dict[str, str] | None = None, json: Any = None
) -> Any:
    """One JSON request to ``url``, egress-checked; an error status is ``SourceRefused``, silence unavailable."""
    await check_egress(url)
    try:
        async with httpx2.AsyncClient(timeout=httpx2.Timeout(TIMEOUT)) as http:
            response = await http.request(method, url, headers=headers, json=json)
    except (httpx2.TransportError, OSError) as error:
        raise SourceUnavailable(f"{title} did not answer: {error or type(error).__name__}") from error
    if response.status_code >= 400:
        raise SourceRefused(f"{title} answered {response.status_code}: {response.text[:300]}")
    try:
        return response.json()
    except ValueError as error:
        raise SourceRefused(f"{title} answered something that is not JSON.") from error


class LlmProvider(Connector):
    """A provider of LLMs: what it offers, and one answer from one of them."""

    @tool(LIST_LLMS)
    @abstractmethod
    async def llms(self) -> list[Llm]:
        """Every LLM the provider offers, each pinned to its exact version."""

    @tool(GENERATE)
    @abstractmethod
    async def generate(self, llm: str, messages: list[Message], max_tokens: int = DEFAULT_MAX_TOKENS) -> Generated:
        """One answer from ``llm`` to ``messages``, in at most ``max_tokens`` tokens."""

    async def open(self) -> None:
        """Nothing to start: each read is one request."""

    async def close(self) -> None:
        """Nothing held between reads."""

    async def stats(self) -> Stats:
        """How many LLMs the provider offers."""
        return Stats(figures=[Figure(key="llms", label="LLMs", value=len(await self.llms()))])
