"""The built-in ``claude-agent-sdk`` LLM provider: Claude through the Claude Code CLI the SDK ships.

Needs ``invana[claude-agent]`` (``claude-agent-sdk``, and ``anthropic`` to list
the LLMs). Generation only: each answer is one turn with no tools, no settings
files and only the system prompt Invana gives, so Invana's own tools behind the
guard stay the only tools. The API key reaches the CLI through its environment
only. A single user message is the prompt as it is; a longer conversation is
sent as a transcript, as the SDK takes one prompt.

Sign in with Claude (a person's Claude plan) is not offered: Anthropic does not
allow a third-party product to offer claude.ai sign-in without its approval.
"""

import claude_agent_sdk as sdk
from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.llm.base import Generated, Llm, LlmProvider, Message, Stop, split_system
from invana.backend.connectors.sources.llm.builtin.anthropic.connector import URL, list_claude
from invana.backend.core.errors import SourceRefused, SourceUnavailable

STOPS: dict[str, Stop] = {"end_turn": "end", "stop_sequence": "end", "max_tokens": "max_tokens", "refusal": "refusal"}


class ClaudeAgentSettings(BaseModel):
    """An Anthropic API key for the CLI."""

    api_key: SecretStr = Field(title="API key", description="An Anthropic API key, passed to the Claude Code CLI.")


def _prompt(turns: list[Message]) -> str:
    if len(turns) == 1 and turns[0].role == "user":
        return turns[0].text
    return "\n\n".join(f"{m.role.capitalize()}: {m.text}" for m in turns)


class ClaudeAgentConnector(LlmProvider):
    """The Claude Agent SDK, answering in one turn with no tools."""

    config: ClaudeAgentSettings

    async def version(self) -> str | None:
        """The SDK's version, once the key lists the LLMs."""
        await self.llms()
        return f"Claude Agent SDK {sdk.__version__}"

    async def llms(self) -> list[Llm]:
        return await list_claude(self.config.api_key.get_secret_value(), URL, self.manifest.title)

    async def generate(self, llm: str, messages: list[Message], max_tokens: int = 1024) -> Generated:
        system, turns = split_system(messages)
        options = sdk.ClaudeAgentOptions(
            model=llm,
            system_prompt=system or "",
            tools=[],
            setting_sources=[],
            max_turns=1,
            env={
                "ANTHROPIC_API_KEY": self.config.api_key.get_secret_value(),
                "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(max_tokens),
            },
        )
        result: sdk.ResultMessage | None = None
        try:
            async for message in sdk.query(prompt=_prompt(turns), options=options):
                if isinstance(message, sdk.ResultMessage):
                    result = message
        except sdk.CLINotFoundError as error:
            raise SourceUnavailable(f"{self.manifest.title} found no Claude Code CLI: {error}") from error
        except sdk.ClaudeSDKError as error:
            raise SourceRefused(f"{self.manifest.title} refused the request: {error}") from error
        if result is None or result.is_error:
            why = (result.result or result.subtype) if result else "no answer"
            raise SourceRefused(f"{self.manifest.title} refused the request: {why}")
        usage = result.usage or {}
        return Generated(
            llm=llm,
            text=result.result or "",
            tokens_in=int(usage.get("input_tokens", 0))
            + int(usage.get("cache_creation_input_tokens", 0))
            + int(usage.get("cache_read_input_tokens", 0)),
            tokens_out=int(usage.get("output_tokens", 0)),
            stop=STOPS.get(str(result.stop_reason), "other"),
        )
