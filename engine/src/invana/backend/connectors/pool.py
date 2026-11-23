"""``ConnectorPool``: one open connector per saved connection.

A connector is opened on first use and kept, so its driver's connection pool is
reused across requests. Editing a connection changes its ``updated_at``, and the
next use reopens it; deleting one drops it. ``close_all`` runs at shutdown.
"""

import asyncio
import uuid
from datetime import datetime

from invana.backend.connectors.base import Connector
from invana.backend.connectors.connections import Connection, connector_kind, open_values
from invana.backend.core.secrets import SecretBox


class ConnectorPool:
    """Open connectors, keyed by connection id."""

    def __init__(self, box: SecretBox) -> None:
        self.box = box
        self._open: dict[uuid.UUID, tuple[datetime, Connector]] = {}
        self._lock = asyncio.Lock()

    async def get(self, connection: Connection) -> Connector:
        """Return the open connector for ``connection``, opening or reopening it as needed."""
        async with self._lock:
            held = self._open.get(connection.id)
            if held is not None and held[0] == connection.updated_at:
                return held[1]
            if held is not None:
                await held[1].close()
            connector = connector_kind(connection.kind).from_values(open_values(connection, self.box))
            await connector.open()
            self._open[connection.id] = (connection.updated_at, connector)
            return connector

    async def drop(self, connection_id: uuid.UUID) -> None:
        """Close and forget the connector for ``connection_id``, if open."""
        async with self._lock:
            held = self._open.pop(connection_id, None)
        if held is not None:
            await held[1].close()

    async def close_all(self) -> None:
        """Close every open connector."""
        async with self._lock:
            held, self._open = list(self._open.values()), {}
        for _, connector in held:
            await connector.close()
