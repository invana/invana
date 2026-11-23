"""The PostgreSQL connector: tables and views over the Postgres wire protocol.

Its manifest names it; the engine imports it on first use. PostgreSQL needs
nothing beyond the SQL protocol base.
"""

from invana.backend.connectors.sources.datasets.sql import SqlConnector


class PostgresConnector(SqlConnector):
    """PostgreSQL, read as datasets."""
