"""Helpers for rendering project image sequences into MPEG videos."""
from __future__ import annotations

import asyncio
import csv
import datetime
import logging
import shutil
import subprocess
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from ..settings import PreviewSettings
from .query import QueryContext, fetch_all_records

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # pragma: no cover - optional dependency
    Image = ImageDraw = ImageFont = None  # type: ignore

try:
    import cairosvg  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    cairosvg = None

STATIC_DIR = Path(__file__).resolve().parents[1] / "static"
WEATHER_ICON_DIR = STATIC_DIR / "weather-icons"

_DEFAULT_FONT_CANDIDATES: Tuple[str, ...] = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
    "/Library/Fonts/Menlo.ttc",
    "C:/Windows/Fonts/consola.ttf",
    "DejaVuSansMono.ttf",
)


class VideoGenerationError(RuntimeError):
    """Raised when the video renderer cannot complete the request."""


@dataclass
class RenderStats:
    project_id: str
    total_records: int
    size_details: Dict[str, "SizeDetail"]


@dataclass
class SizeDetail:
    frames: int
    missing: int


@dataclass
class OverlayOptions:
    enabled: bool = False
    font_size: int = 20
    text_color: str = "#FFFFFF"
    background_color: str = "#000000"
    background_opacity: float = 0.0


@dataclass
class RenderResult:
    file_path: Path
    temp_dir: Path
    frame_count: int
    filename: str
    content_type: str
    log_path: Path
    output_mode: str
    log_persisted: bool


_WEATHER_ICON_MAP: Tuple[Dict[str, Any], ...] = (
    {"codes": (0,), "icon": "code_0_clear_sky.svg", "label": "Clear sky"},
    {"codes": (1, 2, 3), "icon": "code_1-3_mainly_cloudy.svg", "label": "Mainly cloudy"},
    {"codes": (45, 48), "icon": "code_45-48_fog.svg", "label": "Fog"},
    {"codes": (51, 52, 53, 55), "icon": "code_51-55_drizzle.svg", "label": "Drizzle"},
    {"codes": (56, 57), "icon": "code_56-57_freezing_drizzle.svg", "label": "Freezing drizzle"},
    {"codes": (61, 63, 65), "icon": "code_61-65_rain.svg", "label": "Rain"},
    {"codes": (66, 67), "icon": "code_66-67_freezing_rain.svg", "label": "Freezing rain"},
    {"codes": (71, 73, 75), "icon": "code_71-75_snow.svg", "label": "Snow"},
    {"codes": (77,), "icon": "code_77_snow_grains.svg", "label": "Snow grains"},
    {"codes": (80, 81, 82), "icon": "code_80-82_rain_showers.svg", "label": "Rain showers"},
    {"codes": (85, 86), "icon": "code_85-86_snow_showers.svg", "label": "Snow showers"},
    {"codes": (95,), "icon": "code_95_thunderstorm.svg", "label": "Thunderstorm"},
    {"codes": (96, 99), "icon": "code_96-99_thunderstorm_hail.svg", "label": "Thunderstorm w/ hail"},
)

OUTPUT_MODES: Tuple[str, ...] = ("mpg", "image_sequence", "both")
LOGGER = logging.getLogger(__name__)
RENDER_LOG_FIELDS: Tuple[str, ...] = ("frame_index", "capture_timestamp", "preview_path", "sequence_filename", "size")

def _normalize_output_mode(mode: str) -> str:
    if mode not in OUTPUT_MODES:
        allowed = ", ".join(OUTPUT_MODES)
        raise VideoGenerationError(f"Unsupported output mode '{mode}'. Choose one of: {allowed}.")
    return mode


