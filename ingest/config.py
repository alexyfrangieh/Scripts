"""Configuration loader for ingest tooling."""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
from typing import Any, Dict

DEFAULT_ROOT = Path("/mnt/pool/sohdo")
CONFIG_PATH = Path(os.getenv("INGEST_CONFIG", Path.home() / ".config" / "ingest" / "config.json"))


@dataclass(frozen=True)
class Settings:
    """Runtime settings for the ingest toolchain."""

    projects_root: Path
    output_dir: Path
    log_dir: Path

    @property
    def projects(self) -> Dict[str, Path]:
        try:
            return {item.name: item for item in self.projects_root.iterdir() if item.is_dir()}
        except FileNotFoundError:
            return {}


def _load_from_file(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    try:
        with path.open("r", encoding="utf-8") as handle:
            return json.load(handle)
    except json.JSONDecodeError as exc:
        raise RuntimeError(f"Invalid JSON in config file {path}: {exc}") from exc


def load_settings() -> Settings:
    """Load settings from config file and environment with sensible defaults."""
    data = _load_from_file(CONFIG_PATH)

    projects_root = Path(os.getenv("INGEST_ROOT", data.get("projects_root", DEFAULT_ROOT)))
    output_dir = Path(
        os.getenv("INGEST_OUTPUT_DIR", data.get("output_dir", projects_root))
    ) / "validation"
    log_dir = Path(os.getenv("INGEST_LOG_DIR", data.get("log_dir", projects_root / "logs")))

    return Settings(
        projects_root=projects_root,
        output_dir=output_dir,
        log_dir=log_dir,
    )
