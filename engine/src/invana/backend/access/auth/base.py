"""The contract every auth backend fulfils."""

from abc import ABC, abstractmethod

from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.identity.models import Principal


class AuthBackend(ABC):
    """Turns one kind of bearer credential into a ``Principal``.

    ``recognises`` looks only at the credential's shape; ``authenticate`` checks
    it and returns None when it is wrong, expired, revoked or its user inactive.
    """

    @abstractmethod
    def recognises(self, credential: str) -> bool:
        """Return whether ``credential`` has this backend's shape."""

    @abstractmethod
    async def authenticate(self, session: AsyncSession, credential: str) -> Principal | None:
        """Return the principal ``credential`` proves, or None."""
