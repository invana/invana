"""A package, as an ``invana.extensions`` entry point names it: one route of its own, and an Approver that lets a
platform admin decide anyone's tool request, and no one else."""

from fastapi import APIRouter, FastAPI

from invana.api.extensions import Services
from invana.backend.access.identity.models import Principal
from invana.backend.ai.tools.requests import ToolRequest

router = APIRouter()


@router.get("/api/extension-test")
async def hello() -> dict[str, str]:
    """The package's own route."""
    return {"from": "the package"}


class AdminsDecide:
    """An Approver: a platform admin decides every request, the run's person none."""

    async def can_decide(self, principal: Principal, request: ToolRequest) -> bool:
        return principal.is_platform_admin and principal.user_id != request.user_id


def register(app: FastAPI, services: Services) -> None:
    app.include_router(router)
    services.approver = AdminsDecide()
