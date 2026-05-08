#!/usr/bin/env python3
"""Create the ingest directory scaffolding for a project."""
from __future__ import annotations

import argparse
import os
import re
import shlex
import shutil
import sys
from pathlib import Path
from typing import Iterable, List, Tuple

# Directory layout specification relative to the project root.
SCAFFOLD_LAYOUT: Tuple[Tuple[Path, Tuple[Path, ...]], ...] = (
    (Path("10SRC"), ()),
    (Path("20SCL"), (Path("0160"), Path("0320"), Path("0520"), Path("0800"), Path("1920"))),
    (
        Path("30MTA"),
        (
            Path("00hash"),
            Path("10exif"),
            Path("20histo"),
            Path("21color"),
            Path("22diff"),
            Path("30weather"),
            Path("40astro"),
            Path("41sht"),
            Path("50yolo"),
        ),
    ),
    (Path("50XPR"), ()),
    (Path("60CSV"), ()),
    (Path("70QRY"), ()),
    (Path("75NFO"), ()),
    (Path("80DOC"), ()),
    (Path("90LOG"), ()),
    (Path("91ERR"), ()),
    (Path("92MSG"), ()),
    (Path("99CFG"), ()),
)

YEAR_DIR_PATTERN = re.compile(r"^\d{4}$")
SCAFFOLD_ROOT_NAMES = {layout[0].name for layout in SCAFFOLD_LAYOUT}

COORDINATES_TEMPLATE = """{
  "default": {
    "latitude": 0.0,
    "longitude": 0.0
  },
  "locations": {}
}
"""

COLOR_REFERENCES_TEMPLATE = "{}\n"

EXPECTED_JPG_NAME_LENGTH = len("6812702N157355.jpg")
ERROR_REPORT_DIR = Path("91ERR")
ERROR_REPORT_FILE = "non-comform.txt"
MESSAGE_REPORT_DIR = Path("92MSG")
MESSAGE_REPORT_FILE = "ALERT.txt"


def parse_args(argv: Iterable[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Provision the standard ingest scaffold and move any existing top-level "
            "year directories into 10SRC."
        )
    )
    parser.add_argument(
        "-p",
        "--project-root",
        "--path",
        dest="project_root",
        type=Path,
        help="Path to the project root that should contain the ingest scaffold.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Describe the actions without making filesystem changes.",
    )
    parser.add_argument(
        "--skip-year-move",
        "--skip-year-copy",
        dest="skip_year_move",
        action="store_true",
        help="Skip moving existing YYYY directories into 10SRC (legacy alias --skip-year-copy).",
    )
    parser.add_argument(
        "--verbose",
        action="store_true",
        help="Print progress details while creating directories and moving data.",
    )
    parser.add_argument(
        "--skip-permissions",
        action="store_true",
        help="Skip the permissions/ownership normalization sweep.",
    )
    return parser.parse_args(list(argv) if argv is not None else None)


def prompt_for_project_root() -> Path | None:
    """Interactively obtain the project root, defaulting to the current directory."""
    default_path = Path.cwd()
    try:
        response = input(f"Enter the project root path [{default_path}]: ")
    except EOFError:
        return None

    response = response.strip()
    if not response:
        return default_path
    return Path(response)


def log(msg: str, *, verbose: bool = False) -> None:
    if verbose:
        print(msg)


def ensure_directory(path: Path, *, dry_run: bool, verbose: bool) -> None:
    if path.exists():
        if not path.is_dir():
            raise RuntimeError(f"Path exists and is not a directory: {path}")
        log(f"exists  {path}", verbose=verbose)
        return

    log(f"create  {path}", verbose=verbose or dry_run)
    if dry_run:
        return
    try:
        path.mkdir(parents=True, exist_ok=True)
    except PermissionError as exc:
        raise PermissionError(f"insufficient permissions to create directory: {path}") from exc


def rename_uppercase_jpg(root: Path, *, dry_run: bool, verbose: bool) -> None:
    """Rename any *.JPG files under root to use lowercase .jpg extensions."""
    if not root.exists():
        return
    for path in root.rglob("*.JPG"):
        dest = path.with_suffix(".jpg")
        if dest.exists() and dest.resolve() != path.resolve():
            log(f"skip    {path} -> {dest} (target exists)", verbose=verbose or dry_run)
            continue
        log(f"rename  {path} -> {dest}", verbose=verbose or dry_run)
        if dry_run:
            continue
        path.rename(dest)


