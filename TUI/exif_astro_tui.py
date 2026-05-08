#!/usr/bin/env python3
import curses, os, subprocess, shlex
from dataclasses import dataclass
from typing import List, Optional

TARGET_SCRIPT = os.path.expanduser("~/Scripts/TUI/exif_astro_histo.py")

HIST_TYPES = ["all", "color", "grayscale", "grayscale_binned"]
EXIF_SCOPES = ["all", "pending"]
LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]

@dataclass
class FieldDef:
    label: str
    key: str
    ftype: str  # 'bool', 'enum', 'int', 'float', 'text', 'path'
    value: object
    choices: Optional[List[str]] = None
    help: str = ""

@dataclass
class ConfigModel:
    source_dir: str = ""
    destination_dir: str = ""
    enable_exif: bool = True
    enable_astro: bool = True
    hist_type: str = "all"
    bins: int = 64
    recursive: bool = True
    overwrite: bool = False
    exif_scope: str = "all"
    exif_batch_size: int = 0
    timezone: str = "Asia/Beirut"
    latitude: str = "34.29066"
    longitude: str = "35.96568"
    altitude: float = 1500.0
    tolerance: int = 5
    beirut_2013_dst_fix: bool = False
    ephemeris_csv: str = ""
    workers: int = 16
    log_level: str = "INFO"

    def to_argv(self) -> List[str]:
        argv = [TARGET_SCRIPT, self.source_dir or "", self.destination_dir or ""]
        argv += ["--hist-type", self.hist_type, "--bins", str(self.bins)]
        if not self.recursive: argv.append("--no-recursive")
        if self.overwrite: argv.append("--overwrite")
        if not self.enable_exif: argv.append("--no-exif")
        argv += ["--exif-scope", self.exif_scope]
        if self.exif_batch_size and int(self.exif_batch_size) > 0:
            argv += ["--exif-batch-size", str(int(self.exif_batch_size))]
        if not self.enable_astro: argv.append("--no-astro")
        argv += ["--timezone", self.timezone]
        if self.latitude.strip(): argv += ["--latitude", self.latitude.strip()]
        if self.longitude.strip(): argv += ["--longitude", self.longitude.strip()]
        argv += ["--altitude", str(self.altitude), "--tolerance", str(self.tolerance)]
        if self.beirut_2013_dst_fix: argv.append("--beirut-2013-dst-fix")
        if self.ephemeris_csv.strip(): argv += ["--ephemeris-csv", self.ephemeris_csv.strip()]
        argv += ["--workers", str(self.workers), "--log-level", self.log_level]
        return argv

def build_fields(cfg: ConfigModel) -> List[FieldDef]:
    return [
        FieldDef("Source dir", "source_dir", "path", cfg.source_dir),
        FieldDef("Destination dir", "destination_dir", "path", cfg.destination_dir),
        FieldDef("Enable EXIF", "enable_exif", "bool", cfg.enable_exif),
        FieldDef("Enable Astronomy", "enable_astro", "bool", cfg.enable_astro),
        FieldDef("Histogram type", "hist_type", "enum", cfg.hist_type, choices=HIST_TYPES),
        FieldDef("Bins", "bins", "int", cfg.bins),
        FieldDef("Recursive", "recursive", "bool", cfg.recursive),
        FieldDef("Overwrite", "overwrite", "bool", cfg.overwrite),
        FieldDef("EXIF scope", "exif_scope", "enum", cfg.exif_scope, choices=EXIF_SCOPES),
        FieldDef("EXIF batch size", "exif_batch_size", "int", cfg.exif_batch_size),
        FieldDef("Timezone", "timezone", "text", cfg.timezone),
        FieldDef("Latitude", "latitude", "text", cfg.latitude),
        FieldDef("Longitude", "longitude", "text", cfg.longitude),
        FieldDef("Altitude (m)", "altitude", "float", cfg.altitude),
        FieldDef("Tolerance (min)", "tolerance", "int", cfg.tolerance),
        FieldDef("Beirut 2013 DST fix", "beirut_2013_dst_fix", "bool", cfg.beirut_2013_dst_fix),
        FieldDef("Ephemeris CSV (opt.)", "ephemeris_csv", "path", cfg.ephemeris_csv),
        FieldDef("Workers", "workers", "int", cfg.workers),
        FieldDef("Log level", "log_level", "enum", cfg.log_level, choices=LOG_LEVELS),
    ]

