"""Creating users and checking their passwords.

Every function takes the caller's session and leaves committing to it::

    async with database.session() as session:
        user = await create_user(session, username="ravi", email="ravi@example.com", password=...)
"""

import re
import uuid
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.auth.api_key import revoke_user_api_keys
from invana.backend.access.auth.tokens import revoke_user_refresh_tokens
from invana.backend.access.identity.models import User, UsernameHistory
from invana.backend.access.identity.passwords import (
    MIN_PASSWORD_LENGTH,
    dummy_hash,
    hash_password,
    needs_rehash,
    verify_password,
)
from invana.backend.core.db import utcnow
from invana.backend.core.errors import (
    Conflict,
    EmailTaken,
    LastAdmin,
    NotAuthenticated,
    NotFound,
    PermissionDenied,
    UsernameRenameLimit,
    UsernameTaken,
    ValidationFailed,
)

USERNAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,63}$")
INVALID_CREDENTIALS = "Invalid username or password."
MAX_DISPLAY_NAME_LENGTH = 80
RENAME_EVERY = timedelta(days=30)  # a user renames themselves at most this often


def _check_username(username: str) -> str:
    username = username.strip().lower()
    if not USERNAME_PATTERN.fullmatch(username):
        raise ValidationFailed(
            "A username is 3 to 64 lowercase letters, digits, '_', '.' or '-', starting with a letter or digit."
        )
    return username


def _check_email(email: str) -> str:
    email = email.strip().lower()
    if "@" not in email or any(c.isspace() for c in email):
        raise ValidationFailed("That is not an email address.")
    return email


async def _reserved(session: AsyncSession, username: str, *, but_for: uuid.UUID | None = None) -> bool:
    """Whether ``username`` is a user's, or one a user gave up, other than ``but_for``'s own."""
    for table in (User, UsernameHistory):
        owner = User.id if table is User else UsernameHistory.user_id
        query = select(owner).where(table.username == username)
        if but_for is not None:
            query = query.where(owner != but_for)
        if await session.scalar(query.limit(1)) is not None:
            return True
    return False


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
    is_platform_admin: bool = False,
    must_change_password: bool = False,
) -> User:
    """Create a user; the username and email are stored lowercase and must be unused."""
    username, email = _check_username(username), _check_email(email)
    _check_password(password)
    if await _reserved(session, username):
        raise UsernameTaken("That username is taken.")

    user = User(
        username=username,
        email=email,
        display_name=(display_name or username).strip(),
        password_hash=hash_password(password),
        is_platform_admin=is_platform_admin,
        must_change_password=must_change_password,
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
    admin: bool | None = None,
    active: bool | None = None,
    offset: int = 0,
    limit: int = 50,
) -> tuple[list[User], int]:
    """A page of users by username, and how many match; ``search`` matches any part of the username, email or name."""
    conditions = []
    if search:
        like = f"%{search.strip()}%"
        conditions.append(or_(User.username.ilike(like), User.email.ilike(like), User.display_name.ilike(like)))
    if admin is not None:
        conditions.append(User.is_platform_admin.is_(admin))
    if active is not None:
        conditions.append(User.is_active.is_(active))
    total = await session.scalar(select(func.count()).select_from(User).where(*conditions)) or 0
    users = await session.scalars(select(User).where(*conditions).order_by(User.username).offset(offset).limit(limit))
    return list(users), total


async def get_user_by_username(session: AsyncSession, username: str) -> User | None:
    """Return the user named ``username`` (any case), now or once; a name a user gave up still finds them."""
    username = username.strip().lower()
    user = await session.scalar(select(User).where(User.username == username))
    if user is not None:
        return user
    return await session.scalar(
        select(User)
        .join(UsernameHistory, UsernameHistory.user_id == User.id)
        .where(UsernameHistory.username == username)
    )


