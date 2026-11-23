"""The TimescaleDB connector: PostgreSQL with TimescaleDB, its hypertables read as datasets.

A hypertable is listed as kind ``hypertable`` and counted with TimescaleDB's
``approximate_row_count()``, as the planner's estimate on the parent table is
empty; TimescaleDB's own schemas (its chunks, catalog and views) are hidden.
"""

from typing import ClassVar

from invana.backend.connectors.sources.datasets.base import Dataset
from invana.backend.connectors.sources.datasets.sql import SqlConnector


class TimescaleDBConnector(SqlConnector):
    """PostgreSQL with TimescaleDB, read as datasets."""

    hidden_schemas: ClassVar[tuple[str, ...]] = (
        *SqlConnector.hidden_schemas,
        "\\_timescaledb%",
        "timescaledb\\_%",
    )

    async def version(self) -> str | None:
        [record] = await self.fetch(
            "SELECT current_setting('server_version') AS postgres,"
            " (SELECT extversion FROM pg_extension WHERE extname = 'timescaledb') AS timescaledb"
        )
        postgres = record["postgres"].split()[0]
        if record["timescaledb"] is None:
            return f"PostgreSQL {postgres}, without TimescaleDB"
        return f"TimescaleDB {record['timescaledb']} on PostgreSQL {postgres}"

    async def datasets(self) -> list[Dataset]:
        found = await super().datasets()
        hypertables = {
            r["name"]: r["count"]
            for r in await self.fetch(
                "SELECT hypertable_schema || '.' || hypertable_name AS name,"
                " approximate_row_count(format('%I.%I', hypertable_schema, hypertable_name)::regclass) AS count"
                " FROM timescaledb_information.hypertables"
            )
        }
        return [
            d.model_copy(update={"kind": "hypertable", "count": int(hypertables[d.name])})
            if d.name in hypertables
            else d
            for d in found
        ]
