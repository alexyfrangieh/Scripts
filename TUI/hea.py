# Save the curses-based TUI for exif_astro_histo.py
tui_code = r"""
#!/usr/bin/env python3
# exif_astro_tui.py — curses-based interactive front-end for exif_astro_histo.py
# Controls:
#   ↑/↓ or j/k : navigate
#   ←/→        : cycle enum values
#   SPACE      : toggle booleans
#   ENTER      : edit text/number
#   r          : run exif_astro_histo.py with current flags
#   c          : print assembled command at bottom
#   q or ESC   : quit

import curses, os, sys, subprocess, shlex
from dataclasses import dataclass
from typing import List, Optional

TARGET_SCRIPT = os.path.join(os.path.dirname(__file__), "exif_astro_histo.py")

HIST_TYPES = ["all", "color", "grayscale", "grayscale_binned"]
EXIF_SCOPES = ["all", "pending"]
LOG_LEVELS = ["DEBUG", "INFO", "WARNING", "ERROR"]

@dataclass
class FieldDef:
    label: str
    key: str
    ftype: str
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
    timezone: str = "Asia/Beirut"
    latitude: str = "34.29066"
    longitude: str = "35.96568"
    altitude: float = 1500.0
    tolerance: int = 5
    workers: int = 4
    log_level: str = "INFO"

    def to_argv(self) -> List[str]:
        argv = [TARGET_SCRIPT, self.source_dir or "", self.destination_dir or ""]
        argv += ["--hist-type", self.hist_type, "--bins", str(self.bins)]
        if not self.recursive: argv.append("--no-recursive")
        if self.overwrite: argv.append("--overwrite")
        if not self.enable_exif: argv.append("--no-exif")
        argv += ["--exif-scope", self.exif_scope]
        if not self.enable_astro: argv.append("--no-astro")
        argv += ["--timezone", self.timezone]
        if self.latitude.strip(): argv += ["--latitude", self.latitude.strip()]
        if self.longitude.strip(): argv += ["--longitude", self.longitude.strip()]
        argv += ["--altitude", str(self.altitude), "--tolerance", str(self.tolerance)]
        argv += ["--workers", str(self.workers), "--log-level", self.log_level]
        return argv

def build_fields(cfg: ConfigModel) -> List[FieldDef]:
    return [
        FieldDef("Source dir", "source_dir", "text", cfg.source_dir),
        FieldDef("Destination dir", "destination_dir", "text", cfg.destination_dir),
        FieldDef("Enable EXIF", "enable_exif", "bool", cfg.enable_exif),
        FieldDef("Enable Astronomy", "enable_astro", "bool", cfg.enable_astro),
        FieldDef("Histogram type", "hist_type", "enum", cfg.hist_type, choices=HIST_TYPES),
        FieldDef("Bins", "bins", "int", cfg.bins),
        FieldDef("Recursive", "recursive", "bool", cfg.recursive),
        FieldDef("Overwrite", "overwrite", "bool", cfg.overwrite),
        FieldDef("EXIF scope", "exif_scope", "enum", cfg.exif_scope, choices=EXIF_SCOPES),
        FieldDef("Timezone", "timezone", "text", cfg.timezone),
        FieldDef("Latitude", "latitude", "text", cfg.latitude),
        FieldDef("Longitude", "longitude", "text", cfg.longitude),
        FieldDef("Altitude (m)", "altitude", "float", cfg.altitude),
        FieldDef("Tolerance (min)", "tolerance", "int", cfg.tolerance),
        FieldDef("Workers", "workers", "int", cfg.workers),
        FieldDef("Log level", "log_level", "enum", cfg.log_level, choices=LOG_LEVELS),
    ]

def draw(stdscr, fields, idx, status, cmd_preview):
    stdscr.clear()
    h, w = stdscr.getmaxyx()
    title = "exif_astro TUI — ↑/↓ to move, ←/→ cycle, SPACE toggle, ENTER edit, r run, c show cmd, q quit"
    stdscr.addnstr(0, 0, title, w-1, curses.A_BOLD)
    for i, f in enumerate(fields):
        sel = (i == idx)
        mark = "► " if sel else "  "
        if f.ftype == "bool":
            valstr = "[X]" if f.value else "[ ]"
        else:
            valstr = str(f.value)
        line = f"{mark}{f.label:<22} {valstr}"
        if sel:
            stdscr.addnstr(2+i, 0, line, w-1, curses.A_REVERSE)
        else:
            stdscr.addnstr(2+i, 0, line, w-1)
    stdscr.addnstr(h-3, 0, "Status: "+status, w-1, curses.A_DIM)
    stdscr.addnstr(h-2, 0, "Cmd: "+cmd_preview, w-1, curses.A_DIM)
    stdscr.refresh()

def edit_value(stdscr, prompt, initial):
    curses.echo()
    h, w = stdscr.getmaxyx()
    stdscr.addnstr(h-1, 0, " "*(w-1))
    stdscr.addnstr(h-1, 0, f"{prompt} [{initial}]: ", w-1, curses.A_BOLD)
    stdscr.refresh()
    s = stdscr.getstr(h-1, len(prompt)+len(initial)+4, 1024)
    curses.noecho()
    s = s.decode("utf-8","ignore").strip()
    return s or initial

def run_process_ui(stdscr, argv):
    h, w = stdscr.getmaxyx()
    cmd = " ".join(shlex.quote(a) for a in ["python3"]+argv)
    stdscr.clear(); stdscr.addnstr(0,0,"Running:\n"+cmd,w-1,curses.A_BOLD)
    stdscr.refresh()
    try:
        proc = subprocess.Popen(["python3"]+argv, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    except Exception as e:
        stdscr.addnstr(2,0,f"Failed to run: {e}",w-1,curses.A_BOLD); stdscr.getch(); return
    row=3
    for line in proc.stdout:
        if row>=h-2: stdscr.scroll(1); row=h-3
        stdscr.addnstr(row,0,line.strip()[:w-1],w-1); row+=1; stdscr.refresh()
    proc.wait()
    stdscr.addnstr(row+1,0,f"[exit {proc.returncode}] Press any key",w-1,curses.A_BOLD); stdscr.refresh(); stdscr.getch()

def main(stdscr):
    curses.curs_set(0)
    cfg=ConfigModel(); fields=build_fields(cfg); idx=0; status="Ready."
    while True:
        for f in fields: setattr(cfg,f.key,f.value)
        argv=cfg.to_argv()
        cmd_preview=" ".join(shlex.quote(a) for a in ["python3"]+argv)
        draw(stdscr,fields,idx,status,cmd_preview)
        ch=stdscr.getch(); status=""
        if ch in (ord('q'),27): break
        elif ch in (curses.KEY_DOWN,ord('j')): idx=min(idx+1,len(fields)-1)
        elif ch in (curses.KEY_UP,ord('k')): idx=max(idx-1,0)
        elif ch==curses.KEY_LEFT:
            f=fields[idx]
            if f.ftype=="enum": cur=f.choices.index(f.value); f.value=f.choices[(cur-1)%len(f.choices)]
        elif ch==curses.KEY_RIGHT:
            f=fields[idx]
            if f.ftype=="enum": cur=f.choices.index(f.value); f.value=f.choices[(cur+1)%len(f.choices)]
        elif ch==ord(' '):
            f=fields[idx]; 
            if f.ftype=="bool": f.value=not f.value
        elif ch in (10,13):
            f=fields[idx]; new=edit_value(stdscr,f.label,str(f.value))
            if f.ftype=="int": 
                try:f.value=int(new)
                except: status="Invalid int"
            elif f.ftype=="float":
                try:f.value=float(new)
                except: status="Invalid float"
            else: f.value=new
        elif ch==ord('r'): run_process_ui(stdscr,argv)
        elif ch==ord('c'): status="Cmd: "+cmd_preview

if __name__=="__main__":
    curses.wrapper(main)
"""
with open("exif_astro_histo.py","w") as f:
    f.write(tui_code)
print("Saved TUI as exif_astro_tui.py")
