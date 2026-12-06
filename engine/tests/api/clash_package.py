"""A package that claims ``GET /health``, a route Invana already serves."""

from fastapi import APIRouter, FastAPI

from invana.api.extensions import Services

router = APIRouter()


@router.get("/health")
async def health() -> dict[str, str]:
    """Never served: the start fails first."""
    return {}


def register(app: FastAPI, _: Services) -> None:
    app.include_router(router)
