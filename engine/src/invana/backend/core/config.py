"""Invana's settings, read once from the environment.

Every setting is an ``INVANA_``-prefixed environment variable or a line in ``.env``
in the working directory. Call ``get_settings()`` for the cached instance; build
``Settings(...)`` directly only where a different configuration is the point, such
as tests::

    from invana.backend.core.config import get_settings

    settings = get_settings()
    settings.database_url
"""

from enum import StrEnum
from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import make_url

DEV_DATABASE_PASSWORD = "change_this_password"
DEV_DATABASE_URL = f"postgresql+asyncpg://invana_user:{DEV_DATABASE_PASSWORD}@localhost:5432/invana_db"
DEV_SECRET_KEY = "development-only-secret-key-never-use-in-production"
DEV_ENCRYPTION_KEY = "L_WlRgIJif7g26mCXQ6YzdWkEAIW0GivE7NiwNzz06A="
DEV_PUBLIC_URL = "http://localhost:8200"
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


class Settings(BaseSettings):
    """Every setting Invana reads, with its default.

    ``log_format`` defaults by environment: ``console`` in development, ``json``
    elsewhere. In production, a database URL that still carries the development
    password, the development secret key, the development encryption key or the
    default public URL or storage secret, is refused.
    """

    model_config = SettingsConfigDict(env_prefix="INVANA_", env_file=".env", extra="ignore")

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
    cors_origins: list[str] = ["http://localhost:8300"]  # JSON list in the environment
    secret_key: str = Field(default=DEV_SECRET_KEY, min_length=32)  # signs access tokens
    encryption_key: str = DEV_ENCRYPTION_KEY  # Fernet key for stored connection secrets
    access_token_minutes: int = Field(default=15, ge=1)
    refresh_token_days: int = Field(default=30, ge=1)
    query_log_retention_days: int = Field(default=90, ge=1)  # query runs older than this are pruned
    query_timeout_s: int = Field(default=30, ge=1)  # a plan or aggregate the database has not answered by then fails
    map_basemap: str = "themed"  # a map panel's basemap: themed (follows the theme), none, or a MapLibre style URL
    storage_url: str = "http://localhost:9000"  # the default storage's S3 store; empty for AWS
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
        if not self.database_url.startswith("postgresql+asyncpg://"):
            raise ValueError("INVANA_DATABASE_URL must be a postgresql+asyncpg:// URL")
        if self.env is Environment.PRODUCTION and make_url(self.database_url).password == DEV_DATABASE_PASSWORD:
            raise ValueError("INVANA_DATABASE_URL still uses the development password; set a production one")
        if self.env is Environment.PRODUCTION and self.secret_key == DEV_SECRET_KEY:
            raise ValueError("INVANA_SECRET_KEY is the development key; set a production one")
        if self.env is Environment.PRODUCTION and self.encryption_key == DEV_ENCRYPTION_KEY:
            raise ValueError("INVANA_ENCRYPTION_KEY is the development key; set a production one")
        if self.env is Environment.PRODUCTION and self.storage_secret_key.get_secret_value() == DEV_STORAGE_SECRET:
            raise ValueError("INVANA_STORAGE_SECRET_KEY is the bundled store's default; set a production one")
        if self.env is Environment.PRODUCTION and self.public_url == DEV_PUBLIC_URL:
            raise ValueError("INVANA_PUBLIC_URL is the development default; set the address browsers reach Invana at")
        self.public_url = self.public_url.rstrip("/")
        if self.log_format is None:
            self.log_format = LogFormat.CONSOLE if self.env is Environment.DEVELOPMENT else LogFormat.JSON
        return self


@lru_cache
def get_settings() -> Settings:
    """Return the process-wide settings, read on first call."""
    return Settings()