async def authenticate(session: AsyncSession, username: str, password: str) -> User:
    """Return the active user whose password matches, recording the sign-in.

    Every failure raises the same ``NotAuthenticated``, and an unknown username
    still costs one password check, so neither the message nor the timing tells
    which part was wrong. A username the user has since changed still signs them in.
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
    """Replace the password of the user named ``username``; they change it at their next sign-in."""
    _check_password(password)
    user = await get_user_by_username(session, username)
    if user is None:
        raise NotFound(f"No user named {username!r}.")
    user.password_hash = hash_password(password)
    user.must_change_password = True
    await revoke_user_refresh_tokens(session, user.id)


async def set_active(session: AsyncSession, username: str, active: bool) -> User:
    """Switch the user named ``username`` on or off; off ends every sign-in and API key they have.

    The last active platform admin cannot be switched off.
    """
    user = await get_user_by_username(session, username)
    if user is None:
        raise NotFound(f"No user named {username!r}.")
    await _switch(session, user, active)
    return user


async def set_platform_admin(session: AsyncSession, username: str, admin: bool) -> User:
    """Make the user named ``username`` a platform admin, or not; the last active one cannot be demoted."""
    user = await get_user_by_username(session, username)
    if user is None:
        raise NotFound(f"No user named {username!r}.")
    await _demote_check(session, user, admin)
    user.is_platform_admin = admin
    return user


async def change_user(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    email: str | None = None,
    display_name: str | None = None,
    is_platform_admin: bool | None = None,
    is_active: bool | None = None,
    password: str | None = None,
) -> tuple[User, dict[str, Any], dict[str, Any]]:
    """Change a user as a platform admin: what the user was and became, each field named.

    A new password ends the user's refresh tokens and has them change it at their next sign-in. The last active
    platform admin can be neither demoted nor switched off.
    """
    user = await session.get(User, user_id)
    if user is None:
        raise NotFound("No such user.")
    before: dict[str, Any] = {}
    after: dict[str, Any] = {}
    if email is not None and _check_email(email) != user.email:
        new_email = _check_email(email)
        if await session.scalar(select(User.id).where(User.email == new_email, User.id != user.id)) is not None:
            raise EmailTaken("That email is already in use.")
        before["email"], after["email"] = user.email, new_email
        user.email = new_email
    if display_name is not None and display_name.strip() != user.display_name:
        name = display_name.strip()
        if not name or len(name) > MAX_DISPLAY_NAME_LENGTH:
            raise ValidationFailed(f"A display name is 1 to {MAX_DISPLAY_NAME_LENGTH} characters.")
        before["display_name"], after["display_name"] = user.display_name, name
        user.display_name = name
    if is_platform_admin is not None and is_platform_admin != user.is_platform_admin:
        await _demote_check(session, user, is_platform_admin)
        before["is_platform_admin"], after["is_platform_admin"] = user.is_platform_admin, is_platform_admin
        user.is_platform_admin = is_platform_admin
    if is_active is not None and is_active != user.is_active:
        await _switch(session, user, is_active)
        before["is_active"], after["is_active"] = not is_active, is_active
    if password is not None:
        _check_password(password)
        user.password_hash = hash_password(password)
        user.must_change_password = True
        await revoke_user_refresh_tokens(session, user.id)
    await session.flush()
    return user, before, after


async def _admins(session: AsyncSession) -> list[uuid.UUID]:
    """The active platform admins, their rows locked until the transaction ends, so two admins demoting each other
    at once cannot both succeed."""
    return list(
        await session.scalars(
            select(User.id).where(User.is_platform_admin.is_(True), User.is_active.is_(True)).with_for_update()
        )
    )


async def is_last_admin(session: AsyncSession, user: User) -> bool:
    """Whether ``user`` is the only active platform admin."""
    if not user.is_platform_admin or not user.is_active:
        return False
    only = await session.scalars(
        select(User.id).where(User.is_platform_admin.is_(True), User.is_active.is_(True)).limit(2)
    )
    return len(list(only)) <= 1


async def _demote_check(session: AsyncSession, user: User, admin: bool) -> None:
    if not admin and user.is_platform_admin and user.is_active and len(await _admins(session)) <= 1:
        raise LastAdmin("You cannot remove the last active platform admin.")


async def _switch(session: AsyncSession, user: User, active: bool) -> None:
    if not active and user.is_platform_admin and user.is_active and len(await _admins(session)) <= 1:
        raise LastAdmin("You cannot switch off the last active platform admin.")
    user.is_active = active
    if not active:
        await revoke_user_refresh_tokens(session, user.id)
        await revoke_user_api_keys(session, user.id)


@dataclass(frozen=True)
class ProfileChange:
    """What a user changed about themselves: each field's value before and after."""

    before: dict[str, str]
    after: dict[str, str]


