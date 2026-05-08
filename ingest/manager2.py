#!/usr/bin/env python3
"""
SOHDO MISSION CONTROL v2 (QBasic Edition)
Hardened version for Retro Putty 0.63 and Tmux.
Now with functional F10 Menus and Pre-Flight Dialogs.
"""

from __future__ import annotations

import curses
import os
import subprocess
import sys
import threading
import time
import traceback
import json
import psutil
from dataclasses import dataclass, field
from pathlib import Path
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple

# --- IBM ASCII / BOX DRAWING CHARS ------------------------------------------
TL, TR, BL, BR = "╔", "╗", "╚", "╝"
HL, VL = "═", "║"
T_SEP, B_SEP = "╦", "╩"
L_SEP, R_SEP = "╠", "╣"
CROSS = "╬"
SHADOW = "▒"

# --- DOMAIN LOGIC -----------------------------------------------------------

@dataclass
class ProjectState:
    path: Optional[Path] = None
    name: str = "UNTITLED.BAS"
    src_count: int = 0
    err_count: int = 0
    last_scan: str = "--:--:--"
    enrichment: Dict[str, int] = field(default_factory=lambda: {
        "S3": 0, "S5": 0, "S8": 0, "S1": 0, 
        "E": 0, "H": 0, "W": 0, "C": 0, "D": 0
    })

@dataclass
class ConfigState:
    auto_scale: bool = True
    strict_verify: bool = True
    force_reprocess: bool = False
    workers: int = 15
    intake_source: str = "/mnt/pool/sohdo/2023_staging"
    intake_decode: bool = True
    intake_mode: str = "copy"
    scaling_selected: Dict[int, bool] = field(default_factory=lambda: {320: False, 520: False, 800: False, 1920: False})
    scaling_custom: str = ""

