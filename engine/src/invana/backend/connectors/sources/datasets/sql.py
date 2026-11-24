"""``SqlConnector``: databases spoken to over the Postgres wire protocol, read as datasets.

Uses ``asyncpg``, already in core, so it needs no extra. Every session is
read-only (``default_transaction_read_only``) and every statement stops after
``STATEMENT_TIMEOUT``. A dataset is a table or view outside the system schemas,
named ``schema.table``; ``rows`` finds the name among them first and quotes it,
so a name is never interpolated into SQL as given::

    connector = PostgresConnector.from_values({"host": "db", "database": "air", "password": "…"})
    await connector.open()
    await connector.rows("public.flights", 25)
    async for batch in connector.iter_rows("public.flights"):   # a server-side cursor, one FETCH per batch
        ...

A vendor subclass widens ``hidden_schemas`` or refines ``datasets``, as
TimescaleDB does with hypertables. ``size_bytes`` is the database's own size.
"""

from collections.abc import AsyncIterator, Iterator
from contextlib import contextmanager
from typing import Any, ClassVar, Literal

import asyncpg
from pydantic import BaseModel, Field, SecretStr

from invana.backend.connectors.sources.datasets.base import BATCH, Dataset, DatasetConnector, DatasetField
from invana.backend.connectors.sources.graph.base import plain
from invana.backend.core.errors import NotFound, SourceRefused, SourceUnavailable

STATEMENT_TIMEOUT = "10s"
CONNECT_TIMEOUT = 5  # seconds
POOL_SIZE = 4


class SqlConnectionSettings(BaseModel):
    """Where a Postgres-protocol database is, and how to sign in to it."""

    host: str = Field(title="Host", description="The server's name or IP address, e.g. db.example.com")
    port: int = Field(default=5432, ge=1, le=65535, title="Port", description="5432 unless the server moved it.")
    database: str = Field(title="Database", description="The database whose tables and views are read.")
    username: str = Field(default="postgres", title="Username", description="A role that can read; it needs no writes.")
    password: SecretStr = Field(title="Password", description="The role's password.")
    ssl: Literal["disable", "prefer", "require", "verify-full"] = Field(
        default="prefer", title="SSL", description="prefer tries SSL first; verify-full also checks the certificate."
    )


def quote(name: str) -> str:
    """Quote an identifier for SQL."""
    return '"' + name.replace('"', '""') + '"'


# The relations a reader may see, outside the hidden schemas ($1, LIKE patterns), for pg_class c and pg_namespace n.
_WHERE = (
    "WHERE c.relkind IN ('r', 'p', 'v', 'm') AND NOT c.relispartition"
    " AND NOT n.nspname LIKE ANY($1::text[]) AND has_table_privilege(c.oid, 'SELECT')"
)


class SqlConnector(DatasetConnector):
    """A Postgres-protocol database: its tables and views, and their first rows."""

    config: SqlConnectionSettings
    hidden_schemas: ClassVar[tuple[str, ...]] = ("pg\\_%", "information\\_schema")  # LIKE patterns

    def __init__(self, config: BaseModel) -> None:
        super().__init__(config)
        self._pool: asyncpg.Pool | None = None

    async def open(self) -> None:
        # min_size=0 connects nothing yet, so a source that is down still opens.
        self._pool = await asyncpg.create_pool(
            host=self.config.host,
            port=self.config.port,
            database=self.config.database,
            user=self.config.username,
            password=self.config.password.get_secret_value(),
            ssl=self.config.ssl,
            timeout=CONNECT_TIMEOUT,
            min_size=0,
            max_size=POOL_SIZE,
            server_settings={"default_transaction_read_only": "on", "statement_timeout": STATEMENT_TIMEOUT},
        )

    async def close(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @contextmanager
    def _errors(self) -> Iterator[None]:
        """Tell a source that cannot be reached from one that answers with an error."""
        try:
            yield
        except asyncpg.PostgresConnectionError as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error}") from error
        except asyncpg.PostgresError as error:
            raise SourceRefused(f"{self.manifest.title} refused the request: {error}") from error
        except (OSError, TimeoutError, asyncpg.InterfaceError) as error:
            raise SourceUnavailable(f"{self.manifest.title} did not answer: {error or type(error).__name__}") from error

    async def fetch(self, query: str, *arguments: Any) -> list[asyncpg.Record]:
        """Run a read query and return its records, with source errors told apart."""
        if self._pool is None:
            await self.open()
        assert self._pool is not None
        with self._errors():
            return await self._pool.fetch(query, *arguments)

    async def version(self) -> str | None:
        [record] = await self.fetch("SELECT current_setting('server_version') AS version")
        return f"PostgreSQL {record['version'].split()[0]}"

    async def datasets(self) -> list[Dataset]:
        relations = await self.fetch(
            "SELECT n.nspname || '.' || c.relname AS name, c.relkind::text AS relkind, c.reltuples AS estimate,"
            " coalesce(array_agg(a.attname ORDER BY a.attnum) FILTER (WHERE a.attnum IS NOT NULL), '{}') AS fields,"
            " coalesce(array_agg(format_type(a.atttypid, a.atttypmod) ORDER BY a.attnum)"
            " FILTER (WHERE a.attnum IS NOT NULL), '{}') AS types"
            " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
            " LEFT JOIN pg_attribute a ON a.attrelid = c.oid AND a.attnum > 0 AND NOT a.attisdropped"
            f" {_WHERE} GROUP BY n.nspname, c.relname, c.relkind, c.reltuples ORDER BY 1",
            list(self.hidden_schemas),
        )
        return [
            Dataset(
                name=r["name"],
                kind="view" if r["relkind"] in ("v", "m") else "table",
                count=int(r["estimate"]) if r["estimate"] >= 0 else None,
                fields=[DatasetField(name=n, type=t) for n, t in zip(r["fields"], r["types"], strict=True)],
            )
            for r in relations
        ]

    async def size_bytes(self) -> int | None:
        [record] = await self.fetch("SELECT pg_database_size(current_database()) AS size")
        return int(record["size"])

    async def _relation(self, dataset: str) -> str:
        """The quoted ``schema.table`` of a dataset the reader may see; ``NotFound`` otherwise."""
        found = await self.fetch(
            "SELECT n.nspname AS schema, c.relname AS name"
            " FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace"
            f" {_WHERE} AND n.nspname || '.' || c.relname = $2",
            list(self.hidden_schemas),
            dataset,
        )
        if not found:
            raise NotFound(f"{self.manifest.title} holds no dataset {dataset!r}.")
        return f"{quote(found[0]['schema'])}.{quote(found[0]['name'])}"

    async def rows(self, dataset: str, limit: int) -> list[dict[str, Any]]:
        records = await self.fetch(f"SELECT * FROM {await self._relation(dataset)} LIMIT $1", limit)
        return [{key: plain(value) for key, value in record.items()} for record in records]

    async def iter_rows(self, dataset: str, batch: int = BATCH) -> AsyncIterator[list[dict[str, Any]]]:
        relation = await self._relation(dataset)
        assert self._pool is not None
        with self._errors():
            async with self._pool.acquire() as connection, connection.transaction():
                cursor = await connection.cursor(f"SELECT * FROM {relation}")
                while records := await cursor.fetch(batch):
                    yield [{key: plain(value) for key, value in record.items()} for record in records]
