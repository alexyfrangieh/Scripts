"""Runtime configuration helpers for the Harvester service."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Optional, Tuple


def _env(key: str, default: Optional[str] = None) -> Optional[str]:
    value = os.getenv(key)
    if value is None or value.strip() == "":
        return default
    return value.strip()


@dataclass(frozen=True)
class DatabaseSettings:
    """Connection configuration for the Harvester database layer."""

    host: str = "127.0.0.1"
    port: int = 5432
    user: str = "sohdo"
    password: Optional[str] = "Aadmin9_"
    database: str = "sohdo"
    application_name: str = "harvester"
    ssl_mode: Optional[str] = None
    min_pool_size: int = 2
    max_pool_size: int = 10
    timeout_seconds: int = 30

    @classmethod
    def from_env(cls) -> "DatabaseSettings":
        """Instantiate settings from environment variables."""
        return cls(
            host=_env("HARVESTER_DB_HOST", "127.0.0.1"),
            port=int(_env("HARVESTER_DB_PORT", "5432")),
            user=_env("HARVESTER_DB_USER", "sohdo"),
            password=_env("HARVESTER_DB_PASSWORD", "Aadmin9_"),
            database=_env("HARVESTER_DB_NAME", "sohdo"),
            application_name=_env("HARVESTER_DB_APP", "harvester"),
            ssl_mode=_env("HARVESTER_DB_SSL_MODE", None),
            min_pool_size=int(_env("HARVESTER_DB_POOL_MIN", "2")),
            max_pool_size=int(_env("HARVESTER_DB_POOL_MAX", "10")),
            timeout_seconds=int(_env("HARVESTER_DB_TIMEOUT", "30")),
        )

    def dsn(self) -> str:
        """Return a connection string suitable for psycopg/asyncpg."""
        parts = [
            f"host={self.host}",
            f"port={self.port}",
            f"user={self.user}",
            f"dbname={self.database}",
            f"application_name={self.application_name}",
            f"connect_timeout={self.timeout_seconds}",
        ]
        if self.password:
            parts.append(f"password={self.password}")
        if self.ssl_mode:
            parts.append(f"sslmode={self.ssl_mode}")
        return " ".join(parts)


@dataclass(frozen=True)
class PreviewSettings:
    """Filesystem configuration for preview image assets and video rendering."""

    root: Path
    prefix: str
    sizes: Tuple[str, ...]
    overrides: Dict[str, Path]
    ffmpeg_path: str = "ffmpeg"

    @classmethod
    def from_env(cls) -> "PreviewSettings":
        root = Path(_env("HARVESTER_PREVIEW_ROOT", "/mnt/pool/sohdo"))
        prefix = _env("HARVESTER_PREVIEW_PREFIX", "20SCL") or "20SCL"
        sizes_raw = _env("HARVESTER_PREVIEW_SIZES", "0320,0520,0800,1920")
        sizes = tuple(part.strip() for part in sizes_raw.split(",") if part.strip())
        ffmpeg_path = _env("HARVESTER_FFMPEG_PATH", "ffmpeg") or "ffmpeg"
        overrides_raw = _env("HARVESTER_PREVIEW_OVERRIDES", "") or ""
        overrides: Dict[str, Path] = {}
        for item in overrides_raw.split(","):
            item = item.strip()
            if not item or "=" not in item:
                continue
            project, path_value = item.split("=", 1)
            project = project.strip()
            path_value = path_value.strip()
            if not project or not path_value:
                continue
            path_obj = Path(path_value)
            overrides[project] = path_obj
        return cls(root=root, prefix=prefix, sizes=sizes, overrides=overrides, ffmpeg_path=ffmpeg_path)

    @property
    def prefix_parts(self) -> List[str]:
        return [part for part in self.prefix.split("/") if part]

    def validate_size(self, size: str) -> str:
        if size in self.sizes or not self.sizes:
            return size
        raise ValueError(f"Preview size '{size}' is not available. Known sizes: {', '.join(self.sizes)}")

    def resolve_base_path(self, project_id: str) -> Path:
        override = self.overrides.get(project_id)
        if override:
            return override
        return self.root / project_id
