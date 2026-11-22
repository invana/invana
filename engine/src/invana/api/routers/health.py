"""Liveness and readiness probes, at the root rather than under ``/api``.

``/health`` answers while the process runs. ``/health/ready`` answers only when
Invana can reach its database, so a load balancer holds traffic until then.
"""

from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel

from invana import __version__
from invana.api.deps import DatabaseDep
from invana.backend.core.errors import NotReady

router = APIRouter(tags=["health"])


class Health(BaseModel):
    """The process is up."""

    status: Literal["ok"] = "ok"
    version: str


class Ready(BaseModel):
    """Every dependency answers."""

    status: Literal["ready"] = "ready"


@router.get("/health")
async def health() -> Health:
    """Report that the process runs, and its version."""
    return Health(version=__version__)


@router.get("/health/ready", responses={503: {"description": "The database is unreachable."}})
async def ready(database: DatabaseDep) -> Ready:
    """Report ready once the database answers."""
    if not await database.ping():
        raise NotReady("The database is unreachable.")
    return Ready()
