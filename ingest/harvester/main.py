"""FastAPI application entry point for the Harvester service."""
from __future__ import annotations

import os
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from .api import api_router
from .db import lifespan

try:
    from ingest.config import DEFAULT_ROOT as DEFAULT_PROJECT_ROOT
except Exception:  # pragma: no cover - fallback when ingest not available
    DEFAULT_PROJECT_ROOT = Path("/mnt/pool/sohdo")
# Do not import static.index_html at module import time — it expects index.html.
# We read index3.html dynamically in the root route instead.

STATIC_DIR = Path(__file__).resolve().parent / "static"


def create_app() -> FastAPI:
    app = FastAPI(
        title="Harvester Query Interface",
        version="0.1.0",
        description="Query API and UI backend for SOHDO timelapse curation.",
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.include_router(api_router)

    @app.get("/health", tags=["system"])
    async def health() -> dict[str, str]:
        return {"status": "ok"}

    app.mount("/assets", StaticFiles(directory=str(STATIC_DIR)), name="assets")

    # Optional: mount preview images directory when configured.
    preview_root_str = os.getenv("HARVESTER_PREVIEW_ROOT")
    preview_overrides_raw = os.getenv("HARVESTER_PREVIEW_OVERRIDES", "")
    preview_overrides: dict[str, Path] = {}
    if preview_overrides_raw:
        for item in preview_overrides_raw.split(","):
            item = item.strip()
            if not item or "=" not in item:
                continue
            project, path_value = item.split("=", 1)
            project = project.strip()
            path_value = path_value.strip()
            if not project or not path_value:
                continue
            path_obj = Path(path_value)
            if path_obj.is_dir():
                preview_overrides[project] = path_obj

    for project, path_obj in preview_overrides.items():
        mount_path = f"/preview/{project}"
        app.mount(mount_path, StaticFiles(directory=str(path_obj), check_dir=False), name=f"preview_{project}")

    preview_root: Path
    if preview_root_str:
        candidate = Path(preview_root_str)
        preview_root = candidate if candidate.is_dir() else DEFAULT_PROJECT_ROOT
    else:
        preview_root = DEFAULT_PROJECT_ROOT

    if preview_root.is_dir():
        app.mount("/preview", StaticFiles(directory=str(preview_root), check_dir=False), name="preview")

    @app.get("/", include_in_schema=False)
    async def root_page() -> HTMLResponse:
        # Load index3.html at request time so markup changes are reflected without restart
        html_path = STATIC_DIR / "index3.html"
        try:
            html = html_path.read_text(encoding="utf-8")
        except FileNotFoundError:
            # Graceful fallback: point user to static asset route
            html = """
            <!doctype html><meta charset="utf-8" />
            <title>Harvester</title>
            <meta http-equiv="refresh" content="0; url=/assets/index3.html">
            <p>Redirecting to <a href="/assets/index3.html">/assets/index3.html</a>…</p>
            """
        return HTMLResponse(
            html,
            headers={
                "Cache-Control": "no-store, no-cache, must-revalidate, max-age=0",
                "Pragma": "no-cache",
                "Expires": "0",
            },
        )

    @app.get("/favicon.ico", include_in_schema=False)
    async def favicon() -> FileResponse:
        return FileResponse(
            STATIC_DIR / "favicon.ico",
            media_type="image/x-icon",
            headers={
                "Cache-Control": "public, max-age=86400",
            },
        )

    return app


app = create_app()
