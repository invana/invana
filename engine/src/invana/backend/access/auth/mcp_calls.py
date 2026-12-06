"""MCP tool calls per credential, counted in PostgreSQL so every engine process shares one count.

Each ``tools/call`` an MCP client makes is one ``mcp_calls`` row under its credential. ``take`` counts the calls of
the last window under a transaction lock on the credential, so two processes never both take the last call, then
adds this one; the credential's rows past the window are deleted as it goes, so it keeps at most ``calls``. Time is
the database's, the same for every process::

    async with database.session() as session:
        allowed = await take(session, credential, calls=60, window_seconds=60)   # False: the window's calls are spent
"""

from datetime import datetime, timedelta

from sqlalchemy import Index, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, HasId


class McpCall(HasId, Base):
    """One ``tools/call`` an MCP client made."""

    __tablename__ = "mcp_calls"
    __table_args__ = (Index("ix_mcp_calls_credential_called_at", "credential", "called_at"),)

    credential: Mapped[str]  # who the call signed in as: Invana's is the API key's id
    called_at: Mapped[datetime] = mapped_column(server_default=func.now())  # the database's clock, one for all


async def take(session: AsyncSession, credential: str, *, calls: int, window_seconds: int) -> bool:
    """Count one call for ``credential`` when it made fewer than ``calls`` in the last ``window_seconds``; whether it
    was counted."""
    since = func.now() - timedelta(seconds=window_seconds)
    await session.execute(select(func.pg_advisory_xact_lock(func.hashtext(credential))))
    await session.execute(delete(McpCall).where(McpCall.credential == credential, McpCall.called_at < since))
    made = await session.scalar(
        select(func.count()).where(McpCall.credential == credential, McpCall.called_at >= since)
    )
    if (made or 0) >= calls:
        return False
    session.add(McpCall(credential=credential))
    return True
