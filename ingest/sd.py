#!/usr/bin/env python3
"""Monitor removable SD cards and optionally ingest detected media."""
from __future__ import annotations

import argparse
import json
import platform
import plistlib
import shutil
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, Iterable, Iterator, List, Optional, Sequence, Tuple

from sd_import import run_import as run_sd_import
from sd_import import setup_logging as setup_sd_import_logging

if __package__ in {None, ""}:
    import scaffold as scaffold_mod
else:
    from . import scaffold as scaffold_mod


IMAGE_EXTENSIONS = {
    ".arw",
    ".cr2",
    ".cr3",
    ".dng",
    ".erf",
    ".heic",
    ".jpeg",
    ".jpg",
    ".nef",
    ".orf",
    ".pef",
    ".png",
    ".raf",
    ".raw",
    ".rw2",
    ".sr2",
    ".tif",
    ".tiff",
}


SIZE_LIMIT_BYTES = 128 * 1024 ** 3  # 128 GiB ceiling for SD cards
ALLOWED_FS_TYPES = {
    "vfat",
    "msdos",
    "msdosfs",
    "fat",
    "fat16",
    "fat32",
    "exfat",
    "ntfs",
    "fuseblk",
}


@dataclass(frozen=True)
class MountInfo:
    name: str
    mountpoint: Path
    removable: bool
    fs_type: Optional[str]
    transport: Optional[str]
    label: Optional[str]
    size_bytes: Optional[int]


class SDWatcherError(RuntimeError):
    """Raised when the SD watcher encounters unrecoverable problems."""


DESTRUCTIVE_ACTIONS = {"clear", "format"}
SAFE_MOUNT_ROOTS = ("/media", "/run/media", "/mnt", "/Volumes")
SCAFFOLD_DIRS = tuple(root.name for root, _ in scaffold_mod.SCAFFOLD_LAYOUT)


