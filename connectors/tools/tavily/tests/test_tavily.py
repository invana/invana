"""The Tavily connector is read from its manifest, presets Tavily's server and allows its read tools to every role."""

from invana.backend.access.roles import EVERYONE, NOBODY
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.tools import Kind, Tool

TavilyConnector = connector_registry.get("tavily").connector()


def _tool(name: str) -> Tool:
    return Tool(name=name, title=name, description="", kind=Kind.WRITE, input_schema={})


def test_the_server_is_preset_and_search_and_extract_are_every_roles() -> None:
    connector = TavilyConnector.from_values({"token": "tvly-test"})
    tools = [_tool("tavily_search"), _tool("tavily_extract"), _tool("tavily_crawl")]

    assert connector.config.url == "https://mcp.tavily.com/mcp/"
    assert [connector.default_roles(t) for t in tools] == [EVERYONE, EVERYONE, NOBODY]
