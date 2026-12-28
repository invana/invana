"""Saved connections: a name, a connector kind, its settings and its encrypted secrets.

Every function takes the caller's session and leaves committing to it. Settings
and secrets arrive together in one dict; the kind's settings model says which fields
are secret, and those are stored only encrypted. Each check of a saved
connection is stored on it (``record_check``), so its state is known without
contacting the source. A kind that signs in with OAuth keeps its tokens in
``oauth`` (``sources/tools/sign_in.py``); changing its address deletes them. The storage the install gives a user
(``storage.py``) keeps no settings here: ``open_values`` fills them in from the engine's, and nobody can edit them::

    connection = await create_connection(session, box, name="airways", kind="neo4j",
                                         values={"uri": "bolt://…", "password": "…"})
"""

import re
import uuid
from datetime import datetime
from typing import Any

from pydantic import ValidationError
from sqlalchemy import ForeignKey, LargeBinary, UniqueConstraint, func, select
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.connectors.base import ConnectionCheck, Connector, split_config
from invana.backend.connectors.manifest import InstalledConnector
from invana.backend.connectors.registry import connector_registry
from invana.backend.connectors.stats import Stats
from invana.backend.connectors.tools import Kind, Tool, tools_of
from invana.backend.core.config import Settings
from invana.backend.core.db import Base, HasId, HasTimestamps, utcnow
from invana.backend.core.errors import Conflict, NotFound, ValidationFailed
from invana.backend.core.secrets import SecretBox

NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{1,62}$")


class Connection(HasId, HasTimestamps, Base):
    """A saved instance of a connector kind."""

    __tablename__ = "connections"
    __table_args__ = (UniqueConstraint("owner_id", "name"),)

    name: Mapped[str]  # lowercase; unique per owner
    kind: Mapped[str]  # a registered connector kind
    config: Mapped[dict[str, Any]] = mapped_column(JSONB)  # settings, no secrets
    secrets: Mapped[bytes] = mapped_column(LargeBinary)  # Fernet-encrypted JSON
    oauth: Mapped[bytes | None] = mapped_column(
        LargeBinary
    )  # an OAuth sign-in's tokens, encrypted; null: not signed in
    owner_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))  # who may see and use it
    last_check_ok: Mapped[bool | None]  # null until checked
    last_check_version: Mapped[str | None]
    last_check_latency_ms: Mapped[float | None]
    last_check_error: Mapped[str | None]
    last_checked_at: Mapped[datetime | None]
    tool_access: Mapped[dict[str, bool] | None] = mapped_column(JSONB)  # tool → on or off; missing: its default
    tool_access_changed_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    tool_access_changed_at: Mapped[datetime | None]  # null until the owner changes a switch
    llm_access: Mapped[dict[str, dict[str, Any]] | None] = mapped_column(JSONB)  # LLM id → {in_use}
    last_stats: Mapped[dict[str, Any] | None] = mapped_column(JSONB)  # the last Stats read; null until read
    stats_read_at: Mapped[datetime | None]
    # the install's own storage, opened with the engine's settings; null: not looked at since the upgrade
    install_storage: Mapped[bool | None] = mapped_column(default=False)


def installed_connector(kind: str) -> InstalledConnector:
    """Return the installed connector for ``kind``; an unknown kind is ``ValidationFailed``."""
    try:
        return connector_registry.get(kind)
    except NotFound as error:
        raise ValidationFailed(error.detail) from error


def connector_kind(kind: str) -> type[Connector]:
    """Return the connector class for ``kind``, importing it on first use."""
    return installed_connector(kind).connector()


def validate_values(kind: str, values: dict[str, Any]) -> Connector:
    """Build a connector of ``kind`` from ``values``, turning bad settings into ``ValidationFailed``."""
    cls = connector_kind(kind)
    try:
        return cls.from_values(values)
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in error.errors())
        raise ValidationFailed(f"The {cls.manifest.title} settings are not valid: {problems}.") from error