def normalize_permissions(root: Path, *, dry_run: bool, verbose: bool) -> None:
    """Ensure directories/files use standard permissions and ownership."""
    if not root.exists():
        return

    uid = os.getuid() if hasattr(os, "getuid") else None
    gid = os.getgid() if hasattr(os, "getgid") else None

    for path in root.rglob("*"):
        try:
            if path.is_symlink():
                continue
            mode = 0o755 if path.is_dir() else 0o644
            log(f"chmod   {oct(mode)} {path}", verbose=verbose)
            if not dry_run:
                os.chmod(path, mode)
            if uid is not None and gid is not None:
                log(f"chown   {uid}:{gid} {path}", verbose=verbose)
                if not dry_run:
                    os.chown(path, uid, gid)
        except PermissionError:
            log(f"warn    insufficient permissions for {path}", verbose=True)


def ensure_file(path: Path, content: str, *, dry_run: bool, verbose: bool) -> None:
    if path.exists():
        if not path.is_file():
            raise RuntimeError(f"Path exists and is not a file: {path}")
        log(f"exists  {path}", verbose=verbose)
        return

    log(f"create  {path}", verbose=verbose or dry_run)
    if dry_run:
        return
    try:
        path.write_text(content)
    except PermissionError as exc:
        raise PermissionError(f"insufficient permissions to write file: {path}") from exc


def collect_noncompliant_jpgs(
    source_root: Path,
    final_root: Path,
    *,
    dry_run: bool,
) -> List[Path]:
    """Return final paths for JPEGs that do not match the required naming rules."""
    scan_root = source_root if dry_run else final_root
    if not scan_root.exists():
        return []

    noncompliant: List[Path] = []
    for file_path in scan_root.rglob("*"):
        if not file_path.is_file():
            continue
        if file_path.suffix.lower() != ".jpg":
            continue
        name = file_path.name
        if len(name) == EXPECTED_JPG_NAME_LENGTH and name[0].isdigit():
            continue

        if dry_run:
            try:
                relative = file_path.relative_to(source_root)
            except ValueError:
                relative = Path(file_path.name)
            final_path = final_root / relative
            if final_path.suffix.lower() != ".jpg":
                final_path = final_path.with_suffix(".jpg")
            noncompliant.append(final_path)
        else:
            noncompliant.append(file_path)

    return noncompliant


def write_noncompliance_report(
    project_root: Path,
    noncompliant_paths: Iterable[Path],
    *,
    dry_run: bool,
    verbose: bool,
) -> None:
    err_dir = project_root / ERROR_REPORT_DIR
    err_file = err_dir / ERROR_REPORT_FILE
    msg_dir = project_root / MESSAGE_REPORT_DIR
    msg_file = msg_dir / MESSAGE_REPORT_FILE

    entries = []
    for path in noncompliant_paths:
        try:
            relative = path.relative_to(project_root)
            entry = relative.as_posix()
        except ValueError:
            entry = str(path)
        entries.append(entry)

    unique_entries = sorted(set(entries))

    if not unique_entries:
        if err_file.exists():
            log(f"remove  {err_file}", verbose=verbose or dry_run)
            if not dry_run:
                err_file.unlink()
        if msg_file.exists():
            log(f"remove  {msg_file}", verbose=verbose or dry_run)
            if not dry_run:
                msg_file.unlink()
        return

    ensure_directory(err_dir, dry_run=dry_run, verbose=verbose or dry_run)
    ensure_directory(msg_dir, dry_run=dry_run, verbose=verbose or dry_run)

    for entry in unique_entries:
        log(f"flag    {entry}", verbose=verbose or dry_run)

    content = "\n".join(shlex.quote(entry) for entry in unique_entries)
    if content:
        content += "\n"

    log(f"write   {err_file}", verbose=verbose or dry_run)
    if not dry_run:
        err_file.write_text(content)

    alert_msg = f"!!! WARNING: {len(unique_entries)} non-compliant files detected. Check 91ERR/non-comform.txt !!!\n"
    log(f"write   {msg_file}", verbose=verbose or dry_run)
    if not dry_run:
        msg_file.write_text(alert_msg)


