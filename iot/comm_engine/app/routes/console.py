from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

from ..config import settings
from .. import services

TEMPLATE_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=TEMPLATE_DIR)

router = APIRouter()


@router.get("/console", response_class=HTMLResponse)
async def console_index(request: Request) -> HTMLResponse:
    """Minimal operator landing page until the full console ships."""
    nodes = await services.list_nodes()
    return templates.TemplateResponse(
        "console_index.html",
        {
            "request": request,
            "environment": settings.environment,
            "nodes": nodes,
        },
    )
