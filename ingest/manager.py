#!/usr/bin/env python3
"""Retro-style TUI manager for ingest tooling."""
from __future__ import annotations

import curses
from datetime import date
import os
import re
import shlex
import subprocess
import sys
import textwrap
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

if __package__ in {None, ""}:
    PACKAGE_ROOT = Path(__file__).resolve().parent.parent
    if str(PACKAGE_ROOT) not in sys.path:
        sys.path.insert(0, str(PACKAGE_ROOT))
    from ingest.config import Settings, load_settings
    from ingest import validator as validator_module
    from ingest.granular.pipeline_import import PIPELINE_SCRIPTS as IMPORT_PIPELINE_STEPS
else:
    from .config import Settings, load_settings
    from . import validator as validator_module
    from .granular.pipeline_import import PIPELINE_SCRIPTS as IMPORT_PIPELINE_STEPS


def _safe_addstr(win: "curses._CursesWindow", y: int, x: int, text: str, attr: int = 0) -> None:
    if y < 0 or x < 0:
        return
    try:
        win.addstr(y, x, text, attr)
    except curses.error:
        pass

PROGRESS_FRAMES = [
    "[==========]",
    "[#=========]",
    "[##========]",
    "[###=======]",
    "[####======]",
    "[#####=====]",
    "[######====]",
    "[#######===]",
    "[########==]",
    "[#########=]",
]

KEY_ENTER = {curses.KEY_ENTER, 10, 13}

INGEST_DIR = Path(__file__).resolve().parent

DEFAULT_SCALE_SIZES = [320, 520, 800, 1920]

PROGRESS_LABELS = {
    "Config": "Config",
    "Scaffold": "Scaffolding",
    "Scale": "Scaling",
    "Hash": "Hashing",
    "HashBatch": "Hashing",
    "EXIF": "EXIF",
    "Histo": "Histogramming",
    "Color": "Color",
    "Differential": "Differential",
    "Weather": "Weather",
    "Audit": "Audit",
    "DBAudit": "DB Audit",
    "Validate": "Validating",
    "Import": "Importing",
    "SDIngest": "SD Ingest",
}

INFO_LABEL_WIDTH = 14
SUMMARY_SCAN_MAX_FILES = 20000
SUMMARY_SCAN_MAX_SECONDS = 0.35
SUMMARY_DEBOUNCE_SECONDS = 3.0
DATE_FOLDER_PATTERN = re.compile(r"^\d{4}-\d{2}-\d{2}$")


@dataclass(frozen=True)
class CommandDefinition:
    """Represents a runnable ingest command."""

    name: str
    script_name: str
    description: str
    extra_args: List[str] = field(default_factory=list)
    shortcut: str = ""
    menu_label: Optional[str] = None
    target_mode: str = "positional"  # positional, flag, none
    target_flag: Optional[str] = None

    @property
    def script_path(self) -> Path:
        return INGEST_DIR / self.script_name

    def is_available(self) -> bool:
        return self.script_path.exists()


COMMAND_DEFINITIONS: List[CommandDefinition] = [
    CommandDefinition(
        name="Config",
        script_name="",
        description="Configure project root directories",
        shortcut="G",
        menu_label="Config",
        target_mode="none",
    ),
    CommandDefinition(
        name="Scaffold",
        script_name="scaffold.py",
        description="Create standard ingest directory layout",
        shortcut="S",
        menu_label="Scaffold",
        target_mode="flag",
        target_flag="--project-root",
        extra_args=["--skip-permissions"],
    ),
    CommandDefinition(
        name="Hash",
        script_name="hasher.py",
        description="Compute SHA-256 hashes for source images",
        shortcut="X",
        menu_label="Hash",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="Import",
        script_name="granular/pipeline_import.py",
        description="Import source into scaffold and run selected pipelines",
        shortcut="I",
        menu_label="Import",
        target_mode="none",
    ),
    CommandDefinition(
        name="SDIngest",
        script_name="sd.py",
        description="Detect SD media and ingest into selected project scaffold",
        shortcut="J",
        menu_label="SD Ingest",
        target_mode="none",
    ),
    CommandDefinition(
        name="EXIF",
        script_name="exif.py",
        description="Process EXIF metadata for source images",
        shortcut="E",
        menu_label="EXIF",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="Validate",
        script_name="validator.py",
        description="Generate validation.csv for scaffold/coordinates checks",
        shortcut="V",
        menu_label="Validate",
        target_mode="positional",
    ),
    CommandDefinition(
        name="Audit",
        script_name="validator.py",
        description="View scaffold validation summary",
        shortcut="A",
        menu_label="Audit",
        target_mode="none",
    ),
    CommandDefinition(
        name="DBAudit",
        script_name="db_audit.py",
        description="Cross-check source ingestion against database coverage",
        shortcut="K",
        menu_label="DB Audit",
        target_mode="none",
    ),
    CommandDefinition(
        name="Histo",
        script_name="histo.py",
        description="Build histogram data for project imagery",
        shortcut="H",
        menu_label="Histogram",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="Color",
        script_name="histo_color.py",
        description="Build color palette metadata for project imagery",
        shortcut="L",
        menu_label="Color",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="Differential",
        script_name="differential.py",
        description="Build reference differential metadata for project imagery",
        shortcut="F",
        menu_label="Differential",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="Weather",
        script_name="weather.py",
        description="Update weather data files for project scope",
        shortcut="W",
        menu_label="Weather",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="Astro",
        script_name="astro.py",
        description="Process astronomy datasets for project imagery",
        shortcut="R",
        menu_label="Astro",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="Yolo",
        script_name="yolo.py",
        description="Run YOLO inference on project imagery",
        shortcut="Y",
        menu_label="Yolo",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="OpenCV",
        script_name="opencv.py",
        description="OpenCV processing helpers",
        shortcut="O",
        menu_label="OpenCV",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="Scale",
        script_name="scaler.py",
        description="Generate scaled derivatives from source assets",
        shortcut="C",
        menu_label="Scale",
        target_mode="flag",
        target_flag="--project-root",
    ),
    CommandDefinition(
        name="HashBatch",
        script_name="hasher.py",
        description="Batch hash generation for selected projects",
        shortcut="M",
        menu_label="HashBatch",
        target_mode="none",
    ),
    CommandDefinition(
        name="HistoBatch",
        script_name="histo.py",
        description="Batch histogram generation for projects missing outputs",
        shortcut="B",
        menu_label="HistoBatch",
        target_mode="none",
    ),
]

COMMAND_LONG_DESCRIPTIONS = {
    "Config": (
        "Manage project root directories scanned by the manager. Provide one or more paths "
        "using label=path pairs (comma separated) to aggregate multiple storage locations."
    ),
    "Scaffold": (
        "Provision the ingest scaffold for a project, creating the canonical directories "
        "such as 10SRC/, 20SCL/, 30MTA/, 60CSV/, and 99CFG/. Optionally normalises "
        "permissions and migrates legacy year folders into 10SRC."
    ),
    "Hash": (
        "Scan 10SRC/ for media files, compute SHA-256 digests for each asset, and write "
        "JSON payloads under 30MTA/00hash/. Skips unchanged files unless forced."
    ),
    "Import": (
        "Link or copy a source directory into a destination scaffold, then run selected "
        "pipelines (hash, exif, histograms, weather, scaling) in sequence for the target project."
    ),
    "SDIngest": (
        "Run removable-media intake via sd.py with explicit project selection, routing imports "
        "into <Project>/10SRC with optional rename mode plus strict verify and decode preflight."
    ),
    "EXIF": (
        "Invoke exiftool in batches to extract metadata from 10SRC/, writing per-image JSON "
        "under 30MTA/10exif/ and appending run summaries to 60CSV/10exif*.csv."
    ),
    "Validate": (
        "Generate validation reports for the current project, checking scaffold completeness, "
        "coordinate coverage, and pipeline outputs, emitting CSV summaries."
    ),
    "Audit": (
        "Summarise ingest health across all projects in the root, highlighting hash/exif/histo/weather "
        "coverage, scaling derivatives, and coordinate status."
    ),
    "DBAudit": (
        "Compare 10SRC/ JPGs and 30MTA/ JSON mirrors with rows present in the PostgreSQL images table, "
        "flagging gaps or dangling database references."
    ),
    "Histo": (
        "Build colour and grayscale histograms for each source image, storing JSON payloads "
        "under 30MTA/20histo/ with optional bin and mode customisation."
    ),
    "Color": (
        "Build LAB-based palette descriptors and wall-sort metadata from source imagery, "
        "writing per-image JSON payloads under 30MTA/21color/."
    ),
    "Differential": (
        "Build scene-differential indices using project color reference anchors from "
        "99CFG/color_references.json, writing outputs under 30MTA/22diff/."
    ),
    "Weather": (
        "Derive capture timestamps from EXIF or CSV records, fetch historical weather data from "
        "Open-Meteo, and write mirrored JSON artefacts to 30MTA/30weather/ plus CSV logs."
    ),
    "Astro": (
        "Process astronomy datasets associated with project imagery, generating supporting "
        "metadata under the 30MTA/40astro/ branch."
    ),
    "Yolo": (
        "Run YOLO-based inference across the source imagery, writing detections into "
        "30MTA/50yolo/ and optional CSV exports."
    ),
    "OpenCV": (
        "Execute OpenCV-powered post-processing routines against project assets, producing "
        "derived artefacts alongside other pipeline outputs."
    ),
    "Scale": (
        "Produce scaled derivatives of source imagery into 20SCL/<size>/, honouring aspect ratios "
        "and optional custom size/worker overrides."
    ),
    "HashBatch": (
        "Select multiple projects that need hash generation and run the hashing pipeline for each in turn."
    ),
    "HistoBatch": (
        "Queue multiple projects lacking histogram data and invoke the histogram pipeline sequentially."
    ),
}

MENU_STRUCTURE = [
    {"label": "Setup", "commands": ["Config"]},
    {"label": "Import", "commands": ["Import", "SDIngest"]},
    {"label": "Structure", "commands": ["Scaffold", "Hash", "EXIF", "Validate", "Audit", "DBAudit"]},
    {
        "label": "Process",
        "commands": [
            "HashBatch",
            "HistoBatch",
            "Histo",
            "Color",
            "Differential",
            "Weather",
            "Scale",
            "Astro",
            "Yolo",
            "OpenCV",
        ],
    },
]

PROJECT_ROOT_COMMANDS = {
    "Scaffold",
    "Hash",
    "EXIF",
    "Histo",
    "Color",
    "Differential",
    "Weather",
    "Astro",
    "Yolo",
    "OpenCV",
    "Scale",
}


@dataclass
class ProjectSummary:
    size_bytes: int = 0
    time_span_days: Optional[float] = None
    span_source: str = ""
    jpg_count: int = 0
    mta_status: Dict[str, bool] = field(default_factory=dict)
    scaling: List[str] = field(default_factory=list)
    location: str = ""
    errors: List[str] = field(default_factory=list)


@dataclass(frozen=True)
class HistoryEntry:
    """Tracks navigator state so back navigation restores selection."""

    cwd: Path
    selection: int
    entered: Optional[Path] = None


