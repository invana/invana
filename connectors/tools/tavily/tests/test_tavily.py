"""The Tavily connector is read from its manifest, presets Tavily's server and allows its read tools."""

from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.sources.tools.base import Tool

TavilyConnector = connector_registry.get("tavily").connector()


def _tool(name: str) -> Tool:
    return Tool(name=name, description="", input_schema={}, read_only=False, destructive=False)


def test_the_server_is_preset_and_search_and_extract_are_allowed() -> None:
    connector = TavilyConnector.from_values({"token": "tvly-test"})
    tools = [_tool("tavily_search"), _tool("tavily_extract"), _tool("tavily_crawl")]

    assert connector.config.url == "https://mcp.tavily.com/mcp/"
    assert connector.default_allowed(tools) == ["tavily_search", "tavily_extract"]
