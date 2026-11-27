"""Creating users and checking their passwords.

Every function takes the caller's session and leaves committing to it::

    async with database.session() as session:
        user = await create_user(session, username="ravi", email="ravi@example.com", password=...)
"""

import re
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.auth.api_key import revoke_user_api_keys
from invana.backend.access.auth.tokens import revoke_user_refresh_tokens
from invana.backend.access.identity.models import User
from invana.backend.access.identity.passwords import (
    MIN_PASSWORD_LENGTH,
    dummy_hash,
    hash_password,
    needs_rehash,
    verify_password,
)
from invana.backend.access.roles import Role
from invana.backend.core.db import utcnow
from invana.backend.core.errors import (
    Conflict,
    LastAdmin,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    ValidationFailed,
)

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,63}$")
INVALID_CREDENTIALS = "Invalid username or password."
MAX_DISPLAY_NAME_LENGTH = 80


def _check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValidationFailed(f"A password needs at least {MIN_PASSWORD_LENGTH} characters.")


async def create_user(
    session: AsyncSession,
    *,
    username: str,
    email: str,
    password: str,
    display_name: str | None = None,
    role: Role = Role.ANALYST,
) -> User:
    """Create a user; the username and email are stored lowercase and must be unused."""
    username, email = username.strip().lower(), email.strip().lower()
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValidationFailed(
            "A username is 3 to 64 lowercase letters, digits, '_', '.' or '-', starting with a letter or digit."
        )
    if "@" not in email or any(c.isspace() for c in email):
        raise ValidationFailed("That is not an email address.")
    _check_password(password)

    user = User(
        username=username,
        email=email,
        display_name=(display_name or username).strip(),
        password_hash=hash_password(password),
        role=role,
    )
    session.add(user)
    try:
        await session.flush()
    except IntegrityError as error:
        raise Conflict("That username or email is already in use.") from error
    return user


async def get_user(session: AsyncSession, user_id: uuid.UUID) -> User | None:
    """Return the user with ``user_id``, or None."""
    return await session.get(User, user_id)


async def list_users(
    session: AsyncSession,
    *,
    search: str | None = None,
    role: Role | None = None,
    active: bool | None = None,
    offset: int = 0,
    limit: int = 50,
) -> tuple[list[User], int]:
    """A page of users by username, and how many match; ``search`` matches any part of the username, email or name."""
    conditions = []
    if search:
        like = f"%{search.strip()}%"
        conditions.append(or_(User.username.ilike(like), User.email.ilike(like), User.display_name.ilike(like)))
    if role is not None:
        conditions.append(User.role == role)
    if active is not None:
        conditions.append(User.is_active.is_(active))
    total = await session.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    users = await session.scalars(select(User).where(*conditions).order_by(User.username).offset(offset).limit(limit))
    return list(users), total


async def get_user_by_username(session: AsyncSession, username: str) -> User | None:
    """Return the user named ``username`` (any case), or None."""
    return await session.scalar(select(User).where(User.username == username.strip().lower()))


async def authenticate(session: AsyncSession, username: str, password: str) -> User:
    """Return the active user whose password matches, recording the sign-in.

    Every failure raises the same ``NotAuthenticated``, and an unknown username
    still costs one password check, so neither the message nor the timing tells
    which part was wrong.
    """
    user = await get_user_by_username(session, username)
    if user is None:
        verify_password(dummy_hash(), password)
        raise NotAuthenticated(INVALID_CREDENTIALS)
    if not verify_password(user.password_hash, password) or not user.is_active:
        raise NotAuthenticated(INVALID_CREDENTIALS)
    if needs_rehash(user.password_hash):
        user.password_hash = hash_password(password)
    user.last_login_at = utcnow()
    return user


async def set_password(session: AsyncSession, username: str, password: str) -> None:
    """Replace the password of the user named ``username``."""
    _check_password(password)
    user = await get_user_by_username(session, username)
    if user is None:
        raise NotFound(f"No user named {username!r}.")
    user.password_hash = hash_password(password)


async def set_role(session: AsyncSession, username: str, role: Role) -> User:
    """Give the user named ``username`` ``role``; it takes effect on their next request."""
    user = await get_user_by_username(session, username)
    if user is None:
        raise NotFound(f"No user named {username!r}.")
    user.role = role
    return user


async def change_display_name(session: AsyncSession, user_id: uuid.UUID, display_name: str) -> tuple[User, str]:
    """Rename ``user_id`` as they are shown; returns the user and the name they had."""
    display_name = display_name.strip()
    if not display_name or len(display_name) > MAX_DISPLAY_NAME_LENGTH:
        raise ValidationFailed(f"A display name is 1 to {MAX_DISPLAY_NAME_LENGTH} characters.")
    user = await _get(session, user_id)
    before, user.display_name = user.display_name, display_name
    return user, before


async def change_own_password(
    session: AsyncSession, user_id: uuid.UUID, current_password: str, new_password: str, keep_token: str | None = None
) -> None:
    """Replace ``user_id``'s password after checking the current one.

    Every refresh token ends except the sign-in ``keep_token`` belongs to; API keys keep working.
    """
    user = await _get(session, user_id)
    if not verify_password(user.password_hash, current_password):
        raise PermissionDenied("The current password is wrong.")
    _check_password(new_password)
    user.password_hash = hash_password(new_password)
    await revoke_user_refresh_tokens(session, user_id, keep=keep_token)


async def deactivate_user(session: AsyncSession, user_id: uuid.UUID) -> User:
    """Turn ``user_id`` off and end every sign-in and API key they have.

    The last active admin is refused: the check locks the active admins' rows, so two admins deactivating each other
    at once cannot both succeed.
    """
    user = await _get(session, user_id)
    if await is_last_admin(session, user, lock=True):
        raise LastAdmin("You are the last active admin. Make another person an admin first.")
    user.is_active = False
    await revoke_user_refresh_tokens(session, user_id)
    await revoke_user_api_keys(session, user_id)
    return user


async def is_last_admin(session: AsyncSession, user: User, *, lock: bool = False) -> bool:
    """Whether ``user`` is the only active admin; ``lock`` holds the admins' rows until the transaction ends."""
    if user.role is not Role.ADMIN or not user.is_active:
        return False
    query = select(User.id).where(User.role == Role.ADMIN, User.is_active.is_(True))
    admins = await session.scalars(query.with_for_update() if lock else query)
    return len(list(admins)) <= 1


async def _get(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise NotAuthenticated("Sign in to continue.")
    return user
