"""The ``users`` table and ``Principal``.

A ``User`` is a row; a ``Principal`` is who a single request runs as, built by
the auth chain from a token or API key and carried through the call.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import ForeignKey
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.core.db import Base, HasId, HasTimestamps


class User(HasId, HasTimestamps, Base):
    """A person or service account that signs in."""

    __tablename__ = "users"

    username: Mapped[str] = mapped_column(unique=True)  # lowercase
    email: Mapped[str] = mapped_column(unique=True)  # lowercase
    display_name: Mapped[str]
    password_hash: Mapped[str]  # argon2id
    is_platform_admin: Mapped[bool] = mapped_column(default=False)  # the one privilege; not a role
    is_active: Mapped[bool] = mapped_column(default=True)
    must_change_password: Mapped[bool] = mapped_column(default=False)  # set by the operator; cleared on change
    last_login_at: Mapped[datetime | None]


class UsernameHistory(HasId, Base):
    """A username a user gave up; reserved for them for good."""

    __tablename__ = "username_history"

    user_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    username: Mapped[str] = mapped_column(unique=True)  # no other user may register or take it
    changed_at: Mapped[datetime]  # when the user moved off it; the newest per user paces renames


@dataclass(frozen=True)
class Principal:
    """Who a request runs as, and how it proved it."""

    user_id: uuid.UUID
    username: str
    via: Literal["access_token", "api_key"]
    is_platform_admin: bool = False
    must_change_password: bool = False
    auth_time: datetime | None = None  # when they last proved who they are; none for an API key