def _hex_to_rgb(value: str) -> Tuple[int, int, int]:
    stripped = value.lstrip("#")
    if len(stripped) == 3:
        stripped = "".join(ch * 2 for ch in stripped)
    if len(stripped) != 6:
        raise VideoGenerationError(f"Invalid color value '{value}'. Use hex notation like #RRGGBB.")
    try:
        r = int(stripped[0:2], 16)
        g = int(stripped[2:4], 16)
        b = int(stripped[4:6], 16)
    except ValueError as exc:
        raise VideoGenerationError(f"Invalid color value '{value}'. Use hex notation like #RRGGBB.") from exc
    return r, g, b


def _load_font(font_size: int):
    if ImageFont is None:
        raise VideoGenerationError("Overlay rendering requires Pillow; install pillow to enable overlays.")
    for candidate in _DEFAULT_FONT_CANDIDATES:
        try:
            return ImageFont.truetype(candidate, font_size)
        except (OSError, IOError):
            continue
    return ImageFont.load_default()


def _format_timestamp(value: Any) -> Optional[str]:
    if not value:
        return None
    if isinstance(value, datetime.datetime):
        dt_obj = value
    else:
        text = str(value)
        try:
            if text.endswith("Z"):
                text = text[:-1] + "+00:00"
            dt_obj = datetime.datetime.fromisoformat(text)
        except ValueError:
            return str(value)
    dt_obj = dt_obj.astimezone(datetime.timezone.utc)
    return dt_obj.strftime("%Y-%m-%d %H:%M:%S UTC")


def _build_overlay_lines(project_id: str, record: Dict[str, Any]) -> List[str]:
    lines: List[str] = []
    if project_id:
        lines.append(project_id)
    capture_line = _format_timestamp(record.get("capture_timestamp"))
    if capture_line:
        lines.append(capture_line)
    metadata = record.get("metadata") or {}
    context = record.get("context") or {}
    exif = metadata.get("exif") or {}
    weather = context.get("weather") or {}
    temperature = weather.get("temperature_c")
    humidity = weather.get("humidity_percent")
    weather_code = record.get("weather_code") or weather.get("weather_code")
    if weather_code is not None:
        lines.append(f"Weather code: {weather_code}")
    if temperature is not None:
        lines.append(f"Temp: {temperature:.1f} °C")
    if humidity is not None:
        lines.append(f"Humidity: {humidity:.0f}%")
    exposure_time = exif.get("ExposureTime")
    if exposure_time:
        lines.append(f"Exposure: {exposure_time}")
    iso = exif.get("ISO") or record.get("iso")
    if iso:
        lines.append(f"ISO: {iso}")
    return lines or [project_id or "Harvester"]


