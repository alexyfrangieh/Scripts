#!/usr/bin/env python3
"""
exif_probe.py — interactive stress tester for loading exif.csv

• No flags. Just run and answer prompts.
• Source defaults to ./exif.csv (you can hit Enter to accept).
• Modes:
   1) Parse-only (no writes)
   2) Devnull (exercise CSV writer to os.devnull)
   3) Temp (write to a temp CSV, then auto-delete)
• Live progress with % complete, rows/sec, ETA, and peak memory (tracemalloc).
• Clean exit with Ctrl+C or press 'q' during the run to stop early.

Timezone-aware datetimes are used throughout.
"""
from __future__ import annotations

import csv
import os
import sys
import tempfile
import time
import tracemalloc
from contextlib import contextmanager
from datetime import datetime, UTC
from typing import Iterator, List, Optional

# --------- Utils ---------

def clear_line() -> None:
    # Carriage return + clear line ANSI sequence
    sys.stdout.write("\r\x1b[2K")
    sys.stdout.flush()


def human(n: float) -> str:
    # Compact integer formatter
    if n >= 1_000_000_000:
        return f"{n/1_000_000_000:.2f}B"
    if n >= 1_000_000:
        return f"{n/1_000_000:.2f}M"
    if n >= 1_000:
        return f"{n/1_000:.2f}K"
    return f"{int(n)}"


def count_lines(path: str, has_header: bool = True, encoding: str = "utf-8") -> int:
    """Return number of *data* rows (excludes header if present)."""
    total = 0
    with open(path, "r", encoding=encoding, newline="") as f:
        for _ in f:
            total += 1
    if has_header and total > 0:
        total -= 1
    return max(total, 0)


def stream_csv_rows(path: str, has_header: bool = True, encoding: str = "utf-8") -> Iterator[List[str]]:
    with open(path, "r", encoding=encoding, newline="") as f:
        reader = csv.reader(f)
        first = True
        for row in reader:
            if first and has_header:
                first = False
                header = row
                yield ["__HEADER__", *header]
                continue
            first = False
            yield row


@contextmanager
def raw_input_mode():
    """Enable non-blocking single-key reads when possible.
    - On Windows, uses msvcrt.kbhit/getwch.
    - On POSIX, sets terminal to cbreak and uses select.
    """
    if os.name == "nt":
        yield
        return
    try:
        import tty, termios  # type: ignore
        fd = sys.stdin.fileno()
        old = termios.tcgetattr(fd)
        tty.setcbreak(fd)
        try:
            yield
        finally:
            termios.tcsetattr(fd, termios.TCSADRAIN, old)
    except Exception:
        # Fallback: no raw mode
        yield


def nonblocking_keypress() -> Optional[str]:
    """Return a single char if available on stdin without blocking, else None."""
    if os.name == "nt":
        try:
            import msvcrt  # type: ignore
            if msvcrt.kbhit():
                ch = msvcrt.getwch()
                return ch
        except Exception:
            return None
        return None
    try:
        import select
        if select.select([sys.stdin], [], [], 0)[0]:
            ch = sys.stdin.read(1)
            return ch
    except Exception:
        return None
    return None

# --------- Sinks ---------

def write_to_devnull(rows: Iterator[List[str]]) -> int:
    c = 0
    with open(os.devnull, "w", newline="") as sink:
        w = csv.writer(sink)
        for row in rows:
            w.writerow(row)
            c += 1
    return c


def write_to_tempfile(rows: Iterator[List[str]]) -> int:
    c = 0
    tmp = None
    path = None
    try:
        tmp = tempfile.NamedTemporaryFile(prefix="exif_probe_", suffix=".csv", delete=False, mode="w", newline="")
        path = tmp.name
        w = csv.writer(tmp)
        for row in rows:
            w.writerow(row)
            c += 1
    finally:
        try:
            if tmp is not None:
                tmp.close()
        finally:
            if path and os.path.exists(path):
                try:
                    os.unlink(path)
                except OSError:
                    # As a fallback, truncate it
                    try:
                        with open(path, "w"):
                            pass
                    except Exception:
                        pass
    return c

# --------- Runner ---------

def progress_bar(pct: float, width: int = 40) -> str:
    pct = max(0.0, min(1.0, pct))
    filled = int(round(pct * width))
    return "[" + ("#" * filled).ljust(width, "-") + f"] {pct*100:6.2f}%"