async def change_profile(
    session: AsyncSession,
    user_id: uuid.UUID,
    *,
    display_name: str | None = None,
    username: str | None = None,
    email: str | None = None,
    current_password: str | None = None,
) -> tuple[User, ProfileChange]:
    """Change the user's own display name, username or email.

    A new username or email needs the current password. The old username is kept
    in ``username_history``, reserved for the user for good; a second rename
    inside 30 days is refused.
    """
    user = await _get(session, user_id)
    before: dict[str, str] = {}
    after: dict[str, str] = {}
    if display_name is not None:
        display_name = display_name.strip()
        if not display_name or len(display_name) > MAX_DISPLAY_NAME_LENGTH:
            raise ValidationFailed(f"A display name is 1 to {MAX_DISPLAY_NAME_LENGTH} characters.")
        if display_name != user.display_name:
            before["display_name"], after["display_name"] = user.display_name, display_name
            user.display_name = display_name
    new_username = (
        _check_username(username) if username is not None and username.strip().lower() != user.username else None
    )
    new_email = _check_email(email) if email is not None and email.strip().lower() != user.email else None
    asked = new_username is not None or new_email is not None
    if asked and (current_password is None or not verify_password(user.password_hash, current_password)):
        raise PermissionDenied("The current password is wrong.")
    if new_username is not None:
        before["username"], after["username"] = user.username, new_username
        await _rename(session, user, new_username)
    if new_email is not None:
        taken = await session.scalar(select(User.id).where(User.email == new_email, User.id != user.id))
        if taken is not None:
            raise EmailTaken("That email is already in use.")
        before["email"], after["email"] = user.email, new_email
        user.email = new_email
    await session.flush()
    return user, ProfileChange(before, after)


async def _rename(session: AsyncSession, user: User, new_username: str) -> None:
    last = await session.scalar(select(func.max(UsernameHistory.changed_at)).where(UsernameHistory.user_id == user.id))
    if last is not None and utcnow() - last < RENAME_EVERY:
        raise UsernameRenameLimit("You renamed yourself less than 30 days ago.")
    if await _reserved(session, new_username, but_for=user.id):
        raise UsernameTaken("That username is taken.")
    history = await session.scalar(
        select(UsernameHistory).where(UsernameHistory.user_id == user.id, UsernameHistory.username == new_username)
    )
    if history is not None:  # taking back one of their own names
        await session.delete(history)
        await session.flush()
    session.add(UsernameHistory(user_id=user.id, username=user.username, changed_at=utcnow()))
    user.username = new_username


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
    user.must_change_password = False
    await revoke_user_refresh_tokens(session, user_id, keep=keep_token)


async def deactivate_user(session: AsyncSession, user_id: uuid.UUID) -> User:
    """Turn ``user_id`` off and end every sign-in and API key they have; the last platform admin is refused."""
    user = await _get(session, user_id)
    await _switch(session, user, False)
    return user


async def _get(session: AsyncSession, user_id: uuid.UUID) -> User:
    user = await session.get(User, user_id)
    if user is None:
        raise NotAuthenticated("Sign in to continue.")
    return user
