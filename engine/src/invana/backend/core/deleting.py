"""What a delete would take and what stops it, in one shape for every thing that owns or is used by others.

A ``DeleteImpact`` answers ``GET …/delete-impact`` and decides ``DELETE``: a delete whose impact has ``blocked_by``
raises ``DeleteBlocked`` (409) with the same list, before anything is deleted::

    impact = DeleteImpact(blocked_by=[Blocker(kind="world", id=w.id, name=w.name)])
    refuse_blocked(impact)  # raises DeleteBlocked
"""

import uuid
from datetime import datetime

from pydantic import BaseModel, computed_field

from invana.backend.core.errors import Conflict

NAMES_SHOWN = 3  # names listed per kind that goes with a delete


class Blocker(BaseModel):
    """A separate thing that uses the one being deleted; it is let go of where it lives."""

    kind: str  # graph, world, board, llm_default
    id: uuid.UUID | str
    name: str


class GoesWith(BaseModel):
    """One kind the deleted thing owns, which goes with it."""

    kind: str
    count: int
    names: list[str] = []  # up to NAMES_SHOWN


class DatabaseHeld(BaseModel):
    """What the Graph's database held when last read; it stays when the Graph goes."""

    nodes: int | float
    edges: int | float
    read_at: datetime


class DeleteImpact(BaseModel):
    """What deleting a thing would take and what stops it; a delete is never undone."""

    blocked_by: list[Blocker] = []
    goes_with: list[GoesWith] = []
    undoable: bool = False
    database: DatabaseHeld | None = None  # a Graph's only; null until its connection's figures were read

    @computed_field  # type: ignore[prop-decorator]
    @property
    def can_delete(self) -> bool:
        """Whether nothing blocks the delete."""
        return not self.blocked_by


class DeleteBlocked(Conflict):
    """A delete refused because other things still use the thing; ``blocked_by`` lists them."""

    code = "delete_blocked"
    title = "Delete blocked"


def goes_with(kind: str, names: list[str]) -> list[GoesWith]:
    """``kind`` as a ``GoesWith`` with its first names, or nothing when there are none."""
    return [GoesWith(kind=kind, count=len(names), names=names[:NAMES_SHOWN])] if names else []


def refuse_blocked(impact: DeleteImpact, what: str) -> None:
    """Raise ``DeleteBlocked`` naming each blocker when ``impact`` has any."""
    if impact.can_delete:
        return
    names = ", ".join(f"{b.kind} {b.name}" for b in impact.blocked_by)
    error = DeleteBlocked(f"{what} is still used by {names}; let go of them first.")
    error.extra["blocked_by"] = [b.model_dump(mode="json") for b in impact.blocked_by]
    raise error
