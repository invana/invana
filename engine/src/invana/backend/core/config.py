"""Invana's settings, read once from the environment.

Every setting is an ``INVANA_``-prefixed environment variable or a line in ``.env``
in the working directory. Call ``get_settings()`` for the cached instance; build
``Settings(...)`` directly only where a different configuration is the point, such
as tests::

    from invana.backend.core.config import get_settings

    settings = get_settings()
    settings.database_url

``INVANA_EGRESS_ALLOW`` takes the same two forms and is read at each use, by
``egress_allow()``.
"""

from enum import StrEnum
from functools import lru_cache
from typing import Literal, Self
from urllib.parse import urlsplit

from cryptography.fernet import Fernet
from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url
from sqlalchemy.exc import ArgumentError

DEV_DATABASE_PASSWORD = "change_this_password"
DEV_DATABASE_URL = f"postgresql+asyncpg://invana_user:{DEV_DATABASE_PASSWORD}@localhost:5432/invana_db"
DEV_SECRET_KEY = "development-only-secret-key-never-use-in-production"
DEV_ENCRYPTION_KEY = "L_WlRgIJif7g26mCXQ6YzdWkEAIW0GivE7NiwNzz06A="
DEV_PUBLIC_URL = "http://localhost:8200"
DEV_STUDIO_URL = "http://localhost:8300"
DEV_STORAGE_URL = "http://localhost:9000"
DEV_STORAGE_SECRET = "change_this_password"  # the bundled RustFS's, in docker-compose.yml


class Environment(StrEnum):
    """Where Invana runs; production refuses development defaults."""

    DEVELOPMENT = "development"
    TEST = "test"
    PRODUCTION = "production"


class LogFormat(StrEnum):
    """How log lines are rendered."""

    CONSOLE = "console"
    JSON = "json"


MIN_ACCESS_EVENTS_KEEP_DAYS = 30


def _is_http_url(value: str) -> bool:
    """Whether ``value`` is an http or https URL with a host, and a port that can be one."""
    try:
        parts = urlsplit(value)
        _ = parts.port  # raises when it is not a port
    except ValueError:
        return False
    return parts.scheme in ("http", "https") and bool(parts.hostname) and not any(c.isspace() for c in value)


def _is_database_url(value: str) -> bool:
    """Whether ``value`` is a postgresql+asyncpg URL that parses, with a port that can be one.

    A host or database name with an ``@`` in it is the rest of a password whose own ``@`` was not percent-encoded.
    """
    if not value.startswith("postgresql+asyncpg://"):
        return False
    try:
        url = make_url(value)
    except ArgumentError, ValueError:
        return False
    return "@" not in f"{url.host}{url.database}" and 0 <= (url.port or 0) <= 65535


def _same_address(value: str, address: str) -> bool:
    """Whether ``value`` is ``address``, whatever its case and with or without a slash at the end."""
    return value.rstrip("/").lower() == address


class _EgressSettings(BaseSettings):
    """``INVANA_EGRESS_ALLOW`` on its own, so reading it again does not read every other setting."""

    model_config = SettingsConfigDict(env_prefix="INVANA_", env_file=".env", extra="ignore")

    egress_allow: str = ""  # comma-separated hosts or CIDRs inside the network that may be called


def egress_allow() -> str:
    """Return ``INVANA_EGRESS_ALLOW`` as it is now, from the environment or ``.env``."""
    return _EgressSettings().egress_allow


