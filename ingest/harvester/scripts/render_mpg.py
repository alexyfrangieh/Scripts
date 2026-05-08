#!/usr/bin/env python3
"""Render a simple MPEG video from Harvester preview images.

This utility reproduces the “full query” behaviour used by the web UI:

* Fetches every record for a project (optionally honouring a JSON filter file)
* Downloads the 320 px preview for each record in capture order
* Pipes the frames through ``ffmpeg`` to build an MPEG video

Example:
    python render_mpg.py --project 20MTA --server http://127.0.0.1:8000 --output 20MTA.mpg
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.parse
import urllib.request
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


DEFAULT_SERVER = "http://127.0.0.1:8000"
DEFAULT_SIZE = "0320"
DEFAULT_PREFIX = "20SCL"
DEFAULT_LIMIT = 750


class QueryError(RuntimeError):
    """Raised when the Harvester API returns an error."""


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Render an MPEG video from Harvester preview images.")
    parser.add_argument("--project", required=True, help="Project identifier (e.g. 20MTA).")
    parser.add_argument(
        "--server",
        default=DEFAULT_SERVER,
        help=f"Base server URL serving both the API and preview assets (default: {DEFAULT_SERVER}).",
    )
    parser.add_argument(
        "--api-base",
        help="Override the API base URL; defaults to <server>/api/v1.",
    )
    parser.add_argument(
        "--preview-base",
        help="Override the preview asset base URL; defaults to <server>/preview.",
    )
    parser.add_argument(
        "--preview-prefix",
        default=DEFAULT_PREFIX,
        help="Preview path prefix (mirrors ``preview-prefix`` meta tag in the UI).",
    )
    parser.add_argument(
        "--size",
        default=DEFAULT_SIZE,
        help=f"Preview size identifier to download (default: {DEFAULT_SIZE}).",
    )
    parser.add_argument(
        "--fps",
        type=float,
        default=12.0,
        help="Frames per second for the output video (default: 12).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=DEFAULT_LIMIT,
        help=f"Batch size for paginated API requests (default: {DEFAULT_LIMIT}).",
    )
    parser.add_argument(
        "--output",
        default="harvester_render.mpg",
        help="Output MPEG filename (default: harvester_render.mpg).",
    )
    parser.add_argument(
        "--filters",
        help="Optional path to a JSON file containing query filters (keys map to API parameters).",
    )
    parser.add_argument(
        "--ffmpeg",
        default="ffmpeg",
        help="ffmpeg executable to use (default: ffmpeg).",
    )
    parser.add_argument(
        "--keep-frames",
        action="store_true",
        help="Preserve downloaded frames on disk for inspection.",
    )
    return parser.parse_args(argv)


def build_api_urls(
    api_base: str,
    project_id: str,
    limit: int,
    filters: Optional[Dict[str, Any]] = None,
) -> Iterable[str]:
    safe_project = urllib.parse.quote(project_id, safe="")
    params = {"limit": limit, "offset": 0}
    if filters:
        for key, value in filters.items():
            if value is None:
                continue
            params[key] = value

    while True:
        query = urllib.parse.urlencode(params, doseq=True)
        url = f"{api_base}/projects/{safe_project}/images?{query}"
        yield url
        params["offset"] += limit


def request_json(url: str) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "HarvesterMPG/1.0"})
    try:
        with urllib.request.urlopen(req) as response:
            if response.status != 200:
                raise QueryError(f"Unexpected HTTP {response.status} for {url}")
            charset = response.headers.get_content_charset("utf-8")
            payload = response.read().decode(charset)
    except urllib.error.HTTPError as err:
        raise QueryError(f"HTTP error for {url}: {err}") from err
    except urllib.error.URLError as err:
        raise QueryError(f"Failed to reach {url}: {err}") from err
    try:
        return json.loads(payload)
    except json.JSONDecodeError as err:
        raise QueryError(f"Invalid JSON from {url}: {err}") from err


def parse_filters(path: Optional[str]) -> Optional[Dict[str, Any]]:
    if not path:
        return None
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError("Filter JSON must map parameter names to values.")
    return data


def compute_subpath(capture_ts: str) -> str:
    if not capture_ts:
        return ""
    try:
        if capture_ts.endswith("Z"):
            capture_dt = dt.datetime.fromisoformat(capture_ts.replace("Z", "+00:00"))
        else:
            capture_dt = dt.datetime.fromisoformat(capture_ts)
    except ValueError:
        return ""
    capture_dt = capture_dt.astimezone(dt.timezone.utc)
    year = capture_dt.year
    month = f"{capture_dt.month:02d}"
    day = f"{capture_dt.day:02d}"
    return f"{year}/{year}-{month}-{day}"


def join_url(*parts: str) -> str:
    cleaned: List[str] = []
    for index, part in enumerate(parts):
        if not part:
            continue
        segment = str(part)
        if index == 0:
            cleaned.append(segment.rstrip("/"))
        else:
            cleaned.append(segment.strip("/"))
    if not cleaned:
        return ""
    return "/".join(cleaned)


def build_preview_url(
    preview_base: str,
    project_id: str,
    prefix_parts: Sequence[str],
    size: str,
    record: Dict[str, Any],
) -> Optional[str]:
    metadata = record.get("metadata") or {}
    file_name = record.get("file_name") or metadata.get("exif", {}).get("FileName")
    if not file_name:
        return None
    subpath = compute_subpath(record.get("capture_timestamp"))
    segments: List[str] = [project_id]
    segments.extend(prefix_parts)
    segments.append(size)
    if subpath:
        segments.extend(subpath.split("/"))
    segments.append(file_name)
    return join_url(preview_base, *segments)


def fetch_all_records(
    api_base: str,
    project_id: str,
    limit: int,
    filters: Optional[Dict[str, Any]] = None,
) -> List[Dict[str, Any]]:
    records: List[Dict[str, Any]] = []
    total_expected: Optional[int] = None
    for url in build_api_urls(api_base, project_id, limit, filters):
        payload = request_json(url)
        batch = payload.get("data") or []
        records.extend(batch)
        count = len(batch)
        total_expected = payload.get("total") if payload.get("total") is not None else total_expected
        offset = payload.get("count", count)
        if count < limit:
            break
        if total_expected is not None and len(records) >= total_expected:
            break
        # Update offset for next loop (done in generator by query params)
    return records


def ensure_ffmpeg(ffmpeg_bin: str) -> None:
    try:
        subprocess.run([ffmpeg_bin, "-version"], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    except FileNotFoundError as err:
        raise RuntimeError("ffmpeg executable not found; please install ffmpeg or provide --ffmpeg path.") from err
    except subprocess.CalledProcessError as err:
        raise RuntimeError(f"ffmpeg failed to run: {err}") from err


def download_preview(url: str, destination: str) -> bool:
    req = urllib.request.Request(url, headers={"User-Agent": "HarvesterMPG/1.0"})
    try:
        with urllib.request.urlopen(req) as resp, open(destination, "wb") as handle:
            shutil.copyfileobj(resp, handle)
        return True
    except Exception as err:  # broad catch to continue sequence gracefully
        sys.stderr.write(f"[warn] Failed to download {url}: {err}\n")
        return False


def prepare_frames(
    records: List[Dict[str, Any]],
    preview_base: str,
    project_id: str,
    prefix_parts: Sequence[str],
    size: str,
    workdir: str,
) -> Tuple[List[str], List[str]]:
    sorted_records = sorted(records, key=lambda item: item.get("capture_timestamp") or "")
    frame_paths: List[str] = []
    skipped: List[str] = []
    for index, record in enumerate(sorted_records):
        preview_url = build_preview_url(preview_base, project_id, prefix_parts, size, record)
        if not preview_url:
            skipped.append(record.get("image_id") or f"idx-{index}")
            continue
        frame_path = os.path.join(workdir, f"frame_{index:05d}.jpg")
        if download_preview(preview_url, frame_path):
            frame_paths.append(frame_path)
        else:
            skipped.append(preview_url)
    return frame_paths, skipped


def render_mpeg(ffmpeg_bin: str, frame_pattern: str, fps: float, output_path: str) -> None:
    cmd = [
        ffmpeg_bin,
        "-y",
        "-framerate",
        f"{fps}",
        "-pattern_type",
        "glob",
        "-i",
        frame_pattern,
        "-c:v",
        "mpeg1video",
        "-qscale:v",
        "4",
        output_path,
    ]
    subprocess.run(cmd, check=True)


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    server = args.server.rstrip("/")
    api_base = args.api_base.rstrip("/") if args.api_base else f"{server}/api/v1"
    preview_base = args.preview_base.rstrip("/") if args.preview_base else f"{server}/preview"
    prefix_parts = [part for part in args.preview_prefix.split("/") if part]

    filters = parse_filters(args.filters)

    print(f"[info] Fetching records for project {args.project} ...")
    records = fetch_all_records(api_base, args.project, args.limit, filters)
    if not records:
        print("[warn] No records returned – aborting.")
        return 1
    print(f"[info] Retrieved {len(records)} records.")

    ensure_ffmpeg(args.ffmpeg)

    temp_dir = tempfile.mkdtemp(prefix="harvester_frames_")
    print(f"[info] Downloading {len(records)} preview frames (size {args.size}) ...")
    frames, skipped = prepare_frames(records, preview_base, args.project, prefix_parts, args.size, temp_dir)
    if not frames:
        print("[error] Failed to download any frames; nothing to render.")
        shutil.rmtree(temp_dir, ignore_errors=True)
        return 1
    if skipped:
        print(f"[warn] Skipped {len(skipped)} frames (missing preview).")

    pattern = os.path.join(temp_dir, "frame_*.jpg")
    print(f"[info] Rendering MPEG to {args.output} at {args.fps} fps ...")
    try:
        render_mpeg(args.ffmpeg, pattern, args.fps, args.output)
    except subprocess.CalledProcessError as err:
        print(f"[error] ffmpeg failed with return code {err.returncode}")
        if not args.keep_frames:
            shutil.rmtree(temp_dir, ignore_errors=True)
        return err.returncode or 1

    print(f"[info] MPEG write complete: {args.output}")
    print(f"[info] Frames stored in {temp_dir}")
    if not args.keep_frames:
        shutil.rmtree(temp_dir, ignore_errors=True)
        print("[info] Temporary frames removed.")
    else:
        print("[info] Temporary frames preserved (--keep-frames).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
