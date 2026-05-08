#!/usr/bin/env python3
"""Entry point for the Ingest Commander TUI."""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in {None, ""}:
    PACKAGE_ROOT = Path(__file__).resolve().parent.parent
    if str(PACKAGE_ROOT) not in sys.path:
        sys.path.insert(0, str(PACKAGE_ROOT))
    from ingest.manager import main
else:
    from .manager import main


if __name__ == "__main__":
    raise SystemExit(main())
