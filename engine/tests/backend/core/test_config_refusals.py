"""What a refused setting says, and the forms of an address that keep working."""

import pytest
from pydantic import ValidationError

from invana.backend.core.config import Settings


def test_a_refusal_never_shows_the_value_it_refused() -> None:
    with pytest.raises(ValidationError) as refusal:
        Settings(encryption_key="mistyped-key", _env_file=None)

    assert "INVANA_ENCRYPTION_KEY" in str(refusal.value)
    assert "mistyped-key" not in str(refusal.value)


def test_a_collector_can_be_given_as_a_host_and_port() -> None:
    settings = Settings(telemetry_enabled=True, telemetry_otlp_endpoint="collector:4317", _env_file=None)

    assert settings.telemetry_otlp_endpoint == "collector:4317"