def _render_overlay_frame(
    source: Path,
    destination: Path,
    overlay: OverlayOptions,
    project_id: str,
    record: Dict[str, Any],
) -> None:
    if Image is None or ImageDraw is None or ImageFont is None:
        raise VideoGenerationError("Overlay rendering requires Pillow; install pillow to enable overlays.")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with Image.open(source) as base_image:
        base = base_image.convert("RGBA")
        overlay_layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
        draw = ImageDraw.Draw(overlay_layer)
        font = _load_font(max(overlay.font_size, 10))
        lines = _build_overlay_lines(project_id, record)
        text = "\n".join(lines)
        margin = int(overlay.font_size * 0.6)
        try:
            bbox = draw.multiline_textbbox((0, 0), text, font=font, spacing=int(overlay.font_size * 0.4))
        except AttributeError:
            width, height = draw.multiline_textsize(text, font=font, spacing=int(overlay.font_size * 0.4))
            bbox = (0, 0, width, height)
        text_width = bbox[2] - bbox[0]
        text_height = bbox[3] - bbox[1]
        x = margin
        y = base.height - text_height - margin
        if y < margin:
            y = margin
        bg_opacity = max(0.0, min(1.0, overlay.background_opacity))
        if bg_opacity > 0:
            r, g, b = _hex_to_rgb(overlay.background_color)
            bg_alpha = int(bg_opacity * 255)
            draw.rectangle(
                [(x - margin // 2, y - margin // 2), (x + text_width + margin // 2, y + text_height + margin // 2)],
                fill=(r, g, b, bg_alpha),
            )
        r_text, g_text, b_text = _hex_to_rgb(overlay.text_color)
        draw.multiline_text(
            (x, y),
            text,
            fill=(r_text, g_text, b_text, 255),
            font=font,
            spacing=int(overlay.font_size * 0.4),
        )
        combined = Image.alpha_composite(base, overlay_layer)
        format_hint = base_image.format or destination.suffix.lstrip(".").upper() or "JPEG"
        if format_hint.upper() in {"JPG", "JPEG"}:
            combined.convert("RGB").save(destination, quality=95)
        else:
            combined.save(destination)


def _relative_path(path: Path, base: Path) -> str:
    try:
        return str(path.relative_to(base))
    except ValueError:
        return str(path)


def _write_render_log_file(path: Path, rows: List[Dict[str, Any]]) -> None:
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=RENDER_LOG_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow(row)


def _write_render_log(
    project_dir: Path,
    temp_dir: Path,
    project_id: str,
    size: str,
    rows: List[Dict[str, Any]],
) -> Tuple[Path, bool]:
    timestamp = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    filename = f"{project_id}_{size}_{timestamp}.csv"
    primary_dir = project_dir / "70QRY" / "render_logs"
    try:
        primary_dir.mkdir(parents=True, exist_ok=True)
        primary_path = primary_dir / filename
        _write_render_log_file(primary_path, rows)
        return primary_path, True
    except OSError as exc:
        LOGGER.warning("Unable to persist render log under %s: %s", primary_dir, exc)
        fallback_dir = temp_dir / "logs"
        fallback_dir.mkdir(parents=True, exist_ok=True)
        fallback_path = fallback_dir / filename
        _write_render_log_file(fallback_path, rows)
        return fallback_path, False


def _coerce_overlay_options(config: Optional[Any]) -> OverlayOptions:
    if isinstance(config, OverlayOptions):
        return config
    if config is None:
        return OverlayOptions()
    if hasattr(config, "model_dump"):
        payload = config.model_dump()
    elif isinstance(config, dict):
        payload = dict(config)
    else:
        payload = {
            attr: getattr(config, attr)
            for attr in ("enabled", "font_size", "text_color", "background_color", "background_opacity")
            if hasattr(config, attr)
        }
    return OverlayOptions(
        enabled=bool(payload.get("enabled", False)),
        font_size=int(payload.get("font_size", 20) or 20),
        text_color=payload.get("text_color", "#FFFFFF") or "#FFFFFF",
        background_color=payload.get("background_color", "#000000") or "#000000",
        background_opacity=float(payload.get("background_opacity", 0.0) or 0.0),
    )


def _compute_capture_subpath(capture_timestamp: Optional[Any]) -> List[str]:
    if not capture_timestamp:
        return []
    try:
        if isinstance(capture_timestamp, datetime.datetime):
            dt_obj = capture_timestamp
        else:
            capture_str = str(capture_timestamp)
            if capture_str.endswith("Z"):
                capture_str = capture_str[:-1] + "+00:00"
            dt_obj = datetime.datetime.fromisoformat(capture_str)
    except (ValueError, TypeError):
        return []
    dt_obj = dt_obj.astimezone(datetime.timezone.utc)
    year = f"{dt_obj.year:04d}"
    month = f"{dt_obj.month:02d}"
    day = f"{dt_obj.day:02d}"
    return [year, f"{year}-{month}-{day}"]


def _escape_ffmpeg_path(path: Path) -> str:
    # ffmpeg concat demuxer expects POSIX paths.
    posix = path.as_posix()
    return posix.replace("'", r"'\''")


def _build_preview_path(settings: PreviewSettings, project_id: str, size: str, record: Dict[str, Any]) -> Optional[Path]:
    metadata = record.get("metadata") or {}
    file_name = record.get("file_name") or metadata.get("exif", {}).get("FileName")
    if not file_name:
        return None

    path = settings.resolve_base_path(project_id)
    prefix_parts = settings.prefix_parts
    if prefix_parts:
        existing_parts = path.parts
        if len(existing_parts) >= len(prefix_parts) and list(existing_parts[-len(prefix_parts) :]) == list(prefix_parts):
            # Prefix already present on override path; do not duplicate
            pass
        else:
            for part in prefix_parts:
                path /= part
    path /= size
    for part in _compute_capture_subpath(record.get("capture_timestamp")):
        path /= part
    path /= file_name
    return path if path.is_file() else None


MIN_FPS = 1
MAX_FPS = 120


def _normalize_fps(fps: float) -> int:
    if fps <= 0:
        return 24
    rounded = int(round(fps))
    return max(MIN_FPS, min(MAX_FPS, rounded))


async def render_mpeg_video(
    db,
    project_id: str,
    size: str,
    filters: Optional[Dict[str, Any]] = None,
    fps: float = 12.0,
    batch_size: int = 750,
    overlay: Optional[Any] = None,
    output: str = "mpg",
) -> RenderResult:
    """Render media outputs for the specified project, returning a packaged result."""

    settings = PreviewSettings.from_env()
    if not settings.root.is_dir():
        raise VideoGenerationError(f"Preview root '{settings.root}' does not exist or is not accessible.")
    try:
        size = settings.validate_size(size)
    except ValueError as exc:
        raise VideoGenerationError(str(exc)) from exc

    output_mode = _normalize_output_mode(output)
    overlay_opts = _coerce_overlay_options(overlay)
    overlay_opts.background_opacity = max(0.0, min(1.0, overlay_opts.background_opacity))
    if overlay_opts.enabled and Image is None:
        raise VideoGenerationError("Overlay rendering requires Pillow; install pillow to enable overlays.")

    filter_kwargs = filters.copy() if filters else {}
    context = QueryContext(project_id=project_id, limit=batch_size, offset=0, **filter_kwargs)
    records = await fetch_all_records(db, context, batch_size=batch_size)
    if not records:
        raise VideoGenerationError("No records found for the specified project/filters.")

    project_dir = settings.resolve_base_path(project_id)
    temp_dir = Path(tempfile.mkdtemp(prefix="harvester_render_"))
    frames_dir: Optional[Path] = None
    if overlay_opts.enabled or output_mode in ("image_sequence", "both"):
        frames_dir = temp_dir / "frames"
        frames_dir.mkdir(parents=True, exist_ok=True)

    ffmpeg_paths: List[Path] = []
    sequence_files: List[Path] = []
    csv_rows: List[Dict[str, Any]] = []
    frame_count = 0

    sorted_records = sorted(records, key=lambda r: r.get("capture_timestamp") or "")
    for index, record in enumerate(sorted_records):
        preview_path = _build_preview_path(settings, project_id, size, record)
        if not preview_path:
            continue
        render_path = preview_path
        sequence_path: Optional[Path] = None
        sequence_filename = ""
        overlay_path: Optional[Path] = None
        suffix = preview_path.suffix.lower()
        if not suffix:
            suffix = ".jpg"
        if overlay_opts.enabled:
            if frames_dir is None:
                frames_dir = temp_dir / "frames"
                frames_dir.mkdir(parents=True, exist_ok=True)
            overlay_path = frames_dir / f"frame_{index:06d}{suffix}"
            await asyncio.to_thread(
                _render_overlay_frame,
                preview_path,
                overlay_path,
                overlay_opts,
                project_id,
                record,
            )
            render_path = overlay_path
        if output_mode in ("image_sequence", "both"):
            if overlay_path is not None:
                sequence_path = overlay_path
            else:
                if frames_dir is None:
                    frames_dir = temp_dir / "frames"
                    frames_dir.mkdir(parents=True, exist_ok=True)
                sequence_path = frames_dir / f"frame_{index:06d}{suffix}"
                await asyncio.to_thread(shutil.copy2, preview_path, sequence_path)
            sequence_files.append(sequence_path)
            sequence_filename = sequence_path.name
        elif overlay_path is not None:
            sequence_filename = overlay_path.name

        timestamp_str = _format_timestamp(record.get("capture_timestamp")) or ""
        csv_rows.append(
            {
                "frame_index": index,
                "capture_timestamp": timestamp_str,
                "preview_path": _relative_path(preview_path, project_dir),
                "sequence_filename": sequence_filename,
                "size": size,
            }
        )
        ffmpeg_paths.append(render_path)
        frame_count += 1

    if frame_count == 0:
        shutil.rmtree(temp_dir, ignore_errors=True)
        raise VideoGenerationError("No preview frames available for rendering.")

    log_path, log_persisted = _write_render_log(project_dir, temp_dir, project_id, size, csv_rows)
    timestamp = datetime.datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    download_stub = f"{project_id}_{size}_{timestamp}"

    list_path: Optional[Path] = None
    if output_mode in ("mpg", "both"):
        list_path = temp_dir / "frames.txt"
        with list_path.open("w", encoding="utf-8") as handle:
            for path in ffmpeg_paths:
                handle.write(f"file '{_escape_ffmpeg_path(path)}'\n")

    video_path: Optional[Path] = None
    if output_mode in ("mpg", "both"):
        video_path = temp_dir / f"{project_id}_{size}.mpg"
        try:
            await asyncio.to_thread(
                subprocess.run,
                [
                    settings.ffmpeg_path,
                    "-y",
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-r",
                    f"{_normalize_fps(fps)}",
                    "-i",
                    str(list_path),
                    "-c:v",
                    "mpeg1video",
                    "-qscale:v",
                    "4",
                    str(video_path),
                ],
                check=True,
            )
        except FileNotFoundError as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise VideoGenerationError(
                "ffmpeg executable not found. Set HARVESTER_FFMPEG_PATH or install ffmpeg."
            ) from exc
        except subprocess.CalledProcessError as exc:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise VideoGenerationError(f"ffmpeg failed with exit code {exc.returncode}") from exc

    if output_mode == "mpg":
        if video_path is None:
            shutil.rmtree(temp_dir, ignore_errors=True)
            raise VideoGenerationError("Failed to generate MPEG output.")
        return RenderResult(
            file_path=video_path,
            temp_dir=temp_dir,
            frame_count=frame_count,
            filename=f"{download_stub}.mpg",
            content_type="video/mpeg",
            log_path=log_path,
            output_mode=output_mode,
            log_persisted=log_persisted,
        )

    archive_path = temp_dir / f"{download_stub}.zip"
    with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.write(log_path, arcname=f"logs/{log_path.name}")
        for frame_file in sequence_files:
            if frame_file is None:
                continue
            archive.write(frame_file, arcname=f"frames/{frame_file.name}")
        if video_path is not None:
            archive.write(video_path, arcname=video_path.name)

    return RenderResult(
        file_path=archive_path,
        temp_dir=temp_dir,
        frame_count=frame_count,
        filename=archive_path.name,
        content_type="application/zip",
        log_path=log_path,
        output_mode=output_mode,
        log_persisted=log_persisted,
    )


async def gather_render_stats(
    db,
    project_id: str,
    filters: Optional[Dict[str, Any]] = None,
    batch_size: int = 750,
) -> RenderStats:
    settings = PreviewSettings.from_env()
    filters = filters or {}
    context = QueryContext(project_id=project_id, limit=batch_size, offset=0, **filters)
    records = await fetch_all_records(db, context, batch_size=batch_size)

    sizes = settings.sizes or ("0320",)
    size_details: Dict[str, SizeDetail] = {size: SizeDetail(frames=0, missing=0) for size in sizes}

    for record in records:
        for size in sizes:
            path = _build_preview_path(settings, project_id, size, record)
            if path and path.is_file():
                size_details[size].frames += 1
            else:
                size_details[size].missing += 1

    return RenderStats(project_id=project_id, total_records=len(records), size_details=size_details)
