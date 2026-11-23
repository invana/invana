"""The GitHub connector: GitHub's hosted MCP server, signed in with a personal access token.

GitHub Enterprise Server has no hosted MCP server; point ``url`` at one the
customer runs. Its read tools start allowed for every role, as GitHub marks them
(``trust_marks``). Its package's manifest names it; the engine imports it on first use.
"""

from invana.backend.connectors.sources.tools.mcp import McpConnector, McpSettings
from pydantic import Field, SecretStr

URL = "https://api.githubcopilot.com/mcp/"


class GitHubSettings(McpSettings):
    """GitHub's MCP server and a personal access token."""

    url: str = Field(
        default=URL, title="URL", description="GitHub's MCP server; change it for GitHub Enterprise Server."
    )
    token: SecretStr = Field(title="Personal access token", description="Its scopes limit what the tools can reach.")


class GitHubConnector(McpConnector):
    """GitHub, through its MCP server."""

    config: GitHubSettings
    trust_marks = True
