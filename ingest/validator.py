#!/usr/bin/env python3
"""Validate scaffold layout, 30MTA pipelines, coordinates, and 20SCL subdirectories."""
import argparse
import csv
import json
import os
import sys
from pathlib import Path
from typing import Any, Iterable

DEFAULT_SCAFFOLD = (
    "10SRC",
    "20SCL",
    "30MTA",
    "50XPR",
    "60CSV",
    "70QRY",
    "75NFO",
    "80DOC",
    "90LOG",
    "99CFG",
)


def parse_args():
    parser = argparse.ArgumentParser(
        description="Scan a root directory for scaffolded projects and report related metadata.",
    )
    parser.add_argument(
        "root",
        help="Root directory that contains project folders to inspect",
    )
    parser.add_argument(
        "-o",
        "--output",
        help="CSV output path (defaults to <root>/90LOG/validation.csv)",
    )
    parser.add_argument(
        "--scaffold",
        help="Comma-separated list of required scaffold directories",
        default=",".join(DEFAULT_SCAFFOLD),
    )
    parser.add_argument(
        "--mode",
        choices=("children", "self"),
        default="children",
        help="Validation scope: child projects under root or the root project itself",
    )
    return parser


def list_immediate_dirs(path):
    def is_directory_entry(entry):
        try:
            if entry.is_dir(follow_symlinks=False):
                return True
            return entry.is_symlink() and entry.is_dir(follow_symlinks=True)
        except OSError:
            return False

    try:
        with os.scandir(path) as entries:
            return {
                entry.name
                for entry in entries
                if is_directory_entry(entry)
            }
    except PermissionError:
        return set()


def populated_subdirs(path):
    def is_directory_entry(entry):
        try:
            if entry.is_dir(follow_symlinks=False):
                return True
            return entry.is_symlink() and entry.is_dir(follow_symlinks=True)
        except OSError:
            return False

    try:
        with os.scandir(path) as entries:
            directories = [
                entry
                for entry in entries
                if is_directory_entry(entry)
            ]
    except PermissionError:
        return ["<permission denied>"]

    populated = []
    for entry in sorted(directories, key=lambda e: e.name.lower()):
        try:
            with os.scandir(entry.path) as child_entries:
                has_content = next(child_entries, None) is not None
        except PermissionError:
            populated.append(f"{entry.name} (permission denied)")
        else:
            if has_content:
                populated.append(entry.name)
    return populated


def populated_mta_pipelines(mta_path):
    return populated_subdirs(mta_path)


def _coerce_number(value):
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            return float(text)
        except ValueError:
            return None
    return None


def _extract_pair(payload):
    if not isinstance(payload, dict):
        return None
    latitude = _coerce_number(payload.get("latitude"))
    longitude = _coerce_number(payload.get("longitude"))
    if latitude is None or longitude is None:
        return None
    return latitude, longitude


def _pair_is_nonzero(pair):
    return bool(pair and (pair[0] != 0.0 or pair[1] != 0.0))


def _iter_coordinate_pairs(data):
    if not isinstance(data, dict):
        return []
    pairs = []
    top_pair = _extract_pair(data)
    if top_pair is not None:
        pairs.append(top_pair)
    default_pair = _extract_pair(data.get("default"))
    if default_pair is not None:
        pairs.append(default_pair)
    locations = data.get("locations")
    if isinstance(locations, dict):
        for payload in locations.values():
            pair = _extract_pair(payload)
            if pair is not None:
                pairs.append(pair)
    for key, payload in data.items():
        if key in {"default", "locations"}:
            continue
        pair = _extract_pair(payload)
        if pair is not None:
            pairs.append(pair)
    return pairs


def _format_pair(pair):
    return f"{pair[0]:.5f},{pair[1]:.5f}"


def _coordinate_label(data, status):
    if not isinstance(data, dict):
        return ""
    place = str(data.get("place", "")).strip()
    if place:
        return place
    locations = data.get("locations")
    if isinstance(locations, dict):
        for key in sorted(locations):
            pair = _extract_pair(locations[key])
            if _pair_is_nonzero(pair):
                return str(key)
    for key, payload in data.items():
        if key in {"default", "locations", "place", "latitude", "longitude"}:
            continue
        pair = _extract_pair(payload)
        if _pair_is_nonzero(pair):
            return str(key)
    top_pair = _extract_pair(data)
    if _pair_is_nonzero(top_pair):
        return _format_pair(top_pair)
    default_pair = _extract_pair(data.get("default"))
    if _pair_is_nonzero(default_pair):
        return f"default {_format_pair(default_pair)}"
    if status == "template":
        return "<template coordinates>"
    return "<unnamed location>"


