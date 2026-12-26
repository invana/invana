"""The built-in ``anthropic`` LLM provider: Claude through the Anthropic API.

Needs the ``anthropic`` SDK (``invana[anthropic]``). ``models.list`` gives the
LLMs with their context (``max_input_tokens``), every one taking tools;
``messages.create`` answers, with tools as ``tool_use`` blocks. A run of tool
answers is sent as one user message of ``tool_result`` blocks.
``list_claude`` is shared with the ``claude-agent-sdk`` kind, which lists the
same LLMs with the same key::

    llms = await list_claude(api_key, "https://api.anthropic.com")
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import anthropic
from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.llm.base import (
    TIMEOUT,
    Conversed,
    ConverseStop,
    Llm,
    LlmProvider,
    Message,
    ToolCall,
    ToolSpec,
    split_system,
)
from invana.backend.connectors.sources.tools.egress import check_egress, guarded
from invana.backend.core.errors import SourceRefused, SourceUnavailable, ValidationFailed

URL = "https://api.anthropic.com"
STOPS: dict[str, ConverseStop] = {
    "end_turn": "end",
    "stop_sequence": "end",
    "max_tokens": "max_tokens",
    "refusal": "refusal",
    "tool_use": "tool_calls",
}


class AnthropicSettings(BaseModel):
    """The Anthropic API and a key."""

    url: str = Field(default=URL, title="URL", description="The Anthropic API, or a gateway in front of it.")
    api_key: SecretStr = Field(title="API key", description="An Anthropic API key.")


@asynccontextmanager
async def claude(api_key: str, url: str, title: str) -> AsyncIterator[anthropic.AsyncAnthropic]:
    """An Anthropic client for one read, its errors turned into Invana's: refused or unavailable.

    It follows no redirect: a gateway that answers with one has refused the request.
    """
    await check_egress(url)
    http = guarded(anthropic.DefaultAsyncHttpxClient(timeout=TIMEOUT, follow_redirects=False))
    client = anthropic.AsyncAnthropic(api_key=api_key, base_url=url, timeout=TIMEOUT, max_retries=1, http_client=http)
    try:
        yield client
    except anthropic.APIConnectionError as error:
        if isinstance(error.__cause__, ValidationFailed):  # the connection was refused by the egress rules
            raise error.__cause__ from None
        raise SourceUnavailable(f"{title} did not answer: {error}") from error
    except anthropic.APIStatusError as error:
        raise SourceRefused(f"{title} answered {error.status_code}: {error.message}") from error
    finally:
        await client.close()


async def list_claude(api_key: str, url: str, title: str) -> list[Llm]:
    """Every LLM the Anthropic API offers this key, with its context."""
    async with claude(api_key, url, title) as client:
        return [
            Llm(
                id=m.id,
                title=m.display_name or m.id,
                context_tokens=m.max_input_tokens,
                retired=m.lifecycle == "retired",
                tools=True,
            )
            async for m in client.models.list()
        ]


class AnthropicConnector(LlmProvider):
    """The Anthropic API."""

    config: AnthropicSettings

    async def version(self) -> str | None:
        """The API says no version; listing its LLMs proves it answers and takes the key."""
        await self.llms()
        return None

    async def llms(self) -> list[Llm]:
        return await list_claude(self.config.api_key.get_secret_value(), self.config.url, self.manifest.title)

    async def converse(
        self, llm: str, messages: list[Message], tools: list[ToolSpec], max_tokens: int = 1024
    ) -> Conversed:
        system, turns = split_system(messages)
        offered = [{"name": t.name, "description": t.description, "input_schema": t.input_schema} for t in tools]
        async with claude(self.config.api_key.get_secret_value(), self.config.url, self.manifest.title) as client:
            answer = await client.messages.create(
                model=llm,
                max_tokens=max_tokens,
                messages=_messages(turns),  # type: ignore[arg-type]
                **({"system": system} if system else {}),
                **({"tools": offered} if offered else {}),  # type: ignore[arg-type]
            )
        return Conversed(
            llm=llm,
            text="".join(block.text for block in answer.content if block.type == "text"),
            tool_calls=[
                ToolCall(id=block.id, name=block.name, arguments=dict(block.input))  # type: ignore[arg-type]
                for block in answer.content
                if block.type == "tool_use"
            ],
            tokens_in=answer.usage.input_tokens,
            tokens_out=answer.usage.output_tokens,
            stop=STOPS.get(str(answer.stop_reason), "other"),
        )


def _messages(turns: list[Message]) -> list[dict[str, Any]]:
    """The API's messages: an assistant's tool calls as ``tool_use`` blocks, a run of tool answers (and words after
    them) as one user turn."""
    sent: list[dict[str, Any]] = []
    for m in turns:
        if m.role == "tool":
            result = {"type": "tool_result", "tool_use_id": m.tool_call_id, "content": m.text}
            if sent and sent[-1]["role"] == "user" and isinstance(sent[-1]["content"], list):
                sent[-1]["content"].append(result)
            else:
                sent.append({"role": "user", "content": [result]})
        elif m.tool_calls:
            blocks: list[dict[str, Any]] = [{"type": "text", "text": m.text}] if m.text else []
            blocks += [{"type": "tool_use", "id": c.id, "name": c.name, "input": c.arguments} for c in m.tool_calls]
            sent.append({"role": "assistant", "content": blocks})
        elif m.role == "user" and sent and sent[-1]["role"] == "user" and isinstance(sent[-1]["content"], list):
            sent[-1]["content"].append({"type": "text", "text": m.text})  # words after tool answers: the same turn
        else:
            sent.append({"role": m.role, "content": m.text})
    return sent
