"""The ``users`` table and ``Principal``.

A ``User`` is a row; a ``Principal`` is who a single request runs as, built by
the auth chain from a token or API key and carried through the call.
"""

import uuid
from dataclasses import dataclass
from datetime import datetime
from typing import Literal

from sqlalchemy import Enum
from sqlalchemy.orm import Mapped, mapped_column

from invana.backend.access.roles import Role
from invana.backend.core.db import Base, HasId, HasTimestamps


class User(HasId, HasTimestamps, Base):
    """A person or service account that signs in."""

    __tablename__ = "users"

    username: Mapped[str] = mapped_column(unique=True)  # lowercase
    email: Mapped[str] = mapped_column(unique=True)  # lowercase
    display_name: Mapped[str]
    password_hash: Mapped[str]  # argon2id
    role: Mapped[Role] = mapped_column(
        Enum(Role, name="user_role", values_callable=lambda roles: [r.value for r in roles]),
        default=Role.ANALYST,
    )
    is_active: Mapped[bool] = mapped_column(default=True)
    last_login_at: Mapped[datetime | None]


@dataclass(frozen=True)
class Principal:
    """Who a request runs as, and how it proved it."""

    user_id: uuid.UUID
    username: str
    role: Role
    via: Literal["access_token", "api_key"]

    @property
    def is_admin(self) -> bool:
        """Whether the principal may manage the install."""
        return self.role is Role.ADMIN

    @property
    def can_model(self) -> bool:
        """Whether the principal may build and publish models: a modeller or an admin."""
        return self.role in (Role.MODELLER, Role.ADMIN)
