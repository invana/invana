"""The Tavily connector: web search through Tavily's hosted MCP server, signed in with an API key.

Tavily's server takes a key, not OAuth, so this preset sets ``oauth = False`` and
sends its ``api_key`` as ``Authorization: Bearer``. Its search and extract tools
read the web without changing anything, so they start allowed for every role
even when the server does not mark them read-only. Its package's manifest names
it; the engine imports it on first use.
"""

from typing import ClassVar

from invana.backend.access.roles import EVERYONE, NOBODY, Role
from invana.backend.connectors.sources.tools.mcp import McpConnector, McpSettings
from invana.backend.connectors.tools import Tool
from pydantic import Field, SecretStr

URL = "https://mcp.tavily.com/mcp/"
READ_TOOLS = ("tavily_search", "tavily_extract")


class TavilySettings(McpSettings):
    """Tavily's MCP server and an API key."""

    url: str = Field(default=URL, title="URL", description="Tavily's MCP server; keep the default.")
    api_key: SecretStr = Field(title="API key", description="A Tavily API key.")


class TavilyConnector(McpConnector):
    """Web search, through Tavily's MCP server."""

    config: TavilySettings
    oauth: ClassVar[bool] = False  # a key, not OAuth

    async def auth_headers(self) -> dict[str, str]:
        """The API key, as ``Authorization: Bearer``."""
        return {"Authorization": f"Bearer {self.config.api_key.get_secret_value()}"}

    def default_roles(self, tool: Tool) -> frozenset[Role]:
        """Every role for search and extract, which only read the web; none for the rest."""
        return EVERYONE if tool.name in READ_TOOLS else NOBODY
