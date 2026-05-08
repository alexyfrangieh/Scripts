#!/usr/bin/env python3
"""Entry point for the Ingest Commander TUI."""
from __future__ import annotations

import os
import sys

SCRIPT_ROOT = os.path.expanduser("~/Scripts")
if SCRIPT_ROOT not in sys.path:
    sys.path.insert(0, SCRIPT_ROOT)

from ingest.manager import main  # type: ignore  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
