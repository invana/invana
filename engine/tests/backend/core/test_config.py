"""Settings come from the environment or ``.env``; a value Invana cannot use, or must not use, stops the start."""

import re
from pathlib import Path
from typing import Any

import pytest
from cryptography.fernet import Fernet
from pydantic import ValidationError

from invana.api.app import create_app
from invana.backend.core.config import (
    DEV_DATABASE_URL,
    DEV_ENCRYPTION_KEY,
    DEV_PUBLIC_URL,
    DEV_SECRET_KEY,
    DEV_STORAGE_SECRET,
    Settings,
)

DEV_STUDIO_URL = "http://localhost:8300"
DEV_STORAGE_URL = "http://localhost:9000"


def _named(refusal: ValueError) -> set[str]:
    """The settings a refusal names: the fields it is about, and every ``INVANA_…`` variable its message says."""
    errors = refusal.errors() if isinstance(refusal, ValidationError) else [{"loc": (), "msg": str(refusal)}]
    fields = {str(part) for error in errors for part in error["loc"]}
    said = {name.lower() for error in errors for name in re.findall(r"INVANA_([A-Z_]+)", error["msg"])}
    return fields | said


def _production(**values: Any) -> Settings:
    """Production settings with every password, key and address its own, but for ``values``."""
    own = {
        "env": "production",
        "database_url": "postgresql+asyncpg://invana_user:a-production-password@db.example.com:5432/invana_db",
        "secret_key": "a-production-secret-key-of-more-than-32-characters",
        "encryption_key": Fernet.generate_key().decode(),
        "storage_secret_key": "a-production-storage-secret",
        "storage_url": "https://storage.example.com",
        "public_url": "https://invana.example.com",
        "cors_origins": ["https://studio.example.com"],
    }
    return Settings(**{**own, **values}, _env_file=None)


def test_a_setting_is_read_from_a_env_file(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.delenv("INVANA_PORT", raising=False)
    (tmp_path / ".env").write_text("INVANA_PORT=8201\n")

    assert Settings().port == 8201


def test_a_port_it_cannot_use_stops_the_start() -> None:
    with pytest.raises(ValidationError) as refusal:
        Settings(env="test", port=0, _env_file=None)

    assert "port" in _named(refusal.value)


def test_a_malformed_encryption_key_stops_the_start_and_is_named() -> None:
    with pytest.raises(ValueError) as refusal:
        create_app(Settings(env="test", encryption_key="not-a-fernet-key", _env_file=None))

    assert "encryption_key" in _named(refusal.value), str(refusal.value)


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("public_url", "invana.example.com"),
        ("storage_url", "localhost:9000"),
        ("telemetry_otlp_endpoint", "not an address"),
        ("map_basemap", "satellite"),
    ],
)
def test_an_unusable_address_stops_the_start_and_is_named(setting: str, value: str) -> None:
    with pytest.raises(ValidationError) as refusal:
        Settings(env="test", telemetry_enabled=True, _env_file=None, **{setting: value})

    assert setting in _named(refusal.value)


@pytest.mark.parametrize(
    "values",
    [
        {"storage_url": "", "map_basemap": "none"},  # no storage address means AWS
        {
            "storage_url": "http://storage:9000",
            "map_basemap": "https://tiles.example.com/style.json",
            "telemetry_enabled": True,
            "telemetry_otlp_endpoint": "http://collector:4317",
        },
    ],
    ids=["none", "own-hosts"],
)
def test_usable_addresses_are_accepted(values: dict[str, Any]) -> None:
    settings = Settings(env="test", _env_file=None, **values)

    assert {name: getattr(settings, name) for name in values} == values


def test_production_refuses_the_development_database_password() -> None:
    with pytest.raises(ValidationError, match="development password"):
        Settings(env="production", database_url=DEV_DATABASE_URL, _env_file=None)


def test_production_starts_with_its_own_passwords_keys_and_addresses() -> None:
    assert _production().public_url == "https://invana.example.com"


@pytest.mark.parametrize(
    ("setting", "value"),
    [
        ("secret_key", DEV_SECRET_KEY),
        ("encryption_key", DEV_ENCRYPTION_KEY),
        ("storage_secret_key", DEV_STORAGE_SECRET),
        ("public_url", DEV_PUBLIC_URL),
        ("public_url", f"{DEV_PUBLIC_URL}/"),
        ("cors_origins", [DEV_STUDIO_URL]),
        ("cors_origins", ["https://studio.example.com", f"{DEV_STUDIO_URL}/"]),
        ("storage_url", DEV_STORAGE_URL),
        ("storage_url", f"{DEV_STORAGE_URL}/"),
    ],
    ids=[
        "secret-key",
        "encryption-key",
        "storage-secret",
        "public-url",
        "public-url-with-a-slash",
        "studio-address",
        "studio-address-among-others",
        "storage-address",
        "storage-address-with-a-slash",
    ],
)
def test_production_refuses_what_is_meant_for_development_and_names_it(setting: str, value: Any) -> None:
    with pytest.raises(ValidationError) as refusal:
        _production(**{setting: value})

    assert setting in _named(refusal.value)
