"""``StoredCheck``: the last check of a saved connection, as the connection and its Graphs show it.

::

    check = last_check(connection)  # None until the connection has been checked
"""

from datetime import datetime

from invana.backend.connectors.base import ConnectionCheck
from invana.backend.connectors.connections import Connection


class StoredCheck(ConnectionCheck):
    """A check of a saved connection, and when it ran."""

    checked_at: datetime


def last_check(connection: Connection) -> StoredCheck | None:
    """The check stored on ``connection``; ``None`` until it has been checked."""
    if connection.last_checked_at is None or connection.last_check_ok is None:
        return None
    return StoredCheck(
        ok=connection.last_check_ok,
        version=connection.last_check_version,
        latency_ms=connection.last_check_latency_ms,
        error=connection.last_check_error,
        checked_at=connection.last_checked_at,
    )