class IngestOrchestrator:
    def __init__(self, base_dir: Path):
        self.base_dir = base_dir
        self.scripts_dir = base_dir
        self.fleet_root = Path("/mnt/pool/sohdo")
        self.fleet: List[ProjectState] = []
        self.current_project = ProjectState()
        self.is_running = False
        self.current_task = ""
        self.logs: List[str] = ["System ready."]
        self.attached_pid: Optional[int] = None

    def add_log(self, msg: str):
        now = datetime.now().strftime('%H:%M:%S')
        self.logs.append(f" {now} > {msg}")
        if len(self.logs) > 100:
            self.logs.pop(0)

    def _find_running_scripts(self) -> Optional[Tuple[int, str]]:
        for proc in psutil.process_iter(['pid', 'name', 'cmdline']):
            try:
                cmdline = proc.info['cmdline']
                if cmdline and len(cmdline) > 1 and "python3" in cmdline[0]:
                    for arg in cmdline:
                        if arg.endswith((".py", ".sh")) and "Scripts/ingest" in arg:
                            if "manager2.py" not in arg:
                                return proc.info['pid'], os.path.basename(arg)
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                continue
        return None

    def monitor_orphans(self):
        def target():
            while True:
                if not self.is_running:
                    found = self._find_running_scripts()
                    if found:
                        self.attached_pid, self.current_task = found
                        self.is_running = True
                        self.current_task = f"ATTACHED: {self.current_task} ({self.attached_pid})"
                        self.add_log(f"Detected orphan process {self.attached_pid}. Monitoring.")
                else:
                    if self.attached_pid:
                        if not psutil.pid_exists(self.attached_pid):
                            self.add_log(f"Process {self.attached_pid} finished.")
                            self.attached_pid = None
                            self.is_running = False
                            self.current_task = ""
                            self.refresh_state()
                time.sleep(3)
        threading.Thread(target=target, daemon=True).start()

    def _fast_count(self, path: Path, pattern: str = "*.json") -> int:
        if not path.exists():
            return 0
        try:
            # Increase depth to 5 to reach 10SRC/2025/2025-12-22/image.jpg
            # Use -iname for case-insensitive matching if it's a JPEG pattern
            if "jpg" in pattern.lower():
                cmd = ["find", str(path), "-maxdepth", "5", "-iname", pattern]
            else:
                cmd = ["find", str(path), "-maxdepth", "5", "-name", pattern]
            
            result = subprocess.run(cmd, capture_output=True, text=True, check=False)
            return len(result.stdout.splitlines())
        except:
            return 0

    def scan_fleet(self, on_complete: Optional[Callable] = None):
        def target():
            try:
                if not self.fleet_root.exists():
                    return
                dirs = [p for p in sorted(self.fleet_root.iterdir()) if p.is_dir() and (p / "10SRC").exists()]
                new_fleet = []
                for p in dirs:
                    state = ProjectState(path=p, name=p.name, src_count=-1)
                    new_fleet.append(state)
                self.fleet = new_fleet
                for state in self.fleet:
                    state.src_count = self._fast_count(state.path / "10SRC", "*.jpg")
                    mta = state.path / "30MTA"
                    scl = state.path / "20SCL"
                    state.enrichment["S3"] = self._fast_count(scl / "0320", "*.jpg")
                    state.enrichment["S5"] = self._fast_count(scl / "0520", "*.jpg")
                    state.enrichment["S8"] = self._fast_count(scl / "0800", "*.jpg")
                    state.enrichment["S1"] = self._fast_count(scl / "1920", "*.jpg")
                    state.enrichment["E"] = self._fast_count(mta / "10exif")
                    state.enrichment["H"] = self._fast_count(mta / "20histo")
                    state.enrichment["W"] = self._fast_count(mta / "30weather")
                    state.enrichment["C"] = self._fast_count(mta / "21color")
                    state.enrichment["D"] = self._fast_count(mta / "22diff")
                    state.last_scan = datetime.now().strftime("%H:%M:%S")
            finally:
                if on_complete:
                    on_complete()
        threading.Thread(target=target, daemon=True).start()

    def create_project(self, name: str, lat: float, lon: float):
        p = self.fleet_root / name
        if p.exists():
            return False, "Project already exists!"
        try:
            p.mkdir(parents=True)
            scaffold_script = self.scripts_dir / "scaffold.py"
            subprocess.run([sys.executable, str(scaffold_script), "--project-root", str(p)], check=True)
            coord_file = p / "99CFG" / "coordinates.json"
            coord_data = {"default": {"latitude": lat, "longitude": lon}, "locations": {}}
            coord_file.write_text(json.dumps(coord_data, indent=2))
            self.scan_fleet()
            return True, f"Project {name} created."
        except Exception as e:
            return False, str(e)

    def select_project(self, state: ProjectState):
        self.current_project = state
        self.refresh_state()

    def refresh_state(self):
        if not self.current_project.path:
            return
        p = self.current_project.path
        self.is_running = True
        self.add_log(f"Re-scanning {p.name}...")
        def target():
            try:
                self.current_project.src_count = self._fast_count(p / "10SRC", "*.jpg")
                mta = p / "30MTA"
                scl = p / "20SCL"
                self.current_project.enrichment["S3"] = self._fast_count(scl / "0320", "*.jpg")
                self.current_project.enrichment["S5"] = self._fast_count(scl / "0520", "*.jpg")
                self.current_project.enrichment["S8"] = self._fast_count(scl / "0800", "*.jpg")
                self.current_project.enrichment["S1"] = self._fast_count(scl / "1920", "*.jpg")
                self.current_project.enrichment["E"] = self._fast_count(mta / "10exif")
                self.current_project.enrichment["H"] = self._fast_count(mta / "20histo")
                self.current_project.enrichment["W"] = self._fast_count(mta / "30weather")
                self.current_project.enrichment["C"] = self._fast_count(mta / "21color")
                self.current_project.enrichment["D"] = self._fast_count(mta / "22diff")
                self.current_project.last_scan = datetime.now().strftime("%H:%M:%S")
                err_f = p / "91ERR" / "corrupt_files.txt"
                if err_f.exists():
                    self.current_project.err_count = sum(1 for line in err_f.open() if not line.startswith("#"))
                else:
                    self.current_project.err_count = 0
            finally:
                self.is_running = False
        threading.Thread(target=target, daemon=True).start()

    def run_script_async(self, script_name: str, args: List[str]):
        if self.is_running:
            return False
        script_path = self.scripts_dir / script_name
        if not script_path.exists():
            script_path = self.scripts_dir / "granular" / script_name
            if not script_path.exists():
                return False
        def target():
            self.is_running = True
            cmd = [sys.executable, str(script_path)] + args
            try:
                proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
                self.attached_pid = proc.pid
                self.current_task = f"{script_name} ({proc.pid})"
                proc.wait()
            except:
                pass
            finally:
                self.is_running = False
                self.attached_pid = None
                self.refresh_state()
        threading.Thread(target=target, daemon=True).start()
        return True