def parse_args(argv: Optional[Sequence[str]] = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Detect mounted SD-like media and optionally run ingest import on detection."
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=2.0,
        help="Polling interval in seconds (default: 2).",
    )
    parser.add_argument(
        "--include-existing",
        action="store_true",
        help="Evaluate already-mounted removable media on startup as detections.",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Exit after reporting the first matching SD card.",
    )
    parser.add_argument(
        "--sample-limit",
        type=int,
        default=500,
        help="Maximum entries to scan when inspecting a card (default: 500).",
    )
    parser.add_argument(
        "--select",
        action="store_true",
        help="Interactively choose a detected SD card and display its details.",
    )
    parser.add_argument(
        "--ingest",
        "--ingest-destination",
        dest="ingest_destination",
        type=Path,
        metavar="PROJECT_ROOT",
        help="If provided, ingest detected media into PROJECT_ROOT/10SRC using EXIF CreateDate routing.",
    )
    parser.add_argument(
        "--project-selection",
        choices=("existing", "new"),
        help="Required with --ingest. Choose existing scaffold or scaffold a new project first.",
    )
    parser.add_argument(
        "--project-coordinates-lat",
        type=float,
        help="Latitude for new project coordinates.json (omit with --project-coordinates-lon to keep template defaults).",
    )
    parser.add_argument(
        "--project-coordinates-lon",
        type=float,
        help="Longitude for new project coordinates.json (omit with --project-coordinates-lat to keep template defaults).",
    )
    parser.add_argument(
        "--ingest-extensions",
        default="jpg,jpeg",
        help="Comma-separated extensions for ingest mode (default: jpg,jpeg).",
    )
    parser.add_argument(
        "--ingest-file-list-mode",
        choices=("new", "append", "overwrite"),
        default="overwrite",
        help="File-list mode for ingest output (default: overwrite).",
    )
    parser.add_argument(
        "--ingest-file-list-name",
        default="file_list.txt",
        help="File-list name for append/overwrite ingest modes (default: file_list.txt).",
    )
    parser.add_argument(
        "--ingest-rename-mode",
        choices=("keep", "exif-datetime", "exif-camera-counter"),
        default="keep",
        help="Filename strategy forwarded to sd_import (default: keep).",
    )
    parser.add_argument(
        "--ingest-preview-renames",
        action="store_true",
        help="Forward rename preview printing to sd_import before copy.",
    )
    parser.add_argument(
        "--ingest-preview-only",
        action="store_true",
        help="Forward preview-only mode to sd_import (no copy).",
    )
    parser.add_argument(
        "--ingest-preview-limit",
        type=int,
        default=30,
        help="Forward preview row limit to sd_import (default: 30).",
    )
    parser.add_argument(
        "--ingest-verify-strict",
        action="store_true",
        help="Strictly verify imported files against card (size+SHA256) before success.",
    )
    parser.add_argument(
        "--ingest-preflight-decode",
        action="store_true",
        help="Run decode preflight on source media before import copy starts.",
    )
    parser.add_argument(
        "--ingest-dry-run",
        action="store_true",
        help="Preview ingest copy actions without writing files.",
    )
    parser.add_argument(
        "--ingest-verbose",
        action="store_true",
        help="Enable verbose logging for the ingest stage.",
    )
    parser.add_argument(
        "--post-action",
        choices=("none", "clear", "format"),
        default="none",
        help="Optional action on source media after successful ingest+verification.",
    )
    parser.add_argument(
        "--post-format-fstype",
        choices=("exfat", "vfat"),
        default="exfat",
        help="Filesystem type when --post-action format (default: exfat).",
    )
    parser.add_argument(
        "--post-format-label",
        default="SDCARD",
        help="Volume label when --post-action format (default: SDCARD).",
    )
    parser.add_argument(
        "--confirm-media-action",
        default="",
        help=(
            "Required for --post-action clear/format. Must match '<action>:<mountpoint>' "
            "(example: clear:/media/user/CARD)."
        ),
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def ensure_lsblk_available() -> None:
    if not shutil.which("lsblk"):
        raise SDWatcherError("lsblk not found in PATH; required for device discovery on Linux")


def read_lsblk() -> Dict:
    try:
        result = subprocess.run(
            [
                "lsblk",
                "--bytes",
                "--json",
                "-o",
                "NAME,TYPE,MOUNTPOINTS,MOUNTPOINT,RM,FSTYPE,LABEL,TRAN,SIZE",
            ],
            check=True,
            capture_output=True,
            text=True,
        )
    except subprocess.CalledProcessError as exc:  # noqa: BLE001
        raise SDWatcherError(f"lsblk invocation failed: {exc}") from exc

    try:
        payload = json.loads(result.stdout)
    except json.JSONDecodeError as exc:  # noqa: BLE001
        raise SDWatcherError("Failed to parse lsblk output as JSON") from exc
    return payload


def gather_mounts(blockdevices: Iterable[Dict], *, parent: Optional[MountInfo] = None) -> Iterator[MountInfo]:
    for entry in blockdevices:
        name = entry.get("name", "")
        mountpoints = entry.get("mountpoints") or []
        mountpoint = entry.get("mountpoint")
        if mountpoint and mountpoint not in mountpoints:
            mountpoints = list(mountpoints) + [mountpoint]

        removable = bool(entry.get("rm", parent.removable if parent else False))
        transport = entry.get("tran") or (parent.transport if parent else None)
        fs_type = entry.get("fstype") or (parent.fs_type if parent else None)
        label = entry.get("label") or (parent.label if parent else None)
        size_field = entry.get("size")
        try:
            size_bytes = int(size_field)
        except (TypeError, ValueError):
            size_bytes = parent.size_bytes if parent else None

        for mp in mountpoints:
            if not mp:
                continue
            yield MountInfo(
                name=name,
                mountpoint=Path(mp),
                removable=removable,
                fs_type=fs_type,
                transport=transport,
                label=label,
                size_bytes=size_bytes,
            )

        children = entry.get("children") or []
        if children:
            inherited = MountInfo(
                name=name,
                mountpoint=Path(mountpoints[0]) if mountpoints else Path("/"),
                removable=removable,
                fs_type=fs_type,
                transport=transport,
                label=label,
                size_bytes=size_bytes,
            )
            yield from gather_mounts(children, parent=inherited)


def enumerate_linux_mounts() -> List[MountInfo]:
    ensure_lsblk_available()
    snapshot = read_lsblk()
    return list(gather_mounts(snapshot.get("blockdevices", [])))


def enumerate_diskutil_mounts() -> List[MountInfo]:
    if not shutil.which("diskutil"):
        raise SDWatcherError("diskutil not found in PATH; required for device discovery on macOS")

    try:
        result = subprocess.run(
            ["diskutil", "list", "-plist"],
            check=True,
            capture_output=True,
        )
    except subprocess.CalledProcessError as exc:  # noqa: BLE001
        raise SDWatcherError(f"diskutil invocation failed: {exc}") from exc

    try:
        payload = plistlib.loads(result.stdout)
    except Exception as exc:  # noqa: BLE001
        raise SDWatcherError("Failed to parse diskutil output") from exc

    mounts: List[MountInfo] = []

    def walk(entry: Dict, inherited: Dict[str, Optional[object]]) -> None:
        mountpoint = entry.get("MountPoint")
        identifier = entry.get("DeviceIdentifier") or inherited.get("identifier") or ""

        removable_field = entry.get("RemovableMedia")
        if removable_field is None:
            removable = bool(inherited.get("removable", False))
        else:
            removable = bool(removable_field)

        if entry.get("Internal") is True and removable_field is None:
            removable = False

        transport = entry.get("BusProtocol") or inherited.get("transport")
        fs_type = (
            entry.get("Content")
            or entry.get("Filesystem")
            or entry.get("FilesystemType")
            or inherited.get("fs_type")
        )
        label = entry.get("VolumeName") or entry.get("MediaName") or inherited.get("label")
        size_field = (
            entry.get("Size")
            or entry.get("DiskSize")
            or entry.get("TotalSize")
            or entry.get("VolumeTotalSize")
            or entry.get("APFSPhysicalStoreSize")
            or inherited.get("size_bytes")
        )
        try:
            size_bytes = int(size_field) if size_field is not None else inherited.get("size_bytes")
        except (TypeError, ValueError):
            size_bytes = inherited.get("size_bytes")

        if mountpoint:
            mounts.append(
                MountInfo(
                    name=identifier or (label or "disk"),
                    mountpoint=Path(mountpoint),
                    removable=removable,
                    fs_type=fs_type,
                    transport=transport,
                    label=label,
                    size_bytes=size_bytes,
                )
            )

        next_inherited = {
            "identifier": identifier,
            "removable": removable,
            "transport": transport,
            "fs_type": fs_type,
            "label": label,
            "size_bytes": size_bytes,
        }

        for child in entry.get("Partitions", []) or []:
            walk(child, next_inherited)
        for child in entry.get("APFSVolumes", []) or []:
            walk(child, next_inherited)
        for store in entry.get("APFSPhysicalStores", []) or []:
            if isinstance(store, dict):
                walk(store, next_inherited)

    for disk in payload.get("AllDisksAndPartitions", []) or []:
        walk(disk, {})

    return mounts


def enumerate_mounts() -> List[MountInfo]:
    system = platform.system()
    if system == "Linux":
        return enumerate_linux_mounts()
    if system == "Darwin":
        return enumerate_diskutil_mounts()
    raise SDWatcherError(f"Unsupported platform for SD detection: {system}")


def looks_like_sd_card(info: MountInfo) -> bool:
    if not info.mountpoint or info.mountpoint == Path("/"):
        return False
    if not info.mountpoint.exists():
        return False

    by_transport = (info.transport or "").lower() in {"usb", "mmc", "sd"}
    by_path = any(part.lower() in {"media", "run", "mnt", "volumes"} for part in info.mountpoint.parts[:2])
    if not (info.removable or by_transport or by_path):
        return False

    if info.size_bytes is not None and info.size_bytes > SIZE_LIMIT_BYTES:
        return False

    fs_type = (info.fs_type or "").lower()
    if fs_type and fs_type not in ALLOWED_FS_TYPES:
        return False

    return True


def inspect_mount(mountpoint: Path, *, sample_limit: int) -> Dict[str, object]:
    dcim_present = False
    total_files = 0
    image_files = 0
    non_image_files = 0
    directories: List[str] = []
    errors: List[str] = []

    try:
        entries = list(mountpoint.iterdir())
    except PermissionError:
        errors.append("permission denied at root")
        entries = []
    except FileNotFoundError:
        errors.append("mount disappeared during inspection")
        entries = []

    for entry in entries[:sample_limit]:
        lower_name = entry.name.lower()
        if entry.is_dir():
            directories.append(entry.name)
            if lower_name == "dcim":
                dcim_present = True
        elif entry.is_file():
            total_files += 1
            if entry.suffix.lower() in IMAGE_EXTENSIONS:
                image_files += 1
            else:
                non_image_files += 1

    if dcim_present:
        dcim_path = mountpoint / "DCIM"
        try:
            for idx, child in enumerate(dcim_path.rglob("*")):
                if idx >= sample_limit:
                    break
                if child.is_file():
                    total_files += 1
                    if child.suffix.lower() in IMAGE_EXTENSIONS:
                        image_files += 1
                    else:
                        non_image_files += 1
        except (PermissionError, FileNotFoundError):
            errors.append("unable to inspect DCIM contents")

    return {
        "dcim_present": dcim_present,
        "directories": directories,
        "image_files": image_files,
        "non_image_files": non_image_files,
        "total_files": total_files,
        "errors": errors,
    }


def describe_detection(info: MountInfo, inspection: Dict[str, object]) -> str:
    label = info.label or info.name
    fs_type = info.fs_type or "?"
    status_parts = [
        f"Detected removable media at {info.mountpoint}",
        f"label={label}",
        f"fs_type={fs_type}",
    ]
    if info.transport:
        status_parts.append(f"transport={info.transport}")
    if info.removable:
        status_parts.append("removable=yes")
    else:
        status_parts.append("removable=no")

    lines = ["; ".join(status_parts)]

    dcim_flag = "present" if inspection.get("dcim_present") else "missing"
    image_files = inspection.get("image_files") or 0
    non_image_files = inspection.get("non_image_files") or 0
    total_files = inspection.get("total_files") or 0
    lines.append(
        f"DCIM directory {dcim_flag}; sampled files={total_files} (images={image_files}, other={non_image_files})"
    )

    directories = inspection.get("directories") or []
    if directories:
        lines.append("Top-level directories: " + ", ".join(sorted(directories)[:6]))

    errors = inspection.get("errors") or []
    for err in errors:
        lines.append(f"Inspection warning: {err}")

    return "\n".join(lines)


def format_size(num_bytes: Optional[int]) -> str:
    if num_bytes is None or num_bytes <= 0:
        return "?"
    units = ["B", "KiB", "MiB", "GiB", "TiB"]
    value = float(num_bytes)
    for unit in units:
        if value < 1024.0 or unit == units[-1]:
            return f"{value:.1f} {unit}"
        value /= 1024.0
    return f"{value:.1f} {units[-1]}"


def _project_has_scaffold(project_root: Path) -> bool:
    if not project_root.exists() or not project_root.is_dir():
        return False
    return all((project_root / root_name).is_dir() for root_name in SCAFFOLD_DIRS)


def _coordinates_payload(lat_lon: Optional[Tuple[float, float]]) -> str:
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


def _ensure_directory(path: Path, *, dry_run: bool, verbose: bool) -> None:
    if path.exists():
        if not path.is_dir():
            raise SDWatcherError(f"Path exists and is not a directory: {path}")
        return
    if verbose:
        print(f"[create] {path}")
    if dry_run:
        return
    path.mkdir(parents=True, exist_ok=True)


def _ensure_scaffold(
    project_root: Path,
    *,
    dry_run: bool,
    verbose: bool,
    coordinates_text: str,
) -> None:
    for root, children in scaffold_mod.SCAFFOLD_LAYOUT:
        _ensure_directory(project_root / root, dry_run=dry_run, verbose=verbose)
        for child in children:
            _ensure_directory(project_root / root / child, dry_run=dry_run, verbose=verbose)

    coord_file = project_root / "99CFG" / "coordinates.json"
    if coord_file.exists():
        return
    if verbose:
        print(f"[create] {coord_file}")
    if dry_run:
        return
    coord_file.write_text(coordinates_text, encoding="utf-8")


def _resolve_ingest_target_dir(args: argparse.Namespace) -> Optional[Path]:
    if not args.ingest_destination:
        return None
    if not args.project_selection:
        raise SDWatcherError("Missing required --project-selection for --ingest (choose existing or new).")

    project_root = args.ingest_destination.expanduser().resolve()
    lat = args.project_coordinates_lat
    lon = args.project_coordinates_lon
    if (lat is None) ^ (lon is None):
        raise SDWatcherError(
            "Provide both --project-coordinates-lat and --project-coordinates-lon, or leave both blank."
        )
    coordinates_text = _coordinates_payload((lat, lon) if lat is not None and lon is not None else None)

    if args.project_selection == "existing":
        if not project_root.exists():
            raise SDWatcherError(f"Existing project root not found: {project_root}")
        if not project_root.is_dir():
            raise SDWatcherError(f"Existing project root is not a directory: {project_root}")
        if not _project_has_scaffold(project_root):
            raise SDWatcherError(
                f"Destination is not scaffolded; choose --project-selection new first: {project_root}"
            )
    else:
        if project_root.exists() and not project_root.is_dir():
            raise SDWatcherError(f"Project root exists and is not a directory: {project_root}")
        if not _project_has_scaffold(project_root):
            _ensure_scaffold(
                project_root,
                dry_run=args.ingest_dry_run,
                verbose=args.ingest_verbose,
                coordinates_text=coordinates_text,
            )
        elif args.ingest_verbose:
            print(f"[project-new] scaffold already exists, reusing {project_root}")

    destination_dir = project_root / "10SRC"
    if destination_dir.exists() and not destination_dir.is_dir():
        raise SDWatcherError(f"Ingest target exists and is not a directory: {destination_dir}")
    return destination_dir


def _validate_ingest_flags(args: argparse.Namespace) -> None:
    has_ingest = bool(args.ingest_destination)
    has_selection = bool(args.project_selection)
    if has_ingest and not has_selection:
        raise SDWatcherError("Missing required --project-selection for --ingest (choose existing or new).")
    if has_selection and not has_ingest:
        raise SDWatcherError("--project-selection requires --ingest <PROJECT_ROOT>.")
    lat = args.project_coordinates_lat
    lon = args.project_coordinates_lon
    if (lat is None) ^ (lon is None):
        raise SDWatcherError(
            "Provide both --project-coordinates-lat and --project-coordinates-lon, or leave both blank."
        )
    if (lat is not None or lon is not None) and args.project_selection != "new":
        raise SDWatcherError("Project coordinates are only used with --project-selection new.")
    if has_ingest and args.project_selection == "existing":
        project_root = args.ingest_destination.expanduser().resolve()
        if not project_root.exists():
            raise SDWatcherError(f"Existing project root not found: {project_root}")
        if not project_root.is_dir():
            raise SDWatcherError(f"Existing project root is not a directory: {project_root}")
        if not _project_has_scaffold(project_root):
            raise SDWatcherError(
                f"Destination is not scaffolded; choose --project-selection new first: {project_root}"
            )


def _ensure_safe_destructive_target(mountpoint: Path) -> None:
    mount_resolved = mountpoint.resolve()
    if mount_resolved == Path("/"):
        raise SDWatcherError("Refusing destructive action on filesystem root.")
    mount_str = mount_resolved.as_posix()
    if not any(mount_str == root or mount_str.startswith(root + "/") for root in SAFE_MOUNT_ROOTS):
        raise SDWatcherError(f"Refusing destructive action outside safe mount roots: {mount_resolved}")


def _require_destructive_confirmation(action: str, mountpoint: Path, provided: str) -> None:
    expected = f"{action}:{mountpoint.resolve().as_posix()}"
    if provided.strip() != expected:
        raise SDWatcherError(
            f"Confirmation token mismatch for {action}. Use --confirm-media-action '{expected}'"
        )


def _run_checked_command(cmd: List[str]) -> None:
    try:
        result = subprocess.run(cmd, check=False, capture_output=True, text=True)
    except OSError as exc:
        raise SDWatcherError(f"Failed to execute command {' '.join(cmd)}: {exc}") from exc
    if result.returncode != 0:
        stderr = (result.stderr or "").strip()
        stdout = (result.stdout or "").strip()
        message = stderr or stdout or f"exit code {result.returncode}"
        raise SDWatcherError(f"Command failed ({' '.join(cmd)}): {message}")


def _clear_mount_contents(mountpoint: Path) -> int:
    _ensure_safe_destructive_target(mountpoint)
    removed = 0
    for child in list(mountpoint.iterdir()):
        if child.is_dir() and not child.is_symlink():
            shutil.rmtree(child)
        else:
            child.unlink()
        removed += 1
    return removed


def _format_media(info: MountInfo, *, fs_type: str, label: str) -> None:
    system = platform.system()
    if system == "Linux":
        device = Path("/dev") / info.name
        if not device.exists():
            raise SDWatcherError(f"Cannot resolve block device for format: {device}")

        if shutil.which("udisksctl"):
            _run_checked_command(["udisksctl", "unmount", "-b", str(device)])
        else:
            _run_checked_command(["umount", str(info.mountpoint)])

        if fs_type == "exfat":
            mkfs_tool = shutil.which("mkfs.exfat")
            if not mkfs_tool:
                raise SDWatcherError("mkfs.exfat not found in PATH.")
            _run_checked_command([mkfs_tool, "-n", label, str(device)])
        else:
            mkfs_tool = shutil.which("mkfs.vfat")
            if not mkfs_tool:
                raise SDWatcherError("mkfs.vfat not found in PATH.")
            _run_checked_command([mkfs_tool, "-F", "32", "-n", label, str(device)])

        if shutil.which("udisksctl"):
            _run_checked_command(["udisksctl", "mount", "-b", str(device)])
        return

    if system == "Darwin":
        if not shutil.which("diskutil"):
            raise SDWatcherError("diskutil not found in PATH for format operation.")
        device = info.name if info.name.startswith("/dev/") else f"/dev/{info.name}"
        volume_type = "ExFAT" if fs_type == "exfat" else "MS-DOS FAT32"
        _run_checked_command(["diskutil", "eraseVolume", volume_type, label, device])
        return

    raise SDWatcherError(f"Unsupported platform for format action: {system}")


def _run_post_action(info: MountInfo, args: argparse.Namespace) -> int:
    action = args.post_action
    if action == "none":
        return 0
    if action in DESTRUCTIVE_ACTIONS and (args.ingest_dry_run or args.ingest_preview_only):
        print("Post-action skipped because ingest ran in dry-run/preview-only mode.")
        return 0

    try:
        _require_destructive_confirmation(action, info.mountpoint, args.confirm_media_action)
        if action == "clear":
            removed = _clear_mount_contents(info.mountpoint)
            print(f"Post-action clear complete: removed {removed} entries from {info.mountpoint}")
        elif action == "format":
            _format_media(info, fs_type=args.post_format_fstype, label=args.post_format_label)
            print(
                "Post-action format complete: "
                f"{info.name} reformatted as {args.post_format_fstype} label={args.post_format_label}"
            )
        else:
            raise SDWatcherError(f"Unsupported post action: {action}")
    except SDWatcherError as exc:
        print(f"error: post-action failed: {exc}", file=sys.stderr)
        return 5
    return 0


def run_ingest_for_mount(info: MountInfo, args: argparse.Namespace) -> int:
    mountpoint = info.mountpoint
    if not args.ingest_destination:
        return 0
    try:
        destination_dir = _resolve_ingest_target_dir(args)
    except SDWatcherError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if destination_dir is None:
        return 0

    verify_strict = args.ingest_verify_strict or args.post_action in DESTRUCTIVE_ACTIONS
    preflight_decode = args.ingest_preflight_decode or args.post_action in DESTRUCTIVE_ACTIONS
    ingest_args = argparse.Namespace(
        source_dir=mountpoint,
        destination_dir=destination_dir,
        extensions=args.ingest_extensions,
        file_list_mode=args.ingest_file_list_mode,
        file_list_name=args.ingest_file_list_name,
        rename_mode=args.ingest_rename_mode,
        transfer_mode="copy",
        preview_renames=args.ingest_preview_renames,
        preview_only=args.ingest_preview_only,
        preview_limit=args.ingest_preview_limit,
        verify_after_import=verify_strict,
        preflight_decode=preflight_decode,
        source_type="card",
        remote_host=None,
        remote_user=None,
        remote_pass=None,
        post_ingest_action="none",
        dry_run=args.ingest_dry_run,
        interactive=False,
        verbose=args.ingest_verbose,
    )
    logger = setup_sd_import_logging(args.ingest_verbose)
    ingest_rc = run_sd_import(ingest_args, logger)
    if ingest_rc != 0:
        return ingest_rc
    return _run_post_action(info, args)


def interactive_select(args: argparse.Namespace) -> int:
    try:
        devices = enumerate_mounts()
    except SDWatcherError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    candidates = [info for info in devices if looks_like_sd_card(info)]
    if not candidates:
        print("No probable SD cards detected. Insert one and retry.")
        return 1

    print("Detected removable volumes:")
    for idx, info in enumerate(candidates, start=1):
        fs_type = info.fs_type or "?"
        size_str = format_size(info.size_bytes)
        label = info.label or info.name
        print(f"  [{idx}] {info.mountpoint} | label={label} | fs={fs_type} | size={size_str}")

    while True:
        response = input("Select a volume number (or 'q' to exit): ").strip().lower()
        if response in {"q", "quit", "exit"}:
            print("No selection made.")
            return 0
        try:
            choice = int(response)
        except ValueError:
            print("Enter a valid number or 'q' to quit.")
            continue
        if not 1 <= choice <= len(candidates):
            print(f"Choose a number between 1 and {len(candidates)}.")
            continue
        selected = candidates[choice - 1]
        inspection = inspect_mount(selected.mountpoint, sample_limit=args.sample_limit)
        print()
        print(describe_detection(selected, inspection))
        print()
        ingest_rc = run_ingest_for_mount(selected, args)
        if ingest_rc:
            return ingest_rc
        return 0


def watch(args: argparse.Namespace) -> int:
    try:
        devices = enumerate_mounts()
    except SDWatcherError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    seen: Dict[Path, MountInfo] = {info.mountpoint: info for info in devices}

    if args.include_existing:
        for info in devices:
            if looks_like_sd_card(info):
                inspection = inspect_mount(info.mountpoint, sample_limit=args.sample_limit)
                print(describe_detection(info, inspection))
                print()
                ingest_rc = run_ingest_for_mount(info, args)
                if ingest_rc:
                    return ingest_rc
                if args.once:
                    return 0

    try:
        while True:
            time.sleep(max(args.interval, 0.25))
            try:
                current_devices = enumerate_mounts()
            except SDWatcherError as exc:
                print(f"error: {exc}", file=sys.stderr)
                return 2

            current_map: Dict[Path, MountInfo] = {}
            for info in current_devices:
                mountpoint = info.mountpoint
                current_map[mountpoint] = info
                if mountpoint in seen:
                    continue
                if not looks_like_sd_card(info):
                    continue
                inspection = inspect_mount(mountpoint, sample_limit=args.sample_limit)
                print(describe_detection(info, inspection))
                print()
                ingest_rc = run_ingest_for_mount(info, args)
                if ingest_rc:
                    return ingest_rc
                if args.once:
                    return 0
            seen = current_map
    except KeyboardInterrupt:
        print("Interrupted.")
        return 130


def main(argv: Optional[Sequence[str]] = None) -> int:
    args = parse_args(argv)
    try:
        _validate_ingest_flags(args)
    except SDWatcherError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.select:
        return interactive_select(args)
    return watch(args)


if __name__ == "__main__":
    sys.exit(main())
