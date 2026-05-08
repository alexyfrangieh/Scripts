#!/usr/bin/env python3
"""CLI helper to import a source tree into a scaffold and run selected stages."""

from __future__ import annotations

import argparse
import json
import os
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

if __package__ in {None, ""}:
    PACKAGE_ROOT = Path(__file__).resolve().parent.parent.parent
    if str(PACKAGE_ROOT) not in sys.path:
        sys.path.insert(0, str(PACKAGE_ROOT))
    from ingest import scaffold as scaffold_mod
else:
    from .. import scaffold as scaffold_mod

INGEST_DIR = Path(__file__).resolve().parent.parent

PIPELINE_SCRIPTS: Dict[str, str] = {
    "hash": "hasher.py",
    "exif": "exif.py",
    "sht": "sht.py",
    "histo": "histo.py",
    "weather": "weather.py",
    "astro": "astro.py",
    "scale": "scaler.py",
}
SCAFFOLD_DIRS = tuple(root.name for root, _ in scaffold_mod.SCAFFOLD_LAYOUT)
JPEG_EXTENSIONS = {".jpg", ".jpeg"}
IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".tif", ".tiff", ".bmp"}
DUPLICATE_LOG_DIR = Path("90LOG")
RUN_LOG_NAME = "pipeline_import.log"
RUN_LOG_PATH: Optional[Path] = None
SESSION_ERROR_LOG_PATH: Optional[Path] = None


