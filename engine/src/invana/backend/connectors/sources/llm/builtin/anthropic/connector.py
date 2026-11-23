"""The built-in ``anthropic`` LLM provider: Claude through the Anthropic API.

Needs the ``anthropic`` SDK (``invana[anthropic]``). ``models.list`` gives the
LLMs with their context (``max_input_tokens``); ``messages.create`` answers.
``list_claude`` is shared with the ``claude-agent-sdk`` kind, which lists the
same LLMs with the same key::

    llms = await list_claude(api_key, "https://api.anthropic.com")
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import anthropic
from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.llm.base import (
    TIMEOUT,
    Generated,
    Llm,
    LlmProvider,
    Message,
    Stop,
    split_system,
)
from invana.backend.connectors.sources.tools.egress import check_egress
from invana.backend.core.errors import SourceRefused, SourceUnavailable

URL = "https://api.anthropic.com"
STOPS: dict[str, Stop] = {"end_turn": "end", "stop_sequence": "end", "max_tokens": "max_tokens", "refusal": "refusal"}


class AnthropicSettings(BaseModel):
    """The Anthropic API and a key."""

    url: str = Field(default=URL, title="URL", description="The Anthropic API, or a gateway in front of it.")
    api_key: SecretStr = Field(title="API key", description="An Anthropic API key.")


@asynccontextmanager
async def claude(api_key: str, url: str, title: str) -> AsyncIterator[anthropic.AsyncAnthropic]:
    """An Anthropic client for one read, its errors turned into Invana's: refused or unavailable."""
    await check_egress(url)
    client = anthropic.AsyncAnthropic(api_key=api_key, base_url=url, timeout=TIMEOUT, max_retries=1)
    try:
        yield client
    except anthropic.APIConnectionError as error:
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

    async def generate(self, llm: str, messages: list[Message], max_tokens: int = 1024) -> Generated:
        system, turns = split_system(messages)
        async with claude(self.config.api_key.get_secret_value(), self.config.url, self.manifest.title) as client:
            answer = await client.messages.create(
                model=llm,
                max_tokens=max_tokens,
                messages=[{"role": m.role, "content": m.text} for m in turns],  # type: ignore[misc]
                **({"system": system} if system else {}),
            )
        return Generated(
            llm=llm,
            text="".join(block.text for block in answer.content if block.type == "text"),
            tokens_in=answer.usage.input_tokens,
            tokens_out=answer.usage.output_tokens,
            stop=STOPS.get(str(answer.stop_reason), "other"),
        )
