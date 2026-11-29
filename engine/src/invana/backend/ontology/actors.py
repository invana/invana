"""Who acted: a person, a person's API key, or an agent. A query run and a draft change each name one::

caller = caller_of(principal)       # Caller(kind=CallerKind.API_KEY, id=<the key owner>) for an API key
"""

import uuid
from enum import StrEnum

from pydantic import BaseModel

from invana.backend.access.identity.models import Principal


class CallerKind(StrEnum):
    """Who acted."""

    USER = "user"
    API_KEY = "api_key"
    AGENT = "agent"


class Caller(BaseModel):
    """Who acted, and their id: for an API key, the key owner's user."""

    kind: CallerKind
    id: uuid.UUID | None


def caller_of(principal: Principal) -> Caller:
    """The person a request runs as, or their API key."""
    return Caller(kind=CallerKind.API_KEY if principal.via == "api_key" else CallerKind.USER, id=principal.user_id)
