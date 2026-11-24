"""The built-in ``lmstudio`` LLM provider: an LM Studio server, 0.4.0 or later.

LM Studio's native REST API (``GET /api/v1/models``) lists what it has
downloaded: only its LLMs are offered (embedding and decision models are left
out), each with its context (``max_context_length``) and whether it is loaded
(``loaded_instances``) and whether it was trained for tool use (its
``capabilities``; when the list does not say, it is taken to take tools, as for
``openai-compatible``). Answers go through its OpenAI-compatible
``POST /v1/chat/completions``, as for the ``openai-compatible`` kind. LM Studio
asks for a token only when its server is set to require one; ``api_key`` is then
sent as ``Authorization: Bearer``.
"""

from typing import Any

from pydantic import Field

from invana.backend.connectors.sources.llm.base import Llm, call_json
from invana.backend.connectors.sources.llm.builtin.openai_compatible.connector import (
    OpenAiCompatibleConnector,
    OpenAiCompatibleSettings,
)


class LmStudioSettings(OpenAiCompatibleSettings):
    """Where LM Studio's server is, and a token when it requires one."""

    url: str = Field(
        default="http://127.0.0.1:1234", title="URL", description="LM Studio's server, e.g. http://127.0.0.1:1234"
    )


class LmStudioConnector(OpenAiCompatibleConnector):
    """An LM Studio server."""

    config: LmStudioSettings

    def _chat_url(self) -> str:
        return self._url("/v1/chat/completions")

    async def llms(self) -> list[Llm]:
        listed = await call_json(self.manifest.title, "GET", self._url("/api/v1/models"), headers=self._headers())
        return sorted(
            (
                Llm(
                    id=str(m["key"]),
                    title=str(m.get("display_name") or m["key"]),
                    context_tokens=m.get("max_context_length"),
                    loaded=bool(m.get("loaded_instances")),
                    tools=_takes_tools(m.get("capabilities")),
                )
                for m in listed.get("models", [])
                if m.get("type") == "llm" and m.get("key")
            ),
            key=lambda llm: llm.id,
        )


def _takes_tools(capabilities: Any) -> bool:
    """Whether the models list says an LLM takes tools; taken to when it does not say."""
    if isinstance(capabilities, dict):
        return bool(capabilities.get("trained_for_tool_use", True))
    if isinstance(capabilities, list):
        return "tool_use" in capabilities
    return True