def create_scaffold(project_root: Path, *, dry_run: bool, verbose: bool) -> None:
    for base_dir, subdirs in SCAFFOLD_LAYOUT:
        target_dir = project_root / base_dir
        ensure_directory(target_dir, dry_run=dry_run, verbose=verbose)
        for subdir in subdirs:
            ensure_directory(target_dir / subdir, dry_run=dry_run, verbose=verbose)

    ensure_file(
        project_root / "99CFG" / "coordinates.json",
        COORDINATES_TEMPLATE,
        dry_run=dry_run,
        verbose=verbose,
    )
    ensure_file(
        project_root / "99CFG" / "color_references.json",
        COLOR_REFERENCES_TEMPLATE,
        dry_run=dry_run,
        verbose=verbose,
    )


def discover_year_directories(project_root: Path) -> List[Path]:
    candidates: List[Path] = []
    for entry in project_root.iterdir():
        if not entry.is_dir():
            continue
        if entry.name in SCAFFOLD_ROOT_NAMES:
            continue
        if YEAR_DIR_PATTERN.match(entry.name):
            candidates.append(entry)
    return sorted(candidates)


def move_year_directories(
    year_dirs: Iterable[Path],
    dest_root: Path,
    *,
    project_root: Path,
    dry_run: bool,
    verbose: bool,
) -> None:
    ensure_directory(dest_root, dry_run=dry_run, verbose=verbose)
    noncompliant: List[Path] = []

    for src in year_dirs:
        rename_uppercase_jpg(src, dry_run=dry_run, verbose=verbose)
        dest = dest_root / src.name
        if dest.resolve() == src.resolve():
            log(
                f"skip    {src} -> {dest} (source equals destination)",
                verbose=verbose or dry_run,
            )
            noncompliant.extend(
                collect_noncompliant_jpgs(src, dest, dry_run=dry_run)
            )
            continue

        exists = dest.exists()
        action = "replace" if exists else "move"
        log(f"{action:7} {src} -> {dest}", verbose=verbose or dry_run)
        if not dry_run:
            if exists:
                if dest.is_dir():
                    shutil.rmtree(dest)
                else:
                    dest.unlink()
            shutil.move(src, dest)
        rename_uppercase_jpg(dest, dry_run=dry_run, verbose=verbose)
        noncompliant.extend(
            collect_noncompliant_jpgs(src, dest, dry_run=dry_run)
        )

    write_noncompliance_report(
        project_root,
        noncompliant,
        dry_run=dry_run,
        verbose=verbose,
    )


def main(argv: Iterable[str] | None = None) -> int:
    args = parse_args(argv)

    project_root_arg = args.project_root
    if project_root_arg is None:
        if not sys.stdin.isatty():
            print(
                "error: project root path required; provide one with --project-root PATH",
                file=sys.stderr,
            )
            return 1
        project_root_arg = prompt_for_project_root()
        if project_root_arg is None:
            print("error: project root path is required.", file=sys.stderr)
            return 1

    project_root = project_root_arg.expanduser().resolve()

    if not project_root.exists():
        print(f"error: project root not found: {project_root}", file=sys.stderr)
        return 1
    if not project_root.is_dir():
        print(f"error: project root is not a directory: {project_root}", file=sys.stderr)
        return 1

    log(f"Scaffolding project at {project_root}", verbose=args.verbose or args.dry_run)

    try:
        create_scaffold(project_root, dry_run=args.dry_run, verbose=args.verbose)

        if not args.skip_year_move:
            year_dirs = discover_year_directories(project_root)
            if year_dirs:
                move_year_directories(
                    year_dirs,
                    project_root / "10SRC",
                    project_root=project_root,
                    dry_run=args.dry_run,
                    verbose=args.verbose,
                )
            else:
                log(
                    "no YYYY directories discovered to move",
                    verbose=args.verbose or args.dry_run,
                )

        rename_uppercase_jpg(project_root / "10SRC", dry_run=args.dry_run, verbose=args.verbose)

        if args.skip_permissions:
            log("skip permissions normalization", verbose=args.verbose or args.dry_run)
        else:
            normalize_permissions(project_root, dry_run=args.dry_run, verbose=args.verbose)
    except (RuntimeError, PermissionError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
