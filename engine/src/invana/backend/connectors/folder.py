"""``Folder``: a connector's own folder in its owner's storage, for a kind that keeps files of its own.

A kind that sets ``keeps_files`` (a web extract keeps what it fetched) is given a ``Folder`` by the pool. The folder
is ``connectors/<connection id>/`` under the owner's storage connection (``storage.py``), opened on first use as a
``FileConnector`` of its own, so the kind reads and writes it with the file methods and reads its files back as
datasets::

    store = await connector.folder.files()              # StorageNotSet when the owner has picked none
    await store.create_file("competitors/01a2/company.jsonl", chunks)
    rows = await store.rows("competitors/01a2/company.jsonl", 25)

The folder is the connector's, not the person's: its calls are not checked against the storage connection's
switches, as the connection that keeps it is checked against its own. Picking another storage moves the folder there
at the next use; what the old one held stays where it was.
"""

import asyncio
from typing import TYPE_CHECKING

from invana.backend.connectors.connections import Connection
from invana.backend.connectors.sources.datasets.files import FileConnector

if TYPE_CHECKING:
    from invana.backend.connectors.pool import ConnectorPool

ROOT = "connectors"  # the folders' root under the storage connection's prefix


class Folder:
    """One connection's own folder in its owner's storage."""

    def __init__(self, pool: ConnectorPool, connection: Connection) -> None:
        self._pool = pool
        self.connection_id = connection.id
        self.owner_id = connection.owner_id
        self._open: tuple[tuple[object, object], FileConnector] | None = None
        self._lock = asyncio.Lock()

    async def files(self) -> FileConnector:
        """The folder as a ``FileConnector`` rooted at it, opened once per storage connection and its settings."""
        from invana.backend.connectors.storage import StorageNotSet, storage_connection  # noqa: PLC0415 - storage imports the pool

        async with self._pool.database.session() as session:
            store = await storage_connection(session, self.owner_id)
        if store is None:
            raise StorageNotSet("No connection is picked as storage, so there is nowhere to keep what this fetches.")
        key = (store.id, store.updated_at)
        async with self._lock:
            if self._open is not None and self._open[0] == key:
                return self._open[1]
            base = await self._pool.get(store)
            if not isinstance(base, FileConnector):
                raise StorageNotSet(f"{store.name} is not a store of files.")
            parent = (getattr(base.config, "prefix", None) or "").strip("/")
            prefix = "/".join(p for p in (parent, ROOT, str(self.connection_id)) if p)
            opened = type(base)(base.config.model_copy(update={"prefix": prefix}))
            await opened.open()
            if self._open is not None:
                await self._open[1].close()
            self._open = (key, opened)
            return opened

    async def close(self) -> None:
        """Close the folder's store, if open."""
        if self._open is not None:
            await self._open[1].close()
            self._open = None
