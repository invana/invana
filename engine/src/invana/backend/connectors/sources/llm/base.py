"""``LlmProvider`` and the shapes an LLM provider answers with.

An LLM provider offers **LLMs**, each pinned to an exact version, and answers
with one of them; Invana never calls an LLM a "model", which is an ontology
model. Three reads, all tools::

    for llm in await provider.llms():            # Llm: id, title, context_tokens, tools
        ...
    answer = await provider.generate("qwen2.5:0.5b", [Message(role="user", text="Hi")], max_tokens=64)
    answer.text, answer.tokens_in, answer.tokens_out

    step = await provider.converse("qwen2.5:0.5b", messages, [ToolSpec(name="read_model", ...)])
    if step.stop == "tool_calls":                # run each, then answer it by its id
        messages += [Message(role="assistant", text=step.text, tool_calls=step.tool_calls)]
        messages += [Message(role="tool", tool_call_id=c.id, text=result) for c in step.tool_calls]

Each kind implements ``converse``; ``generate`` is ``converse`` with no tools.
An LLM that takes no tools (``Llm.tools``) is refused ``LlmTakesNoTools`` when
tools are passed, before anything is sent or when the provider refuses them.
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
from pydantic import BaseModel, model_validator

from invana.backend.connectors.base import Connector
from invana.backend.connectors.sources.llm.tools import GENERATE, LIST_LLMS
from invana.backend.connectors.sources.tools.egress import check_egress, guarded
from invana.backend.connectors.stats import Figure, Stats
from invana.backend.connectors.tools import tool
from invana.backend.core.errors import SourceRefused, SourceUnavailable

MAX_TOKENS = 32_000
DEFAULT_MAX_TOKENS = 1024
TIMEOUT = 120.0  # seconds; an answer can take a while

type Stop = Literal["end", "max_tokens", "refusal", "other"]
type ConverseStop = Literal["end", "tool_calls", "max_tokens", "refusal", "other"]


class Llm(BaseModel):
    """One LLM, pinned to its exact version."""

    id: str  # the exact version, e.g. claude-opus-5-5
    title: str
    context_tokens: int | None = None  # null when the provider does not say
    loaded: bool | None = None  # in memory now; null when the provider does not say
    tools: bool = False  # it takes tools, so it can run the assistant
    retired: bool = False  # pinned here, but the provider no longer offers it


class ToolCall(BaseModel):
    """A tool the LLM asks to be run, answered by a ``tool`` message with its ``id``."""

    id: str
    name: str
    arguments: dict[str, Any] = {}


class ToolSpec(BaseModel):
    """A tool offered to the LLM."""

    name: str
    description: str
    input_schema: dict[str, Any]  # JSON Schema of its arguments

    def as_function(self) -> dict[str, Any]:
        """The tool as OpenAI's chat completions and Ollama take it."""
        return {
            "type": "function",
            "function": {"name": self.name, "description": self.description, "parameters": self.input_schema},
        }


class Message(BaseModel):
    """One turn of a conversation: text, an assistant's tool calls, or a tool's answer to one."""

    role: Literal["system", "user", "assistant", "tool"]
    text: str = ""
    tool_calls: list[ToolCall] = []  # assistant only
    tool_call_id: str | None = None  # tool only: the call it answers

    @model_validator(mode="after")
    def _whole(self) -> Message:
        if self.tool_calls and self.role != "assistant":
            raise ValueError("Only an assistant message carries tool calls.")
        if (self.role == "tool") != (self.tool_call_id is not None):
            raise ValueError("A tool message, and only one, answers a tool call by its id.")
        if not self.text and not self.tool_calls:
            raise ValueError("A message needs text.")
        return self


class Generated(BaseModel):
    """An LLM's answer and the tokens it took."""

    llm: str
    text: str
    tokens_in: int
    tokens_out: int
    stop: Stop


class Conversed(BaseModel):
    """One step of a conversation: an answer, or the tool calls the LLM asks for, and the tokens it took."""

    llm: str
    text: str
    tool_calls: list[ToolCall] = []
    tokens_in: int
    tokens_out: int
    stop: ConverseStop


class LlmTakesNoTools(SourceRefused):
    """Tools were offered to an LLM that takes none."""

    code = "llm.no_tools"
    title = "LLM takes no tools"


def no_tools(title: str, llm: str) -> LlmTakesNoTools:
    """The refusal for ``llm`` on ``title``."""
    return LlmTakesNoTools(f"{llm} on {title} takes no tools.")


def tools_refused(error: SourceRefused, title: str, llm: str, tools: list[ToolSpec]) -> SourceRefused:
    """A provider's refusal of a request that offered tools, read as ``LlmTakesNoTools`` when it names them."""
    return no_tools(title, llm) if tools and "tool" in str(error).lower() else error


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
        async with guarded(httpx2.AsyncClient(timeout=httpx2.Timeout(TIMEOUT))) as http:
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
    """A provider of LLMs: what it offers, and one answer or step of a conversation from one of them."""

    @tool(LIST_LLMS)
    @abstractmethod
    async def llms(self) -> list[Llm]:
        """Every LLM the provider offers, each pinned to its exact version."""

    @tool(GENERATE)
    async def generate(self, llm: str, messages: list[Message], max_tokens: int = DEFAULT_MAX_TOKENS) -> Generated:
        """One answer from ``llm`` to ``messages``, in at most ``max_tokens`` tokens: ``converse`` with no tools."""
        step = await self.converse(llm, messages, [], max_tokens)
        stop: Stop = "other" if step.stop == "tool_calls" else step.stop
        return Generated(llm=step.llm, text=step.text, tokens_in=step.tokens_in, tokens_out=step.tokens_out, stop=stop)

    @tool(GENERATE)
    @abstractmethod
    async def converse(
        self, llm: str, messages: list[Message], tools: list[ToolSpec], max_tokens: int = DEFAULT_MAX_TOKENS
    ) -> Conversed:
        """One step of a conversation with ``llm``, offered ``tools``: an answer, or the tool calls it asks for."""

    async def open(self) -> None:
        """Nothing to start: each read is one request."""

    async def close(self) -> None:
        """Nothing held between reads."""

    async def stats(self) -> Stats:
        """How many LLMs the provider offers."""
        return Stats(figures=[Figure(key="llms", label="LLMs", value=len(await self.llms()))])
