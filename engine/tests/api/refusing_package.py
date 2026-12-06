"""A package, as an ``invana.extensions`` entry point names it, whose user hook refuses every deactivation."""

from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncSession

from invana.api.extensions import Services
from invana.backend.access.identity.models import User
from invana.backend.core.errors import Conflict


class KeepEveryone(Conflict):
    """The package's refusal."""

    code = "test.keep_everyone"
    title = "Kept"


class Refuse:
    """A ``UserHooks`` that switches no one off."""

    async def deactivating(self, session: AsyncSession, user: User) -> None:
        raise KeepEveryone(f"{user.username} stays on.")


def register(app: FastAPI, services: Services) -> None:
    services.user_hooks = Refuse()
