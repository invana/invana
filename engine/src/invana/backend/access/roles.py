"""The three roles, and which roles may do something.

Each user has one role. A thing a role may or may not do (a connection's tool) has
default roles, which an admin may replace with stored ones::

    allowed_roles(stored=None, defaults=EVERYONE)                     # every role
    allowed_roles(stored=["analyst"], defaults=MODELLING)             # {Role.ANALYST}
"""

from collections.abc import Iterable
from enum import StrEnum


class Role(StrEnum):
    """What a user is for: analysts read and ask, modellers shape the models, admins run the install."""

    ANALYST = "analyst"
    MODELLER = "modeller"
    ADMIN = "admin"


EVERYONE = frozenset(Role)
MODELLING = frozenset({Role.MODELLER, Role.ADMIN})
NOBODY: frozenset[Role] = frozenset()


def allowed_roles(stored: Iterable[str] | None, defaults: frozenset[Role]) -> frozenset[Role]:
    """The roles allowed: ``stored`` when an admin set them, else ``defaults``."""
    return frozenset(Role(r) for r in stored) if stored is not None else defaults
