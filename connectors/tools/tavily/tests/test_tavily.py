"""The Tavily connector is read from its manifest, presets Tavily's server, sends its key and allows its read tools."""

import asyncio

import pytest
from invana.backend.access.roles import EVERYONE, NOBODY
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.tools import Kind, Tool
from pydantic import ValidationError

TavilyConnector = connector_registry.get("tavily").connector()


def _tool(name: str) -> Tool:
    return Tool(name=name, title=name, description="", kind=Kind.UPDATE, input_schema={})


def test_the_server_is_preset_the_key_is_a_bearer_and_search_and_extract_are_every_roles() -> None:
    connector = TavilyConnector.from_values({"api_key": "tvly-test"})
    tools = [_tool("tavily_search"), _tool("tavily_extract"), _tool("tavily_crawl")]

    assert connector.config.url == "https://mcp.tavily.com/mcp/"
    assert not TavilyConnector.oauth
    assert asyncio.run(connector.auth_headers()) == {"Authorization": "Bearer tvly-test"}
    assert [connector.default_roles(t) for t in tools] == [EVERYONE, EVERYONE, NOBODY]


def test_a_key_is_required() -> None:
    with pytest.raises(ValidationError, match="api_key"):
        TavilyConnector.from_values({})
