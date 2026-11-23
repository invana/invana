"""The Gitea connector: a self-hosted Gitea MCP server in HTTP mode, signed in with a Gitea token.

The token is passed through on every request, so the tools act as that Gitea
user. Its read tools start allowed for every role, as the server marks them
(``trust_marks``). Its package's manifest names it; the engine imports it on first use.
"""

from invana.backend.connectors.sources.tools.mcp import McpConnector, McpSettings
from pydantic import Field, SecretStr


class GiteaSettings(McpSettings):
    """Where the Gitea MCP server runs, and a Gitea access token."""

    url: str = Field(title="URL", description="The Gitea MCP server's endpoint, e.g. https://gitea.example.com/mcp")
    token: SecretStr = Field(title="Access token", description="A Gitea access token; the tools act as its user.")


class GiteaConnector(McpConnector):
    """Gitea, through a Gitea MCP server."""

    config: GiteaSettings
    trust_marks = True