def _check_name(name: str) -> str:
    name = name.strip().lower()
    if not NAME_PATTERN.fullmatch(name):
        raise ValidationFailed(
            "A connection name is 2 to 63 lowercase letters, digits, '_' or '-', starting with a letter or digit."
        )
    return name


def _store(connection: Connection, connector: Connector, box: SecretBox) -> None:
    public, secrets = split_config(connector.config)
    connection.config = public
    connection.secrets = box.encrypt(secrets)


async def _flush(session: AsyncSession, name: str) -> None:
    try:
        await session.flush()
    except IntegrityError as error:
        raise Conflict(f"A connection named {name!r} already exists.") from error


def write_tools(kind: str) -> list[Tool]:
    """Every built-in tool of ``kind`` that creates, updates or deletes; none for a kind that is not installed."""
    try:
        cls = connector_kind(kind)
    except ValidationFailed:
        return []
    return [t for t in tools_of(cls, set(cls.manifest.capabilities)) if t.kind is not Kind.READ]


def is_read_only(connection: Connection) -> bool:
    """Whether the connection offers tools that write and every one of them is off."""
    writes = write_tools(connection.kind)
    stored = connection.tool_access or {}
    return bool(writes) and not any(stored.get(t.name, t.default_on) for t in writes)


async def create_connection(
    session: AsyncSession,
    box: SecretBox,
    *,
    name: str,
    kind: str,
    values: dict[str, Any],
    owner_id: uuid.UUID,
    read_only: bool = False,
) -> Connection:
    """Save a connection; it is not contacted, so a source that is down can still be saved. ``read_only`` starts
    every tool that writes switched off, so Invana never writes data or schema through it."""
    name = _check_name(name)
    connection = Connection(name=name, kind=kind, owner_id=owner_id)
    _store(connection, validate_values(kind, values), box)
    if read_only:
        connection.tool_access = {t.name: False for t in write_tools(kind)} or None
    session.add(connection)
    await _flush(session, name)
    return connection


async def list_connections(session: AsyncSession, owner_id: uuid.UUID) -> list[Connection]:
    """The owner's connections, by name."""
    return list(
        await session.scalars(select(Connection).where(Connection.owner_id == owner_id).order_by(Connection.name))
    )


async def get_connection(session: AsyncSession, connection_id: uuid.UUID, owner_id: uuid.UUID) -> Connection:
    """Return the owner's connection, or raise ``NotFound``; another user's is as absent as a missing one."""
    connection = await session.get(Connection, connection_id)
    if connection is None or connection.owner_id != owner_id:
        raise NotFound("No such connection.")
    return connection


async def update_connection(
    session: AsyncSession,
    box: SecretBox,
    connection_id: uuid.UUID,
    owner_id: uuid.UUID,
    *,
    name: str | None = None,
    values: dict[str, Any] | None = None,
) -> Connection:
    """Rename a connection or change its settings; a secret left out of ``values`` keeps its stored value.

    A new address deletes the connection's OAuth tokens, which were issued for the old one. The install's storage
    can be renamed, and its settings are refused.
    """
    connection = await get_connection(session, connection_id, owner_id)
    _looked_at(connection)
    if connection.install_storage and values:
        raise ValidationFailed(
            f"{connection.name} is storage this install provides; its settings cannot be changed. "
            "Add an S3 connection of your own to keep files elsewhere."
        )
    if name is not None:
        connection.name = _check_name(name)
    if not connection.install_storage:
        current = {**connection.config, **box.decrypt(connection.secrets)}
        address = installed_connector(connection.kind).manifest.address
        before = connection.config.get(address) if address else None
        _store(connection, validate_values(connection.kind, {**current, **(values or {})}), box)
        if address and connection.config.get(address) != before:
            connection.oauth = None
    await _flush(session, connection.name)
    return connection


