"""``/api/access``: the access record, for admins."""

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict

from invana.api.auth.deps import AdminPrincipal
from invana.api.deps import DatabaseDep
from invana.backend.access.record.recorder import AccessAction, Outcome, list_events

router = APIRouter(prefix="/api/access", tags=["access"])


class AccessEventOut(BaseModel):
    """One access event."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    occurred_at: datetime
    action: AccessAction
    outcome: Outcome
    user_id: uuid.UUID | None
    username: str | None
    via: str | None
    method: str
    path: str
    status: int
    ip: str | None
    user_agent: str | None
    request_id: str
    detail: dict[str, Any]


class AccessEventsOut(BaseModel):
    """A page of events, newest first; pass ``next_before`` as ``before`` for the next page."""

    events: list[AccessEventOut]
    next_before: uuid.UUID | None


@router.get("/events")
async def events(
    _: AdminPrincipal,
    database: DatabaseDep,
    action: AccessAction | None = None,
    user_id: uuid.UUID | None = None,
    before: uuid.UUID | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> AccessEventsOut:
    """List access events, newest first."""
    async with database.session() as session:
        rows = await list_events(session, action=action, user_id=user_id, before=before, limit=limit + 1)
    page = rows[:limit]
    return AccessEventsOut(
        events=[AccessEventOut.model_validate(r) for r in page],
        next_before=page[-1].id if len(rows) > limit else None,
    )
