"""Access tokens and refresh tokens.

An access token is a JWT signed with ``INVANA_SECRET_KEY`` that lives for
``INVANA_ACCESS_TOKEN_MINUTES``; it is not stored, but names the family of the
sign-in it belongs to and stops working when that family is revoked. A refresh
token is random, stored only as its SHA-256 hash, and lives for
``INVANA_REFRESH_TOKEN_DAYS``. Every refresh revokes the token it used and issues
a successor in the same family; presenting a revoked token again revokes the
whole family, so a stolen refresh token stops working for everyone.
"""

import hashlib
import secrets
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from enum import StrEnum

import jwt
from sqlalchemy import ForeignKey, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.identity.models import User
from invana.backend.core.config import Settings
from invana.backend.core.db import Base, HasCreatedAt, HasId, utcnow

ALGORITHM = "HS256"
ACCESS = "access"


class RefreshToken(HasId, HasCreatedAt, Base):
    """One refresh token, kept as a hash; a sign-in and its rotations share a family."""

    __tablename__ = "refresh_tokens"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    family_id: Mapped[uuid.UUID] = mapped_column(index=True)
    token_hash: Mapped[str] = mapped_column(unique=True)  # SHA-256 hex
    expires_at: Mapped[datetime]
    revoked_at: Mapped[datetime | None]
    auth_time: Mapped[datetime]  # when the person last proved who they are; a rotation keeps it


class RefreshRefused(StrEnum):
    """Why a refresh token could not be used."""

    UNKNOWN = "unknown"
    REUSED = "reused"
    EXPIRED = "expired"
    INACTIVE = "inactive"


@dataclass(frozen=True)
class AccessToken:
    """A signed access token and how many seconds it lives."""

    token: str
    expires_in: int


def hash_token(token: str) -> str:
    """Return the SHA-256 hex digest under which a token is stored."""
    return hashlib.sha256(token.encode()).hexdigest()


def issue_access_token(
    user: User, settings: Settings, family_id: uuid.UUID, auth_time: datetime | None = None
) -> AccessToken:
    """Sign an access token for ``user``, good while the sign-in ``family_id`` is live; ``auth_time`` is when they
    last proved who they are, now when left out."""
    now = utcnow()
    lifetime = timedelta(minutes=settings.access_token_minutes)
    claims = {
        "sub": str(user.id),
        "sid": str(family_id),
        "typ": ACCESS,
        "iat": now,
        "exp": now + lifetime,
        "jti": str(uuid.uuid7()),
        "auth_time": int((auth_time or now).timestamp()),
    }
    return AccessToken(jwt.encode(claims, settings.secret_key, algorithm=ALGORITHM), int(lifetime.total_seconds()))


def read_access_token(token: str, settings: Settings) -> tuple[uuid.UUID, uuid.UUID, datetime | None] | None:
    """Return the user id an access token was issued to, the family of its sign-in and when they last proved who they
    are, or None if it is invalid, expired or names no family; a token with no ``auth_time`` was never fresh.

    Whether the family is still live is ``family_is_live``'s to say."""
    try:
        claims = jwt.decode(
            token, settings.secret_key, algorithms=[ALGORITHM], options={"require": ["sub", "sid", "exp", "iat", "typ"]}
        )
        if claims["typ"] != ACCESS:
            return None
        proved = claims.get("auth_time")
        auth_time = datetime.fromtimestamp(proved, UTC) if isinstance(proved, int) else None
        return uuid.UUID(claims["sub"]), uuid.UUID(claims["sid"]), auth_time
    except jwt.PyJWTError, ValueError:
        return None


async def family_is_live(session: AsyncSession, family_id: uuid.UUID) -> bool:
    """Whether the sign-in ``family_id`` has not been ended: a rotation always leaves one unrevoked token."""
    live = select(RefreshToken.id).where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
    return await session.scalar(live.limit(1)) is not None


async def issue_refresh_token(
    session: AsyncSession,
    user: User,
    settings: Settings,
    family_id: uuid.UUID,
    auth_time: datetime | None = None,
) -> str:
    """Store a new refresh token for ``user`` in ``family_id`` and return it; a sign-in brings a new family id.

    ``auth_time`` is when the person last proved who they are: now for a sign-in, the spent token's for a rotation.
    """
    token = secrets.token_urlsafe(32)
    session.add(
        RefreshToken(
            user_id=user.id,
            family_id=family_id,
            token_hash=hash_token(token),
            expires_at=utcnow() + timedelta(days=settings.refresh_token_days),
            auth_time=auth_time or utcnow(),
        )
    )
    await session.flush()
    return token


async def revoke_family(session: AsyncSession, family_id: uuid.UUID) -> None:
    """Revoke every unrevoked token in ``family_id``."""
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.family_id == family_id, RefreshToken.revoked_at.is_(None))
        .values(revoked_at=utcnow())
    )


async def revoke_user_refresh_tokens(
    session: AsyncSession, user_id: uuid.UUID, keep: str | None = None, keep_family: uuid.UUID | None = None
) -> None:
    """Revoke every refresh token of ``user_id``, except the sign-in the refresh token ``keep`` belongs to and the
    sign-in ``keep_family``, where given.

    Locks the user's row until the transaction ends, so a rotation under way is waited for and its successor revoked
    too, and a later one finds its token revoked.
    """
    await session.execute(select(User.id).where(User.id == user_id).with_for_update(key_share=True))
    kept = [keep_family] if keep_family is not None else []
    if keep is not None:
        row = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(keep)))
        if row is not None and row.user_id == user_id:
            kept.append(row.family_id)
    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.revoked_at.is_(None), RefreshToken.family_id.not_in(kept))
        .values(revoked_at=utcnow())
    )


async def rotate_refresh_token(
    session: AsyncSession, token: str, settings: Settings
) -> tuple[User, str, uuid.UUID, datetime] | RefreshRefused:
    """Spend ``token`` and return its user with a successor, their family and when the user last proved who they are,
    or why it may not be used.

    A token that was already revoked revokes its whole family. Refusal is
    returned rather than raised, so the caller's session commits that revocation.

    Shares a lock on the user's row, which ``revoke_user_refresh_tokens`` takes for itself. Both take it before any
    token's, so neither waits for the other in a circle.
    """
    token_hash = hash_token(token)
    user_id = await session.scalar(select(RefreshToken.user_id).where(RefreshToken.token_hash == token_hash))
    if user_id is None:
        return RefreshRefused.UNKNOWN
    user = await session.get(User, user_id, with_for_update={"read": True})
    row = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == token_hash).with_for_update())
    if row is None:
        return RefreshRefused.UNKNOWN
    if row.revoked_at is not None:
        await revoke_family(session, row.family_id)
        return RefreshRefused.REUSED
    if row.expires_at <= utcnow():
        return RefreshRefused.EXPIRED
    if user is None or not user.is_active:
        return RefreshRefused.INACTIVE
    row.revoked_at = utcnow()
    successor = await issue_refresh_token(session, user, settings, row.family_id, row.auth_time)
    return user, successor, row.family_id, row.auth_time


async def revoke_refresh_token(session: AsyncSession, token: str) -> User | None:
    """Sign out: revoke the family ``token`` belongs to and return its user, or None if unknown."""
    row = await session.scalar(select(RefreshToken).where(RefreshToken.token_hash == hash_token(token)))
    if row is None:
        return None
    await revoke_family(session, row.family_id)
    return await session.get(User, row.user_id)
