#!/usr/bin/env python3
"""Shared progress display helper for ingest pipelines."""
from __future__ import annotations

import sys
import time
from typing import Optional, TextIO


class ProgressTracker:
    """Render a single-line progress indicator with rate, elapsed, and ETA."""

    def __init__(
        self,
        total: int,
        label: str,
        *,
        stream: Optional[TextIO] = None,
        bar_width: int = 24,
    ) -> None:
        self.total = max(0, total)
        self.label = label.upper()
        self.stream = stream or sys.stdout
        self.bar_width = max(8, bar_width)
        self._start = time.monotonic()
        self._count = 0
        self._line_width = 0
        self._last_render = ""
        self._spinner = "|/-\\"

    def advance(self, step: int = 1, *, note: Optional[str] = None) -> None:
        self._count = min(self._count + max(0, step), self.total if self.total else self._count + max(0, step))
        self.render(note=note)

    def render(self, *, note: Optional[str] = None) -> None:
        elapsed = max(time.monotonic() - self._start, 0.0)
        rate = (self._count / elapsed) if elapsed > 0 else 0.0
        remaining = (self.total - self._count) if self.total else 0
        eta = (remaining / rate) if rate > 0 and remaining >= 0 else None
        percent = (self._count / self.total * 100.0) if self.total else 0.0
        elapsed_str = self._format_duration(elapsed)
        eta_str = self._format_duration(eta) if eta is not None else "--"
        rate_str = f"{rate:.2f}" if rate > 0 else "--"
        if self.total:
            filled = min(self.bar_width, int((self._count / self.total) * self.bar_width))
            bar = "[" + ("#" * filled) + ("." * (self.bar_width - filled)) + "]"
        else:
            frame = self._spinner[self._count % len(self._spinner)]
            bar = f"[{frame}]"
        parts = [
            f"{self.label}:",
            bar,
            f"{self._count}/{self.total if self.total else '?'}",
            f"({percent:5.1f}%)" if self.total else "(--)",
            f"rate={rate_str}/s",
            f"elapsed={elapsed_str}",
            f"eta={eta_str}",
        ]
        if note:
            parts.append(f":: {note}")
        line = " ".join(parts)
        self._write_line(line)

    def finish(self, *, note: Optional[str] = None) -> None:
        if note:
            self.render(note=note)
        elif self._last_render:
            self._write_line(self._last_render)
        self.stream.write("\n")
        self.stream.flush()

    def _write_line(self, text: str) -> None:
        is_atty = getattr(self.stream, "isatty", lambda: False)()
        if is_atty:
            pad = max(self._line_width - len(text), 0)
            self.stream.write("\r" + text + " " * pad)
        else:
            self.stream.write(text + "\n")
        
        self.stream.flush()
        if hasattr(self.stream, "flush"):
            self.stream.flush()
        self._line_width = max(self._line_width, len(text))
        self._last_render = text

    @staticmethod
    def _format_duration(seconds: Optional[float]) -> str:
        if seconds is None:
            return "--"
        total = int(seconds)
        hours, rem = divmod(total, 3600)
        minutes, secs = divmod(rem, 60)
        if hours:
            return f"{hours:02d}:{minutes:02d}:{secs:02d}"
        return f"{minutes:02d}:{secs:02d}"
