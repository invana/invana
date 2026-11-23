"""``ToolConnector`` and the shapes a tool read or call returns.

An app is a connection whose connector lists named operations (tools), each with
a JSON Schema for its arguments, a kind and its default roles, and calls them::

    for tool in await connector.tools():          # Tool: name, title, kind, default_roles, input_schema
        ...
    result = await connector.call("search", {"query": "graph databases"})
    result.is_error, result.content               # [{"type": "text", "text": "…"}]

What the app refuses (an unknown tool, arguments that do not fit) comes back as a
result with ``is_error``; an app that turns the connection away is
``SourceRefused``, one that does not answer ``SourceUnavailable``. Which roles may
call a tool is the guard's concern (``connectors/guard.py``); ``call`` is labelled
``by_name``, so the guard checks the tool ``tools()`` names ``name``.
"""

import json
from abc import abstractmethod
from typing import Any, Literal

from pydantic import BaseModel, SecretStr

from invana.backend.connectors.base import Connector
from invana.backend.connectors.tools import Tool, by_name


def extra_headers(value: SecretStr | None) -> dict[str, str]:
    """Extra request headers kept as a secret JSON object of strings; ``ValueError`` when it is not one."""
    text = value.get_secret_value() if value is not None else ""
    if not text:
        return {}
    parsed = json.loads(text)
    if not isinstance(parsed, dict) or not all(isinstance(v, str) for v in parsed.values()):
        raise ValueError("Extra headers must be a JSON object of strings.")
    return parsed


class ToolContent(BaseModel):
    """One part of a result: text, or JSON data."""

    type: Literal["text", "json"]
    text: str | None = None
    data: Any = None


class ToolResult(BaseModel):
    """What a call returned, and whether the app refused it."""

    content: list[ToolContent]
    is_error: bool = False


class ToolConnector(Connector):
    """An app: the tools it offers, and a call to one."""

    @abstractmethod
    async def tools(self) -> list[Tool]:
        """Every tool the app offers."""

    @by_name
    @abstractmethod
    async def call(self, name: str, arguments: dict[str, Any]) -> ToolResult:
        """Run the tool ``name`` with JSON ``arguments``."""
