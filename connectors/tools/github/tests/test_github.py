"""The GitHub connector is read from its manifest and presets GitHub's MCP server."""

from invana.backend.connectors.registry import connector_registry

GitHubConnector = connector_registry.get("github").connector()


def test_the_manifest_names_the_connector_and_the_server_is_preset() -> None:
    connector = GitHubConnector.from_values({"token": "ghp_test"})

    assert connector_registry.get("github").manifest.title == "GitHub"
    assert connector.config.url == "https://api.githubcopilot.com/mcp/"
    assert connector.auth_headers() == {"Authorization": "Bearer ghp_test"}
    assert GitHubConnector.trust_marks
