"""The Tavily connector: web search through Tavily's hosted MCP server, signed in with an API key.

Its search and extract tools read the web without changing anything, so a new
connection allows them even when the server does not mark them read-only.
Its package's manifest names it; the engine imports it on first use.
"""

from invana.backend.connectors.sources.tools.base import Tool
from invana.backend.connectors.sources.tools.mcp import McpConnector, McpSettings
from pydantic import Field, SecretStr

URL = "https://mcp.tavily.com/mcp/"
READ_TOOLS = ("tavily_search", "tavily_extract")


class TavilySettings(McpSettings):
    """Tavily's MCP server and an API key."""

    url: str = Field(default=URL, title="URL")
    token: SecretStr = Field(title="API key", description="A Tavily API key.")


class TavilyConnector(McpConnector):
    """Web search, through Tavily's MCP server."""

    config: TavilySettings

    def default_allowed(self, tools: list[Tool]) -> list[str]:
        """Search and extract, which only read the web."""
        return [tool.name for tool in tools if tool.name in READ_TOOLS]