async def delete_connection(session: AsyncSession, connection_id: uuid.UUID, owner_id: uuid.UUID) -> Connection:
    """Delete the owner's connection and return it."""
    connection = await get_connection(session, connection_id, owner_id)
    await session.delete(connection)
    return connection


async def record_check(
    session: AsyncSession, connection_id: uuid.UUID, owner_id: uuid.UUID, check: ConnectionCheck
) -> Connection:
    """Store ``check`` as the connection's last check, stamped now, and return the connection."""
    connection = await get_connection(session, connection_id, owner_id)
    connection.last_check_ok = check.ok
    connection.last_check_version = check.version
    connection.last_check_latency_ms = check.latency_ms
    connection.last_check_error = check.error
    connection.last_checked_at = utcnow()
    return connection


async def record_stats(
    session: AsyncSession, connection_id: uuid.UUID, owner_id: uuid.UUID, stats: Stats
) -> Connection:
    """Store ``stats`` as the connection's last figures and return the connection."""
    connection = await get_connection(session, connection_id, owner_id)
    connection.last_stats = stats.model_dump(mode="json")
    connection.stats_read_at = stats.read_at
    return connection


async def set_tool_access(
    session: AsyncSession, connection_id: uuid.UUID, owner_id: uuid.UUID, access: dict[str, bool | None] | None
) -> Connection:
    """Set the switch per tool; a tool given ``None`` returns to its default, ``None`` resets every tool."""
    connection = await get_connection(session, connection_id, owner_id)
    stored = dict(connection.tool_access or {}) if access is not None else {}
    for name, on in (access or {}).items():
        if on is None:
            stored.pop(name, None)
        else:
            stored[name] = on
    connection.tool_access = stored or None
    connection.tool_access_changed_by = owner_id
    connection.tool_access_changed_at = utcnow()
    return connection


async def count_by_kind(session: AsyncSession, owner_id: uuid.UUID) -> dict[str, int]:
    """How many connections of each kind the owner has."""
    rows = await session.execute(
        select(Connection.kind, func.count()).where(Connection.owner_id == owner_id).group_by(Connection.kind)
    )
    return {kind: count for kind, count in rows.all()}  # noqa: C416 - a Result has keys(), so dict() misreads it


def _looked_at(connection: Connection) -> None:
    """Refuse a connection the engine has not looked at since the upgrade: it may hold the install's keys."""
    if connection.install_storage is None:
        raise Conflict(f"Invana has not finished upgrading {connection.name}; restart the engine, then try again.")


def install_prefix(user_id: uuid.UUID) -> str:
    """The user's own folder in the install's bucket, so nobody's storage reaches another's files."""
    return f"users/{user_id}"


def open_values(connection: Connection, box: SecretBox, settings: Settings) -> dict[str, Any]:
    """A connection's settings and decrypted secrets, as one dict for its connector.

    The install's storage opens with ``INVANA_STORAGE_*`` under its owner's folder, whatever its row holds.
    """
    _looked_at(connection)
    if connection.install_storage:
        return {
            "bucket": settings.storage_bucket,
            "prefix": install_prefix(connection.owner_id),
            "endpoint_url": settings.storage_url or None,
            "access_key_id": settings.storage_access_key,
            "secret_access_key": settings.storage_secret_key.get_secret_value(),
        }
    return {**connection.config, **box.decrypt(connection.secrets)}


def database_counts(connection: Connection) -> tuple[int | float, int | float, datetime] | None:
    """The nodes, relationships and read time last stored on ``connection``; ``None`` until read or when the
    source reports no such figures."""
    if connection.last_stats is None or connection.stats_read_at is None:
        return None
    stats = Stats.model_validate(connection.last_stats)
    figures = {f.key: f.value for f in stats.figures}
    nodes, edges = figures.get("nodes"), figures.get("relationships")
    if not isinstance(nodes, int | float) or not isinstance(edges, int | float):
        return None
    return nodes, edges, connection.stats_read_at
