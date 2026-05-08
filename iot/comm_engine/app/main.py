from fastapi import FastAPI

from .config import settings
from .routes import lease, console


def create_app() -> FastAPI:
    """Application factory so tests can instantiate the service in isolation."""
    app = FastAPI(
        title="Rendezvous Communication Engine",
        version="0.1.0",
        description="Manages leases, health ingest, and operator controls for edge nodes.",
    )

    app.include_router(lease.router, prefix="/lease", tags=["lease"])
    app.include_router(console.router, tags=["console"])

    @app.get("/healthz", tags=["meta"])
    async def healthcheck() -> dict[str, str]:
        return {"status": "ok", "environment": settings.environment}

    return app


app = create_app()
