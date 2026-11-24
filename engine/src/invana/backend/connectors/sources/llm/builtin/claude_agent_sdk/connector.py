"""The built-in ``claude-agent-sdk`` LLM provider: Claude through the Claude Code CLI the SDK ships.

Needs ``invana[claude-agent]`` (``claude-agent-sdk``, and ``anthropic`` to list
the LLMs). Generation only: each answer is one turn with no tools, no settings
files and only the system prompt Invana gives, so Invana's own tools behind the
guard stay the only tools. Its LLMs are listed as taking no tools, and
``converse`` offered tools is refused ``LlmTakesNoTools`` before anything runs.
A single user message is the prompt as it is; a longer conversation is sent as
a transcript, as the SDK takes one prompt.

The credential is an Anthropic API key or a ``claude setup-token`` token, as
``credential`` says. It reaches the CLI on each call, in the environment of the
CLI's own process only: an API key as ``ANTHROPIC_API_KEY``, a setup-token as
``CLAUDE_CODE_OAUTH_TOKEN``. The LLMs are listed with it through the Anthropic
API either way.

Each call runs the CLI in an empty folder of its own, removed afterwards, so it
sends no Claude Code memory and no path of the engine host; and with
``CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC``, so it makes no call of its own (a
session title) beside the answer. ``max_tokens`` reaches it as
``CLAUDE_CODE_MAX_OUTPUT_TOKENS``, the SDK having no option for it.
"""

import tempfile
from typing import Literal

import claude_agent_sdk as sdk
from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.llm.base import (
    Conversed,
    Llm,
    LlmProvider,
    Message,
    Stop,
    ToolSpec,
    no_tools,
    split_system,
)
from invana.backend.connectors.sources.llm.builtin.anthropic.connector import URL, list_claude
from invana.backend.core.errors import SourceRefused, SourceUnavailable

STOPS: dict[str, Stop] = {"end_turn": "end", "stop_sequence": "end", "max_tokens": "max_tokens", "refusal": "refusal"}


ENV: dict[str, str] = {"api_key": "ANTHROPIC_API_KEY", "setup_token": "CLAUDE_CODE_OAUTH_TOKEN"}


class ClaudeAgentSettings(BaseModel):
    """What the CLI signs in with: an Anthropic API key or a ``claude setup-token`` token."""

    credential: Literal["api_key", "setup_token"] = Field(
        default="api_key",
        title="Credential",
        description="api_key: an Anthropic API key. setup_token: a token from `claude setup-token`.",
    )
    api_key: SecretStr = Field(title="Key or token", description="The API key, or the setup-token.")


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
        listed = await list_claude(self.config.api_key.get_secret_value(), URL, self.manifest.title)
        return [llm.model_copy(update={"tools": False}) for llm in listed]

    async def converse(
        self, llm: str, messages: list[Message], tools: list[ToolSpec], max_tokens: int = 1024
    ) -> Conversed:
        if tools:
            raise no_tools(self.manifest.title, llm)
        system, turns = split_system(messages)
        result: sdk.ResultMessage | None = None
        try:
            # An empty folder of its own: the CLI loads the Claude Code memory of the folder it runs in.
            with tempfile.TemporaryDirectory(prefix="invana-claude-") as cwd:
                options = sdk.ClaudeAgentOptions(
                    model=llm,
                    system_prompt=system or "",
                    tools=[],
                    setting_sources=[],
                    max_turns=1,
                    cwd=cwd,
                    env={
                        ENV[self.config.credential]: self.config.api_key.get_secret_value(),
                        "CLAUDE_CODE_MAX_OUTPUT_TOKENS": str(max_tokens),
                        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",  # no session-title call, telemetry, update
                    },
                )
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
        return Conversed(
            llm=llm,
            text=result.result or "",
            tokens_in=int(usage.get("input_tokens", 0))
            + int(usage.get("cache_creation_input_tokens", 0))
            + int(usage.get("cache_read_input_tokens", 0)),
            tokens_out=int(usage.get("output_tokens", 0)),
            stop=STOPS.get(str(result.stop_reason), "other"),
        )