class ManagerApp:
    COLOR_MENU = 1
    COLOR_MENU_ACTIVE = 2
    COLOR_FOOTER = 3
    COLOR_STATUS = 4
    COLOR_TITLE = 5
    COLOR_LIST = 6
    COLOR_LIST_SELECTED = 7
    COLOR_AUDIT_HEADER = 8
    COLOR_AUDIT_ROW = 9
    COLOR_AUDIT_ROW_ALT = 10
    COLOR_DROPDOWN_BORDER = 11
    COLOR_DROPDOWN_FILL = 12
    COLOR_DROPDOWN_ACTIVE = 13
    def __init__(
        self,
        settings: Settings,
        *,
        root_sections: Optional[List[Tuple[str, Path]]] = None,
    ) -> None:
        self.settings = settings
        self.cwd = settings.projects_root
        base_sections = root_sections or [("Projects", settings.projects_root)]
        self.root_sections = self._normalize_root_sections(base_sections)
        self.history: List[HistoryEntry] = []
        self.entries: List[Path] = []
        self.entry_labels: Dict[Path, str] = {}
        self.entry_sections: Dict[Path, str] = {}
        self.section_order: List[str] = []
        self.section_status: Dict[str, str] = {}
        self.selection = 0
        self.status = "Ready"
        self.last_output: List[str] = []
        self.commands = COMMAND_DEFINITIONS
        self.command_index = 0
        self.dry_mode = False
        self.summary_cache: Dict[Path, ProjectSummary] = {}
        self.summary_pending_path: Optional[Path] = None
        self.summary_pending_since: float = 0.0
        self.scaler_override: Optional[List[int]] = None
        self.scaler_custom_options: Set[int] = set()
        self.scaler_workers_override: Optional[int] = None
        self.progress_line: str = ""
        self._progress_counts: Optional[tuple[int, int]] = None
        self._progress_last_detail: str = ""
        self._progress_task_name: str = ""
        self._progress_target: str = ""
        self._progress_started: float = 0.0
        self.last_histo_scl: Optional[str] = None
        self._image_counts: Dict[Path, int] = {}
        self._camera_models: Dict[Path, str] = {}
        self._colors = False
        self._colors_initialized = False
        self.menu_index = 0
        self.submenu_index = 0
        self.menu_open = False
        self.menu_focus_row = 0  # 0=category row, 1=command row
        self._command_lookup: Dict[str, int] = {cmd.name: idx for idx, cmd in enumerate(self.commands)}
        self._audit_cache: Optional[Tuple[float, List[Tuple[str, ...]], List[Path], List[str]]] = None
        self._audit_error: Optional[str] = None
        self._audit_error_projects: List[str] = []
        self._audit_project_paths: List[Path] = []
        self.audit_selection = 0
        self._sync_menu_selection()

    # ------------------------------ drawing helpers ------------------------------
    def _init_colors(self) -> None:
        if self._colors_initialized:
            return
        self._colors_initialized = True
        if not curses.has_colors():
            self._colors = False
            return
        try:
            curses.start_color()
        except curses.error:
            self._colors = False
            return
        try:
            curses.use_default_colors()
        except curses.error:
            pass
        curses.init_pair(self.COLOR_MENU, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(self.COLOR_MENU_ACTIVE, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(self.COLOR_FOOTER, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(self.COLOR_STATUS, curses.COLOR_YELLOW, curses.COLOR_BLUE)
        curses.init_pair(self.COLOR_TITLE, curses.COLOR_YELLOW, curses.COLOR_BLUE)
        curses.init_pair(self.COLOR_LIST, curses.COLOR_WHITE, -1)
        curses.init_pair(self.COLOR_LIST_SELECTED, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(self.COLOR_AUDIT_HEADER, curses.COLOR_YELLOW, curses.COLOR_BLUE)
        curses.init_pair(self.COLOR_AUDIT_ROW, curses.COLOR_WHITE, -1)
        curses.init_pair(self.COLOR_AUDIT_ROW_ALT, curses.COLOR_CYAN, -1)
        curses.init_pair(self.COLOR_DROPDOWN_BORDER, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(self.COLOR_DROPDOWN_FILL, curses.COLOR_BLACK, curses.COLOR_WHITE)
        curses.init_pair(self.COLOR_DROPDOWN_ACTIVE, curses.COLOR_WHITE, curses.COLOR_CYAN)
        self._colors = True

    def _color(self, pair: int, extra: int = 0) -> int:
        if not self._colors:
            return extra
        return curses.color_pair(pair) | extra

    def _normalize_root_sections(self, sections: Iterable[Tuple[str, Path]]) -> List[Tuple[str, Path]]:
        normalized: List[Tuple[str, Path]] = []
        seen: Set[Path] = set()
        for label, raw_path in sections:
            resolved = Path(raw_path).expanduser()
            label_text = str(label).strip() if isinstance(label, str) else ""
            if not label_text:
                label_text = resolved.name or str(resolved)
            if resolved in seen:
                continue
            normalized.append((label_text, resolved))
            seen.add(resolved)
        if not normalized:
            normalized.append(("Projects", self.settings.projects_root))
        return normalized

    def _apply_root_sections(
        self,
        sections: Iterable[Tuple[str, Path]],
        *,
        refresh: bool = True,
        reset_history: bool = True,
        update_status: bool = True,
    ) -> None:
        normalized = self._normalize_root_sections(sections)
        if normalized == self.root_sections:
            if update_status:
                self.status = "Project roots unchanged"
            return
        self.root_sections = normalized
        if reset_history:
            self.history.clear()
            self.cwd = self.settings.projects_root
        self._invalidate_audit_cache()
        if refresh:
            self.refresh_entries()
        if update_status:
            self.status = f"Project roots updated ({len(self.root_sections)})"

    def _root_metadata_for(self, project_path: Path) -> Tuple[str, int]:
        for index, (label, root_path) in enumerate(self.root_sections):
            try:
                project_path.relative_to(root_path)
                return label, index
            except ValueError:
                continue
        return "", len(self.root_sections)

    def _root_label_for(self, project_path: Path) -> str:
        label, _ = self._root_metadata_for(project_path)
        return label

    def _project_sort_key(self, project_path: Path) -> Tuple[int, str]:
        _, index = self._root_metadata_for(project_path)
        return index, project_path.name.lower()

    def _format_project_display(self, project_path: Path) -> str:
        base = project_path.name or project_path.as_posix()
        label = self._root_label_for(project_path)
        if label:
            return f"{base} [{label}]"
        return base

    def _projects_root_for(self, path: Path) -> Path:
        for _, root_path in self.root_sections:
            try:
                path.relative_to(root_path)
                return root_path
            except ValueError:
                continue
        return self.settings.projects_root

    def _looks_like_project_root(self, path: Path) -> bool:
        markers = ("10SRC", "20SCL", "30MTA", "99CFG")
        return any((path / marker).is_dir() for marker in markers)

    def _project_root_for_path(self, path: Path) -> Optional[Path]:
        for _, root_path in self.root_sections:
            rel_parts: Optional[Tuple[str, ...]]
            try:
                rel_parts = path.relative_to(root_path).parts
            except ValueError:
                rel_parts = None
            if rel_parts is None:
                try:
                    rel_parts = path.resolve().relative_to(root_path.resolve()).parts
                except (OSError, ValueError):
                    rel_parts = None
            if rel_parts is None:
                continue
            if not rel_parts:
                return None
            return root_path / rel_parts[0]

        candidate = path
        if not candidate.exists():
            parent = candidate.parent
            candidate = parent if parent != candidate else candidate
        for probe in (candidate, *candidate.parents):
            if self._looks_like_project_root(probe):
                return probe
        return None

    def _collect_project_dirs(self) -> Tuple[List[Path], Dict[Path, str], List[str]]:
        directories: List[Path] = []
        display_map: Dict[Path, str] = {}
        errors: List[str] = []
        for label, root_path in self.root_sections:
            if not root_path.exists():
                errors.append(f"{label} missing: {root_path}")
                continue
            try:
                entries = sorted(
                    (
                        entry
                        for entry in root_path.iterdir()
                        if entry.is_dir()
                    ),
                    key=lambda entry: entry.name.lower(),
                )
            except OSError as exc:
                errors.append(f"{label} unreadable: {exc}")
                continue
            for entry in entries:
                directories.append(entry)
                display_map[entry] = self._format_project_display(entry)
        directories.sort(key=self._project_sort_key)
        return directories, display_map, errors

    def _command_label(self, name: str) -> str:
        idx = self._command_lookup.get(name)
        if idx is None:
            return name
        definition = self.commands[idx]
        return definition.menu_label or definition.name

    def _select_command_by_name(self, name: str, *, notify: bool = False) -> None:
        idx = self._command_lookup.get(name)
        if idx is None:
            return
        self.command_index = idx
        if notify:
            label = self.commands[idx].menu_label or self.commands[idx].name
            self.status = f"Selected command: {label}"

    def _command_description_lines(self, width: int, max_lines: int = 3) -> List[str]:
        if not self.commands:
            return []
        command = self.commands[self.command_index]
        description = (command.description or "").strip()
        if not description:
            return []
        usable_width = max(20, width - 4)
        wrapped = textwrap.wrap(description, width=usable_width)
        lines = []
        for line in wrapped[:max_lines]:
            lines.append(f"  {line}")
        return lines

    def _get_menu_command_names(self, menu_index: int) -> List[str]:
        if 0 <= menu_index < len(MENU_STRUCTURE):
            return MENU_STRUCTURE[menu_index]["commands"]
        return []

    def _align_submenu_on_menu_change(self) -> None:
        commands = self._get_menu_command_names(self.menu_index)
        if not commands:
            self.submenu_index = 0
            return
        current_name = self.commands[self.command_index].name if self.commands else None
        if current_name and current_name in commands:
            self.submenu_index = commands.index(current_name)
        else:
            self.submenu_index %= len(commands)
            self._select_command_by_name(commands[self.submenu_index])

    def _ensure_submenu_index(self) -> None:
        commands = self._get_menu_command_names(self.menu_index)
        if not commands:
            self.submenu_index = 0
            return
        self.submenu_index %= len(commands)

    def _sync_menu_selection(self) -> None:
        if not self.commands:
            self.menu_index = 0
            self.submenu_index = 0
            return
        current_name = self.commands[self.command_index].name
        for mi, menu in enumerate(MENU_STRUCTURE):
            if current_name in menu["commands"]:
                self.menu_index = mi
                self.submenu_index = menu["commands"].index(current_name)
                break
        else:
            self.menu_index = 0
            self.submenu_index = 0
        self._ensure_submenu_index()

    def draw(self, stdscr: "curses._CursesWindow") -> None:
        self._init_colors()
        if not self.menu_open:
            self._sync_menu_selection()
        stdscr.erase()
        height, width = stdscr.getmaxyx()

        if height < 10 or width < 40:
            warning_attr = self._color(self.COLOR_STATUS, curses.A_BOLD)
            _safe_addstr(stdscr, 0, 0, "Terminal too small (min 40x10 required)", warning_attr)
            _safe_addstr(stdscr, 2, 0, "Resize your window or zoom out to continue.", warning_attr)
            stdscr.refresh()
            return

        active_command = self.commands[self.command_index] if self.commands else None
        active_label = active_command.menu_label or active_command.name if active_command else "No Command Selected"
        title = f" INGEST COMMANDER :: {active_label} "
        _safe_addstr(stdscr, 0, 0, title.ljust(width)[:width], self._color(self.COLOR_TITLE, curses.A_BOLD))

        menu_height = self._draw_menu(stdscr, 1, width)
        blank_row = 1 + menu_height
        if blank_row < height:
            _safe_addstr(stdscr, blank_row, 0, " " * width, self._color(self.COLOR_LIST))

        desc_lines = self._command_description_lines(width)
        desc_top = blank_row + 1
        for offset, line in enumerate(desc_lines):
            y = desc_top + offset
            if y < height:
                _safe_addstr(stdscr, y, 0, line.ljust(width)[:width], self._color(self.COLOR_STATUS))

        content_top = desc_top + len(desc_lines)
        progress_line = self._progress_display()
        if progress_line and content_top < height:
            _safe_addstr(stdscr, content_top, 0, progress_line.ljust(width)[:width], self._color(self.COLOR_STATUS, curses.A_BOLD))
            content_top += 1
        content_top = max(content_top, blank_row + 1)
        content_height = max(1, height - content_top - 4)

        if active_command and active_command.name == "Audit":
            self._draw_audit_view(stdscr, content_top, content_height, width)
        else:
            entries_left = 1
            entries_width = min(max(32, width // 2 - 4), max(32, width - 45))
            info_left = entries_left + entries_width + 1
            info_width = max(20, width - info_left - 1)

            self._draw_entries(stdscr, content_top, entries_left, content_height, entries_width)
            self._draw_info(stdscr, content_top, info_left, content_height, info_width)

        footer = (
            " F1 Help  F5 Run/Refresh  F9 Menu  Enter Open/Select  P Next Missing (Audit)  Backspace Up  F8 Scale Workers  D Dry  R Scale Sizes  Q Quit "
        )
        _safe_addstr(stdscr, height - 2, 0, footer.ljust(width)[:width], self._color(self.COLOR_FOOTER))
        mode_label = "DRY" if self.dry_mode else "RUN"
        _safe_addstr(
            stdscr,
            height - 1,
            0,
            f" [{mode_label}] {self.status}".ljust(width)[:width],
            self._color(self.COLOR_STATUS, curses.A_BOLD),
        )
        stdscr.refresh()

    def _draw_menu(self, stdscr: "curses._CursesWindow", top: int, width: int) -> int:
        category_active = self._color(self.COLOR_MENU_ACTIVE, curses.A_BOLD)
        category_focus = self._color(self.COLOR_MENU_ACTIVE, curses.A_BOLD | curses.A_UNDERLINE)
        category_inactive = self._color(self.COLOR_MENU, curses.A_BOLD)
        spacer = "   "
        x = 0
        for idx, menu in enumerate(MENU_STRUCTURE):
            label = menu["label"].upper()
            if idx == self.menu_index:
                display = f">{label}<"
                if self.menu_open and self.menu_focus_row == 0:
                    attr = category_focus
                else:
                    attr = category_active
            else:
                display = label
                attr = category_inactive
            token = f" {display} "
            if x < width:
                _safe_addstr(stdscr, top, x, token[: width - x], attr)
            x += len(token)
            if idx < len(MENU_STRUCTURE) - 1 and x < width:
                _safe_addstr(stdscr, top, x, spacer[: width - x], category_inactive)
                x += len(spacer)
            if x >= width:
                break
        if x < width:
            _safe_addstr(stdscr, top, x, " " * (width - x), category_inactive)

        commands = self._get_menu_command_names(self.menu_index)
        command_active = self._color(self.COLOR_LIST_SELECTED, curses.A_BOLD)
        command_focus = self._color(self.COLOR_LIST_SELECTED, curses.A_BOLD | curses.A_UNDERLINE)
        command_inactive = self._color(self.COLOR_LIST, curses.A_BOLD)
        command_dim = self._color(self.COLOR_LIST, curses.A_DIM)
        x = 0
        separator = " │ "
        for idx, name in enumerate(commands):
            cmd_index = self._command_lookup.get(name)
            label = self._command_label(name)
            available = bool(cmd_index is not None and self.commands[cmd_index].is_available())
            is_active = cmd_index is not None and cmd_index == self.command_index
            is_focus = (
                self.menu_open
                and self.menu_focus_row == 1
                and idx == self.submenu_index
            )
            if is_focus:
                token = f">{label}<"
                attr = command_focus if available else command_dim
            elif is_active:
                token = f"[{label}]"
                attr = command_active if available else command_dim
            else:
                token = f" {label} "
                attr = command_inactive if available else command_dim
            if x < width:
                _safe_addstr(stdscr, top + 1, x, token[: width - x], attr)
            x += len(token)
            if idx < len(commands) - 1 and x < width:
                _safe_addstr(stdscr, top + 1, x, separator[: width - x], command_inactive)
                x += len(separator)
            if x >= width:
                break
        if x < width:
            _safe_addstr(stdscr, top + 1, x, " " * (width - x), command_inactive)

        return 2

    def _handle_menu_navigation(self, stdscr: "curses._CursesWindow", key: int) -> bool:
        if not MENU_STRUCTURE:
            self.menu_open = False
            return True

        commands = self._get_menu_command_names(self.menu_index)

        if key in (curses.KEY_LEFT, curses.KEY_BTAB, curses.KEY_F7):
            if self.menu_focus_row == 0:
                self.menu_index = (self.menu_index - 1) % len(MENU_STRUCTURE)
                self._align_submenu_on_menu_change()
                commands = self._get_menu_command_names(self.menu_index)
                if commands:
                    self._select_command_by_name(commands[self.submenu_index])
            elif commands:
                self.submenu_index = (self.submenu_index - 1) % len(commands)
                self._select_command_by_name(commands[self.submenu_index])
            return True

        if key in (curses.KEY_RIGHT, curses.KEY_F6):
            if self.menu_focus_row == 0:
                self.menu_index = (self.menu_index + 1) % len(MENU_STRUCTURE)
                self._align_submenu_on_menu_change()
                commands = self._get_menu_command_names(self.menu_index)
                if commands:
                    self._select_command_by_name(commands[self.submenu_index])
            elif commands:
                self.submenu_index = (self.submenu_index + 1) % len(commands)
                self._select_command_by_name(commands[self.submenu_index])
            return True

        if key == curses.KEY_UP:
            self.menu_focus_row = 0
            return True

        if key == curses.KEY_DOWN:
            if commands:
                self.menu_focus_row = 1
                self._ensure_submenu_index()
                self._select_command_by_name(commands[self.submenu_index])
            return True

        if key in KEY_ENTER:
            if self.menu_focus_row == 0:
                if commands:
                    self.menu_focus_row = 1
                    self._ensure_submenu_index()
                    self._select_command_by_name(commands[self.submenu_index], notify=True)
                return True
            if self.menu_focus_row == 1 and commands:
                name = commands[self.submenu_index]
                idx = self._command_lookup.get(name)
                if idx is None or not self.commands[idx].is_available():
                    self.status = f"{name} command unavailable"
                else:
                    self.command_index = idx
                    self.menu_open = False
                    self.menu_focus_row = 0
                    self._sync_menu_selection()
                    label = self.commands[idx].menu_label or self.commands[idx].name
                    self.status = f"Selected command: {label}"
                return True
            return True

        if key in (27, curses.KEY_EXIT):
            self.menu_open = False
            self.menu_focus_row = 0
            self.status = "Menu closed"
            return True

        return False

    def _draw_entries(self, stdscr: "curses._CursesWindow", top: int, left: int, height: int, width: int) -> None:
        header = "DIRECTORIES"
        _safe_addstr(stdscr, top - 1, left, header.ljust(width)[:width], self._color(self.COLOR_MENU, curses.A_BOLD))
        limit = top + height
        row = top
        if self.section_order:
            entry_positions = {entry: idx for idx, entry in enumerate(self.entries)}
            for section in self.section_order:
                if row >= limit:
                    break
                section_label = f"-- {section} --"
                _safe_addstr(stdscr, row, left, section_label.ljust(width)[:width], self._color(self.COLOR_MENU_ACTIVE, curses.A_BOLD))
                row += 1
                if row >= limit:
                    break
                section_entries = [entry for entry in self.entries if self.entry_sections.get(entry) == section]
                if section_entries:
                    for entry in section_entries:
                        if row >= limit:
                            break
                        label = self.entry_labels.get(entry)
                        if not label:
                            label = entry.name
                            if entry.is_dir():
                                label += "/"
                        idx = entry_positions[entry]
                        attr = self._color(self.COLOR_LIST_SELECTED if idx == self.selection else self.COLOR_LIST)
                        _safe_addstr(stdscr, row, left, label.ljust(width)[:width], attr)
                        row += 1
                else:
                    status = self.section_status.get(section, "(empty)")
                    _safe_addstr(stdscr, row, left, status.ljust(width)[:width], self._color(self.COLOR_LIST))
                    row += 1
                if row >= limit:
                    break
            while row < limit:
                _safe_addstr(stdscr, row, left, " " * width, self._color(self.COLOR_LIST))
                row += 1
            return
        idx = 0
        while idx < len(self.entries) and row < limit:
            entry = self.entries[idx]
            label = self.entry_labels.get(entry)
            if not label:
                label = entry.name
                if entry.is_dir():
                    label += "/"
            if idx == self.selection:
                attr = self._color(self.COLOR_LIST_SELECTED)
            else:
                attr = self._color(self.COLOR_LIST)
            _safe_addstr(stdscr, row, left, label.ljust(width)[:width], attr)
            row += 1
            idx += 1
        while row < limit:
            _safe_addstr(stdscr, row, left, " " * width, self._color(self.COLOR_LIST))
            row += 1

    def _draw_info(self, stdscr: "curses._CursesWindow", top: int, left: int, height: int, width: int) -> None:
        command = self.commands[self.command_index]
        shortcut = command.shortcut.upper() if command.shortcut else "-"
        header = f"{command.menu_label or command.name} ({shortcut})"
        _safe_addstr(stdscr, top - 1, left, header.ljust(width)[:width], self._color(self.COLOR_MENU, curses.A_BOLD))
        lines = self._info_lines(width)
        for idx in range(height):
            row = top + idx
            if idx < len(lines):
                _safe_addstr(stdscr, row, left, lines[idx].ljust(width)[:width], self._color(self.COLOR_LIST))

    def _draw_audit_view(self, stdscr: "curses._CursesWindow", top: int, height: int, width: int) -> None:
        if height <= 0:
            return
        rows = self._get_audit_rows()
        age_text = ""
        if self._audit_cache:
            age = max(0.0, time.time() - self._audit_cache[0])
            age_text = f" (updated {self._format_duration(age)} ago)"
        if self.root_sections:
            root_summary = " | ".join(f"{label}: {path}" for label, path in self.root_sections)
        else:
            root_summary = str(self.settings.projects_root)
        header = f"AUDIT OVERVIEW :: {root_summary}{age_text}"
        _safe_addstr(stdscr, top, 0, header.ljust(width)[:width], self._color(self.COLOR_AUDIT_HEADER, curses.A_BOLD))
        if self._audit_error:
            _safe_addstr(stdscr, min(top + 1, top + height - 1), 0, self._audit_error.ljust(width)[:width], self._color(self.COLOR_STATUS, curses.A_BOLD))
            return
        if not rows:
            message = "No projects found under root."
            _safe_addstr(stdscr, min(top + 1, top + height - 1), 0, message.ljust(width)[:width], self._color(self.COLOR_STATUS))
            return
        columns = [
            ("Project", 24),
            ("Count", 9),
            ("hash", 4),
            ("exif", 4),
            ("histo", 5),
            ("color", 5),
            ("diff", 6),
            ("weather", 7),
            ("GPS", 3),
            ("scale", 11),
            ("CMR", 4),
        ]
        col_widths = [col[1] for col in columns]
        base_total = sum(col_widths) + 3 * (len(col_widths) - 1)
        if base_total > width:
            overflow = base_total - width
            for idx in reversed(range(len(col_widths))):
                reducible = col_widths[idx] - 8
                if reducible <= 0:
                    continue
                delta = min(reducible, overflow)
                col_widths[idx] -= delta
                overflow -= delta
                if overflow <= 0:
                    break
        headers = tuple(col[0] for col in columns)
        header_line = self._format_audit_row(headers, col_widths)
        separator_line = "-" * min(width, len(header_line))
        table_top = top + 1
        if height < 3:
            _safe_addstr(stdscr, table_top, 0, header_line.ljust(width)[:width])
            return
        _safe_addstr(stdscr, table_top, 0, header_line.ljust(width)[:width], self._color(self.COLOR_AUDIT_HEADER, curses.A_BOLD))
        _safe_addstr(stdscr, table_top + 1, 0, separator_line.ljust(width)[:width], self._color(self.COLOR_AUDIT_HEADER))
        data_top = table_top + 2
        available_rows = max(0, height - 3)
        if self.audit_selection >= len(rows):
            self.audit_selection = max(0, len(rows) - 1)
        if self.audit_selection < 0:
            self.audit_selection = 0
        start_idx = 0
        if available_rows > 0 and self.audit_selection >= available_rows:
            start_idx = self.audit_selection - available_rows + 1
        display_rows = rows[start_idx : start_idx + available_rows]
        for idx, row in enumerate(display_rows):
            row_index = start_idx + idx
            line = self._format_audit_row(row, col_widths)
            if row_index == self.audit_selection:
                attr = self._color(self.COLOR_LIST_SELECTED, curses.A_BOLD)
            else:
                attr = self._color(self.COLOR_AUDIT_ROW_ALT if row_index % 2 else self.COLOR_AUDIT_ROW)
            _safe_addstr(stdscr, data_top + idx, 0, line.ljust(width)[:width], attr)
        remaining = len(rows) - (start_idx + len(display_rows))
        current_row = data_top + len(display_rows)
        limit_row = top + height
        if remaining > 0 and available_rows > 0 and current_row < limit_row:
            note = f"... {remaining} more projects not shown ..."
            _safe_addstr(stdscr, current_row, 0, note.ljust(width)[:width], self._color(self.COLOR_STATUS))
            current_row += 1
        if current_row < limit_row:
            view_from = start_idx + 1 if rows else 0
            view_to = start_idx + len(display_rows)
            hint = f"Rows {view_from}-{view_to}/{len(rows)}  Enter jump  P run next missing  F5 refresh"
            _safe_addstr(stdscr, current_row, 0, hint.ljust(width)[:width], self._color(self.COLOR_STATUS))
            current_row += 1
        errors = self._audit_error_projects
        if current_row < limit_row:
            if errors:
                header_line = "91ERR issues:"
                _safe_addstr(stdscr, current_row, 0, header_line.ljust(width)[:width], self._color(self.COLOR_STATUS, curses.A_BOLD))
                current_row += 1
                max_error_lines = max(0, limit_row - current_row)
                show_errors = errors[:max_error_lines]
                for err in show_errors:
                    _safe_addstr(stdscr, current_row, 0, f" - {err}".ljust(width)[:width], self._color(self.COLOR_STATUS))
                    current_row += 1
                extra = len(errors) - len(show_errors)
                if extra > 0 and current_row < limit_row:
                    _safe_addstr(stdscr, current_row, 0, f"... {extra} more 91ERR projects ...".ljust(width)[:width], self._color(self.COLOR_STATUS))
            else:
                _safe_addstr(
                    stdscr,
                    current_row,
                    0,
                    "91ERR issues: none".ljust(width)[:width],
                    self._color(self.COLOR_STATUS),
                )

    def _format_audit_row(self, values: Tuple[str, ...], col_widths: List[int]) -> str:
        cells: List[str] = []
        for idx, (value, width) in enumerate(zip(values, col_widths)):
            cleaned = value.replace("\n", " ").replace(";", ", ")
            if width <= 0:
                continue
            if len(cleaned) > width:
                cleaned = (cleaned[: max(0, width - 1)] + "…") if width > 1 else cleaned[:width]
            if idx == 1:
                cells.append(cleaned.rjust(width)[:width])
            else:
                cells.append(cleaned.ljust(width)[:width])
        return " | ".join(cells)

    def _move_audit_selection(self, delta: int) -> None:
        rows = self._get_audit_rows()
        if not rows:
            self.audit_selection = 0
            return
        self.audit_selection = max(0, min(self.audit_selection + delta, len(rows) - 1))

    def _selected_audit_project(self) -> Optional[Path]:
        rows = self._get_audit_rows()
        if not rows or not self._audit_project_paths:
            return None
        index = max(0, min(self.audit_selection, len(rows) - 1))
        if index >= len(self._audit_project_paths):
            return None
        return self._audit_project_paths[index]

    def _next_missing_pipeline_name(self, row: Tuple[str, ...]) -> Optional[str]:
        checks = (
            (2, "Hash"),
            (3, "EXIF"),
            (4, "Histo"),
            (5, "Color"),
            (6, "Differential"),
            (7, "Weather"),
        )
        for idx, command_name in checks:
            if idx < len(row) and row[idx] != "X":
                if command_name == "Differential" and row[idx] == "CFG":
                    continue
                return command_name
        if len(row) > 9:
            scale_tokens = row[9].split()
            if any(token.startswith("-") for token in scale_tokens):
                return "Scale"
        return None

    def _focus_project_in_browser(self, project_path: Path) -> bool:
        self.cwd = self.settings.projects_root
        self.refresh_entries()
        if self._select_entry(project_path):
            return True
        self.cwd = project_path.parent
        self.refresh_entries()
        return self._select_entry(project_path)

    def _jump_to_selected_audit_project(self) -> None:
        project_path = self._selected_audit_project()
        if project_path is None:
            self.status = "No audit project selected"
            return
        rows = self._get_audit_rows()
        index = max(0, min(self.audit_selection, len(rows) - 1))
        command_name = self._next_missing_pipeline_name(rows[index]) if rows else None
        fallback = "Validate"
        self._select_command_by_name(command_name or fallback)
        if self._focus_project_in_browser(project_path):
            chosen = command_name or fallback
            self.status = f"Focused {self._format_project_display(project_path)} ({chosen} selected)"
            return
        self.status = f"Unable to focus {project_path}"

    def _run_next_missing_audit_pipeline(self, stdscr: "curses._CursesWindow") -> None:
        project_path = self._selected_audit_project()
        rows = self._get_audit_rows()
        if project_path is None or not rows:
            self.status = "No audit project selected"
            return
        index = max(0, min(self.audit_selection, len(rows) - 1))
        row = rows[index]
        if len(row) > 11 and row[11] == "ref_config_pending":
            self.status = "Populate 99CFG/color_references.json before running Differential"
            return
        next_command = self._next_missing_pipeline_name(rows[index])
        if not next_command:
            self.status = "No missing pipeline detected for selected project"
            return
        self._select_command_by_name(next_command)
        self.run_current_command(stdscr, target=project_path)

    def _invalidate_audit_cache(self) -> None:
        self._audit_cache = None
        self._audit_error = None
        self._audit_error_projects = []
        self._audit_project_paths = []
        self.audit_selection = 0
        self._image_counts.clear()
        self._camera_models.clear()

    def _count_project_images(self, project_dir: Path) -> int:
        cached = self._image_counts.get(project_dir)
        if cached is not None:
            return cached
        ten_src = project_dir / "10SRC"
        if not ten_src.exists():
            self._image_counts[project_dir] = 0
            return 0
        total = 0
        stack = [ten_src]
        try:
            while stack:
                current = stack.pop()
                try:
                    with os.scandir(current) as entries:
                        for entry in entries:
                            if entry.is_dir(follow_symlinks=False):
                                stack.append(Path(entry.path))
                            elif entry.is_file(follow_symlinks=False):
                                name = entry.name.lower()
                                if name.endswith(".jpg") or name.endswith(".jpeg"):
                                    total += 1
                except PermissionError:
                    self._image_counts[project_dir] = -1
                    return -1
        except Exception:
            self._image_counts[project_dir] = -1
            return -1
        self._image_counts[project_dir] = total
        return total

    def _get_audit_rows(self, force: bool = False) -> List[Tuple[str, ...]]:
        if not force and self._audit_cache and time.time() - self._audit_cache[0] < 10:
            _, rows, project_paths, err_projects = self._audit_cache
            self._audit_project_paths = project_paths
            self._audit_error_projects = err_projects
            return rows
        rows: List[Tuple[str, ...]] = []
        project_paths: List[Path] = []
        err_projects: List[str] = []
        errors: List[str] = []
        scaffold_set = set(validator_module.DEFAULT_SCAFFOLD)

        for label, root_path in self.root_sections:
            if not root_path.exists():
                errors.append(f"{label}: missing {root_path}")
                continue
            try:
                entries = sorted(
                    (
                        entry
                        for entry in os.scandir(root_path)
                        if entry.is_dir(follow_symlinks=False)
                    ),
                    key=lambda e: e.name.lower(),
                )
            except FileNotFoundError:
                errors.append(f"{label}: missing {root_path}")
                continue
            except PermissionError as exc:
                errors.append(f"{label}: {exc}")
                continue

            for entry in entries:
                project_path = Path(entry.path)
                display_name = entry.name if len(self.root_sections) == 1 else f"{entry.name} [{label}]"
                try:
                    row = validator_module.collect_project_row(project_path, display_name, scaffold_set)
                except Exception as exc:  # pragma: no cover - defensive
                    errors.append(f"Audit failed for {display_name}: {exc}")
                    continue
                project, _, mta_csv, coords_status, scl_csv, color_diff_status = row

                pipelines = {p for p in mta_csv.split(";") if p}
                image_count = self._count_project_images(project_path)
                if image_count < 0:
                    count_cell = "?"
                else:
                    count_cell = f"{image_count:,}".replace(",", ".")

                hash_cell = "X" if "00hash" in pipelines else "-"
                exif_cell = "X" if "10exif" in pipelines else "-"
                histo_cell = "X" if "20histo" in pipelines else "-"
                color_cell = "X" if color_diff_status != "missing_color" else "-"
                if color_diff_status == "ref_config_pending":
                    diff_cell = "CFG"
                else:
                    diff_cell = "X" if color_diff_status == "ok" else "-"
                weather_cell = "X" if "30weather" in pipelines else "-"

                gps_cell = "X" if coords_status == "populated" else "-"

                scl_entries = {p for p in scl_csv.split(";") if p}
                scale_markers = []
                for dirname, marker in (("0320", "S"), ("0520", "M"), ("0800", "N"), ("1920", "HD")):
                    if dirname in scl_entries:
                        scale_markers.append(marker)
                    else:
                        scale_markers.append("-" if len(marker) == 1 else "--")
                scale_cell = " ".join(scale_markers)

                cmr_cell = self._camera_models.get(project_path, "-")

                rows.append(
                    (
                        project,
                        count_cell,
                        hash_cell,
                        exif_cell,
                        histo_cell,
                        color_cell,
                        diff_cell,
                        weather_cell,
                        gps_cell,
                        scale_cell,
                        cmr_cell,
                        color_diff_status,
                    )
                )
                project_paths.append(project_path)
                err_dir = project_path / "91ERR"
                if err_dir.exists():
                    err_count = 0
                    try:
                        for root_dir, _, files in os.walk(err_dir):
                            err_count += len(files)
                            if err_count > 9999:
                                break
                    except OSError:
                        err_count = -1
                    if err_count == -1:
                        err_projects.append(f"{display_name} (unreadable)")
                    elif err_count > 0:
                        err_projects.append(f"{display_name} ({err_count} files)")
                    else:
                        try:
                            has_content = next(os.scandir(err_dir), None) is not None
                        except OSError:
                            err_projects.append(f"{display_name} (unreadable)")
                        else:
                            if has_content:
                                err_projects.append(f"{display_name} (dirs only)")

        err_projects.sort(key=str.lower)
        self._audit_cache = (time.time(), rows, project_paths, err_projects)
        self._audit_error = " | ".join(errors) if errors else None
        self._audit_project_paths = project_paths
        self._audit_error_projects = err_projects
        if self.audit_selection >= len(rows):
            self.audit_selection = max(0, len(rows) - 1)
        return rows

    def _info_lines(self, width: int) -> List[str]:
        command = self.commands[self.command_index]
        label_width = INFO_LABEL_WIDTH

        def fmt(label: str, value: object) -> str:
            return f"{label:<{label_width}}: {value}"

        script_path = command.script_path
        try:
            script_display = f"/{script_path.relative_to(INGEST_DIR.parent).as_posix()}"
        except ValueError:
            script_display = str(script_path)

        command_label = PROGRESS_LABELS.get(command.name, command.name)
        lines = [
            fmt("Command", f"{command_label} ({command.shortcut or '-'})"),
            fmt("Script", script_display),
            fmt("Available", "yes" if command.is_available() else "missing"),
            fmt("Dry mode", "ON" if self.dry_mode else "OFF"),
        ]
        if command.name == "Scale":
            lines.extend(self._scale_size_lines())
            lines.append(self._scale_workers_line())
        lines.append("")
        description = COMMAND_LONG_DESCRIPTIONS.get(command.name, command.description or "")
        if description:
            wrap_width = max(20, width - 2)
            wrapped = textwrap.wrap(description, width=wrap_width)
            lines.extend(wrapped)
            lines.append("")
        if self.entries:
            entry = self.entries[self.selection]
            lines.append(fmt("Selected", entry.name))
            summary = self._get_summary(entry, debounce=True)
            lines.append(fmt("Path", entry))
            if summary is None:
                lines.append(fmt("Size", "… (loading)"))
                lines.append(fmt("Span", "…"))
                lines.append(fmt("Actuations", "…"))
                lines.append(fmt("Process", "…"))
                lines.append(fmt("Scaling", "…"))
                lines.append(fmt("Location", "…"))
            else:
                if summary.size_bytes < 0:
                    size_text = "n/a (fast)"
                else:
                    size_text = self._format_size(summary.size_bytes) if summary.size_bytes else "0 B"
                lines.append(fmt("Size", size_text))
                if summary.time_span_days is not None:
                    span_text = self._format_span(summary.time_span_days)
                    if summary.span_source:
                        span_text += f" ({summary.span_source})"
                    lines.append(fmt("Span", span_text))
                else:
                    lines.append(fmt("Span", "n/a"))
                lines.append(fmt("Actuations", f"{summary.jpg_count}"))
                if summary.mta_status:
                    labels = []
                    for label in ("Hash", "EXIF", "Histograms", "Weather", "Astro"):
                        flag = summary.mta_status.get(label, False)
                        marker = "[X]" if flag else "[ ]"
                        labels.append(f"{label}:{marker}")
                    lines.append(fmt("Process", " ".join(labels)))
                else:
                    lines.append(fmt("Process", "(none)"))
                if summary.scaling:
                    formatted = []
                    for size in summary.scaling:
                        try:
                            formatted.append(f"{int(size):04d}")
                        except (ValueError, TypeError):
                            formatted.append(str(size))
                    lines.append(fmt("Scaling", ", ".join(formatted)))
                else:
                    lines.append(fmt("Scaling", "(none)"))
                if summary.location:
                    lines.append(fmt("Location", summary.location))
                else:
                    lines.append(fmt("Location", "(missing)"))
                if summary.errors:
                    lines.append("Errors:")
                    lines.extend(summary.errors[:3])
        else:
            lines.append("No entries")
        if self.last_output:
            lines.append("")
            lines.append("Last command output:")
            lines.extend(self.last_output[-(len(self.last_output)) :])
        return lines

    # ------------------------------ navigation ------------------------------
    def refresh_entries(self) -> None:
        self.entry_labels = {}
        self.entry_sections = {}
        self.section_order = []
        self.section_status = {}
        if not self.cwd.exists():
            self.status = f"Path missing: {self.cwd}"
            self.entries = []
            self.selection = 0
            return
        def list_dirs(path: Path) -> List[Path]:
            try:
                return [
                    entry
                    for entry in sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))
                    if entry.is_dir()
                ]
            except OSError:
                return []

        if self.cwd == self.settings.projects_root and self.root_sections:
            entries: List[Path] = []
            for label, root_path in self.root_sections:
                self.section_order.append(label)
                if not root_path.exists():
                    self.section_status[label] = f"(missing: {root_path})"
                    continue
                section_entries = list_dirs(root_path)
                if not section_entries:
                    self.section_status[label] = "(empty)"
                else:
                    for item in section_entries:
                        entries.append(item)
                        self.entry_sections[item] = label
            self.entries = entries
            self.selection = 0 if self.entries else 0
            self._reset_summary_pending()
            return

        entries = list_dirs(self.cwd)
        parent = self.cwd.parent
        if self.cwd != self.settings.projects_root:
            entries.insert(0, parent)
            self.entry_labels[parent] = "../"
        self.entries = entries
        self.selection = 0 if self.entries else 0
        self._reset_summary_pending()

    def move_selection(self, delta: int) -> None:
        if not self.entries:
            return
        self.selection = max(0, min(self.selection + delta, len(self.entries) - 1))
        self._reset_summary_pending()

    def _select_entry(self, entry: Path) -> bool:
        for idx, candidate in enumerate(self.entries):
            if candidate == entry:
                self.selection = idx
                return True
        return False

    def _select_index(self, index: int) -> None:
        if not self.entries:
            self.selection = 0
            return
        self.selection = max(0, min(index, len(self.entries) - 1))

    def _scale_size_lines(self) -> List[str]:
        options = sorted(
            set(DEFAULT_SCALE_SIZES)
            | self.scaler_custom_options
            | set(self.scaler_override or [])
        )
        selected = set(self.scaler_override or DEFAULT_SCALE_SIZES)
        tokens = [f"[{'X' if size in selected else ' '}] {size}" for size in options]
        if not tokens:
            return [f"{'Scale sizes':<{INFO_LABEL_WIDTH}}: (none)"]
        return [f"{'Scale sizes':<{INFO_LABEL_WIDTH}}: " + "  ".join(tokens)]

    def _scale_workers_line(self) -> str:
        workers = self.scaler_workers_override
        if workers is None:
            cpu_count = os.cpu_count() or 1
            return f"{'Scale workers':<{INFO_LABEL_WIDTH}}: auto ({cpu_count})"
        return f"{'Scale workers':<{INFO_LABEL_WIDTH}}: {workers}"

    def _resolve_scale_workers(self) -> int:
        if self.scaler_workers_override is not None:
            return max(1, self.scaler_workers_override)
        return max(1, os.cpu_count() or 1)

    def _progress_display(self) -> str:
        if not self._progress_task_name or not self.progress_line:
            return ""
        counts = self._progress_counts
        current = total = None
        percent = None
        if counts:
            current, total = counts
            percent = (current / total * 100.0) if total else None

        elapsed = time.monotonic() - self._progress_started if self._progress_started else 0.0
        estimate_total = None
        if percent and percent > 0:
            estimate_total = elapsed / (percent / 100.0)

        banner_parts = [f"In Progress: {self._progress_task_name}"]
        if self._progress_target:
            banner_parts.append(self._progress_target)
        banner_parts.append("[P][R][Q]")
        if current is not None and total is not None:
            banner_parts.append(f"{current}/{total}")
        if percent is not None:
            banner_parts.append(f"{percent:4.1f}%")
        if elapsed:
            elapsed_text = self._format_duration(elapsed)
            if estimate_total and estimate_total > elapsed:
                banner_parts.append(f"{elapsed_text} / {self._format_duration(estimate_total)}")
            else:
                banner_parts.append(elapsed_text)
        if self._progress_last_detail:
            banner_parts.append(self._progress_last_detail)
        return " | ".join(banner_parts)

    def _update_progress_counts(self, line: str) -> None:
        match = re.search(r"\[(\d+)/(\d+)\]", line)
        if not match:
            return
        rest = line[match.end() :].strip()
        if rest:
            self._progress_last_detail = rest
        current = int(match.group(1))
        total = int(match.group(2))
        if total <= 0:
            return
        current = max(0, min(current, total))
        self._progress_counts = (current, total)

    def _format_progress_text(self, frame: str) -> str:
        if not self._progress_counts:
            return frame
        current, total = self._progress_counts
        percent = (current / total * 100.0) if total else 0.0
        return f"{frame} {current}/{total} ({percent:5.1f}%)"

    def _prompt_line(self, stdscr: "curses._CursesWindow", prompt: str) -> str:
        height, width = stdscr.getmaxyx()
        y = height - 1
        stdscr.move(y, 0)
        stdscr.clrtoeol()
        _safe_addstr(stdscr, y, 0, prompt[:width])
        stdscr.refresh()

        curses.echo()
        try:
            try:
                curses.curs_set(1)
            except curses.error:
                pass
            start_x = min(len(prompt), max(0, width - 1))
            max_input = max(1, width - start_x - 1)
            try:
                raw = stdscr.getstr(y, start_x, max_input)
            except curses.error:
                raw = b""
        finally:
            curses.noecho()
            try:
                curses.curs_set(0)
            except curses.error:
                pass

        stdscr.move(y, 0)
        stdscr.clrtoeol()
        return raw.decode("utf-8", errors="ignore").strip()

    def configure_roots(self, stdscr: "curses._CursesWindow") -> None:
        sections: List[Tuple[str, Path]] = [(label, path) for label, path in self.root_sections]
        window: Optional["curses._CursesWindow"] = None
        try:
            while True:
                height, width = stdscr.getmaxyx()
                max_line = max(
                    (
                        len(f"{idx + 1:>2}. {label} -> {path}")
                        for idx, (label, path) in enumerate(sections)
                    ),
                    default=24,
                )
                win_height = min(height - 4, max(7, len(sections) + 6))
                win_width = min(width - 4, max(54, min(100, max_line + 6)))
                top = max(1, (height - win_height) // 2)
                left = max(2, (width - win_width) // 2)
                if window is None:
                    window = curses.newwin(win_height, win_width, top, left)
                    window.keypad(True)
                else:
                    try:
                        window.resize(win_height, win_width)
                        window.mvwin(top, left)
                    except curses.error:
                        pass
                window.erase()
                window.box()
                title = " Project Roots "
                _safe_addstr(window, 0, max(1, (win_width - len(title)) // 2), title[: win_width - 2])
                if sections:
                    for idx, (label, path) in enumerate(sections):
                        line = f"{idx + 1:>2}. {label} -> {path}"
                        _safe_addstr(window, 2 + idx, 2, line.ljust(win_width - 4)[: win_width - 4])
                else:
                    _safe_addstr(window, 2, 2, "(no roots configured)".ljust(win_width - 4)[: win_width - 4])
                hint = "A add  R remove  L relabel  Q done"
                _safe_addstr(window, win_height - 2, 2, hint.ljust(win_width - 4)[: win_width - 4])
                window.refresh()

                action = self._prompt_line(stdscr, "Config action [A/R/L/Q]: ").lower()
                if not action or action.startswith("q"):
                    break
                if action.startswith("a"):
                    new_path_text = self._prompt_line(stdscr, "New root path: ").strip()
                    if not new_path_text:
                        self.status = "Add cancelled (no path)"
                        continue
                    new_label = self._prompt_line(stdscr, "Label (blank=auto): ").strip()
                    resolved = Path(new_path_text).expanduser()
                    label = new_label or (resolved.name or str(resolved))
                    if any(resolved == existing for _, existing in sections):
                        self.status = f"Path already configured: {resolved}"
                        continue
                    sections.append((label, resolved))
                    self.status = f"Added root: {label}"
                    continue
                if action.startswith("r"):
                    target = self._prompt_line(stdscr, "Remove index/label/path: ").strip()
                    if not target:
                        self.status = "Remove cancelled"
                        continue
                    removed = False
                    if target.isdigit():
                        idx = int(target) - 1
                        if 0 <= idx < len(sections):
                            removed = True
                            removed_label, _ = sections.pop(idx)
                            self.status = f"Removed root {removed_label}"
                    if not removed:
                        for idx, (label, path) in enumerate(sections):
                            if label.lower() == target.lower() or str(path) == target:
                                sections.pop(idx)
                                removed = True
                                self.status = f"Removed root {label}"
                                break
                    if not removed:
                        self.status = f"No root matched '{target}'"
                    continue
                if action.startswith("l"):
                    target = self._prompt_line(stdscr, "Relabel index/label/path: ").strip()
                    if not target:
                        self.status = "Relabel cancelled"
                        continue
                    idx_match: Optional[int] = None
                    if target.isdigit():
                        idx = int(target) - 1
                        if 0 <= idx < len(sections):
                            idx_match = idx
                    if idx_match is None:
                        for idx, (label, path) in enumerate(sections):
                            if label.lower() == target.lower() or str(path) == target:
                                idx_match = idx
                                break
                    if idx_match is None:
                        self.status = f"No root matched '{target}'"
                        continue
                    new_label = self._prompt_line(stdscr, "New label: ").strip()
                    if not new_label:
                        self.status = "Label unchanged"
                        continue
                    path = sections[idx_match][1]
                    sections[idx_match] = (new_label, path)
                    self.status = f"Updated label to {new_label}"
                    continue
                self.status = f"Unknown action '{action}'"
        finally:
            if window is not None:
                window.erase()
                window.refresh()
                del window
                stdscr.touchwin()
                stdscr.refresh()

        self._apply_root_sections(sections)

    def configure_scale_sizes(self, stdscr: "curses._CursesWindow") -> None:
        command = self.commands[self.command_index]
        if command.name != "Scale":
            self.status = "Select the Scale command to edit sizes"
            return

        original_custom = set(self.scaler_custom_options)
        original_override = None if self.scaler_override is None else list(self.scaler_override)
        default_set = set(DEFAULT_SCALE_SIZES)
        custom_options = set(self.scaler_custom_options)
        selected = set(self.scaler_override or DEFAULT_SCALE_SIZES)
        options = sorted(default_set | custom_options | selected)
        if not options:
            options = list(DEFAULT_SCALE_SIZES)
            selected = set(DEFAULT_SCALE_SIZES)

        index = 0
        window = curses.newwin(1, 1, 0, 0)
        window.keypad(True)
        try:
            while True:
                height, width = stdscr.getmaxyx()
                win_height = min(height - 4, max(7, len(options) + 6))
                win_width = min(width - 8, max(30, min(60, max(len("Scale Sizes"), 24))))
                top = max(1, (height - win_height) // 2)
                left = max(2, (width - win_width) // 2)
                try:
                    window.resize(win_height, win_width)
                    window.mvwin(top, left)
                except curses.error:
                    pass

                window.erase()
                window.box()
                title = " Scale Sizes "
                title_x = max(1, (win_width - len(title)) // 2)
                _safe_addstr(window, 0, title_x, title[: win_width - 2])

                for row, size in enumerate(options):
                    marker = "X" if size in selected else " "
                    label = f"[{marker}] {size} px"
                    attr = curses.A_REVERSE if row == index else 0
                    _safe_addstr(window, 2 + row, 2, label.ljust(win_width - 4)[: win_width - 4], attr)

                hint = "Space toggle  A add  D delete  Enter save  Esc cancel"
                _safe_addstr(window, win_height - 3, 2, hint[: win_width - 4])
                summary = f"Selected: {', '.join(str(s) for s in sorted(selected))}" if selected else "Selected: (none)"
                _safe_addstr(window, win_height - 2, 2, summary[: win_width - 4])

                window.refresh()
                key = window.getch()

                if key in (curses.KEY_UP, ord("k")):
                    index = (index - 1) % len(options)
                    continue
                if key in (curses.KEY_DOWN, ord("j")):
                    index = (index + 1) % len(options)
                    continue
                if key == ord(" "):
                    size = options[index]
                    if size in selected:
                        selected.remove(size)
                    else:
                        selected.add(size)
                    continue
                if key in (ord("a"), ord("A")):
                    window.erase()
                    window.refresh()
                    value = self._prompt_line(stdscr, "Add size (px): ")
                    if not value:
                        continue
                    try:
                        new_size = int(value)
                    except ValueError:
                        self.status = "Enter a numeric pixel size"
                        continue
                    if new_size <= 0:
                        self.status = "Size must be positive"
                        continue
                    custom_options.add(new_size)
                    selected.add(new_size)
                    options = sorted(default_set | custom_options | selected)
                    index = options.index(new_size)
                    self.status = f"Added size {new_size}"
                    continue
                if key in (ord("d"), ord("D"), curses.KEY_DC):
                    size = options[index]
                    if size in default_set:
                        self.status = "Cannot delete default sizes"
                        continue
                    custom_options.discard(size)
                    selected.discard(size)
                    options = sorted(default_set | custom_options | selected)
                    if not options:
                        options = list(DEFAULT_SCALE_SIZES)
                        selected = set(DEFAULT_SCALE_SIZES)
                        custom_options.clear()
                    index = min(index, len(options) - 1)
                    self.status = f"Removed size {size}"
                    continue
                if key in KEY_ENTER:
                    if not selected:
                        self.status = "Select at least one size"
                        continue
                    if selected == default_set:
                        self.scaler_override = None
                        self.scaler_custom_options = set(size for size in custom_options if size not in default_set)
                        self.status = "Scale sizes reset to defaults"
                    else:
                        self.scaler_override = sorted(selected)
                        self.scaler_custom_options = set(size for size in options if size not in default_set)
                        self.status = "Scale sizes set to " + ", ".join(str(size) for size in sorted(selected))
                    break
                if key in (27, curses.KEY_EXIT):
                    self.scaler_override = (
                        None if original_override is None else list(original_override)
                    )
                    self.scaler_custom_options = set(original_custom)
                    self.status = "Scale sizes unchanged"
                    break
        finally:
            window.erase()
            window.refresh()
            del window
            stdscr.touchwin()
            stdscr.refresh()

    def configure_scale_workers(self, stdscr: "curses._CursesWindow") -> None:
        command = self.commands[self.command_index]
        if command.name != "Scale":
            self.status = "Select the Scale command to edit workers"
            return

        default_workers = max(1, os.cpu_count() or 1)
        prompt = f"Worker count (blank auto={default_workers}): "
        value = self._prompt_line(stdscr, prompt)
        if not value:
            self.scaler_workers_override = None
            self.status = f"Scale workers set to auto ({default_workers})"
            return
        try:
            workers = int(value)
        except ValueError:
            self.status = "Invalid worker count"
            return
        if workers < 1:
            self.status = "Worker count must be at least 1"
            return
        self.scaler_workers_override = workers
        self.status = f"Scale workers set to {workers}"

    # ------------------------------ histo helpers ------------------------------
    def _project_has_hashes(self, project: Path) -> bool:
        hash_dir = project / "30MTA" / "00hash"
        return self._dir_has_content(hash_dir)

    def _project_has_histograms(self, project: Path) -> bool:
        histo_dir = project / "30MTA" / "20histo"
        return self._dir_has_content(histo_dir)

    def _list_scl_subdirs(self, project: Path) -> List[str]:
        scl_root = project / "20SCL"
        if not scl_root.is_dir():
            return []
        try:
            subdirs = sorted(sub.name for sub in scl_root.iterdir() if sub.is_dir())
        except OSError:
            return []
        return subdirs

    def _choose_scl_subdir_window(
        self,
        stdscr: "curses._CursesWindow",
        project: Path,
        subdirs: List[str],
        default_subdir: Optional[str] = None,
    ) -> tuple[bool, Optional[str]]:
        if not subdirs:
            return False, None

        options = ["Use original 10SRC"] + subdirs
        default_index = 0
        if default_subdir and default_subdir in subdirs:
            default_index = subdirs.index(default_subdir) + 1
        index = default_index

        window = curses.newwin(1, 1, 0, 0)
        window.keypad(True)
        try:
            while True:
                height, width = stdscr.getmaxyx()
                win_height = min(height - 4, max(7, len(options) + 6))
                win_width = min(width - 6, max(40, min(80, len(project.name) + 28)))
                top = max(1, (height - win_height) // 2)
                left = max(2, (width - win_width) // 2)
                try:
                    window.resize(win_height, win_width)
                    window.mvwin(top, left)
                except curses.error:
                    pass

                window.erase()
                window.box()
                title = f" Histo source :: {project.name} "
                title_x = max(1, (win_width - len(title)) // 2)
                _safe_addstr(window, 0, title_x, title[: win_width - 2])

                for row, label in enumerate(options):
                    attr = curses.A_REVERSE if row == index else 0
                    marker = ">" if row == 0 else " "
                    option_label = label if row else f"{marker} {label}"
                    _safe_addstr(window, 2 + row, 2, option_label.ljust(win_width - 4)[: win_width - 4], attr)

                hint = "Enter select  Esc cancel  ↑/↓ move"
                _safe_addstr(window, win_height - 3, 2, hint[: win_width - 4])
                summary = (
                    "Current: 10SRC" if index == 0 else f"Current: {options[index]}"
                )
                _safe_addstr(window, win_height - 2, 2, summary[: win_width - 4])

                window.refresh()
                key = window.getch()
                if key in (curses.KEY_UP, ord("k")):
                    index = (index - 1) % len(options)
                    continue
                if key in (curses.KEY_DOWN, ord("j")):
                    index = (index + 1) % len(options)
                    continue
                if key in KEY_ENTER:
                    selection = None if index == 0 else subdirs[index - 1]
                    return False, selection
                if key in (27, curses.KEY_EXIT, ord("q"), ord("Q")):
                    return True, None
        finally:
            window.erase()
            window.refresh()
            del window
            stdscr.touchwin()
            stdscr.refresh()

    def _prepare_histo_args(
        self,
        stdscr: "curses._CursesWindow",
        project: Path,
        default_subdir: Optional[str] = None,
    ) -> tuple[bool, List[str]]:
        subdirs = self._list_scl_subdirs(project)
        if not subdirs:
            return False, []
        cancel, selection = self._choose_scl_subdir_window(stdscr, project, subdirs, default_subdir)
        if cancel:
            return True, []
        self.last_histo_scl = selection
        if selection:
            return False, ["--scl-subdir", selection]
        return False, []

    def _select_projects_for_hashing(self, stdscr: "curses._CursesWindow") -> List[Path]:
        project_dirs, display_map, errors = self._collect_project_dirs()
        candidates = [path for path in project_dirs if (path / "10SRC").is_dir()]
        if not candidates:
            if errors:
                self.status = errors[0]
            else:
                self.status = "No projects with 10SRC found"
            return []

        selected: Set[Path] = {
            path for path in candidates if not self._project_has_hashes(path)
        }
        if not selected:
            selected = set(candidates)

        index = 0
        window = curses.newwin(1, 1, 0, 0)
        window.keypad(True)
        try:
            while True:
                height, width = stdscr.getmaxyx()
                win_height = min(height - 4, max(7, len(candidates) + 6))
                label_width = max(len(display_map.get(p, p.name)) for p in candidates)
                win_width = min(width - 6, max(48, min(96, label_width + 26)))
                top = max(1, (height - win_height) // 2)
                left = max(2, (width - win_width) // 2)
                try:
                    window.resize(win_height, win_width)
                    window.mvwin(top, left)
                except curses.error:
                    pass

                window.erase()
                window.box()
                title = " Hash batch :: select projects "
                title_x = max(1, (win_width - len(title)) // 2)
                _safe_addstr(window, 0, title_x, title[: win_width - 2])

                for row, path in enumerate(candidates):
                    marker = "X" if path in selected else " "
                    has_hash = self._project_has_hashes(path)
                    status = "hashed" if has_hash else "missing"
                    display = display_map.get(path, path.name)
                    label = f"[{marker}] {display} ({status})"
                    attr = curses.A_REVERSE if row == index else 0
                    _safe_addstr(window, 2 + row, 2, label.ljust(win_width - 4)[: win_width - 4], attr)

                hint = "Space toggle  A all  N none  Enter run  Esc cancel"
                _safe_addstr(window, win_height - 3, 2, hint[: win_width - 4])
                summary = f"Selected: {len(selected)} / {len(candidates)}"
                _safe_addstr(window, win_height - 2, 2, summary[: win_width - 4])

                window.refresh()
                key = window.getch()
                if key in (curses.KEY_UP, ord("k")):
                    index = (index - 1) % len(candidates)
                    continue
                if key in (curses.KEY_DOWN, ord("j")):
                    index = (index + 1) % len(candidates)
                    continue
                if key == ord(" "):
                    path = candidates[index]
                    if path in selected:
                        selected.remove(path)
                    else:
                        selected.add(path)
                    continue
                if key in (ord("a"), ord("A")):
                    selected = set(candidates)
                    continue
                if key in (ord("n"), ord("N"), ord("d"), ord("D")):
                    selected.clear()
                    continue
                if key in KEY_ENTER:
                    if not selected:
                        self.status = "Select at least one project"
                        continue
                    ordered = [path for path in candidates if path in selected]
                    return ordered
                if key in (27, curses.KEY_EXIT, ord("q"), ord("Q")):
                    self.status = "Batch cancelled"
                    return []
        finally:
            window.erase()
            window.refresh()
            del window
            stdscr.touchwin()
            stdscr.refresh()

    def _run_import_wizard(self, stdscr: "curses._CursesWindow") -> None:
        definition = self.commands[self.command_index]
        script_path = definition.script_path
        if not script_path.exists():
            self.status = f"Missing script: {script_path}"
            return

        step_names = list(IMPORT_PIPELINE_STEPS.keys())
        step_hint = ",".join(step_names)

        source_input = self._prompt_line(stdscr, "Source path (required): ")
        if not source_input:
            self.status = "Import cancelled (no source provided)"
            return

        selection_prompt = self._prompt_line(
            stdscr,
            "Project selection [existing/new] (default existing): ",
        ).strip().lower()
        if selection_prompt in {"", "existing", "e"}:
            project_selection = "existing"
        elif selection_prompt in {"new", "n"}:
            project_selection = "new"
        else:
            self.status = f"Import cancelled (invalid selection: {selection_prompt})"
            return

        source_path = Path(source_input).expanduser()
        target_seed = self._determine_target_path()
        selected_project = self._project_root_for_path(target_seed) or target_seed
        destination_path: Path
        coordinates_lat: Optional[str] = None
        coordinates_lon: Optional[str] = None

        if project_selection == "existing":
            default_target = selected_project
            default_target_str = str(default_target)
            destination_prompt = self._prompt_line(
                stdscr, f"Existing project root [{default_target_str}]: "
            )
            destination_input = destination_prompt.strip() if destination_prompt else ""
            destination_value = destination_input or default_target_str
            if not destination_value:
                self.status = "Import cancelled (no destination)"
                return
            destination_path = Path(destination_value).expanduser()
        else:
            root_hint = self._projects_root_for(selected_project)
            default_name = source_path.name or "new_project"
            default_target = root_hint / default_name
            default_target_str = str(default_target)
            destination_prompt = self._prompt_line(
                stdscr, f"New project root [{default_target_str}]: "
            )
            destination_input = destination_prompt.strip() if destination_prompt else ""
            destination_value = destination_input or default_target_str
            if not destination_value:
                self.status = "Import cancelled (no destination)"
                return
            destination_path = Path(destination_value).expanduser()

            lat_prompt = self._prompt_line(
                stdscr,
                "Coordinates latitude (blank=template default): ",
            ).strip()
            lon_prompt = self._prompt_line(
                stdscr,
                "Coordinates longitude (blank=template default): ",
            ).strip()
            if bool(lat_prompt) ^ bool(lon_prompt):
                self.status = "Import cancelled (enter both latitude and longitude, or leave both blank)"
                return
            if lat_prompt and lon_prompt:
                try:
                    float(lat_prompt)
                    float(lon_prompt)
                except ValueError:
                    self.status = "Import cancelled (invalid coordinate value)"
                    return
                coordinates_lat = lat_prompt
                coordinates_lon = lon_prompt

        stages_prompt = self._prompt_line(
            stdscr,
            f"Stages comma list [{step_hint}] (blank=all): ",
        )
        selected_steps: List[str] = []
        if stages_prompt:
            tokens = [token.strip().lower() for token in stages_prompt.split(",") if token.strip()]
            if not tokens:
                self.status = "Import cancelled (invalid stages)"
                return
            invalid = [token for token in tokens if token not in step_names]
            if invalid:
                bad = ", ".join(invalid)
                self.status = f"Import cancelled (unknown stages: {bad})"
                return
            seen: List[str] = []
            for token in tokens:
                if token not in seen:
                    seen.append(token)
            selected_steps = seen

        mode_prompt = self._prompt_line(
            stdscr, "Import mode [link/copy/skip] (default link): "
        ).strip().lower()
        mode_value = mode_prompt or "link"
        if mode_value not in {"link", "copy", "skip"}:
            self.status = f"Import cancelled (invalid mode: {mode_value})"
            return
        copy_policy_value: Optional[str] = None
        if mode_value == "copy":
            copy_policy_prompt = self._prompt_line(
                stdscr,
                "Copy policy [incremental/strict] (default incremental, existing-name=skip): ",
            ).strip().lower()
            copy_policy_value = copy_policy_prompt or "incremental"
            if copy_policy_value not in {"incremental", "strict"}:
                self.status = f"Import cancelled (invalid copy policy: {copy_policy_value})"
                return

        dry_prompt = self._prompt_line(stdscr, "Dry run? (y/N): ").strip().lower()
        dry_run = dry_prompt.startswith("y")

        verbose_prompt = self._prompt_line(stdscr, "Verbose output? (y/N): ").strip().lower()
        verbose = verbose_prompt.startswith("y")

        command: List[str] = [
            sys.executable,
            str(script_path),
            "--source",
            str(source_path),
            "--destination",
            str(destination_path),
            "--project-selection",
            project_selection,
            "--import-mode",
            mode_value,
        ]
        if copy_policy_value:
            command.extend(["--copy-policy", copy_policy_value])
            command.extend(["--existing-file-policy", "skip"])
        if coordinates_lat is not None and coordinates_lon is not None:
            command.extend(["--coordinates-lat", coordinates_lat, "--coordinates-lon", coordinates_lon])
        for step in selected_steps:
            command.extend(["--step", step])
        if dry_run:
            command.append("--dry-run")
        if verbose:
            command.append("--verbose")

        label_target = destination_path.name or destination_path.as_posix()
        label = f"Import into {label_target}"
        self._progress_task_name = PROGRESS_LABELS.get("Import", "Import")
        self._progress_target = label_target
        self._progress_started = time.monotonic()
        self._progress_counts = None
        self._progress_last_detail = ""
        self.progress_line = ""

        self._run_command_with_progress(stdscr, command, label, destination_path)

    def _run_sd_ingest_wizard(self, stdscr: "curses._CursesWindow") -> None:
        script_path = INGEST_DIR / "sd.py"
        if not script_path.exists():
            self.status = f"Missing script: {script_path}"
            return

        target_seed = self._determine_target_path()
        selected_project = self._project_root_for_path(target_seed) or target_seed
        project_selection_prompt = self._prompt_line(
            stdscr,
            "Project selection [existing/new] (default existing): ",
        ).strip().lower()
        if project_selection_prompt in {"", "existing", "e"}:
            project_selection = "existing"
        elif project_selection_prompt in {"new", "n"}:
            project_selection = "new"
        else:
            self.status = f"SD ingest cancelled (invalid selection: {project_selection_prompt})"
            return

        coordinates_lat: Optional[str] = None
        coordinates_lon: Optional[str] = None
        if project_selection == "existing":
            default_target = selected_project
            default_target_str = str(default_target)
            destination_prompt = self._prompt_line(
                stdscr, f"Existing project root [{default_target_str}]: "
            )
            destination_value = destination_prompt.strip() if destination_prompt else ""
            destination_value = destination_value or default_target_str
            if not destination_value:
                self.status = "SD ingest cancelled (no destination)"
                return
            destination_path = Path(destination_value).expanduser()
        else:
            root_hint = self._projects_root_for(selected_project)
            default_target = root_hint / f"new_project_{date.today().isoformat()}"
            default_target_str = str(default_target)
            destination_prompt = self._prompt_line(
                stdscr, f"New project root [{default_target_str}]: "
            )
            destination_value = destination_prompt.strip() if destination_prompt else ""
            destination_value = destination_value or default_target_str
            if not destination_value:
                self.status = "SD ingest cancelled (no destination)"
                return
            destination_path = Path(destination_value).expanduser()

            lat_prompt = self._prompt_line(
                stdscr,
                "Coordinates latitude (blank=template default): ",
            ).strip()
            lon_prompt = self._prompt_line(
                stdscr,
                "Coordinates longitude (blank=template default): ",
            ).strip()
            if bool(lat_prompt) ^ bool(lon_prompt):
                self.status = "SD ingest cancelled (enter both latitude and longitude, or leave both blank)"
                return
            if lat_prompt and lon_prompt:
                try:
                    float(lat_prompt)
                    float(lon_prompt)
                except ValueError:
                    self.status = "SD ingest cancelled (invalid coordinate value)"
                    return
                coordinates_lat = lat_prompt
                coordinates_lon = lon_prompt

        rename_prompt = self._prompt_line(
            stdscr,
            "Rename mode [keep/exif-datetime/exif-camera-counter] (default keep): ",
        ).strip().lower()
        rename_mode = rename_prompt or "keep"
        if rename_mode not in {"keep", "exif-datetime", "exif-camera-counter"}:
            self.status = f"SD ingest cancelled (invalid rename mode: {rename_mode})"
            return

        file_list_prompt = self._prompt_line(
            stdscr,
            "File list mode [new/append/overwrite] (default new): ",
        ).strip().lower()
        file_list_mode = file_list_prompt or "new"
        if file_list_mode not in {"new", "append", "overwrite"}:
            self.status = f"SD ingest cancelled (invalid file-list mode: {file_list_mode})"
            return

        preflight_prompt = self._prompt_line(stdscr, "Decode preflight? (Y/n): ").strip().lower()
        preflight_decode = not preflight_prompt or not preflight_prompt.startswith("n")

        verify_prompt = self._prompt_line(stdscr, "Strict verify after import? (Y/n): ").strip().lower()
        verify_strict = not verify_prompt or not verify_prompt.startswith("n")

        preview_prompt = self._prompt_line(stdscr, "Preview rename mapping rows? (y/N): ").strip().lower()
        preview_renames = preview_prompt.startswith("y")

        dry_prompt = self._prompt_line(stdscr, "Dry run? (y/N): ").strip().lower()
        dry_run = dry_prompt.startswith("y")

        verbose_prompt = self._prompt_line(stdscr, "Verbose output? (y/N): ").strip().lower()
        verbose = verbose_prompt.startswith("y")

        command: List[str] = [
            sys.executable,
            str(script_path),
            "--select",
            "--ingest",
            str(destination_path),
            "--project-selection",
            project_selection,
            "--ingest-rename-mode",
            rename_mode,
            "--ingest-file-list-mode",
            file_list_mode,
        ]
        if coordinates_lat is not None and coordinates_lon is not None:
            command.extend(
                [
                    "--project-coordinates-lat",
                    coordinates_lat,
                    "--project-coordinates-lon",
                    coordinates_lon,
                ]
            )
        if preflight_decode:
            command.append("--ingest-preflight-decode")
        if verify_strict:
            command.append("--ingest-verify-strict")
        if preview_renames:
            command.append("--ingest-preview-renames")
        if dry_run:
            command.append("--ingest-dry-run")
        if verbose:
            command.append("--ingest-verbose")

        label_target = destination_path.name or destination_path.as_posix()
        label = f"SD ingest into {label_target}"
        self._progress_task_name = PROGRESS_LABELS.get("SDIngest", "SD Ingest")
        self._progress_target = label_target
        self._progress_started = time.monotonic()
        self._progress_counts = None
        self._progress_last_detail = ""
        self.progress_line = ""

        self._run_interactive_command(stdscr, command, label, destination_path)

    def _run_hash_batch(self, stdscr: "curses._CursesWindow") -> None:
        projects = self._select_projects_for_hashing(stdscr)
        if not projects:
            return

        script_path = INGEST_DIR / "hasher.py"
        for project in projects:
            command = [sys.executable, str(script_path), "--project-root", str(project)]
            display_name = self._format_project_display(project)
            label = f"Hash on {display_name}"
            self._progress_task_name = PROGRESS_LABELS.get("Hash", "Hash")
            self._progress_target = display_name
            self._progress_started = time.monotonic()
            self._progress_counts = None
            self._progress_last_detail = ""
            self.progress_line = ""
            return_code = self._run_command_with_progress(stdscr, command, label, project)
            if return_code and return_code != 0:
                self.status = f"Batch halted: {display_name} failed (code {return_code})"
                return

        self.status = f"Hash batch complete ({len(projects)})"

    def _select_projects_missing_histograms(self, stdscr: "curses._CursesWindow") -> List[Path]:
        project_dirs, display_map, errors = self._collect_project_dirs()
        candidates = [
            path
            for path in project_dirs
            if (path / "10SRC").is_dir() and not self._project_has_histograms(path)
        ]
        if not candidates:
            if errors:
                self.status = errors[0]
            else:
                self.status = "No projects without histograms"
            return []

        selected: Set[Path] = set(candidates)
        index = 0
        window = curses.newwin(1, 1, 0, 0)
        window.keypad(True)
        try:
            while True:
                height, width = stdscr.getmaxyx()
                win_height = min(height - 4, max(7, len(candidates) + 6))
                label_width = max(len(display_map.get(p, p.name)) for p in candidates)
                win_width = min(width - 6, max(44, min(90, label_width + 20)))
                top = max(1, (height - win_height) // 2)
                left = max(2, (width - win_width) // 2)
                try:
                    window.resize(win_height, win_width)
                    window.mvwin(top, left)
                except curses.error:
                    pass

                window.erase()
                window.box()
                title = " Histo batch :: select projects "
                title_x = max(1, (win_width - len(title)) // 2)
                _safe_addstr(window, 0, title_x, title[: win_width - 2])

                for row, path in enumerate(candidates):
                    marker = "X" if path in selected else " "
                    display = display_map.get(path, path.name)
                    label = f"[{marker}] {display}"
                    attr = curses.A_REVERSE if row == index else 0
                    _safe_addstr(window, 2 + row, 2, label.ljust(win_width - 4)[: win_width - 4], attr)

                hint = "Space toggle  A all  N none  Enter run  Esc cancel"
                _safe_addstr(window, win_height - 3, 2, hint[: win_width - 4])
                summary = f"Selected: {len(selected)} / {len(candidates)}"
                _safe_addstr(window, win_height - 2, 2, summary[: win_width - 4])

                window.refresh()
                key = window.getch()
                if key in (curses.KEY_UP, ord("k")):
                    index = (index - 1) % len(candidates)
                    continue
                if key in (curses.KEY_DOWN, ord("j")):
                    index = (index + 1) % len(candidates)
                    continue
                if key == ord(" "):
                    path = candidates[index]
                    if path in selected:
                        selected.remove(path)
                    else:
                        selected.add(path)
                    continue
                if key in (ord("a"), ord("A")):
                    selected = set(candidates)
                    continue
                if key in (ord("n"), ord("N"), ord("d"), ord("D")):
                    selected.clear()
                    continue
                if key in KEY_ENTER:
                    if not selected:
                        self.status = "Select at least one project"
                        continue
                    ordered = [path for path in candidates if path in selected]
                    return ordered
                if key in (27, curses.KEY_EXIT, ord("q"), ord("Q")):
                    self.status = "Batch cancelled"
                    return []
        finally:
            window.erase()
            window.refresh()
            del window
            stdscr.touchwin()
            stdscr.refresh()

    def _run_histo_batch(self, stdscr: "curses._CursesWindow") -> None:
        projects = self._select_projects_missing_histograms(stdscr)
        if not projects:
            return

        script_path = INGEST_DIR / "histo.py"
        for project in projects:
            cancelled, extra_args = self._prepare_histo_args(
                stdscr, project, default_subdir=self.last_histo_scl
            )
            if cancelled:
                self.status = "Batch cancelled"
                return
            command = [sys.executable, str(script_path), "--project-root", str(project)]
            command.extend(extra_args)
            display_name = self._format_project_display(project)
            label = f"Histo on {display_name}"
            self._progress_task_name = PROGRESS_LABELS.get("Histo", "Histo")
            self._progress_target = display_name
            self._progress_started = time.monotonic()
            self._progress_counts = None
            self._progress_last_detail = ""
            self.progress_line = ""
            return_code = self._run_command_with_progress(stdscr, command, label, project)
            if return_code and return_code != 0:
                self.status = f"Batch halted: {display_name} failed (code {return_code})"
                return

        self.status = f"Histo batch complete ({len(projects)})"

    # ------------------------------ summaries ------------------------------
    def _reset_summary_pending(self) -> None:
        self.summary_pending_path = None
        self.summary_pending_since = 0.0

    def _invalidate_summary(self, entry: Path) -> None:
        self.summary_cache.pop(entry, None)
        if self.summary_pending_path == entry:
            self._reset_summary_pending()
        self._image_counts.pop(entry, None)

    def _get_summary(self, entry: Path, debounce: bool = False) -> Optional[ProjectSummary]:
        summary = self.summary_cache.get(entry)
        if summary is not None:
            return summary
        if not debounce:
            summary = self._compute_project_summary(entry)
            self.summary_cache[entry] = summary
            return summary
        now = time.monotonic()
        if self.summary_pending_path != entry:
            self.summary_pending_path = entry
            self.summary_pending_since = now
            return None
        if now - self.summary_pending_since < SUMMARY_DEBOUNCE_SECONDS:
            return None
        summary = self._compute_project_summary(entry)
        self.summary_cache[entry] = summary
        self.summary_pending_path = None
        return summary

    def _compute_project_summary(self, entry: Path) -> ProjectSummary:
        summary = ProjectSummary(size_bytes=-1)
        if not entry.exists():
            summary.errors.append("Path missing")
            return summary

        src_root = entry / "10SRC"
        min_day: Optional[str] = None
        max_day: Optional[str] = None
        scan_started = time.monotonic()
        scanned_files = 0
        truncated = False
        if src_root.exists():
            try:
                for root, _, files in os.walk(src_root):
                    root_path = Path(root)
                    try:
                        rel_parts = root_path.relative_to(src_root).parts
                    except ValueError:
                        rel_parts = ()

                    date_token = next((p for p in rel_parts if DATE_FOLDER_PATTERN.fullmatch(p)), None)
                    jpg_in_dir = 0
                    for filename in files:
                        if filename.lower().endswith((".jpg", ".jpeg")):
                            summary.jpg_count += 1
                            jpg_in_dir += 1
                        scanned_files += 1
                        if scanned_files >= SUMMARY_SCAN_MAX_FILES:
                            truncated = True
                            break
                        if (time.monotonic() - scan_started) >= SUMMARY_SCAN_MAX_SECONDS:
                            truncated = True
                            break

                    if date_token and jpg_in_dir:
                        if min_day is None or date_token < min_day:
                            min_day = date_token
                        if max_day is None or date_token > max_day:
                            max_day = date_token

                    if truncated:
                        break
            except PermissionError:
                summary.errors.append("Permission denied while scanning 10SRC")
            except OSError:
                summary.errors.append("Failed to scan 10SRC")
        else:
            summary.errors.append("10SRC missing")

        if truncated:
            summary.errors.append("Summary partial (scan budget)")

        if min_day and max_day:
            try:
                min_date = date.fromisoformat(min_day)
                max_date = date.fromisoformat(max_day)
            except ValueError:
                pass
            else:
                if max_date >= min_date:
                    summary.time_span_days = float((max_date - min_date).days)
                    summary.span_source = "10SRC dates"

        mta_map = {
            "00hash": "Hash",
            "10exif": "EXIF",
            "20histo": "Histograms",
            "21color": "Color",
            "22diff": "Differential",
            "30weather": "Weather",
            "40astro": "Astro",
            "50yolo": "Yolo",
        }
        mta_dir = entry / "30MTA"
        status = {}
        if mta_dir.exists():
            for folder, label in mta_map.items():
                status[label] = self._dir_has_content(mta_dir / folder)
        summary.mta_status = status

        scl_dir = entry / "20SCL"
        scaling = []
        if scl_dir.exists():
            try:
                for sub in sorted(scl_dir.iterdir(), key=lambda p: p.name):
                    if sub.is_dir() and self._dir_has_content(sub):
                        scaling.append(sub.name)
            except OSError:
                summary.errors.append("Failed to scan 20SCL")
        summary.scaling = scaling

        coord_path = entry / "99CFG" / "coordinates.json"
        coord_status, coord_label = validator_module.inspect_coordinates(coord_path)
        if coord_status == "missing":
            summary.location = ""
        elif coord_status == "invalid_json":
            summary.location = "<invalid coordinates.json>"
        elif coord_status == "unreadable":
            summary.location = "<unreadable coordinates.json>"
        else:
            summary.location = coord_label or "<unnamed location>"

        return summary

    def _dir_has_content(self, path: Path) -> bool:
        if not path.exists() or not path.is_dir():
            return False
        try:
            with os.scandir(path) as entries:
                for entry in entries:
                    return True
        except OSError:
            return False
        return False

    def _format_size(self, size_bytes: int) -> str:
        if size_bytes >= 1 << 40:
            return f"{size_bytes / (1 << 40):.2f} TB"
        if size_bytes >= 1 << 30:
            return f"{size_bytes / (1 << 30):.2f} GB"
        if size_bytes >= 1 << 20:
            return f"{size_bytes / (1 << 20):.2f} MB"
        if size_bytes >= 1 << 10:
            return f"{size_bytes / (1 << 10):.0f} KB"
        return f"{size_bytes} B"

    def _format_span(self, days: float) -> str:
        if days < 1:
            hours = days * 24
            if hours < 1:
                minutes = hours * 60
                return f"{minutes:.1f} min"
            return f"{hours:.1f} hrs"
        return f"{days:.1f} days"

    def _format_duration(self, seconds: float) -> str:
        total_seconds = max(0, int(seconds))
        days, rem = divmod(total_seconds, 86400)
        hours, rem = divmod(rem, 3600)
        minutes, secs = divmod(rem, 60)
        if days:
            return f"{days}d {hours:02}:{minutes:02}"
        if hours:
            return f"{hours:02}:{minutes:02}"
        return f"{minutes:02}:{secs:02}"

    def open_selected(self) -> None:
        if not self.entries:
            return
        target = self.entries[self.selection]
        if target == self.cwd.parent and self.cwd != self.settings.projects_root:
            self.cwd = target
            self.refresh_entries()
            return
        if target.is_dir():
            self.history.append(HistoryEntry(self.cwd, self.selection, target))
            self.cwd = target
            self.refresh_entries()
            self._reset_summary_pending()

    def go_back(self) -> None:
        restored = self.history.pop() if self.history else None
        if restored is None:
            self.cwd = self.settings.projects_root
            self.refresh_entries()
            self._reset_summary_pending()
            return

        self.cwd = restored.cwd
        self.refresh_entries()

        if restored.entered and self._select_entry(restored.entered):
            pass
        else:
            self._select_index(restored.selection)

        self._reset_summary_pending()

    # ------------------------------ tasks ------------------------------
    def cycle_command(self, direction: int) -> None:
        if not self.commands:
            return
        self.command_index = (self.command_index + direction) % len(self.commands)
        command = self.commands[self.command_index]
        label = command.menu_label or command.name
        self.status = f"Selected command: {label}"
        self.menu_focus_row = 0
        self._sync_menu_selection()

    def toggle_dry_mode(self) -> None:
        self.dry_mode = not self.dry_mode
        mode = "ON" if self.dry_mode else "OFF"
        self.status = f"Dry mode {mode}"

    def select_command_by_shortcut(self, key: int) -> bool:
        if not self.commands:
            return False
        try:
            char = chr(key).upper()
        except ValueError:
            return False
        for idx, command in enumerate(self.commands):
            if command.shortcut and command.shortcut.upper() == char:
                self.command_index = idx
                label = command.menu_label or command.name
                self.status = f"Selected command: {label}"
                self.menu_focus_row = 0
                self._sync_menu_selection()
                return True
        return False

    def run_current_command(
        self, stdscr: "curses._CursesWindow", target: Optional[Path] = None
    ) -> None:
        if not self.commands:
            self.status = "No commands configured"
            return
        definition = self.commands[self.command_index]
        if definition.name == "HashBatch":
            self._run_hash_batch(stdscr)
            return
        if definition.name == "HistoBatch":
            self._run_histo_batch(stdscr)
            return
        if definition.name == "Config":
            self.configure_roots(stdscr)
            return
        if definition.name == "Audit":
            rows = self._get_audit_rows(force=True)
            self._progress_task_name = ""
            self.progress_line = ""
            self._progress_target = ""
            count_text = f"{len(rows)} projects" if rows else "no projects"
            self.status = f"Audit refreshed ({count_text})"
            return
        if definition.name == "Import":
            self._run_import_wizard(stdscr)
            return
        if definition.name == "SDIngest":
            self._run_sd_ingest_wizard(stdscr)
            return
        script_path = definition.script_path
        if not script_path.exists():
            self.status = f"Missing script: {script_path}"
            return
        raw_target_path = target or self._determine_target_path()
        target_path = raw_target_path
        validate_mode: Optional[str] = None
        if definition.name == "Validate":
            project_target = self._project_root_for_path(raw_target_path)
            if project_target is not None:
                target_path = project_target
                validate_mode = "self"
            else:
                validate_mode = "children"
        elif definition.name in PROJECT_ROOT_COMMANDS:
            project_target = self._project_root_for_path(raw_target_path)
            if project_target is None:
                label = definition.menu_label or definition.name
                self.status = f"Select a project directory for {label}"
                return
            target_path = project_target

        command = [sys.executable, str(script_path)]
        target_mode = definition.target_mode or "positional"
        if target_mode == "positional":
            command.append(str(target_path))
        elif target_mode == "flag":
            flag = definition.target_flag or "--project-root"
            command.extend([flag, str(target_path)])
        elif target_mode == "none":
            pass
        else:
            self.status = f"Unknown target mode: {target_mode}"
            return
        extra_args = list(definition.extra_args)
        if definition.name == "Validate":
            extra_args.extend(["--mode", validate_mode or "children"])
        if definition.name == "Histo":
            cancelled, histo_args = self._prepare_histo_args(
                stdscr, target_path, default_subdir=self.last_histo_scl
            )
            if cancelled:
                self.status = "Histo cancelled"
                return
            extra_args.extend(histo_args)
        if definition.name == "Scale":
            workers_value = self._resolve_scale_workers()
            extra_args.extend(["--workers", str(workers_value)])
            sizes = self.scaler_override or DEFAULT_SCALE_SIZES
            extra_args.extend(["--sizes", *[str(size) for size in sizes]])
            source_dir = target_path / "10SRC"
            extra_args.extend(["--source", str(source_dir)])
            if "--verbose" not in extra_args:
                extra_args.append("--verbose")
        if definition.name == "DBAudit":
            root_path = self._projects_root_for(target_path)
            extra_args.extend(["--projects-root", str(root_path)])
            project_candidate: Optional[Path] = None
            candidate = target_path
            while True:
                if candidate == root_path or candidate.parent == candidate:
                    break
                if candidate.parent == root_path:
                    project_candidate = candidate
                    break
                candidate = candidate.parent
            if project_candidate is not None:
                extra_args.extend(["--project", project_candidate.name])
        command.extend(extra_args)
        label_text = definition.menu_label or definition.name
        target_display = self._format_project_display(target_path)
        label = f"{label_text} on {target_display}"
        self._progress_task_name = PROGRESS_LABELS.get(definition.name, definition.name)
        self._progress_target = target_display
        self._progress_started = time.monotonic()
        self._progress_counts = None
        self._progress_last_detail = ""
        self.progress_line = ""
        self._run_command_with_progress(stdscr, command, label, target_path)

    def _determine_target_path(self) -> Path:
        if not self.entries:
            return self.cwd
        entry = self.entries[self.selection]
        return entry

    def _run_interactive_command(
        self,
        stdscr: "curses._CursesWindow",
        command: List[str],
        label: str,
        target: Optional[Path] = None,
    ) -> int:
        self._progress_counts = None
        self.progress_line = ""
        self._progress_last_detail = ""

        command_str = " ".join(shlex.quote(part) for part in command)
        if self.dry_mode:
            self.last_output = [f"[DRY RUN] {command_str}"]
            self.status = f"{label} (dry)"
            self._progress_task_name = ""
            self._progress_target = ""
            self._progress_started = 0.0
            return 0

        try:
            curses.def_prog_mode()
        except curses.error:
            pass
        try:
            curses.endwin()
        except curses.error:
            pass

        return_code = 1
        failure: Optional[str] = None
        try:
            result = subprocess.run(command, check=False)
            return_code = int(result.returncode)
        except Exception as exc:  # pragma: no cover - defensive
            failure = str(exc)
            return_code = 1
        finally:
            try:
                curses.reset_prog_mode()
                curses.curs_set(0)
                stdscr.keypad(True)
                stdscr.nodelay(False)
                stdscr.touchwin()
                stdscr.refresh()
            except curses.error:
                pass

        if failure is not None:
            self.status = f"{label} failed to start: {failure}"
            self.last_output = [f"Error: {failure}", f"$ {command_str}"]
        elif return_code == 0:
            self.status = f"{label} completed"
            self.last_output = [f"$ {command_str}", "exit code 0"]
            if target is not None:
                self._invalidate_summary(target)
        else:
            self.status = f"{label} failed (code {return_code})"
            self.last_output = [f"$ {command_str}", f"exit code {return_code}"]

        self._progress_task_name = ""
        self._progress_target = ""
        self._progress_started = 0.0
        self._progress_counts = None
        self._progress_last_detail = ""
        self.progress_line = ""
        self._invalidate_audit_cache()
        return return_code

    def _run_command_with_progress(
        self,
        stdscr: "curses._CursesWindow",
        command: List[str],
        label: str,
        target: Optional[Path] = None,
    ) -> int:
        output_store: List[str] = []
        return_code: Optional[int] = None
        self._progress_counts = None
        self.progress_line = ""

        if self.dry_mode:
            command_str = " ".join(shlex.quote(part) for part in command)
            self.last_output = [f"[DRY RUN] {command_str}"]
            self.status = f"{label} (dry)"
            time.sleep(0.3)
            self._progress_task_name = ""
            self._progress_target = ""
            self._progress_started = 0.0
            self._progress_counts = None
            self._progress_last_detail = ""
            self.progress_line = ""
            return 0

        try:
            process = subprocess.Popen(
                command,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception as exc:  # pragma: no cover - defensive
            self.status = f"{label} failed to start: {exc}"
            self.last_output = [f"Error: {exc}"]
            self._progress_task_name = ""
            self._progress_target = ""
            self._progress_started = 0.0
            self._progress_counts = None
            self._progress_last_detail = ""
            self.progress_line = ""
            return 1

        def reader() -> None:
            if not process.stdout:
                return
            for raw_line in process.stdout:
                line = raw_line.rstrip("\n")
                output_store.append(line)
                self._update_progress_counts(line)

        reader_thread = threading.Thread(target=reader, daemon=True)
        reader_thread.start()

        progress_index = 0
        stdscr.nodelay(True)
        try:
            while process.poll() is None:
                frame = PROGRESS_FRAMES[progress_index % len(PROGRESS_FRAMES)]
                progress_index += 1
                progress_text = self._format_progress_text(frame)
                self.progress_line = progress_text
                self.status = self._progress_display()
                self.draw(stdscr)
                try:
                    key = stdscr.getch()
                    if key in (ord("p"), ord("P")):
                        self.status = f"{label}: pause not yet available"
                    elif key in (ord("c"), ord("C")):
                        self.status = f"{label}: cancel not yet available"
                except curses.error:
                    pass
                time.sleep(0.1)
        finally:
            stdscr.nodelay(False)

        reader_thread.join(timeout=0.5)
        if process.stdout:
            process.stdout.close()
        return_code = process.wait()

        if return_code == 0:
            self.status = f"{label} completed"
            if target is not None:
                self._invalidate_summary(target)
        else:
            self.status = f"{label} failed (code {return_code})"
        self.last_output = output_store[-8:]
        self.progress_line = ""
        self._progress_counts = None
        self.draw(stdscr)
        time.sleep(0.2)
        self._progress_task_name = ""
        self._progress_target = ""
        self._progress_started = 0.0
        self._progress_last_detail = ""
        self._invalidate_audit_cache()
        return return_code

    # ------------------------------ main loop ------------------------------
    def run(self) -> None:
        if not sys.stdin.isatty() or not sys.stdout.isatty():
            raise RuntimeError("TTY required to launch Ingest Commander")
        try:
            curses.wrapper(self._curses_main)
        except curses.error as exc:  # pragma: no cover - runtime safeguard
            raise RuntimeError(f"Curses initialization failed: {exc}") from exc

    def _curses_main(self, stdscr: "curses._CursesWindow") -> None:
        curses.curs_set(0)
        stdscr.keypad(True)
        self._init_colors()
        self.entries = []
        self.refresh_entries()
        while True:
            self.draw(stdscr)
            try:
                key = stdscr.getch()
            except curses.error:
                continue
            if key in (ord("q"), ord("Q"), curses.KEY_F10):
                break
            if key == curses.KEY_F9:
                if self.menu_open:
                    self.menu_open = False
                    self.menu_focus_row = 0
                    self.status = "Menu closed"
                else:
                    self._sync_menu_selection()
                    self.menu_open = True
                    commands = self._get_menu_command_names(self.menu_index)
                    if commands:
                        self.menu_focus_row = 1
                        self.submenu_index %= len(commands)
                        self._select_command_by_name(commands[self.submenu_index])
                    else:
                        self.menu_focus_row = 0
                    self.status = "Menu opened"
                continue
            if self.menu_open:
                self._handle_menu_navigation(stdscr, key)
                continue
            active_command = self.commands[self.command_index] if self.commands else None
            if key == curses.KEY_UP:
                if active_command and active_command.name == "Audit":
                    self._move_audit_selection(-1)
                else:
                    self.move_selection(-1)
            elif key == curses.KEY_DOWN:
                if active_command and active_command.name == "Audit":
                    self._move_audit_selection(1)
                else:
                    self.move_selection(1)
            elif key in (curses.KEY_LEFT, curses.KEY_BTAB, curses.KEY_F7):
                self._sync_menu_selection()
                self.menu_open = True
                self.menu_focus_row = 0
                self._handle_menu_navigation(stdscr, key)
                self.status = "Menu opened"
            elif key in (curses.KEY_RIGHT, curses.KEY_F6):
                self._sync_menu_selection()
                self.menu_open = True
                self.menu_focus_row = 0
                self._handle_menu_navigation(stdscr, key)
                self.status = "Menu opened"
            elif key in KEY_ENTER:
                if active_command and active_command.name == "Audit":
                    self._jump_to_selected_audit_project()
                else:
                    self.open_selected()
            elif key in (curses.KEY_BACKSPACE, 127):
                self.go_back()
            elif key == curses.KEY_F5:
                self.run_current_command(stdscr)
            elif key in (ord("p"), ord("P")) and active_command and active_command.name == "Audit":
                self._run_next_missing_audit_pipeline(stdscr)
            elif key in (ord("d"), ord("D")):
                self.toggle_dry_mode()
            elif key in (ord("r"), ord("R")):
                self.configure_scale_sizes(stdscr)
            elif key == curses.KEY_F8:
                self.configure_scale_workers(stdscr)
            elif key == curses.KEY_F1:
                self.status = (
                    "↑/↓ move, Enter open/jump, P run next missing (Audit), Backspace up, F9 menu, ←/→ menu nav, R size picker, F8 workers, F5 run/refresh, D dry, Q quit."
                )
            else:
                self.status = f"Unhandled key: {key}"


def main() -> int:
    settings = load_settings()
    root_sections = [
        ("Pool", settings.projects_root),
        ("sohdo_raid", Path("/mnt/raid0/sohdo_raid")),
    ]
    app = ManagerApp(settings, root_sections=root_sections)
    try:
        app.run()
    except RuntimeError as exc:
        print(f"Ingest Commander error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Ingest Commander interrupted.", file=sys.stderr)
        return 130
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
