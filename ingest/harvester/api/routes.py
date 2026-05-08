"""Public REST endpoints for the Harvester service."""
from __future__ import annotations

import csv
import datetime as dt
import io
import re
import shutil
import time
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from fastapi.responses import JSONResponse, StreamingResponse
from pydantic import ValidationError
from starlette.background import BackgroundTask

from .schemas import (
    ImageQueryResponse,
    ProjectFacets,
    ProjectListResponse,
    ProjectSummary,
    QueryFilters,
    RenderInfoResponse,
    RenderSizeStat,
    OverlayConfig,
    SaveQueryRequest,
    SaveQueryResponse,
    SavedQuery,
    SavedQueryListResponse,
    VideoRenderRequest,
)
from .deps import get_db
from ..services import query as query_service
from ..services import video as video_service
from ..services import query_store
from ..services.query_store import QueryStorageError

router = APIRouter(prefix="/api/v1", tags=["query"])

_FLOAT_PATTERN = re.compile(r"-?\d+(?:\.\d+)?")


def _safe_int(value: object) -> int | None:
    if value is None:
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        match = _FLOAT_PATTERN.search(str(value))
        if not match:
            return None
        try:
            return int(float(match.group()))
        except ValueError:
            return None


def _safe_float(value: object) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    match = _FLOAT_PATTERN.search(str(value))
    if not match:
        return None
    try:
        return float(match.group())
    except ValueError:
        return None


def _preview_rel_path(record: dict) -> str | None:
    file_name = record.get("file_name") or (
        (record.get("metadata") or {}).get("exif", {}).get("FileName")
    )
    if not file_name:
        return None
    capture_value = record.get("capture_timestamp")
    if not capture_value:
        return file_name
    try:
        capture_str = str(capture_value)
        if capture_str.endswith("Z"):
            capture_str = capture_str[:-1] + "+00:00"
        capture_dt = dt.datetime.fromisoformat(capture_str)
    except (ValueError, TypeError):
        return file_name
    capture_dt = capture_dt.astimezone(dt.timezone.utc)
    year = f"{capture_dt.year:04d}"
    day = f"{capture_dt.year:04d}-{capture_dt.month:02d}-{capture_dt.day:02d}"
    return f"{year}/{day}/{file_name}"


def _build_saved_query(project_id: str, payload: dict) -> SavedQuery:
    try:
        filters = QueryFilters.model_validate(payload.get("filters") or {})
    except ValidationError:
        filters = QueryFilters()
    updated_at = payload.get("updated_at")
    if not isinstance(updated_at, int):
        updated_at = int(time.time() * 1000)
    storage_path = payload.get("storage_path")
    return SavedQuery(
        id=str(payload.get("id")),
        project_id=project_id,
        name=str(payload.get("name") or ""),
        description=payload.get("description"),
        filters=filters,
        updated_at=updated_at,
        storage_path=str(storage_path) if storage_path else None,
    )


@router.get("/projects", response_model=ProjectListResponse)
async def list_projects(db=Depends(get_db)) -> ProjectListResponse:
    rows = await query_service.list_projects(db)
    projects = [
        ProjectSummary(
            project_id=row["project_id"],
            image_count=int(row["image_count"]),
            latest_capture=row["latest_capture"].isoformat()
            if row.get("latest_capture")
            else None,
            earliest_capture=row["earliest_capture"].isoformat()
            if row.get("earliest_capture")
            else None,
        )
        for row in rows
    ]
    return ProjectListResponse(projects=projects)