def draw(stdscr, fields: List[FieldDef], idx: int, status: str, cmd_preview: str):
    stdscr.clear()
    h, w = stdscr.getmaxyx()
    title = "exif_astro TUI — ↑/↓ move  ←/→ cycle  SPACE toggle  ENTER edit  r run  c show cmd  Q quit"
    stdscr.addnstr(0, 0, title, w - 1, curses.A_BOLD)
    for i, f in enumerate(fields):
        sel = (i == idx)
        mark = "► " if sel else "  "
        if f.ftype == "bool":
            valstr = "[X]" if f.value else "[ ]"
        else:
            valstr = str(f.value)
        line = f"{mark}{f.label:<22} {valstr}"
        if sel:
            stdscr.addnstr(2 + i, 0, line, w - 1, curses.A_REVERSE)
        else:
            stdscr.addnstr(2 + i, 0, line, w - 1)

    stdscr.addnstr(h - 3, 0, ("Status: " + status)[:w-1], w-1, curses.A_DIM)
    stdscr.addnstr(h - 2, 0, ("Cmd: " + cmd_preview)[:w-1], w-1, curses.A_DIM)
    stdscr.refresh()

def edit_value(stdscr, prompt: str, initial: str) -> str:
    curses.echo()
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(h - 1, 0, " " * (w - 1))
    stdscr.addnstr(h - 1, 0, f"{prompt} [{initial}]: ", w - 1, curses.A_BOLD)
    stdscr.refresh()
    try:
        s = stdscr.getstr(h - 1, min(len(prompt) + len(initial) + 4, w - 2), 1024)
    except Exception:
        s = b""
    finally:
        curses.noecho()
    s = s.decode("utf-8", "ignore").strip()
    return s or initial

def run_process_ui(stdscr, argv: List[str]):
    h, w = stdscr.getmaxyx()
    cmd = " ".join(shlex.quote(a) for a in ["python3"] + argv)
    stdscr.clear()
    stdscr.addnstr(0, 0, "Running:\n" + cmd, w - 1, curses.A_BOLD)
    stdscr.addnstr(2, 0, "Output (press any key to stop viewing):", w - 1)
    stdscr.refresh()

    try:
        proc = subprocess.Popen(["python3"] + argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, bufsize=1, universal_newlines=True)
    except Exception as e:
        stdscr.addnstr(4, 0, f"Failed to start: {e}", w - 1, curses.A_BOLD)
        stdscr.getch()
        return

    row = 4
    try:
        for line in proc.stdout:
            if row >= h - 2:
                stdscr.scroll(1)
                row = h - 3
            stdscr.addnstr(row, 0, line.rstrip()[:w-1], w - 1)
            row += 1
            stdscr.refresh()
    except Exception:
        pass
    finally:
        proc.wait()
        stdscr.addnstr(min(row+1, h-1), 0, f"[exit code {proc.returncode}]  Press any key...", w - 1, curses.A_BOLD)
        stdscr.refresh()
        stdscr.getch()

def main(stdscr):
    curses.curs_set(0)
    curses.noecho()
    curses.cbreak()
    stdscr.keypad(True)

    cfg = ConfigModel()
    fields = build_fields(cfg)
    idx = 0
    status = "Ready."

    while True:
        for f in fields:
            setattr(cfg, f.key, f.value)
        argv = cfg.to_argv()
        cmd_preview = " ".join(shlex.quote(a) for a in ["python3"] + argv)

        draw(stdscr, fields, idx, status, cmd_preview)
        ch = stdscr.getch()
        status = ""

        if ch in (ord('q'), ord('Q')):  # Quit explicitly with Q/q
            break

        elif ch in (curses.KEY_DOWN, ord('j')):
            idx = min(idx + 1, len(fields) - 1)

        elif ch in (curses.KEY_UP, ord('k')):
            idx = max(idx - 1, 0)

        elif ch == curses.KEY_LEFT:
            f = fields[idx]
            if f.ftype == "enum" and f.choices:
                cur = f.choices.index(f.value) if f.value in f.choices else 0
                f.value = f.choices[(cur - 1) % len(f.choices)]

        elif ch == curses.KEY_RIGHT:
            f = fields[idx]
            if f.ftype == "enum" and f.choices:
                cur = f.choices.index(f.value) if f.value in f.choices else 0
                f.value = f.choices[(cur + 1) % len(f.choices)]

        elif ch == ord(' '):
            f = fields[idx]
            if f.ftype == "bool":
                f.value = not bool(f.value)

        elif ch in (curses.KEY_ENTER, 10, 13):
            # ENTER never exits; it edits the focused field
            f = fields[idx]
            if f.ftype == "bool":
                # QBASIC-style convenience: ENTER toggles boolean
                f.value = not bool(f.value)
            else:
                new = edit_value(stdscr, f"Edit {f.label}", str(f.value))
                if f.ftype == "int":
                    try:
                        f.value = int(new)
                    except Exception:
                        status = "Invalid int"
                elif f.ftype == "float":
                    try:
                        f.value = float(new)
                    except Exception:
                        status = "Invalid float"
                else:
                    f.value = new

        elif ch == ord('r'):
            for f in fields:
                setattr(cfg, f.key, f.value)
            argv = cfg.to_argv()
            run_process_ui(stdscr, argv)

        elif ch == ord('c'):
            status = "Cmd: " + cmd_preview

        # ignore all other keys to avoid accidental exits

if __name__ == "__main__":
    curses.wrapper(main)
