"""``invana serve``: run the API with uvicorn."""

import typer
import uvicorn

from invana.backend.core.config import get_settings


def serve(
    host: str | None = typer.Option(None, help="Bind address. Default: INVANA_HOST."),
    port: int | None = typer.Option(None, help="Port. Default: INVANA_PORT."),
    reload: bool = typer.Option(False, help="Restart when the source changes (development)."),
) -> None:
    """Run the Invana API."""
    settings = get_settings()
    uvicorn.run(
        "invana.api.app:create_app",
        factory=True,
        host=host or settings.host,
        port=port or settings.port,
        reload=reload,
        log_config=None,
    )