@router.get("/projects/{project_id}/images", response_model=None)
async def query_images(
    project_id: str,
    limit: int = Query(1000, ge=1, le=10000),
    offset: int = Query(0, ge=0, le=100000),
    date_from: str | None = Query(None),
    date_to: str | None = Query(None),
    file_name: str | None = Query(None),
    temperature: list[float] | None = Query(None),
    humidity: list[float] | None = Query(None),
    light_value: list[float] | None = Query(None),
    serial_number: list[str] | None = Query(None),
    capture_hour: list[int] | None = Query(None),
    capture_minute: list[int] | None = Query(None),
    capture_weekday: list[int] | None = Query(None),
    weather_code: list[int] | None = Query(None),
    quantized_6bit: list[int] | None = Query(None),
    quantized_4bit: list[int] | None = Query(None),
    quantized_3bit: list[int] | None = Query(None),
    format: Literal["json", "csv", "excel"] = Query("json"),
    db=Depends(get_db),
) -> JSONResponse | StreamingResponse:
    ctx = query_service.QueryContext(
        project_id=project_id,
        date_from=date_from,
        date_to=date_to,
        file_name=file_name,
        temperature=temperature,
        humidity=humidity,
        light_value=light_value,
        serial_number=serial_number,
        capture_hour=capture_hour,
        capture_minute=capture_minute,
        capture_weekday=capture_weekday,
        weather_code=weather_code,
        quantized_6bit=quantized_6bit,
        quantized_4bit=quantized_4bit,
        quantized_3bit=quantized_3bit,
        limit=limit,
        offset=offset,
    )
    rows, total = await query_service.execute_query(db, ctx)
    if not rows:
        if not await query_service.project_exists(db, project_id):
            raise HTTPException(status_code=404, detail="Project not found")

    filters = QueryFilters(
        date_from=date_from,
        date_to=date_to,
        file_name=file_name,
        temperature=temperature,
        humidity=humidity,
        light_value=light_value,
        serial_number=serial_number,
        capture_hour=capture_hour,
        capture_minute=capture_minute,
        capture_weekday=capture_weekday,
        weather_code=weather_code,
        quantized_6bit=quantized_6bit,
        quantized_4bit=quantized_4bit,
        quantized_3bit=quantized_3bit,
    )
    data = [
        {
            "image_id": row["image_id"],
            "capture_timestamp": row["capture_timestamp"].isoformat()
            if row.get("capture_timestamp")
            else None,
            "iso": _safe_int(row.get("iso")),
            "light_value": _safe_float(
                row.get("light_value")
                if row.get("light_value") is not None
                else (row.get("metadata") or {}).get("exif", {}).get("LightValue")
            ),
            "focal_length": _safe_float(row.get("focal_length")),
            "file_name": (row.get("metadata") or {})
            .get("exif", {})
            .get("FileName"),
            "preview_rel_path": _preview_rel_path(row),
            "aperture": _safe_float(
                (row.get("metadata") or {}).get("exif", {}).get("Aperture")
            ),
            "camera_model": (row.get("metadata") or {})
            .get("exif", {})
            .get("Model"),
            "lens": (row.get("metadata") or {}).get("exif", {}).get("Lens"),
            "temperature_c": _safe_float(
                (row.get("context") or {})
                .get("weather", {})
                .get("temperature_c")
            ),
            "weather_code": _safe_int(
                (row.get("context") or {})
                .get("weather", {})
                .get("weather_code")
            ),
            "humidity_percent": _safe_float(
                (row.get("context") or {})
                .get("weather", {})
                .get("humidity_percent")
            ),
            "precipitation_mm": _safe_float(
                (row.get("context") or {})
                .get("weather", {})
                .get("precipitation_mm")
            ),
            "metadata": row.get("metadata") or {},
            "analysis": row.get("analysis"),
            "context": row.get("context"),
        }
        for row in rows
    ]
    response = ImageQueryResponse(
        project_id=project_id,
        count=len(data),
        total=total,
        filters=filters,
        data=data,
    )

    if format == "json":
        return JSONResponse(response.model_dump())

    if format == "csv":
        header = [
            "image_id",
            "file_name",
            "preview_rel_path",
            "capture_timestamp",
            "iso",
            "light_value",
            "aperture",
            "focal_length",
            "temperature_c",
            "weather_code",
            "humidity_percent",
            "precipitation_mm",
        ]

        def iterator():
            buffer = io.StringIO()
            writer = csv.writer(buffer)
            writer.writerow(header)
            yield buffer.getvalue()
            buffer.seek(0)
            buffer.truncate(0)
            for item in data:
                writer.writerow(
                    [
                        item.get("image_id", ""),
                        item.get("file_name", ""),
                        item.get("preview_rel_path", ""),
                        item.get("capture_timestamp", ""),
                        item.get("iso", ""),
                        item.get("light_value", ""),
                        item.get("aperture", ""),
                        item.get("focal_length", ""),
                        item.get("temperature_c", ""),
                        item.get("weather_code", ""),
                        item.get("humidity_percent", ""),
                        item.get("precipitation_mm", ""),
                    ]
                )
                yield buffer.getvalue()
                buffer.seek(0)
                buffer.truncate(0)

        filename = f"{project_id}_export.csv"
        return StreamingResponse(
            iterator(),
            media_type="text/csv",
            headers={"Content-Disposition": f'attachment; filename=\"{filename}\"'},
        )

    if format == "excel":
        try:
            import pandas as pd  # type: ignore
        except ImportError as exc:
            raise HTTPException(
                status_code=501,
                detail="Excel export requires pandas (pip install pandas openpyxl).",
            ) from exc

        frame = pd.DataFrame(data)
        output = io.BytesIO()
        with pd.ExcelWriter(output, engine="openpyxl") as writer:
            frame.to_excel(writer, index=False)
        output.seek(0)
        filename = f"{project_id}_export.xlsx"
        return StreamingResponse(
            output,
            media_type=(
                "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ),
            headers={"Content-Disposition": f'attachment; filename=\"{filename}\"'},
        )

    raise HTTPException(status_code=400, detail="Unsupported format")


@router.get("/projects/{project_id}/facets", response_model=ProjectFacets)
async def project_facets(project_id: str, db=Depends(get_db)) -> ProjectFacets:
    if not await query_service.project_exists(db, project_id):
        raise HTTPException(status_code=404, detail="Project not found")
    data = await query_service.fetch_facets(db, project_id)
    return ProjectFacets(**data)


@router.post("/projects/{project_id}/render", response_model=None)
async def render_project_video(
    project_id: str,
    payload: VideoRenderRequest,
    db=Depends(get_db),
) -> StreamingResponse:
    filters_dict = payload.filters.model_dump(exclude_none=True) if payload.filters else {}
    try:
        result = await video_service.render_mpeg_video(
            db,
            project_id=project_id,
            size=payload.size,
            filters=filters_dict,
            fps=payload.fps,
            overlay=payload.overlay,
            output=payload.output,
        )
    except video_service.VideoGenerationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if result.frame_count == 0:
        raise HTTPException(status_code=404, detail="No frames available for rendering.")

    file_handle = result.file_path.open("rb")

    def _cleanup() -> None:
        try:
            file_handle.close()
        finally:
            shutil.rmtree(result.temp_dir, ignore_errors=True)

    background = BackgroundTask(_cleanup)
    headers = {
        "Content-Disposition": f'attachment; filename="{result.filename}"',
        "X-Render-Log": str(result.log_path),
        "X-Render-Mode": result.output_mode,
        "X-Frame-Count": str(result.frame_count),
        "X-Render-Log-Persisted": "true" if result.log_persisted else "false",
    }
    return StreamingResponse(file_handle, media_type=result.content_type, headers=headers, background=background)


@router.post("/projects/{project_id}/render/info", response_model=RenderInfoResponse)
async def render_project_video_info(
    project_id: str,
    payload: VideoRenderRequest,
    db=Depends(get_db),
) -> RenderInfoResponse:
    filters_dict = payload.filters.model_dump(exclude_none=True) if payload.filters else {}
    try:
        stats = await video_service.gather_render_stats(
            db,
            project_id=project_id,
            filters=filters_dict,
        )
    except video_service.VideoGenerationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    size_stats = [
        RenderSizeStat(size=size, frames=data.frames, missing=data.missing)
        for size, data in stats.size_details.items()
    ]

    return RenderInfoResponse(
        project_id=project_id,
        total_records=stats.total_records,
        sizes=size_stats,
    )


@router.get("/projects/{project_id}/queries", response_model=SavedQueryListResponse)
async def list_saved_queries(project_id: str) -> SavedQueryListResponse:
    entries = query_store.load_queries(project_id)
    queries = [_build_saved_query(project_id, entry) for entry in entries]
    return SavedQueryListResponse(project_id=project_id, queries=queries)


@router.post("/projects/{project_id}/queries", response_model=SaveQueryResponse)
async def upsert_saved_query(project_id: str, payload: SaveQueryRequest) -> SaveQueryResponse:
    try:
        record = query_store.save_query(
            project_id,
            {
                "id": payload.id,
                "name": payload.name,
                "description": payload.description,
                "filters": payload.filters.model_dump(exclude_none=True),
            },
        )
    except QueryStorageError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    saved = _build_saved_query(project_id, record)
    return SaveQueryResponse(query=saved)


@router.delete("/projects/{project_id}/queries/{query_id}", status_code=204)
async def delete_saved_query(project_id: str, query_id: str) -> Response:
    deleted = query_store.delete_query(project_id, query_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Saved query not found.")
    return Response(status_code=204)
