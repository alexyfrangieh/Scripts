"""Pydantic models for API responses and requests."""
from __future__ import annotations

from typing import List, Optional, Literal

from pydantic import BaseModel, Field


class ProjectSummary(BaseModel):
    project_id: str = Field(..., description="Canonical project identifier")
    image_count: int = Field(..., ge=0, description="Total number of images available")
    latest_capture: Optional[str] = Field(
        None, description="ISO timestamp for the latest capture in the project"
    )
    earliest_capture: Optional[str] = Field(
        None, description="ISO timestamp for the earliest capture in the project"
    )


class ProjectListResponse(BaseModel):
    projects: List[ProjectSummary]


class ImageRecord(BaseModel):
    image_id: str
    capture_timestamp: str
    iso: Optional[int]
    focal_length: Optional[float]
    file_name: Optional[str]
    preview_rel_path: Optional[str] = Field(
        None, description="Relative preview path (e.g. YYYY/YYYY-MM-DD/filename)"
    )
    aperture: Optional[float]
    camera_model: Optional[str]
    lens: Optional[str]
    temperature_c: Optional[float]
    weather_code: Optional[int]
    humidity_percent: Optional[float]
    precipitation_mm: Optional[float]
    light_value: Optional[float]
    metadata: dict
    analysis: Optional[dict]
    context: Optional[dict]


class QueryFilters(BaseModel):
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    file_name: Optional[str] = None
    temperature: Optional[List[float]] = None
    humidity: Optional[List[float]] = None
    light_value: Optional[List[float]] = None
    serial_number: Optional[List[str]] = None
    capture_hour: Optional[List[int]] = None
    capture_minute: Optional[List[int]] = None
    capture_weekday: Optional[List[int]] = None
    weather_code: Optional[List[int]] = None
    quantized_6bit: Optional[List[int]] = None
    quantized_4bit: Optional[List[int]] = None
    quantized_3bit: Optional[List[int]] = None


class WeekdayFacet(BaseModel):
    value: int
    label: str


class ProjectFacets(BaseModel):
    temperature: List[float]
    humidity: List[float]
    light_value: List[float]
    serial_number: List[str]
    capture_hour: List[int]
    capture_minute: List[int]
    capture_weekday: List[WeekdayFacet]
    weather_code: List[int]
    quantized_6bit: List[int]
    quantized_4bit: List[int]
    quantized_3bit: List[int]


class ImageQueryResponse(BaseModel):
    project_id: str
    count: int
    total: int
    filters: QueryFilters
    data: List[ImageRecord]


class VideoRenderRequest(BaseModel):
    size: str = Field("0320", description="Preview size identifier, e.g. 0320/0800/1920")
    fps: float = Field(12.0, gt=0, le=120, description="Frames per second for the rendered video")
    filters: Optional[QueryFilters] = Field(None, description="Optional query filters to restrict frames")
    overlay: Optional["OverlayConfig"] = Field(
        None,
        description="Optional overlay configuration (e.g., date/time, weather annotations)",
    )
    output: Literal["mpg", "image_sequence", "both"] = Field(
        "mpg",
        description="Controls whether to render an MPG, an image sequence archive, or both.",
    )


class OverlayConfig(BaseModel):
    enabled: bool = Field(False, description="Whether to draw the default overlay onto each frame")
    font_size: int = Field(
        20,
        ge=8,
        le=96,
        description="Monospace font size (in px) for overlay text. Defaults to 20px.",
    )
    text_color: str = Field(
        "#FFFFFF",
        description="CSS-style hex color for overlay text.",
        regex=r"^#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})$",
    )
    background_color: str = Field(
        "#000000",
        description="CSS-style hex color used for overlay text background.",
        regex=r"^#([0-9A-Fa-f]{6}|[0-9A-Fa-f]{3})$",
    )
    background_opacity: float = Field(
        0.0,
        ge=0.0,
        le=1.0,
        description="Opacity (0-1) applied behind text. Use 0 for fully transparent background.",
    )


class RenderSizeStat(BaseModel):
    size: str
    frames: int
    missing: int


class RenderInfoResponse(BaseModel):
    project_id: str
    total_records: int
    sizes: List[RenderSizeStat]


class SaveQueryRequest(BaseModel):
    id: Optional[str] = Field(None, description="Existing query identifier (omit to create a new entry)")
    name: str = Field(..., min_length=1, description="Display name for the saved query")
    description: Optional[str] = Field(
        None, description="Optional human-readable notes stored alongside the query"
    )
    filters: QueryFilters = Field(default_factory=QueryFilters)


class SavedQuery(BaseModel):
    id: str
    project_id: str
    name: str
    description: Optional[str] = None
    filters: QueryFilters
    updated_at: int
    storage_path: Optional[str] = Field(
        None, description="Filesystem path to the JSON file storing this query"
    )


class SavedQueryListResponse(BaseModel):
    project_id: str
    queries: List[SavedQuery]


class SaveQueryResponse(BaseModel):
    query: SavedQuery
