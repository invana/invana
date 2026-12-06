"""API keys: long-lived credentials for scripts, agents and MCP clients.

A key is ``inv_`` plus 40 random characters and is shown once, at creation.
Only its first 12 characters (the prefix, for lookup and lists) and its SHA-256
hash are stored. A key may act as one of its person's agents (``agent_id``):
an MCP client signed in with it runs as that agent, under its job::

    async with database.session() as session:
        new = await create_api_key(session, user_id, "nightly import")
        await act_as(session, user_id, new.api_key.id, agent.id)   # None: no agent, no /mcp
        found = await live_key(session, credential)                # (key, user), or None
    new.key  # give this to the caller; it cannot be read again
"""

import hmac
import secrets
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import ForeignKey, Index, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.auth.base import AuthBackend
from invana.backend.access.auth.tokens import hash_token
from invana.backend.access.identity.models import Principal, User
from invana.backend.core.db import Base, HasCreatedAt, HasId, utcnow
from invana.backend.core.errors import Conflict, NotFound, ValidationFailed

KEY_PREFIX = "inv_"
LOOKUP_LENGTH = 12
MAX_NAME_LENGTH = 100


class ApiKey(HasId, HasCreatedAt, Base):
    """One API key, kept as a prefix and a hash; names are unique among a user's live keys."""

    __tablename__ = "api_keys"
    __table_args__ = (
        Index(
            "uq_api_keys_user_id_name_live",
            "user_id",
            "name",
            unique=True,
            postgresql_where="revoked_at IS NULL",
        ),
    )

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    name: Mapped[str]
    prefix: Mapped[str] = mapped_column(unique=True)  # first 12 characters
    key_hash: Mapped[str]  # SHA-256 hex
    expires_at: Mapped[datetime | None]
    last_used_at: Mapped[datetime | None]
    revoked_at: Mapped[datetime | None]
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("agents.id", ondelete="SET NULL")
    )  # the agent it acts as over MCP; null: it cannot use /mcp


@dataclass(frozen=True)
class NewApiKey:
    """A just-created key: the stored row and the key itself, which is never shown again."""

    api_key: ApiKey
    key: str


async def create_api_key(
    session: AsyncSession,
    user_id: uuid.UUID,
    name: str,
    expires_in_days: int | None = None,
    agent_id: uuid.UUID | None = None,
) -> NewApiKey:
    """Create a key for ``user_id`` named ``name``, optionally expiring and acting as the agent ``agent_id``, which
    the caller has checked is the person's."""
    name = name.strip()
    if not name or len(name) > MAX_NAME_LENGTH:
        raise ValidationFailed(f"A key name is 1 to {MAX_NAME_LENGTH} characters.")
    key = KEY_PREFIX + secrets.token_urlsafe(30)
    api_key = ApiKey(
        user_id=user_id,
        name=name,
        prefix=key[:LOOKUP_LENGTH],
        key_hash=hash_token(key),
        expires_at=utcnow() + timedelta(days=expires_in_days) if expires_in_days else None,
        agent_id=agent_id,
    )
    session.add(api_key)
    try:
        await session.flush()
    except IntegrityError as error:
        raise Conflict(f"You already have a key named {name!r}.") from error
    return NewApiKey(api_key, key)


async def list_api_keys(session: AsyncSession, user_id: uuid.UUID) -> list[ApiKey]:
    """Return ``user_id``'s unrevoked keys, newest first."""
    rows = await session.scalars(
        select(ApiKey).where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None)).order_by(ApiKey.id.desc())
    )
    return list(rows)


async def revoke_api_key(session: AsyncSession, user_id: uuid.UUID, key_id: uuid.UUID) -> ApiKey:
    """Revoke ``user_id``'s key ``key_id`` and return it; another user's key, or a revoked one, is not found."""
    api_key = await session.get(ApiKey, key_id)
    if api_key is None or api_key.user_id != user_id or api_key.revoked_at is not None:
        raise NotFound("No such API key.")
    api_key.revoked_at = utcnow()
    return api_key


async def act_as(session: AsyncSession, user_id: uuid.UUID, key_id: uuid.UUID, agent_id: uuid.UUID | None) -> ApiKey:
    """Set the agent ``user_id``'s live key ``key_id`` acts as (None: none), which the caller has checked is the
    person's; another user's key, or a revoked one, is not found."""
    api_key = await session.get(ApiKey, key_id)
    if api_key is None or api_key.user_id != user_id or api_key.revoked_at is not None:
        raise NotFound("No such API key.")
    api_key.agent_id = agent_id
    return api_key


async def live_key(session: AsyncSession, credential: str) -> tuple[ApiKey, User] | None:
    """The live key ``credential`` is and its active user, its use noted; None for a wrong, revoked or expired key or
    an inactive user."""
    api_key = await session.scalar(select(ApiKey).where(ApiKey.prefix == credential[:LOOKUP_LENGTH]))
    if api_key is None or not hmac.compare_digest(api_key.key_hash, hash_token(credential)):
        return None
    now = utcnow()
    if api_key.revoked_at is not None or (api_key.expires_at is not None and api_key.expires_at <= now):
        return None
    user = await session.get(User, api_key.user_id)
    if user is None or not user.is_active:
        return None
    api_key.last_used_at = now
    return api_key, user


def principal_of(user: User) -> Principal:
    """Who a request signed in with one of ``user``'s keys runs as."""
    return Principal(
        user_id=user.id,
        username=user.username,
        via="api_key",
        is_platform_admin=user.is_platform_admin,
        must_change_password=user.must_change_password,
    )


async def revoke_user_api_keys(session: AsyncSession, user_id: uuid.UUID) -> None:
    """Revoke every live key of ``user_id``."""
    await session.execute(
        update(ApiKey).where(ApiKey.user_id == user_id, ApiKey.revoked_at.is_(None)).values(revoked_at=utcnow())
    )


class ApiKeyAuth(AuthBackend):
    """Accepts bearer values that start with ``inv_``."""

    def recognises(self, credential: str) -> bool:
        return credential.startswith(KEY_PREFIX)

    async def authenticate(self, session: AsyncSession, credential: str) -> Principal | None:
        found = await live_key(session, credential)
        return principal_of(found[1]) if found else None
