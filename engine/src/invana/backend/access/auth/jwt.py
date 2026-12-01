"""``JWTAuth``: bearer access tokens.

The token proves the user id; whether they are active and a platform admin are read
from the database on every request, so a deactivation or a demotion takes effect at once.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from invana.backend.access.auth.api_key import KEY_PREFIX
from invana.backend.access.auth.base import AuthBackend
from invana.backend.access.auth.tokens import read_access_token
from invana.backend.access.identity.models import Principal, User
from invana.backend.core.config import Settings


class JWTAuth(AuthBackend):
    """Accepts any bearer value that is not an API key, as an access token."""

    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    def recognises(self, credential: str) -> bool:
        return not credential.startswith(KEY_PREFIX)

    async def authenticate(self, session: AsyncSession, credential: str) -> Principal | None:
        read = read_access_token(credential, self.settings)
        if read is None:
            return None
        user_id, auth_time = read
        user = await session.get(User, user_id)
        if user is None or not user.is_active:
            return None
        return Principal(
            user_id=user.id,
            username=user.username,
            via="access_token",
            is_platform_admin=user.is_platform_admin,
            must_change_password=user.must_change_password,
            auth_time=auth_time,
        )