def parse_args(argv: Sequence[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True, help="Path to raw assets (SRC-compliant directory)")
    parser.add_argument(
        "--destination",
        type=Path,
        required=True,
        help="Target project root that should contain the ingest scaffold",
    )
    parser.add_argument(
        "--project-selection",
        choices=("existing", "new"),
        required=True,
        help="Require explicit project selection: use existing scaffold or create a new project scaffold first.",
    )
    parser.add_argument(
        "--step",
        dest="steps",
        action="append",
        choices=tuple(PIPELINE_SCRIPTS),
        help="Specific pipeline step to run (repeatable, defaults to all)",
    )
    parser.add_argument(
        "--import-mode",
        choices=("link", "copy", "skip"),
        default="link",
        help="How to populate destination/10SRC from source (default: link)",
    )
    parser.add_argument(
        "--copy-policy",
        choices=("incremental", "strict"),
        default="incremental",
        help=(
            "Policy for --import-mode copy. 'incremental' copies new files and handles existing names "
            "using --existing-file-policy; "
            "'strict' requires an empty 10SRC and performs a one-shot seed copy."
        ),
    )
    parser.add_argument(
        "--existing-file-policy",
        choices=("skip", "update"),
        default="skip",
        help=(
            "How incremental copy handles destination files that already exist. "
            "'skip' leaves existing files in place and marks them as duplicates (default); "
            "'update' keeps legacy behavior (copy when size/mtime differ)."
        ),
    )
    parser.add_argument(
        "--stage-check",
        choices=("off", "quick", "strict"),
        default="quick",
        help=(
            "Post-stage verification level: "
            "'quick' checks expected output roots are populated; "
            "'strict' additionally enforces source/output count parity for hash and exif; "
            "'off' disables post-stage checks."
        ),
    )
    parser.add_argument(
        "--stage-retries",
        type=int,
        default=1,
        help=(
            "Retries per pipeline stage when command/check fails (default: 1). "
            "After retries are exhausted, the stage is skipped and captured in a session error log."
        ),
    )
    parser.add_argument(
        "--stage-retry-delay",
        type=float,
        default=3.0,
        help="Seconds to wait before retrying a failed stage (default: 3.0).",
    )
    parser.add_argument(
        "--coordinates-lat",
        type=float,
        help="Default latitude for new project coordinates.json (blank keeps scaffold template defaults).",
    )
    parser.add_argument(
        "--coordinates-lon",
        type=float,
        help="Default longitude for new project coordinates.json (blank keeps scaffold template defaults).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Describe actions without modifying the filesystem or running stages",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print additional progress details",
    )
    return parser.parse_args(argv)


def _append_run_log(message: str) -> None:
    if RUN_LOG_PATH is None:
        return
    RUN_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with RUN_LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(f"{datetime.now().isoformat(timespec='seconds')} {message}\n")


def _append_session_error_log(message: str) -> None:
    if SESSION_ERROR_LOG_PATH is None:
        return
    SESSION_ERROR_LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
    with SESSION_ERROR_LOG_PATH.open("a", encoding="utf-8") as handle:
        handle.write(message + "\n")


def emit(message: str, *, err: bool = False) -> None:
    print(message, file=sys.stderr if err else sys.stdout)
    _append_run_log(message)


def configure_run_log(destination: Path) -> None:
    global RUN_LOG_PATH, SESSION_ERROR_LOG_PATH
    RUN_LOG_PATH = destination / "90LOG" / RUN_LOG_NAME
    session_tag = datetime.now().strftime("%Y%m%d_%H%M%S")
    SESSION_ERROR_LOG_PATH = destination / "90LOG" / f"pipeline_stage_errors_{session_tag}.log"
    _append_run_log(f"# pipeline_import start destination={destination}")


def build_stage_cmd(name: str, project_root: Path) -> List[str]:
    script = PIPELINE_SCRIPTS[name]
    return [sys.executable, str(INGEST_DIR / script), "--project-root", str(project_root)]


def format_cmd(cmd: Sequence[str]) -> str:
    return " ".join(shlex.quote(part) for part in cmd)


def append_stage_failure_entry(
    *,
    stage: str,
    project_root: Path,
    attempts: int,
    max_attempts: int,
    error: str,
) -> None:
    if SESSION_ERROR_LOG_PATH is None:
        return
    first_write = not SESSION_ERROR_LOG_PATH.exists()
    timestamp = datetime.now().isoformat(timespec="seconds")
    retry_cmd = format_cmd(build_stage_cmd(stage, project_root))
    if first_write:
        _append_session_error_log(f"# pipeline stage failures session {timestamp}")
        _append_session_error_log(f"project_root={project_root}")
        _append_session_error_log("")
    _append_session_error_log(f"[{timestamp}] stage={stage} status=failed")
    _append_session_error_log(f"attempts={attempts}/{max_attempts}")
    _append_session_error_log(f"error={error}")
    _append_session_error_log(f"manual_retry={retry_cmd}")
    _append_session_error_log("")


def log(message: str, *, verbose: bool) -> None:
    _append_run_log(message)
    if verbose:
        print(message)


def ensure_directory(path: Path, *, dry_run: bool, verbose: bool) -> None:
    if path.exists():
        if not path.is_dir():
            raise RuntimeError(f"Path exists and is not a directory: {path}")
        log(f"[ok] {path}", verbose=verbose)
        return
    log(f"[create] {path}", verbose=True)
    if dry_run:
        return
    path.mkdir(parents=True, exist_ok=True)


def project_has_scaffold(project_root: Path) -> bool:
    if not project_root.exists() or not project_root.is_dir():
        return False
    return all((project_root / root_name).is_dir() for root_name in SCAFFOLD_DIRS)


def coordinates_payload(lat_lon: Optional[Tuple[float, float]]) -> str:
    if lat_lon is None:
        text = scaffold_mod.COORDINATES_TEMPLATE
        return text if text.endswith("\n") else f"{text}\n"
    lat, lon = lat_lon
    payload = {
        "default": {
            "latitude": float(lat),
            "longitude": float(lon),
        },
        "locations": {},
    }
    return json.dumps(payload, indent=2) + "\n"


def ensure_scaffold(
    project_root: Path,
    *,
    import_mode: str,
    dry_run: bool,
    verbose: bool,
    coordinates_text: str,
) -> None:
    for root, children in scaffold_mod.SCAFFOLD_LAYOUT:
        if import_mode == "link" and root.name == "10SRC":
            continue
        ensure_directory(project_root / root, dry_run=dry_run, verbose=verbose)
        for child in children:
            ensure_directory(project_root / root / child, dry_run=dry_run, verbose=verbose)

    coord_file = project_root / "99CFG" / "coordinates.json"
    if coord_file.exists():
        return
    log(f"[create] {coord_file}", verbose=True)
    if dry_run:
        return
    coord_file.write_text(coordinates_text)


def normalize_jpeg_relative_path(rel_path: Path) -> Path:
    suffix = rel_path.suffix
    if suffix and suffix.lower() in JPEG_EXTENSIONS and suffix != suffix.lower():
        return rel_path.with_suffix(suffix.lower())
    return rel_path


def dated_duplicate_log_path(dest_root: Path) -> Path:
    return dest_root / DUPLICATE_LOG_DIR / f"{datetime.now().strftime('%y%m%d')}_dupli.txt"


def count_source_images(project_root: Path) -> int:
    src_root = project_root / "10SRC"
    if not src_root.is_dir():
        return 0
    return sum(
        1
        for path in src_root.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )


def count_json_files(root: Path) -> int:
    if not root.is_dir():
        return 0
    return sum(1 for _ in root.rglob("*.json"))


def count_scaled_images(scale_root: Path) -> int:
    if not scale_root.is_dir():
        return 0
    return sum(
        1
        for path in scale_root.rglob("*")
        if path.is_file() and path.suffix.lower() in IMAGE_EXTENSIONS
    )


def check_stage_outputs(stage: str, project_root: Path, *, mode: str) -> Tuple[bool, str]:
    if mode == "off":
        return True, "post-stage check disabled"

    source_count = count_source_images(project_root)
    if source_count == 0:
        return True, "no source images; check skipped"

    if stage == "hash":
        out_count = count_json_files(project_root / "30MTA" / "00hash")
        if mode == "strict" and out_count != source_count:
            return False, f"hash parity failed: source={source_count} output={out_count}"
        if out_count == 0:
            return False, "hash output empty"
        return True, f"hash check ok: source={source_count} output={out_count}"

    if stage == "exif":
        out_count = count_json_files(project_root / "30MTA" / "10exif")
        if mode == "strict" and out_count != source_count:
            return False, f"exif parity failed: source={source_count} output={out_count}"
        if out_count == 0:
            return False, "exif output empty"
        return True, f"exif check ok: source={source_count} output={out_count}"

    if stage == "histo":
        out_count = count_json_files(project_root / "30MTA" / "20histo")
        if out_count == 0:
            return False, "histo output empty"
        return True, f"histo check ok: source={source_count} output={out_count}"

    if stage == "sht":
        out_count = count_json_files(project_root / "30MTA" / "32sht")
        if out_count == 0:
            return False, "sht output empty"
        return True, f"sht check ok: source={source_count} output={out_count}"

    if stage == "weather":
        out_count = count_json_files(project_root / "30MTA" / "30weather")
        if out_count == 0:
            return False, "weather output empty"
        return True, f"weather check ok: source={source_count} output={out_count}"

    if stage == "astro":
        out_count = count_json_files(project_root / "30MTA" / "40astro")
        if out_count == 0:
            return False, "astro output empty"
        return True, f"astro check ok: source={source_count} output={out_count}"

    if stage == "scale":
        out_count = count_scaled_images(project_root / "20SCL")
        if out_count == 0:
            return False, "scale output empty"
        return True, f"scale check ok: source={source_count} scaled_files={out_count}"

    return True, f"no post-stage check for stage={stage}"


def copy_source_with_policy(
    source: Path,
    destination: Path,
    *,
    dry_run: bool,
    verbose: bool,
    incremental: bool,
    existing_file_policy: str,
    duplicate_log_path: Optional[Path],
) -> Tuple[int, int, int, int]:
    copied_new = 0
    updated = 0
    skipped = 0
    duplicate_skipped = 0
    duplicate_lines: List[str] = []
    dest_map: Dict[Path, Path] = {}

    for src_item in source.rglob("*"):
        rel = src_item.relative_to(source)
        if src_item.is_dir():
            dst_item = destination / rel
            if not dst_item.exists():
                log(f"[mkdir] {dst_item}", verbose=verbose)
                if not dry_run:
                    dst_item.mkdir(parents=True, exist_ok=True)
            continue
        if not src_item.is_file():
            continue

        normalized_rel = normalize_jpeg_relative_path(rel)
        dst_item = destination / normalized_rel
        previous = dest_map.get(dst_item)
        if previous is not None and previous != src_item:
            raise RuntimeError(
                "Case-normalized destination collision: "
                f"{previous} and {src_item} both map to {dst_item}"
            )
        dest_map[dst_item] = src_item

        if normalized_rel != rel:
            log(f"[normalize-ext] {rel} -> {normalized_rel}", verbose=verbose)

        if incremental:
            if dst_item.exists():
                if not dst_item.is_file():
                    raise RuntimeError(f"Destination path conflicts with source file: {dst_item}")
                if existing_file_policy == "skip":
                    skipped += 1
                    duplicate_skipped += 1
                    duplicate_lines.append(
                        f"{src_item}\t{normalized_rel.as_posix()}\tdestination filename already exists"
                    )
                    log(f"[duplicate-skip] {src_item} -> {dst_item}", verbose=True)
                    continue
                src_stat = src_item.stat()
                dst_stat = dst_item.stat()
                unchanged = (
                    src_stat.st_size == dst_stat.st_size
                    and int(src_stat.st_mtime) == int(dst_stat.st_mtime)
                )
                if unchanged:
                    skipped += 1
                    continue
                updated += 1
                action = "update"
            else:
                copied_new += 1
                action = "copy"
        else:
            if dst_item.exists():
                raise RuntimeError(
                    f"Destination file already exists under strict copy policy: {dst_item}"
                )
            copied_new += 1
            action = "copy"

        log(f"[{action}] {src_item} -> {dst_item}", verbose=verbose)
        if dry_run:
            continue
        dst_item.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(src_item, dst_item)

    if duplicate_lines and duplicate_log_path is not None and not dry_run:
        duplicate_log_path.parent.mkdir(parents=True, exist_ok=True)
        with duplicate_log_path.open("a", encoding="utf-8") as handle:
            handle.write(
                f"# {datetime.now().isoformat(timespec='seconds')} "
                f"source={source} destination={destination}\n"
            )
            for line in duplicate_lines:
                handle.write(line + "\n")

    return copied_new, updated, skipped, duplicate_skipped


def prepare_source(
    source: Path,
    dest_root: Path,
    *,
    mode: str,
    copy_policy: str,
    existing_file_policy: str,
    dry_run: bool,
    verbose: bool,
) -> Path:
    source = source.expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Source path does not exist: {source}")
    if not source.is_dir():
        raise RuntimeError(f"Source must be a directory: {source}")
    dest_src = dest_root / "10SRC"
    if mode == "skip":
        if not dest_src.exists():
            raise RuntimeError(f"Destination 10SRC missing: {dest_src}")
        return dest_src

    if mode == "link":
        if dest_src.exists():
            if dest_src.is_symlink() and dest_src.resolve() == source:
                log(f"[link-ok] {dest_src} -> {source}", verbose=verbose)
                return dest_src
            if dest_src.resolve() == source:
                log(f"[share] destination 10SRC already points at source", verbose=verbose)
                return dest_src
            if dest_src.is_dir() and not any(dest_src.iterdir()):
                log(f"[replace-empty] removing empty {dest_src} before linking", verbose=True)
                if not dry_run:
                    dest_src.rmdir()
            else:
                raise RuntimeError(f"Destination 10SRC already exists: {dest_src}")
        log(f"[link] {dest_src} -> {source}", verbose=True)
        if dry_run:
            return dest_src
        dest_src.parent.mkdir(parents=True, exist_ok=True)
        os.symlink(source, dest_src, target_is_directory=True)
        return dest_src

    if mode == "copy":
        if copy_policy not in {"incremental", "strict"}:
            raise ValueError(f"Unknown copy policy: {copy_policy}")
        if not dest_src.exists():
            log(f"[create] {dest_src}", verbose=True)
            if not dry_run:
                dest_src.mkdir(parents=True, exist_ok=True)
        elif not dest_src.is_dir():
            raise RuntimeError(f"Destination 10SRC exists and is not a directory: {dest_src}")

        incremental = copy_policy == "incremental"
        if not incremental:
            if dest_src.exists() and any(dest_src.iterdir()):
                raise RuntimeError(
                    f"Destination 10SRC already populated under strict copy policy: {dest_src}"
                )
        if incremental:
            log(f"[copy-incremental] source={source} destination={dest_src}", verbose=True)
        else:
            log(f"[copy-seed] source={source} destination={dest_src}", verbose=True)

        duplicate_log_path = dated_duplicate_log_path(dest_root)
        copied_new, updated, skipped, duplicate_skipped = copy_source_with_policy(
            source,
            dest_src,
            dry_run=dry_run,
            verbose=verbose,
            incremental=incremental,
            existing_file_policy=existing_file_policy,
            duplicate_log_path=duplicate_log_path,
        )
        if incremental:
            log(
                f"[copy-incremental] new={copied_new} updated={updated} "
                f"skipped={skipped} duplicates={duplicate_skipped}",
                verbose=True,
            )
            if duplicate_skipped and not dry_run:
                log(f"[copy-incremental] duplicate log: {duplicate_log_path}", verbose=True)
        else:
            log(f"[copy-strict] copied={copied_new}", verbose=True)
        return dest_src

    raise ValueError(f"Unknown import mode: {mode}")


def run_stage(name: str, project_root: Path, *, dry_run: bool) -> None:
    cmd = build_stage_cmd(name, project_root)
    emit(f"==> {name} ({format_cmd(cmd)})")
    if dry_run:
        return
    result = subprocess.run(cmd, check=False)
    if result.returncode != 0:
        raise RuntimeError(f"{name} failed with exit code {result.returncode}")


def run_stage_with_retry(
    name: str,
    project_root: Path,
    *,
    dry_run: bool,
    check_mode: str,
    retries: int,
    retry_delay: float,
    verbose: bool,
) -> Tuple[bool, int, int, str]:
    max_attempts = max(1, retries + 1)
    delay = max(0.0, retry_delay)
    for attempt in range(1, max_attempts + 1):
        try:
            run_stage(name, project_root, dry_run=dry_run)
            if not dry_run:
                ok, detail = check_stage_outputs(name, project_root, mode=check_mode)
                if ok:
                    log(f"[check-ok] {name}: {detail}", verbose=verbose)
                else:
                    raise RuntimeError(f"{name} post-check failed: {detail}")
            if dry_run:
                return True, attempt, max_attempts, "dry-run"
            return True, attempt, max_attempts, "ok"
        except RuntimeError as exc:
            if attempt >= max_attempts:
                return False, attempt, max_attempts, str(exc)
            emit(
                f"warning: stage {name} attempt {attempt}/{max_attempts} failed: {exc}; "
                f"retrying in {delay:.1f}s",
                err=True,
            )
            if delay > 0:
                time.sleep(delay)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    source = args.source
    destination = args.destination.expanduser().resolve()
    configure_run_log(destination)
    steps: Iterable[str] = args.steps or PIPELINE_SCRIPTS.keys()
    project_selection = args.project_selection

    lat = args.coordinates_lat
    lon = args.coordinates_lon
    if (lat is None) ^ (lon is None):
        emit("error: provide both --coordinates-lat and --coordinates-lon, or leave both blank", err=True)
        return 1
    coordinates_text = coordinates_payload((lat, lon) if lat is not None and lon is not None else None)

    if project_selection == "existing":
        if not destination.exists():
            emit(f"error: existing project root not found: {destination}", err=True)
            return 1
        if not destination.is_dir():
            emit(f"error: existing project root is not a directory: {destination}", err=True)
            return 1
        if not project_has_scaffold(destination):
            emit(
                f"error: destination is not a scaffolded project; use --project-selection new: {destination}",
                err=True,
            )
            return 1
    elif project_selection == "new":
        if destination.exists() and not destination.is_dir():
            emit(f"error: destination exists and is not a directory: {destination}", err=True)
            return 1
        if destination.exists() and project_has_scaffold(destination):
            emit(
                f"error: destination already scaffolded; select existing instead: {destination}",
                err=True,
            )
            return 1
        if args.import_mode == "skip":
            emit("error: --import-mode skip is invalid for --project-selection new", err=True)
            return 1

    try:
        if project_selection == "new":
            ensure_scaffold(
                destination,
                import_mode=args.import_mode,
                dry_run=args.dry_run,
                verbose=args.verbose,
                coordinates_text=coordinates_text,
            )
        else:
            log(f"[existing] using scaffold at {destination}", verbose=True)
        prepare_source(
            source,
            destination,
            mode=args.import_mode,
            copy_policy=args.copy_policy,
            existing_file_policy=args.existing_file_policy,
            dry_run=args.dry_run,
            verbose=args.verbose,
        )

        stage_failures: List[Tuple[str, int, int, str]] = []
        for step in steps:
            ok, attempts, max_attempts, detail = run_stage_with_retry(
                step,
                destination,
                dry_run=args.dry_run,
                check_mode=args.stage_check,
                retries=max(0, args.stage_retries),
                retry_delay=args.stage_retry_delay,
                verbose=args.verbose,
            )
            if not ok:
                stage_failures.append((step, attempts, max_attempts, detail))
                append_stage_failure_entry(
                    stage=step,
                    project_root=destination,
                    attempts=attempts,
                    max_attempts=max_attempts,
                    error=detail,
                )
                emit(
                    f"warning: stage {step} skipped after {attempts}/{max_attempts} failed attempt(s): {detail}",
                    err=True,
                )

        if stage_failures:
            emit(
                f"warning: pipeline finished with {len(stage_failures)} skipped stage(s); "
                f"manual retry log: {SESSION_ERROR_LOG_PATH}",
                err=True,
            )
        else:
            log("[summary] all selected stages completed successfully", verbose=True)
    except (FileNotFoundError, RuntimeError, ValueError) as exc:
        emit(f"error: {exc}", err=True)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