def run_interactive() -> None:
    print("\n=== EXIF Probe (interactive) ===")
    default_path = os.path.join(os.getcwd(), "exif.csv")
    path = input(f"Source CSV path [default: {default_path}]: ").strip() or default_path

    if not os.path.exists(path):
        print(f"\nERROR: File not found: {path}")
        sys.exit(1)

    # Optional quick self-test
    do_self_test = (input("Run quick self-test before starting? [y/N]: ").strip().lower() == "y")
    if do_self_test:
        _self_test()

    # Mode selection
    print("\nChoose mode:")
    print("  1) Parse-only (no writes)")
    print("  2) Devnull (exercise write path to os.devnull)")
    print("  3) Temp    (write to temp CSV then auto-delete)")
    mode_choice = (input("Enter 1/2/3 [1]: ").strip() or "1")
    if mode_choice not in {"1", "2", "3"}:
        print("Invalid choice.")
        sys.exit(2)
    mode = {"1": "none", "2": "devnull", "3": "temp"}[mode_choice]

    # Row limit
    total_rows = count_lines(path, has_header=True)
    print(f"\nDetected ~{total_rows:,} data rows (header excluded).")
    print("Press Enter for full file, or enter a number to cap rows.")
    limit_str = input("Row limit []: ").strip()
    limit: Optional[int] = int(limit_str) if limit_str else None

    # Progress interval
    print_every_default = 10_000
    print_every_str = input(f"Progress update every N rows [{print_every_default}]: ").strip()
    try:
        print_every = int(print_every_str) if print_every_str else print_every_default
    except ValueError:
        print_every = print_every_default

    # Memory profiling
    mem_prof_choice = (input("Enable memory profiling (tracemalloc)? [Y/n]: ").strip().lower() or "y")
    mem_profile = mem_prof_choice in {"y", "yes"}

    header: Optional[List[str]] = None
    rows_done = 0
    started = datetime.now(UTC)

    if mem_profile:
        tracemalloc.start()

    def gen_rows() -> Iterator[List[str]]:
        nonlocal header, rows_done
        for row in stream_csv_rows(path, has_header=True):
            if row and row[0] == "__HEADER__":
                header = row[1:]
                continue
            rows_done += 1
            yield row

    def total_target() -> int:
        return limit if limit is not None else total_rows

    def update_progress() -> None:
        if print_every <= 0:
            return
        now = datetime.now(UTC)
        elapsed = (now - started).total_seconds()
        rate = rows_done / elapsed if elapsed > 0 else 0.0
        target = max(total_target(), 1)
        pct = min(rows_done / target, 1.0)
        remain = max(target - rows_done, 0)
        eta = (remain / rate) if rate > 0 else 0.0
        clear_line()
        sys.stdout.write(f"{progress_bar(pct)}  rows={rows_done:,}  rate={rate:,.0f}/s  ETA={eta:,.1f}s")
        sys.stdout.flush()

    # Wrap a limiter + progress + early-stop
    def progress_rows() -> Iterator[List[str]]:
        count = 0
        with raw_input_mode():
            for r in gen_rows():
                if limit is not None and count >= limit:
                    return
                count += 1
                if print_every and (rows_done % print_every == 0):
                    update_progress()
                ch = nonblocking_keypress()
                if ch and ch.lower() == "q":
                    return
                yield r

    print("\nRunning… (press 'q' to stop early)\n")
    t0 = time.perf_counter()

    try:
        if mode == "none":
            for _ in progress_rows():
                pass
        elif mode == "devnull":
            _ = write_to_devnull(progress_rows())
        elif mode == "temp":
            _ = write_to_tempfile(progress_rows())
    except KeyboardInterrupt:
        print("\nInterrupted by user.")
    finally:
        t1 = time.perf_counter()
        peak = 0
        if mem_profile:
            _, peak = tracemalloc.get_traced_memory()
            tracemalloc.stop()

        # Final progress line
        clear_line()
        elapsed = (datetime.now(UTC) - started).total_seconds()
        rate = rows_done / elapsed if elapsed > 0 else 0.0
        target = max(total_target(), 1)
        pct = min(rows_done / target, 1.0)
        print(progress_bar(pct))
        print(f"Rows: {rows_done:,} | Elapsed: {elapsed:.2f}s | Rate: {rate:,.0f} rows/s")
        print(f"CPU timer (perf_counter): {(t1 - t0):.4f}s")
        if mem_profile:
            print(f"Peak tracked alloc: {int(peak/1024):,} KB")
        if header is not None:
            print(f"Header columns: {len(header)}")


# --------- Self-tests (run interactively on demand) ---------

def _self_test() -> None:
    """Minimal tests to validate parsing, progress wrapping, and sinks.
    These do not touch your real files and run in-memory/temporary files.
    """
    import io

    # Test CSV content
    csv_text = """name,age\nAlice,30\nBob,25\nCharlie,40\n"""

    # Write to a temporary file and stream it
    with tempfile.NamedTemporaryFile("w+", delete=False, suffix=".csv") as tf:
        tf.write(csv_text)
        tf.flush()
        temp_path = tf.name

    # 1) stream_csv_rows yields header marker then rows
    rows = list(stream_csv_rows(temp_path, has_header=True))
    assert rows[0][0] == "__HEADER__" and rows[0][1:] == ["name", "age"], "Header parse mismatch"
    assert rows[1:] == [["Alice", "30"], ["Bob", "25"], ["Charlie", "40"]], "Row parse mismatch"

    # 2) devnull sink counts rows
    count = write_to_devnull(iter(rows[1:]))
    assert count == 3, "Devnull sink row count mismatch"

    # 3) tempfile sink writes and deletes
    count2 = write_to_tempfile(iter(rows[1:]))
    assert count2 == 3, "Tempfile sink row count mismatch"

    # 4) progress bar formatting
    bar = progress_bar(0.5, width=10)
    assert bar.startswith("[") and bar.endswith("%"), "Progress bar format error"

    os.unlink(temp_path)
    print("Self-test passed.\n")


if __name__ == "__main__":
    run_interactive()
