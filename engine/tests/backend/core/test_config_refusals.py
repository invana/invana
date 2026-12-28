"""What a refused setting says, and the forms of an address that keep working."""

import traceback

import pytest
from pydantic import ValidationError

from invana.backend.core.config import Settings


def _everything_said(refusal: ValidationError) -> str:
    """The traceback, text and repr of a refusal, of the errors it holds, and of every cause and context of each."""
    waiting: list[BaseException | None] = [refusal, *(e["ctx"]["error"] for e in refusal.errors() if "ctx" in e)]
    seen: list[BaseException] = []
    while waiting:
        error = waiting.pop()
        if error is not None and error not in seen:
            seen.append(error)
            waiting += [error.__cause__, error.__context__]
    return "\n".join(f"{''.join(traceback.format_exception(e))}\n{e}\n{e!r}" for e in seen)


def test_a_refusal_never_shows_the_value_it_refused() -> None:
    with pytest.raises(ValidationError) as refusal:
        Settings(encryption_key="mistyped-key", _env_file=None)

    assert "INVANA_ENCRYPTION_KEY" in str(refusal.value)
    assert "mistyped-key" not in str(refusal.value)


@pytest.mark.parametrize("env", ["development", "production"])
@pytest.mark.parametrize(
    ("url", "parts"),
    [
        ("postgresql+asyncpg://ursula:hunter2@dbhost7:54x2/graphs9", ["hunter2", "54x2"]),
        ("postgresql+asyncpg://ursula:hunt@er2:zebra@dbhost7:5432/graphs9", ["hunt", "er2", "zebra"]),
        ("postgresql+asyncpg://ursula:hunt:er2@zebra@dbhost7:5432/graphs9", ["hunt", "er2", "zebra"]),
        ("postgresql+asyncpg://ursula:hunt@er2/zebra@dbhost7:5432/graphs9", ["hunt", "er2", "zebra"]),
    ],
    ids=["bad-port", "password-with-at-then-colon", "password-with-colon-then-at", "password-with-at-then-slash"],
)
def test_a_database_url_that_cannot_be_parsed_is_named_and_never_shown(env: str, url: str, parts: list[str]) -> None:
    with pytest.raises(ValidationError) as refusal:
        Settings(env=env, database_url=url, _env_file=None)

    said = _everything_said(refusal.value)
    assert "INVANA_DATABASE_URL must have the form postgresql+asyncpg://" in str(refusal.value)
    assert [part for part in [url, "ursula", "dbhost7", "graphs9", *parts] if part in said] == []


@pytest.mark.parametrize(
    "url",
    [
        "postgresql+asyncpg://ursula:hunt%40er2%3Azebra@dbhost7:5432/graphs9",
        "postgresql+asyncpg://ursula:hunter2@[::1]:5432/graphs9",
        "postgresql+asyncpg:///graphs9?host=/var/run/postgresql",
    ],
    ids=["percent-encoded-password", "ipv6-host", "socket"],
)
def test_a_database_url_that_can_be_parsed_is_kept_as_it_is(url: str) -> None:
    assert Settings(env="test", database_url=url, _env_file=None).database_url == url


def test_a_collector_can_be_given_as_a_host_and_port() -> None:
    settings = Settings(telemetry_enabled=True, telemetry_otlp_endpoint="collector:4317", _env_file=None)

    assert settings.telemetry_otlp_endpoint == "collector:4317"