def inspect_coordinates(coordinates_path):
    if not os.path.exists(coordinates_path):
        return "missing", ""
    try:
        with open(coordinates_path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except json.JSONDecodeError:
        return "invalid_json", "<invalid coordinates.json>"
    except OSError:
        return "unreadable", "<unreadable coordinates.json>"

    pairs = _iter_coordinate_pairs(data)
    status = "populated" if any(_pair_is_nonzero(pair) for pair in pairs) else "template"
    return status, _coordinate_label(data, status)


def evaluate_coordinates(coordinates_path):
    status, _ = inspect_coordinates(coordinates_path)
    return status


def _iter_reference_ids(payload: Any) -> Iterable[str]:
    if isinstance(payload, str):
        value = payload.strip()
        if value:
            yield value
        return
    if isinstance(payload, list):
        for item in payload:
            yield from _iter_reference_ids(item)
        return
    if isinstance(payload, dict):
        for value in payload.values():
            yield from _iter_reference_ids(value)


def inspect_color_references(path: os.PathLike[str] | str) -> str:
    if not os.path.exists(path):
        return "missing"
    try:
        with open(path, "r", encoding="utf-8") as handle:
            data = json.load(handle)
    except json.JSONDecodeError:
        return "invalid_json"
    except OSError:
        return "unreadable"

    if not isinstance(data, dict):
        return "invalid_json"

    for _ in _iter_reference_ids(data):
        return "populated"
    return "empty"


def _count_jpgs(path: Path) -> int:
    if not path.exists() or not path.is_dir():
        return 0
    count = 0
    for root, _, files in os.walk(path):
        for name in files:
            lower = name.lower()
            if lower.endswith(".jpg") or lower.endswith(".jpeg"):
                count += 1
    return count


def _count_json(path: Path) -> int:
    if not path.exists() or not path.is_dir():
        return 0
    count = 0
    for _, _, files in os.walk(path):
        for name in files:
            if name.lower().endswith(".json"):
                count += 1
    return count


def evaluate_color_diff_status(project_path: Path) -> str:
    src_count = _count_jpgs(project_path / "10SRC")
    color_count = _count_json(project_path / "30MTA" / "21color")
    if color_count < src_count:
        return "missing_color"

    refs_status = inspect_color_references(project_path / "99CFG" / "color_references.json")
    if refs_status != "populated":
        return "ref_config_pending"

    diff_count = _count_json(project_path / "30MTA" / "22diff")
    if diff_count < src_count:
        return "missing_diff"
    return "ok"


def collect_project_row(project_path, project_name, scaffold_set):
    child_dirs = list_immediate_dirs(project_path)
    is_scaffolded = scaffold_set.issubset(child_dirs)

    populated_mta = []
    if "30MTA" in child_dirs:
        populated_mta = populated_mta_pipelines(os.path.join(project_path, "30MTA"))

    coordinates_status = (
        evaluate_coordinates(os.path.join(project_path, "99CFG", "coordinates.json"))
        if "99CFG" in child_dirs
        else "missing"
    )

    scl_subdirs = (
        populated_subdirs(os.path.join(project_path, "20SCL"))
        if "20SCL" in child_dirs
        else []
    )
    color_diff_status = evaluate_color_diff_status(Path(project_path))

    return (
        project_name,
        "yes" if is_scaffolded else "no",
        ";".join(populated_mta),
        coordinates_status,
        ";".join(scl_subdirs),
        color_diff_status,
    )


def main(args=None):
    parser = parse_args()
    parsed = parser.parse_args(args=args)
    root = os.path.abspath(parsed.root)
    if not os.path.isdir(root):
        parser.error(f"Root '{parsed.root}' is not a directory")

    default_output = os.path.join(root, "90LOG", "validation.csv")
    output_path = parsed.output or default_output

    scaffold_dirs = [item for item in parsed.scaffold.split(",") if item]
    scaffold_set = set(scaffold_dirs)

    rows = []

    if parsed.mode == "self":
        project_name = os.path.basename(os.path.normpath(root)) or root
        rows.append(collect_project_row(root, project_name, scaffold_set))
    else:
        def is_directory_entry(entry):
            try:
                if entry.is_dir(follow_symlinks=False):
                    return True
                return entry.is_symlink() and entry.is_dir(follow_symlinks=True)
            except OSError:
                return False

        try:
            entries = sorted(
                (
                    entry
                    for entry in os.scandir(root)
                    if is_directory_entry(entry)
                ),
                key=lambda e: e.name.lower(),
            )
        except PermissionError as exc:
            parser.error(f"Cannot access root directory: {exc}")

        for entry in entries:
            rows.append(collect_project_row(entry.path, entry.name, scaffold_set))

    if not rows:
        print("No directories matched the requested validation scope.", file=sys.stderr)
        return 1

    output_dir = os.path.dirname(output_path)
    if output_dir:
        try:
            os.makedirs(output_dir, exist_ok=True)
        except OSError as exc:
            parser.error(f"Cannot create output directory '{output_dir}': {exc}")

    try:
        output = open(output_path, "w", newline="", encoding="utf-8")
    except OSError as exc:
        parser.error(f"Cannot open output file '{output_path}': {exc}")

    with output:
        writer = csv.writer(output)
        writer.writerow(
            (
                "directory",
                "is_scaffolded",
                "populated_30MTA_subdirs",
                "coordinates_status",
                "populated_20SCL_subdirs",
                "color_diff_status",
            )
        )
        writer.writerows(rows)

    print(f"Wrote {len(rows)} records to {output_path}")


if __name__ == "__main__":
    main()
