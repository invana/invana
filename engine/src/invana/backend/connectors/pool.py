"""``ConnectorPool``: one open connector per saved connection.

A connector is opened on first use and kept, so its driver's connection pool is
reused across requests. Editing a connection changes its ``updated_at``, and the
next use reopens it; deleting one drops it. ``close_all`` runs at shutdown. A
connector whose connection is signed in with OAuth is given a ``TokenSource``,
which reads and renews its tokens (``sign_in.py``); one whose kind keeps files is given a
``Folder`` in its owner's storage (``folder.py``).

A request reaches a connector only through ``guarded``, which checks each call
against the caller's role and the connection's tool switches (``guard.py``).
``get`` hands out the connector itself, for scheduled work without a caller.
"""

import asyncio
import uuid
from datetime import datetime

from invana.backend.access.identity.models import Principal
from invana.backend.connectors.base import Connector
from invana.backend.connectors.connections import Connection, connector_kind, open_values
from invana.backend.connectors.folder import Folder
from invana.backend.connectors.guard import Access, CallRecord, Guarded
from invana.backend.connectors.sources.tools.sign_in import TokenSource
from invana.backend.core.config import Settings
from invana.backend.core.db import Database
from invana.backend.core.errors import NotFound
from invana.backend.core.secrets import SecretBox


class ConnectorPool:
    """Open connectors, keyed by connection id."""

    def __init__(self, box: SecretBox, database: Database, settings: Settings) -> None:
        self.box = box
        self.database = database
        self.settings = settings
        self._open: dict[uuid.UUID, tuple[datetime, Connector]] = {}
        self._lock = asyncio.Lock()

    async def get(self, connection: Connection) -> Connector:
        """The open connector for ``connection``, unchecked: only for scheduled work without a caller."""
        async with self._lock:
            held = self._open.get(connection.id)
            if held is not None and held[0] == connection.updated_at:
                return held[1]
            if held is not None:
                await _close(held[1])
            connector = connector_kind(connection.kind).from_values(open_values(connection, self.box, self.settings))
            if connector.oauth and connection.oauth:
                connector.tokens = TokenSource(self.database, self.box, connection.id, connection.owner_id)
            if connector.keeps_files:
                connector.folder = Folder(self, connection)
            await connector.open()
            self._open[connection.id] = (connection.updated_at, connector)
            return connector

    async def guarded(self, connection: Connection, principal: Principal, record: CallRecord | None = None) -> Guarded:
        """The open connector for ``connection``, checked against its switches on every call.

        A connection that is not ``principal``'s is ``NotFound``. Given ``record``, every call is written to the
        access record as ``tool_called``.
        """
        if connection.owner_id != principal.user_id:
            raise NotFound("No such connection.")
        connector = await self.get(connection)
        return Guarded(
            connector,
            Access(connection.name, connection.tool_access, connection.llm_access, connection.id),
            connection_id=connection.id,
            principal=principal,
            record=record,
        )

    async def drop(self, connection_id: uuid.UUID) -> None:
        """Close and forget the connector for ``connection_id``, if open."""
        async with self._lock:
            held = self._open.pop(connection_id, None)
        if held is not None:
            await _close(held[1])

    async def close_all(self) -> None:
        """Close every open connector."""
        async with self._lock:
            held, self._open = list(self._open.values()), {}
        for _, connector in held:
            await _close(connector)


async def _close(connector: Connector) -> None:
    """Close a connector, and its folder when it keeps one."""
    await connector.close()
    if connector.folder is not None:
        await connector.folder.close()