class Settings(BaseSettings):
    """The settings Invana reads once, with their defaults.

    ``log_format`` defaults by environment: ``console`` in development, ``json``
    elsewhere. A value Invana cannot use is refused, and the refusal names the
    setting and never shows what was given, which may be a secret. Production also
    refuses the development database password, secret key, encryption key and
    storage secret, and the development addresses of Invana, Studio and the storage.
    """

    model_config = SettingsConfigDict(env_prefix="INVANA_", env_file=".env", extra="ignore", hide_input_in_errors=True)

    env: Environment = Environment.DEVELOPMENT
    database_url: str = DEV_DATABASE_URL  # postgresql+asyncpg://…
    database_pool_size: int = Field(default=10, ge=1)
    host: str = "127.0.0.1"  # `invana serve` bind address
    port: int = Field(default=8200, ge=1, le=65535)
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    log_format: LogFormat | None = None  # None: picked from env
    telemetry_enabled: bool = False
    telemetry_otlp_endpoint: str = "http://localhost:4317"  # OTLP gRPC
    telemetry_service_name: str = "invana"
    public_url: str = DEV_PUBLIC_URL  # where a browser reaches the engine; OAuth sign-ins return here
    cors_origins: list[str] = [DEV_STUDIO_URL]  # JSON list in the environment
    secret_key: str = Field(default=DEV_SECRET_KEY, min_length=32)  # signs access tokens
    encryption_key: str = DEV_ENCRYPTION_KEY  # Fernet key for stored connection secrets
    access_token_minutes: int = Field(default=15, ge=1)
    refresh_token_days: int = Field(default=30, ge=1)
    query_log_retention_days: int = Field(default=90, ge=1)  # query runs older than this are pruned
    query_timeout_s: int = Field(default=30, ge=1)  # a plan or aggregate the database has not answered by then fails
    map_basemap: str = "themed"  # a map panel's basemap: themed (follows the theme), none, or a MapLibre style URL
    storage_url: str = DEV_STORAGE_URL  # the default storage's S3 store; empty for AWS
    storage_bucket: str = "invana-storage"
    storage_access_key: str = "invana"
    storage_secret_key: SecretStr = SecretStr(DEV_STORAGE_SECRET)
    load_batch: int = Field(default=1_000, ge=1)  # rows a load checks and writes per transaction
    load_max_bytes: int = Field(default=500_000_000, ge=1)  # the largest upload a load accepts
    assistant_max_steps: int = Field(default=12, ge=1, le=40)  # tool calls the LLM may make in one turn
    assistant_max_tokens: int = Field(default=4_096, ge=256, le=32_000)  # the most each LLM step may write
    assistant_ask_hours: int = Field(default=24, ge=1, le=720)  # hours a tool request waits before it expires
    assistant_keep_days: int = Field(
        default=90, ge=-1, le=3_650
    )  # days a session is kept after its last turn; -1 for ever
    access_events_keep_days: int = Field(default=365, ge=-1, le=36_500)  # days an access event is kept; -1 for ever
    mcp_enabled: bool = False  # serve Personal MCP at /mcp; off, /mcp is 404
    mcp_calls_per_minute: int = Field(default=60, ge=1, le=10_000)  # requests to /mcp one API key may make a minute

    @model_validator(mode="after")
    def _check(self) -> Self:
        if 0 <= self.access_events_keep_days < MIN_ACCESS_EVENTS_KEEP_DAYS:
            raise ValueError(
                f"INVANA_ACCESS_EVENTS_KEEP_DAYS is -1 (for ever) or {MIN_ACCESS_EVENTS_KEEP_DAYS} or more"
            )
        if not _is_database_url(self.database_url):
            raise ValueError(
                "INVANA_DATABASE_URL must have the form postgresql+asyncpg://user:password@host:port/database, "
                "with a number as its port and any @, : or / in the password percent-encoded"
            )
        try:
            Fernet(self.encryption_key.encode())
        except ValueError as error:
            raise ValueError("INVANA_ENCRYPTION_KEY must be a Fernet key: 32 bytes in URL-safe base64") from error
        if not _is_http_url(self.public_url):
            raise ValueError("INVANA_PUBLIC_URL must be an http:// or https:// URL")
        if self.storage_url and not _is_http_url(self.storage_url):
            raise ValueError("INVANA_STORAGE_URL must be an http:// or https:// URL, or empty for AWS")
        if self.map_basemap not in ("", "themed", "none") and not _is_http_url(self.map_basemap):
            raise ValueError("INVANA_MAP_BASEMAP must be themed, none, or the http:// or https:// URL of a style")
        if self.telemetry_enabled:
            endpoint = self.telemetry_otlp_endpoint
            # the exporter takes host:port too, and connects to it over TLS
            if not _is_http_url(endpoint if "://" in endpoint else f"https://{endpoint}"):
                raise ValueError("INVANA_TELEMETRY_OTLP_ENDPOINT must be an http:// or https:// URL, or host:port")
        self.public_url = self.public_url.rstrip("/")
        if self.log_format is None:
            self.log_format = LogFormat.CONSOLE if self.env is Environment.DEVELOPMENT else LogFormat.JSON
        return self

    @model_validator(mode="after")
    def _check_production(self) -> Self:
        if self.env is not Environment.PRODUCTION:
            return self
        if make_url(self.database_url).password == DEV_DATABASE_PASSWORD:
            raise ValueError("INVANA_DATABASE_URL still uses the development password; set a production one")
        if self.secret_key == DEV_SECRET_KEY:
            raise ValueError("INVANA_SECRET_KEY is the development key; set a production one")
        if self.encryption_key == DEV_ENCRYPTION_KEY:
            raise ValueError("INVANA_ENCRYPTION_KEY is the development key; set a production one")
        if self.storage_secret_key.get_secret_value() == DEV_STORAGE_SECRET:
            raise ValueError("INVANA_STORAGE_SECRET_KEY is the bundled store's default; set a production one")
        if _same_address(self.public_url, DEV_PUBLIC_URL):
            raise ValueError("INVANA_PUBLIC_URL is the development default; set the address browsers reach Invana at")
        if any(_same_address(origin, DEV_STUDIO_URL) for origin in self.cors_origins):
            raise ValueError("INVANA_CORS_ORIGINS has the development address of Studio; set the one browsers open")
        if _same_address(self.storage_url, DEV_STORAGE_URL):
            raise ValueError("INVANA_STORAGE_URL is the development default; set your store's, or empty for AWS")
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read on first call."""
    return Settings()
