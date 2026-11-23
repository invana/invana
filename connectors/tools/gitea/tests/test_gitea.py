"""The Gitea connector is read from its manifest and needs its server's URL and a token."""

import pytest
from invana.backend.connectors.registry import connector_registry
from pydantic import ValidationError

GiteaConnector = connector_registry.get("gitea").connector()


def test_the_manifest_names_the_connector_and_url_and_token_are_required() -> None:
    connector = GiteaConnector.from_values({"url": "https://gitea.example.com/mcp", "token": "t"})

    assert connector_registry.get("gitea").manifest.title == "Gitea"
    assert connector.auth_headers() == {"Authorization": "Bearer t"}
    assert GiteaConnector.trust_marks
    with pytest.raises(ValidationError):
        GiteaConnector.from_values({"url": "https://gitea.example.com/mcp"})
