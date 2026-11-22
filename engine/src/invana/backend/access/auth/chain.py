"""``AuthChain``: one entry point for every kind of bearer credential."""

from collections.abc import Sequence

from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.auth.base import AuthBackend
from invana.backend.access.identity.models import Principal
from invana.backend.core.errors import NotAuthenticated

NOT_SIGNED_IN = "Sign in to continue."


class AuthChain:
    """Hands a credential to the first backend that recognises it.

    Only that backend is asked: a value shaped like an API key is never tried as
    an access token. No match, or a backend that rejects it, is ``NotAuthenticated``.
    """

    def __init__(self, backends: Sequence[AuthBackend]) -> None:
        self.backends = tuple(backends)

    async def authenticate(self, session: AsyncSession, credential: str) -> Principal:
        """Return the principal ``credential`` proves, or raise ``NotAuthenticated``."""
        backend = next((b for b in self.backends if b.recognises(credential)), None)
        principal = await backend.authenticate(session, credential) if backend else None
        if principal is None:
            raise NotAuthenticated(NOT_SIGNED_IN)
        return principal