# --- TUI VIEW ---------------------------------------------------------------

def _safe_addstr(win, y, x, text, attr=0):
    try:
        h, w = win.getmaxyx()
        if y < 0 or y >= h or x < 0:
            return
        win.addstr(y, x, text[:w-x-1], attr)
    except Exception:
        pass

class QBasicTUI:
    def __init__(self, stdscr, orchestrator: IngestOrchestrator):
        self.stdscr = stdscr
        self.orch = orchestrator
        self.config = ConfigState()
        self.view_mode = "FLEET" 
        self.selected_idx = 0
        self.popup_msg = ""
        self.menu_active = False
        self.menu_idx = 0
        self.submenu_idx = 0
        self.dialog_active = False
        self.dialog_idx = 0
        self.scaling_active = False
        self.scaling_idx = 0
        self.intake_active = False
        self.intake_idx = 0
        self.options_active = False
        self.options_idx = 0
        self.pending_action = None
        self.input_mode = False
        self.input_fields = ["", "0.0", "0.0"]
        self.input_idx = 0
        self.browser_path = None
        self.browser_entries = []
        self.browser_idx = 0
        self.help_active = False
        self.help_idx = 0

        self.stdscr.keypad(True)
        curses.curs_set(0)
        self.stdscr.nodelay(True)
        self.stdscr.timeout(100)
        
        curses.start_color()
        curses.init_pair(1, curses.COLOR_WHITE, curses.COLOR_BLUE)
        curses.init_pair(2, curses.COLOR_BLACK, curses.COLOR_WHITE)
        curses.init_pair(3, curses.COLOR_YELLOW, curses.COLOR_BLUE)
        curses.init_pair(4, curses.COLOR_BLACK, curses.COLOR_CYAN)
        curses.init_pair(5, curses.COLOR_WHITE, curses.COLOR_BLACK)
        curses.init_pair(7, curses.COLOR_GREEN, curses.COLOR_BLACK)
        curses.init_pair(8, curses.COLOR_YELLOW, curses.COLOR_BLACK)
        curses.init_pair(9, curses.COLOR_RED, curses.COLOR_BLACK)

        self.top_menu = [
            ("File", ["New Project", "Fleet View", "Exit"]),
            ("Run", ["Intake (SD)", "Enrich (EXIF)", "Weather", "Process (Histo)", "Differential", "Scaling", "Database"]),
            ("Options", ["Global Config"]),
            ("Help", ["Index"])
        ]

    def draw_top_bar(self):
        h, w = self.stdscr.getmaxyx()
        _safe_addstr(self.stdscr, 0, 0, " " * (w - 1), curses.color_pair(2))
        pos = 2
        for i, (label, _) in enumerate(self.top_menu):
            attr = curses.A_REVERSE if (self.menu_active and self.menu_idx == i) else curses.A_NORMAL
            _safe_addstr(self.stdscr, 0, pos, f" {label} ", curses.color_pair(2) | attr)
            pos += len(label) + 4

    def draw_bottom_bar(self):
        h, w = self.stdscr.getmaxyx()
        _safe_addstr(self.stdscr, h - 1, 0, " " * (w - 1), curses.color_pair(2))
        keys = [("F1", "Help"), ("F10", "Menu"), ("B", "Browse"), ("R", "Re-Scan"), ("F", "Fleet")]
        pos = 1
        for k, v in keys:
            _safe_addstr(self.stdscr, h-1, pos, k, curses.color_pair(2) | curses.A_BOLD)
            _safe_addstr(self.stdscr, h-1, pos + len(k), f"={v}  ", curses.color_pair(2))
            pos += len(k) + len(v) + 4

    def draw_dropdown(self):
        if not self.menu_active:
            return
        pos = 2
        for i in range(self.menu_idx):
            pos += len(self.top_menu[i][0]) + 4
        items = self.top_menu[self.menu_idx][1]
        dw = max(len(it) for it in items) + 4
        dh = len(items) + 2
        for i in range(dh):
            _safe_addstr(self.stdscr, 1+i+1, pos+1, SHADOW * dw, curses.color_pair(5))
        for i in range(dh):
            _safe_addstr(self.stdscr, 1+i, pos, " " * dw, curses.color_pair(2))
        self.draw_box(1, pos, dh, dw, double=False)
        for i, item in enumerate(items):
            attr = curses.A_REVERSE if self.submenu_idx == i else curses.A_NORMAL
            _safe_addstr(self.stdscr, 2+i, pos+1, f" {item.ljust(dw-3)}", curses.color_pair(2) | attr)

    def draw_box(self, y, x, h, w, title="", double=True):
        tl, tr, bl, br = (TL, TR, BL, BR) if double else ("┌", "┐", "└", "┘")
        hl, vl = (HL, VL) if double else ("─", "│")
        _safe_addstr(self.stdscr, y, x, tl + hl*(w-2) + tr)
        for i in range(1, h-1):
            _safe_addstr(self.stdscr, y+i, x, vl)
            _safe_addstr(self.stdscr, y+i, x+w-1, vl)
        _safe_addstr(self.stdscr, y+h-1, x, bl + hl*(w-2) + br)
        if title:
            _safe_addstr(self.stdscr, y, x + (w-len(title)-2)//2, f" {title} ", curses.A_BOLD)

    def draw_fleet(self):
        h, w = self.stdscr.getmaxyx()
        self.stdscr.bkgd(' ', curses.color_pair(1))
        self.stdscr.erase()
        self.draw_top_bar()
        self.draw_bottom_bar()
        win_h, win_w = h-4, w-10
        win_y, win_x = 2, 5
        for i in range(win_h):
            _safe_addstr(self.stdscr, win_y+i+1, win_x+2, SHADOW * win_w, curses.color_pair(5))
        self.draw_box(win_y, win_x, win_h, win_w, " FLEET COMMAND ")
        for i, proj in enumerate(self.orch.fleet):
            y = win_y + 2 + i
            if y >= win_y + win_h - 2:
                break
            attr = curses.color_pair(4) if i == self.selected_idx else curses.color_pair(1)
            sc = "".join([code[1] if proj.enrichment.get(code, 0) >= proj.src_count and proj.src_count > 0 else "·" for code in ["S3", "S5", "S8", "S1"]])
            mt = "".join([c if proj.enrichment.get(c, 0) >= proj.src_count and proj.src_count > 0 else "·" for c in "EHWCD"])
            _safe_addstr(self.stdscr, y, win_x+2, f"  {proj.name.ljust(25)} {str(proj.src_count).rjust(8)} IMG  [{sc}|{mt}] ", attr)

    def draw_mission(self):
        h, w = self.stdscr.getmaxyx()
        self.stdscr.bkgd(' ', curses.color_pair(1))
        self.stdscr.erase()
        self.draw_top_bar()
        self.draw_bottom_bar()
        p = self.orch.current_project
        lp_w = int(w * 0.25)
        self.draw_box(1, 1, h-2, lp_w, p.name)
        menus = ["1. THE HANGAR", "2. THE LABORATORY", "3. THE AUDIT ROOM", "4. THE LAUNCHPAD", "R. RE-SCAN DISK", "F. RETURN TO FLEET"]
        for i, m in enumerate(menus):
            attr = curses.color_pair(4) if i == self.selected_idx else curses.color_pair(1)
            _safe_addstr(self.stdscr, 3 + i, 3, f" {m} ", attr)
        self.draw_box(1, lp_w + 2, h - 2, w - lp_w - 4, " SITUATION ROOM ")
        _safe_addstr(self.stdscr, 3, lp_w + 5, f"STATUS: {'BUSY' if self.orch.is_running else 'IDLE'} | L-SCAN: {p.last_scan}", curses.color_pair(3))
        _safe_addstr(self.stdscr, 4, lp_w + 5, f"TOTAL SOURCE ASSETS: {p.src_count} images", curses.A_BOLD)
        for i, (code, label) in enumerate([("S3","320px"), ("S5","520px"), ("S8","800px"), ("S1","1920px")]):
            cnt = p.enrichment.get(code, 0)
            pct = min(1.0, cnt/(p.src_count or 1))
            bar = "█"*int(15*pct) + "░"*(15-int(15*pct))
            _safe_addstr(self.stdscr, 6+i, lp_w+5, f"{label.ljust(8)} [{bar}] {int(pct*100)}%")
        for i, (c, name) in enumerate([("E","EXIF"), ("H","Histo"), ("W","Weather"), ("C","Color"), ("D","Diff")]):
            cnt = p.enrichment.get(c, 0)
            pct = min(1.0, cnt/(p.src_count or 1))
            bar = "█"*int(15*pct) + "░"*(15-int(15*pct))
            _safe_addstr(self.stdscr, 11+i, lp_w+5, f"{name.ljust(8)} [{bar}] {int(pct*100)}%")
        self.draw_box(17, lp_w+4, h-19, w-lp_w-8, " ENRICHMENT LOG ", double=False)
        for i, log in enumerate(self.orch.logs[-8:]):
            _safe_addstr(self.stdscr, 19+i, lp_w+6, log)
        if self.orch.is_running:
            self.draw_system_load()

    def draw_system_load(self):
        h, w = self.stdscr.getmaxyx()
        lw, lh = 30, 6
        ly, lx = h-lh-2, w-lw-4
        self.draw_box(ly, lx, lh, lw, " SYSTEM LOAD ", double=False)
        cpu = psutil.cpu_percent()
        mem = psutil.virtual_memory().percent
        def get_c(v):
            return curses.color_pair(7 if v < 50 else 8 if v < 85 else 9)
        _safe_addstr(self.stdscr, ly + 2, lx + 2, "CPU: ")
        cbw = lw - 10
        cf = int(cbw * (cpu / 100.0))
        _safe_addstr(self.stdscr, ly + 2, lx + 7, "█" * cf + "░" * (cbw - cf), get_c(cpu))
        _safe_addstr(self.stdscr, ly + 3, lx + 2, "RAM: ")
        mbw = lw - 10
        mf = int(mbw * (mem / 100.0))
        _safe_addstr(self.stdscr, ly + 3, lx + 7, "█" * mf + "░" * (mbw - mf), get_c(mem))

    def draw_intake_dialog(self):
        h, w = self.stdscr.getmaxyx()
        dw, dh = 65, 14
        dy, dx = (h-dh)//2, (w-dw)//2
        for i in range(dh):
            _safe_addstr(self.stdscr, dy+i+1, dx+2, SHADOW*dw, curses.color_pair(5))
        for i in range(dh):
            _safe_addstr(self.stdscr, dy+i, dx, " "*dw, curses.color_pair(2))
        self.draw_box(dy, dx, dh, dw, " INTAKE CONFIG ")
        attr = curses.A_REVERSE if self.intake_idx == 0 else curses.A_NORMAL
        _safe_addstr(self.stdscr, dy+3, dx+4, f" {self.config.intake_source.ljust(55)} ", curses.color_pair(2)|attr)
        btn_y = dy+dh-2
        _safe_addstr(self.stdscr, btn_y, dx+2, "[ LAUNCH ]", curses.color_pair(2)|(curses.A_REVERSE if self.intake_idx==6 else 0))
        _safe_addstr(self.stdscr, btn_y, dx+dw-12, "[ CANCEL ]", curses.color_pair(2)|(curses.A_REVERSE if self.intake_idx==7 else 0))

    def handle_menu_action(self):
        cat, item = self.top_menu[self.menu_idx][0], self.top_menu[self.menu_idx][1][self.submenu_idx]
        self.menu_active = False
        if item == "Exit":
            sys.exit(0)
        elif item == "Fleet View":
            self.view_mode = "FLEET"
            self.selected_idx = 0
        elif item == "New Project":
            self.input_mode = True
            self.input_fields = ["", "0.0", "0.0"]
            self.input_idx = 0
        elif cat == "Run":
            actions = {
                "Intake": self.action_sd,
                "Enrich": self.action_meta,
                "Weather": self.action_weather,
                "Process": self.action_visual,
                "Diff": self.action_diff,
                "Scaling": self.action_scale,
                "Database": self.action_db
            }
            for key, act in actions.items():
                if key in item:
                    self.pending_action = act
                    self.dialog_active = True
                    self.dialog_idx = 0
                    break

    def action_sd(self):
        self.orch.run_script_async("sd.py", ["--select", "--project-selection", "existing", "--ingest", str(self.orch.current_project.path)])

    def action_meta(self):
        self.orch.run_script_async("exif.py", ["--project-root", str(self.orch.current_project.path)])

    def action_weather(self):
        self.orch.run_script_async("weather.py", ["--project-root", str(self.orch.current_project.path)])

    def action_visual(self):
        self.orch.run_script_async("histo_color.py", ["--project-root", str(self.orch.current_project.path)])

    def action_diff(self):
        self.orch.run_script_async("differential.py", ["--project-root", str(self.orch.current_project.path)])

    def action_db(self):
        self.orch.run_script_async("postgres_pilot_ingest.py", ["--project-root", str(self.orch.current_project.path), "--insert-db", "--on-conflict", "update"])

    def action_scale(self):
        self.orch.run_script_async("scaler.py", ["--project-root", str(self.orch.current_project.path)])

    def draw_preflight_dialog(self, title=" MISSION PRE-FLIGHT "):
        h, w = self.stdscr.getmaxyx()
        dw, dh = 60, 10
        dy, dx = (h - dh) // 2, (w - dw) // 2
        for i in range(dh):
            _safe_addstr(self.stdscr, dy + i + 1, dx + 2, SHADOW * dw, curses.color_pair(5))
        for i in range(dh):
            _safe_addstr(self.stdscr, dy + i, dx, " " * dw, curses.color_pair(2))
        self.draw_box(dy, dx, dh, dw, title)
        
        msg = "Ready to launch mission?"
        if "Intake" in title: msg = f"Source: {self.config.intake_source[:45]}"
        _safe_addstr(self.stdscr, dy + 3, dx + (dw - len(msg)) // 2, msg, curses.color_pair(2))
        
        attr_l = curses.A_REVERSE if self.dialog_idx == 0 else curses.A_NORMAL
        attr_c = curses.A_REVERSE if self.dialog_idx == 1 else curses.A_NORMAL
        _safe_addstr(self.stdscr, dy + dh - 2, dx + 10, "[ LAUNCH ]", curses.color_pair(2) | attr_l)
        _safe_addstr(self.stdscr, dy + dh - 2, dx + dw - 20, "[ CANCEL ]", curses.color_pair(2) | attr_c)

    def run(self):
        self.orch.scan_fleet()
        self.orch.monitor_orphans()
        while True:
            try:
                if self.view_mode == "FLEET":
                    self.draw_fleet()
                elif self.view_mode == "MISSION":
                    self.draw_mission()
                
                if self.menu_active:
                    self.draw_dropdown()
                
                if self.dialog_active:
                    title = " PRE-FLIGHT "
                    if self.pending_action == self.action_sd: title = " INTAKE CONFIG "
                    elif self.pending_action == self.action_visual: title = " LABORATORY CONFIG "
                    elif self.pending_action == self.action_db: title = " LAUNCHPAD CONFIG "
                    self.draw_preflight_dialog(title)

                curses.doupdate()
                ch = self.stdscr.getch()
                if ch == -1:
                    continue
                
                if self.dialog_active:
                    if ch == 27: self.dialog_active = False
                    elif ch == curses.KEY_LEFT: self.dialog_idx = 0
                    elif ch == curses.KEY_RIGHT: self.dialog_idx = 1
                    elif ch in {10, 13}:
                        if self.dialog_idx == 0 and self.pending_action:
                            self.pending_action()
                        self.dialog_active = False
                    continue

                if ch == curses.KEY_F10:
                    self.menu_active = not self.menu_active
                    self.menu_idx = 0
                    self.submenu_idx = 0
                    continue
                
                if self.menu_active:
                    if ch == 27:
                        self.menu_active = False
                    elif ch == curses.KEY_LEFT:
                        self.menu_idx = (self.menu_idx - 1) % len(self.top_menu)
                        self.submenu_idx = 0
                    elif ch == curses.KEY_RIGHT:
                        self.menu_idx = (self.menu_idx + 1) % len(self.top_menu)
                        self.submenu_idx = 0
                    elif ch == curses.KEY_UP:
                        self.submenu_idx = (self.submenu_idx - 1) % len(self.top_menu[self.menu_idx][1])
                    elif ch == curses.KEY_DOWN:
                        self.submenu_idx = (self.submenu_idx + 1) % len(self.top_menu[self.menu_idx][1])
                    elif ch in {10, 13}:
                        self.handle_menu_action()
                    continue

                if self.view_mode == "FLEET":
                    flen = len(self.orch.fleet)
                    if ch == curses.KEY_UP and flen > 0:
                        self.selected_idx = (self.selected_idx - 1) % flen
                    elif ch == curses.KEY_DOWN and flen > 0:
                        self.selected_idx = (self.selected_idx + 1) % flen
                    elif ch in {10, 13} and flen > self.selected_idx:
                        self.orch.select_project(self.orch.fleet[self.selected_idx])
                        self.view_mode = "MISSION"
                else:
                    if ch == curses.KEY_UP:
                        self.selected_idx = (self.selected_idx - 1) % 6
                    elif ch == curses.KEY_DOWN:
                        self.selected_idx = (self.selected_idx + 1) % 6
                    elif ch in {ord('f'), ord('F')}:
                        self.view_mode = "FLEET"
                        self.selected_idx = 0
                    elif ch in {ord('r'), ord('R')}:
                        self.orch.refresh_state()
                    elif ch in {10, 13}:
                        if self.selected_idx == 0:
                            self.pending_action = self.action_sd
                            self.dialog_active = True
                        elif self.selected_idx == 1:
                            self.pending_action = self.action_visual
                            self.dialog_active = True
                        elif self.selected_idx == 3:
                            self.pending_action = self.action_db
                            self.dialog_active = True
                        elif self.selected_idx == 4:
                            self.orch.refresh_state()
                        elif self.selected_idx == 5:
                            self.view_mode = "FLEET"
                            self.selected_idx = 0
            except Exception as e:
                with open("manager2_crash.log", "a") as f:
                    f.write(f"{datetime.now()} - {e}\n")
                self.view_mode = "FLEET"
                time.sleep(1)

def main(stdscr):
    orch = IngestOrchestrator(Path(__file__).resolve().parent)
    QBasicTUI(stdscr, orch).run()

if __name__ == "__main__":
    curses.wrapper(main)
