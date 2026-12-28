"""A fresh sign-in: the person proved who they are within the last few minutes, by their own method.

``auth_time`` rides in the access token and is kept by a refresh, so a person signed in all day is not fresh; an API key
never is. An act that widens what an LLM sees, or reveals what was sent, asks for it::

    require_fresh(principal)   # raises ReauthRequired, 401 auth.reauth_required, past 5 minutes
"""

from datetime import timedelta

from invana.backend.access.identity.models import Principal
from invana.backend.core.db import utcnow
from invana.backend.core.errors import InvanaError

FRESH_FOR = timedelta(minutes=5)


class ReauthRequired(InvanaError):
    """The act needs the person to have signed in within the last five minutes."""

    status = 401
    code = "auth.reauth_required"
    title = "Sign in again to continue"


def is_fresh(principal: Principal) -> bool:
    """Whether ``principal`` signed in within ``FRESH_FOR``."""
    return principal.auth_time is not None and utcnow() - principal.auth_time <= FRESH_FOR


def require_fresh(principal: Principal) -> None:
    """Raise ``ReauthRequired`` unless ``principal`` signed in within ``FRESH_FOR``."""
    if not is_fresh(principal):
        raise ReauthRequired("This needs a fresh sign-in: sign in again, then repeat it.")
