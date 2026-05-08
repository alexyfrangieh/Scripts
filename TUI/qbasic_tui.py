#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
QBasic-style TUI skeleton with integrated resizer launcher and populated Resizer panel.
Now tolerant of smaller terminal sizes with complete functionality.
"""

import curses
import curses.textpad
import locale
import sys
import os
from typing import List, Tuple
import subprocess
import json
import time
from datetime import datetime

# Box drawing characters (UTF-8)
BOX_H = "─"
BOX_V = "│"
BOX_TL = "┌"
BOX_TR = "┐"
BOX_BL = "└"
BOX_BR = "┘"
FULL = "█"

REQ_COLS = 128
REQ_ROWS = 48
MENU_ROW = 0
MAIN_TOP = 1
MAIN_BOTTOM = 45
STATUS_ROW = 46
PROGRESS_ROW = 47

MENUS: List[Tuple[str, int]] = [
    ("File", 0), ("Edit", 0), ("View", 0), ("Search", 0),
    ("Run", 0), ("Tools", 0), ("Window", 0), ("Help", 0)
]

# Default Resizer config (edit these in the TUI)
DEFAULT_RESIZER_CFG = {
    "input": os.path.expanduser("~/Pictures/in"),
    "output": os.path.expanduser("~/Pictures/out"),
    "max_size": "4096",   # long edge pixels
    "quality": "90",      # JPEG quality
    "workers": "8"        # parallel workers
}

class AppState:
    def __init__(self):
        self.focus = "main"  # "main", "menu"
        self.menu_index = 0
        self.cursor_x = 1
        self.cursor_y = MAIN_TOP + 1
        self.insert_mode = True
        self.caps_lock = False
        self.progress = 0
        self.message = "Ready - Press 'e' to edit config, 'r' to run, 'q' to quit"
        
        # Buffer for main text area
        self.buffer = []
        self.buffer_scroll = 0
        
        # Resizer configuration
        self.resizer_cfg = DEFAULT_RESIZER_CFG.copy()
        self.resizer_script = "resizer_claude.py"  # Path to the resizer script
        self.cmd_preview = self._build_cmd_preview()
        
        # Recent activity log
        self.activity_log = [
            "TUI Started - Image Resizer Ready",
            "Configuration loaded with defaults",
            "Use 'e' to edit settings, 'r' to run resizer"
        ]

    def _build_cmd_preview(self):
        """Build command preview string"""
        cmd_parts = [
            "python", self.resizer_script,
            "--source", self.resizer_cfg["input"],
            "--dest", self.resizer_cfg["output"],
            "--size", self.resizer_cfg["max_size"],
            "--quality", self.resizer_cfg["quality"],
            "--workers", self.resizer_cfg["workers"],
            "--batch"
        ]
        return " ".join(cmd_parts)

    def add_to_log(self, message):
        """Add message to activity log"""
        timestamp = datetime.now().strftime("%H:%M:%S")
        self.activity_log.append(f"[{timestamp}] {message}")
        if len(self.activity_log) > 100:  # Keep last 100 entries
            self.activity_log = self.activity_log[-100:]

class Palette:
    def __init__(self, stdscr):
        self.has_colors = curses.has_colors()
        self.extended = self.has_colors and curses.COLORS >= 256
        if self.extended:
            self.DARK_NAVY, self.DARKER_BLUE = 18, 19
            self.LIGHT_GRAY, self.WHITE, self.BLACK = 250, 15, 16
            self.YELLOW, self.CYAN = 226, 51
        else:
            self.DARK_NAVY = self.DARKER_BLUE = curses.COLOR_BLUE
            self.LIGHT_GRAY = self.WHITE = curses.COLOR_WHITE
            self.BLACK, self.YELLOW, self.CYAN = curses.COLOR_BLACK, curses.COLOR_YELLOW, curses.COLOR_CYAN
        self._init_pairs()

    def _init_pairs(self):
        if not self.has_colors:
            return
        curses.use_default_colors()
        curses.init_pair(1, self.WHITE, self.DARKER_BLUE)      # Menu bar
        curses.init_pair(2, self.WHITE, self.DARK_NAVY)        # Main window
        curses.init_pair(3, self.WHITE, self.DARK_NAVY)        # Text area
        curses.init_pair(4, self.WHITE, self.DARKER_BLUE)      # Status bar
        curses.init_pair(5, self.BLACK, self.YELLOW)           # Popup/dialog
        curses.init_pair(6, self.BLACK, self.LIGHT_GRAY)       # Input field
        curses.init_pair(7, self.BLACK, self.LIGHT_GRAY)       # Button
        curses.init_pair(9, self.LIGHT_GRAY, self.DARK_NAVY)   # Progress bar

    @property
    def menu(self): return curses.color_pair(1)
    @property
    def main(self): return curses.color_pair(2)
    @property
    def text(self): return curses.color_pair(3)
    @property
    def status(self): return curses.color_pair(4)
    @property
    def popup(self): return curses.color_pair(5)
    @property
    def input_field(self): return curses.color_pair(6)
    @property
    def button(self): return curses.color_pair(7)
    @property
    def progress(self): return curses.color_pair(9)

def safe_addstr(win, y, x, text, attr=0):
    """Safely add string without crashing on boundary"""
    try:
        max_y, max_x = win.getmaxyx()
        if y >= max_y or x >= max_x:
            return
        text = str(text)[:max_x - x - 1] if x < max_x else ""
        if text:
            win.addstr(y, x, text, attr)
    except curses.error:
        pass

def enforce_min_size(stdscr):
    """Check if terminal meets minimum size requirements"""
    rows, cols = stdscr.getmaxyx()
    return cols >= REQ_COLS and rows >= REQ_ROWS, rows, cols

def draw_menu_bar(stdscr, pal, state, width):
    """Draw the menu bar"""
    if curses.has_colors():
        stdscr.attrset(pal.menu)
    safe_addstr(stdscr, MENU_ROW, 0, " " * width)
    
    x = 1
    for i, (menu_name, _) in enumerate(MENUS):
        if state.focus == "menu" and i == state.menu_index:
            stdscr.attrset(pal.menu | curses.A_REVERSE)
        else:
            stdscr.attrset(pal.menu)
        safe_addstr(stdscr, MENU_ROW, x, f" {menu_name} ")
        x += len(menu_name) + 2

def draw_main_window(stdscr, pal, state, width, height):
    """Draw the main content area with resizer information"""
    # Main window background
    if curses.has_colors():
        stdscr.attrset(pal.main)
    
    main_height = min(MAIN_BOTTOM - MAIN_TOP, height - MAIN_TOP - 3)
    
    for row in range(MAIN_TOP, MAIN_TOP + main_height):
        safe_addstr(stdscr, row, 0, " " * width)
    
    # Draw borders
    stdscr.attrset(pal.text)
    
    # Top border
    safe_addstr(stdscr, MAIN_TOP, 0, BOX_TL + BOX_H * (width - 2) + BOX_TR)
    
    # Side borders
    for row in range(MAIN_TOP + 1, MAIN_TOP + main_height - 1):
        safe_addstr(stdscr, row, 0, BOX_V)
        safe_addstr(stdscr, row, width - 1, BOX_V)
    
    # Bottom border
    safe_addstr(stdscr, MAIN_TOP + main_height - 1, 0, BOX_BL + BOX_H * (width - 2) + BOX_BR)
    
    # Content area
    content_width = width - 4
    content_height = main_height - 4
    content_y = MAIN_TOP + 2
    content_x = 2
    
    # Display resizer information
    stdscr.attrset(pal.text)
    
    # Title
    title = "🖼️  IMAGE BATCH RESIZER CONTROL PANEL"
    safe_addstr(stdscr, content_y, content_x + (content_width - len(title)) // 2, title, curses.A_BOLD)
    
    # Configuration display
    config_y = content_y + 2
    safe_addstr(stdscr, config_y, content_x, "CURRENT CONFIGURATION:", curses.A_BOLD)
    config_y += 1
    
    config_items = [
        ("Input Directory", state.resizer_cfg["input"]),
        ("Output Directory", state.resizer_cfg["output"]),
        ("Max Size (pixels)", state.resizer_cfg["max_size"]),
        ("JPEG Quality", state.resizer_cfg["quality"]),
        ("Worker Threads", state.resizer_cfg["workers"])
    ]
    
    for i, (label, value) in enumerate(config_items):
        if config_y + i < MAIN_TOP + main_height - 3:
            safe_addstr(stdscr, config_y + i, content_x + 2, f"• {label:16}: {value}")
    
    # Command preview
    cmd_y = config_y + len(config_items) + 1
    if cmd_y < MAIN_TOP + main_height - 6:
        safe_addstr(stdscr, cmd_y, content_x, "COMMAND PREVIEW:", curses.A_BOLD)
        cmd_y += 1
        
        # Split long command across multiple lines
        cmd = state.cmd_preview
        max_line_length = content_width - 4
        
        words = cmd.split()
        lines = []
        current_line = ""
        
        for word in words:
            if len(current_line + " " + word) <= max_line_length:
                current_line += " " + word if current_line else word
            else:
                if current_line:
                    lines.append(current_line)
                current_line = word
        
        if current_line:
            lines.append(current_line)
        
        for i, line in enumerate(lines[:3]):  # Show max 3 lines
            if cmd_y + i < MAIN_TOP + main_height - 3:
                safe_addstr(stdscr, cmd_y + i, content_x + 2, line)
    
    # Activity log
    log_y = MAIN_TOP + main_height - 8
    if log_y > cmd_y + 4:
        safe_addstr(stdscr, log_y, content_x, "RECENT ACTIVITY:", curses.A_BOLD)
        log_y += 1
        
        # Show last few log entries
        recent_logs = state.activity_log[-5:]
        for i, log_entry in enumerate(recent_logs):
            if log_y + i < MAIN_TOP + main_height - 3:
                display_log = log_entry[:content_width-4] + "..." if len(log_entry) > content_width-4 else log_entry
                safe_addstr(stdscr, log_y + i, content_x + 2, display_log)
    
    # Controls help
    controls_y = MAIN_TOP + main_height - 3
    safe_addstr(stdscr, controls_y, content_x, "CONTROLS: [e]dit config  [r]un resizer  [p]rogress demo  [q]uit", curses.A_REVERSE)

def draw_status_bar(stdscr, pal, state, width, height):
    """Draw the status bar"""
    if height <= STATUS_ROW:
        return
    
    if curses.has_colors():
        stdscr.attrset(pal.status)
    safe_addstr(stdscr, STATUS_ROW, 0, " " * width)
    
    # Status message
    status_text = state.message
    safe_addstr(stdscr, STATUS_ROW, 2, status_text)
    
    # Mode indicators
    mode_text = ""
    if state.insert_mode:
        mode_text += "INS "
    else:
        mode_text += "OVR "
    
    if state.caps_lock:
        mode_text += "CAPS "
    
    # Right-align mode text
    if mode_text:
        safe_addstr(stdscr, STATUS_ROW, width - len(mode_text) - 2, mode_text)

def draw_progress_bar(stdscr, pal, state, width, height):
    """Draw the progress bar"""
    if height <= PROGRESS_ROW:
        return
    
    if curses.has_colors():
        stdscr.attrset(pal.progress)
    safe_addstr(stdscr, PROGRESS_ROW, 0, " " * width)
    
    # Progress bar
    progress_width = width - 20
    filled = int((state.progress / 100.0) * progress_width)
    
    progress_text = f"Progress: {state.progress:3d}% ["
    safe_addstr(stdscr, PROGRESS_ROW, 2, progress_text)
    
    # Progress bar fill
    bar_start = 2 + len(progress_text)
    for i in range(progress_width):
        if i < filled:
            safe_addstr(stdscr, PROGRESS_ROW, bar_start + i, FULL)
        else:
            safe_addstr(stdscr, PROGRESS_ROW, bar_start + i, "·")
    
    safe_addstr(stdscr, PROGRESS_ROW, bar_start + progress_width, "]")

def populate_with_resizer_help(state):
    """Populate the main buffer with resizer help information"""
    help_text = """
🖼️  IMAGE BATCH RESIZER - HELP & INFORMATION

OVERVIEW:
This tool provides a user-friendly interface for batch resizing images while
preserving directory structure and maintaining high quality output.

KEY FEATURES:
• Batch processing with multithread support
• Automatic directory structure preservation  
• EXIF-based image orientation correction
• Smart compression with quality control
• Resume capability for interrupted jobs
• Comprehensive error handling and logging

SUPPORTED FORMATS:
Input:  JPEG, PNG, BMP, TIFF, WebP, GIF
Output: JPEG (default), PNG, WebP (if preserve format enabled)

CONFIGURATION OPTIONS:
• Input Directory:  Source folder containing images
• Output Directory: Destination for resized images
• Max Size:         Maximum pixel dimension (width or height)
• Quality:          JPEG compression quality (1-95)
• Workers:          Number of parallel processing threads

CONTROLS:
• Press 'e' to edit configuration settings
• Press 'r' to run the resizer with current settings
• Press 'p' to simulate progress (demo)
• Press 'q' to quit the application

The resizer will automatically:
- Create necessary output directories
- Preserve folder structure from input
- Maintain aspect ratios during resize
- Apply optimal compression settings
- Generate detailed processing statistics
- Handle errors gracefully without stopping

For best results:
- Use quality 80-90 for good compression/quality balance
- Set max size based on intended use (1080p, 1920p, etc.)
- Adjust workers based on your CPU cores (typically 4-8)
- Ensure sufficient disk space in output directory

The tool supports resuming interrupted jobs and provides detailed
progress information during processing.
"""
    
    state.buffer = help_text.strip().split('\n')
    state.add_to_log("Help information loaded in main panel")

def edit_resizer_popup(stdscr, pal, state):
    """Show popup to edit resizer configuration"""
    rows, cols = stdscr.getmaxyx()
    
    # Popup dimensions
    popup_height = 18
    popup_width = min(80, cols - 4)
    popup_y = max(2, (rows - popup_height) // 2)
    popup_x = (cols - popup_width) // 2
    
    # Create popup window
    popup = curses.newwin(popup_height, popup_width, popup_y, popup_x)
    popup.keypad(True)
    
    if curses.has_colors():
        popup.bkgd(" ", pal.popup)
    
    # Configuration fields
    fields = [
        ("Input Directory", "input"),
        ("Output Directory", "output"),
        ("Max Size (pixels)", "max_size"),
        ("JPEG Quality (1-95)", "quality"),
        ("Worker Threads", "workers")
    ]
    
    current_field = 0
    
    def draw_popup():
        popup.erase()
        
        # Border
        popup.box()
        
        # Title
        title = " IMAGE RESIZER CONFIGURATION "
        safe_addstr(popup, 0, (popup_width - len(title)) // 2, title, curses.A_BOLD)
        
        # Instructions
        safe_addstr(popup, 2, 2, "Use ↑↓ to navigate, Enter to edit, Esc when done")
        
        # Fields
        for i, (label, key) in enumerate(fields):
            y = 4 + i * 2
            
            # Label
            if i == current_field:
                safe_addstr(popup, y, 2, f"→ {label}:", curses.A_BOLD)
            else:
                safe_addstr(popup, y, 2, f"  {label}:")
            
            # Value
            value = str(state.resizer_cfg[key])
            value_y = y + 1
            
            if i == current_field:
                # Highlight current field
                safe_addstr(popup, value_y, 4, f"[{value:<30}]", curses.A_REVERSE)
            else:
                safe_addstr(popup, value_y, 4, f" {value:<30} ")
        
        # Bottom instructions
        safe_addstr(popup, popup_height - 2, 2, "Enter: Edit field  ↑↓: Navigate  Esc: Done")
        
        popup.refresh()
    
    # Initial draw
    draw_popup()
    
    while True:
        ch = popup.getch()
        
        if ch == 27:  # ESC
            break
        elif ch == curses.KEY_DOWN:
            current_field = (current_field + 1) % len(fields)
            draw_popup()
        elif ch == curses.KEY_UP:
            current_field = (current_field - 1) % len(fields)
            draw_popup()
        elif ch in (10, 13, curses.KEY_ENTER):  # Enter
            # Edit current field
            _, key = fields[current_field]
            
            # Create input window
            input_win = curses.newwin(1, 32, popup_y + 5 + current_field * 2, popup_x + 4)
            input_win.bkgd(" ", pal.input_field)
            
            # Pre-fill with current value
            current_value = str(state.resizer_cfg[key])
            
            try:
                # Simple input handling
                curses.echo()
                curses.curs_set(1)
                
                # Clear the input area and show current value
                input_win.clear()
                safe_addstr(input_win, 0, 0, current_value)
                input_win.refresh()
                
                # Get new input
                new_value = input_win.getstr(0, 0, 30).decode('utf-8').strip()
                
                if new_value:
                    # Validate input
                    if key in ["max_size", "quality", "workers"]:
                        try:
                            int_val = int(new_value)
                            if key == "quality" and not (1 <= int_val <= 95):
                                raise ValueError("Quality must be 1-95")
                            elif key == "workers" and not (1 <= int_val <= 32):
                                raise ValueError("Workers must be 1-32")
                            elif key == "max_size" and not (100 <= int_val <= 8192):
                                raise ValueError("Size must be 100-8192")
                        except ValueError as e:
                            state.message = f"Invalid input: {e}"
                            continue
                    
                    # Update configuration
                    state.resizer_cfg[key] = new_value
                    state.cmd_preview = state._build_cmd_preview()
                    state.message = f"Updated {fields[current_field][0]}"
                    state.add_to_log(f"Configuration updated: {key} = {new_value}")
                
            except Exception as e:
                state.message = f"Error editing field: {e}"
            finally:
                curses.noecho()
                curses.curs_set(0)
            
            draw_popup()

def run_resizer_with_config(stdscr, state):
    """Run the resizer script with current configuration"""
    try:
        # End curses mode temporarily
        curses.endwin()
        
        script = state.resizer_script
        cfg = state.resizer_cfg
        
        print("\n" + "="*60)
        print("🚀 LAUNCHING IMAGE BATCH RESIZER")
        print("="*60)
        
        if not os.path.exists(script):
            print(f"❌ Resizer script not found at: {script}")
            print("💡 Make sure 'resizer_claude.py' is in the same directory")
            print("\nPress Enter to return to TUI...")
            try: 
                input()
            except (KeyboardInterrupt, EOFError): 
                pass
            return
        
        # Validate input directory
        if not os.path.exists(cfg["input"]):
            print(f"❌ Input directory not found: {cfg['input']}")
            print("💡 Please check the input directory path in configuration")
            print("\nPress Enter to return to TUI...")
            try: 
                input()
            except (KeyboardInterrupt, EOFError): 
                pass
            return
        
        # Build command
        cmd = [
            sys.executable, script,
            "--source", cfg["input"],
            "--dest", cfg["output"],
            "--size", str(cfg["max_size"]),
            "--quality", str(cfg["quality"]),
            "--workers", str(cfg["workers"]),
            "--batch",
            "--auto-orient",
            "--show-errors"
        ]
        
        print("📝 Command to execute:")
        print("   " + " ".join(cmd))
        print()
        
        # Execute the resizer
        print("⏳ Starting image processing...")
        start_time = time.time()
        
        try:
            result = subprocess.run(cmd, check=False, capture_output=False)
            
            elapsed = time.time() - start_time
            
            if result.returncode == 0:
                print(f"\n✅ Processing completed successfully in {elapsed:.1f} seconds!")
                state.message = f"Resizer completed successfully ({elapsed:.1f}s)"
                state.add_to_log(f"Resizer completed successfully in {elapsed:.1f}s")
            else:
                print(f"\n⚠️  Resizer exited with status {result.returncode}")
                state.message = f"Resizer completed with warnings (exit code {result.returncode})"
                state.add_to_log(f"Resizer completed with exit code {result.returncode}")
        
        except Exception as e:
            print(f"\n❌ Error running resizer: {e}")
            state.message = f"Error running resizer: {e}"
            state.add_to_log(f"Error running resizer: {e}")
        
        print("\n" + "="*60)
        print("Press Enter to return to TUI...")
        try: 
            input()
        except (KeyboardInterrupt, EOFError): 
            pass
            
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        print("Press Enter to return to TUI...")
        try: 
            input()
        except (KeyboardInterrupt, EOFError): 
            pass
    finally:
        # Restore curses mode
        try:
            stdscr.clear()
            curses.doupdate()
        except:
            pass

def draw_tui(stdscr, pal, state):
    """Draw the complete TUI"""
    stdscr.erase()
    ok, rows, cols = enforce_min_size(stdscr)
    width, height = cols, rows
    
    if curses.has_colors():
        stdscr.bkgd(" ", pal.main)
        for r in range(rows):
            safe_addstr(stdscr, r, 0, " " * width)
    
    draw_menu_bar(stdscr, pal, state, width)
    draw_main_window(stdscr, pal, state, width, height)
    draw_status_bar(stdscr, pal, state, width, height)
    draw_progress_bar(stdscr, pal, state, width, height)
    
    if not ok:
        warn = f"Terminal too small: need {REQ_COLS}x{REQ_ROWS}, have {width}x{height}"
        stdscr.attrset(curses.A_REVERSE)
        safe_addstr(stdscr, height//2, max(2,(width-len(warn))//2), warn)
    
    # Position cursor
    cy = max(MAIN_TOP+1, min(min(MAIN_BOTTOM-1,height-2), state.cursor_y))
    cx = max(1, min(max(1,width-2), state.cursor_x))
    try: 
        stdscr.move(cy, cx)
    except curses.error: 
        pass
    
    stdscr.refresh()

def main(stdscr):
    """Main application loop"""
    locale.setlocale(locale.LC_ALL, "")
    curses.curs_set(0)  # Hide cursor initially
    curses.start_color()
    curses.mousemask(curses.ALL_MOUSE_EVENTS | curses.REPORT_MOUSE_POSITION)
    curses.mouseinterval(150)
    stdscr.keypad(True)
    
    pal = Palette(stdscr)
    state = AppState()
    
    # Populate buffer with resizer help on start
    populate_with_resizer_help(state)
    
    draw_tui(stdscr, pal, state)
    
    while True:
        ch = stdscr.getch()
        
        if ch == curses.KEY_RESIZE:
            draw_tui(stdscr, pal, state)
            continue
        
        if ch in (ord('q'), ord('Q'), 3):  # q, Q, or Ctrl+C
            break
        
        if ch == curses.KEY_IC:
            state.insert_mode = not state.insert_mode
            state.message = "Insert mode" if state.insert_mode else "Overwrite mode"
            draw_tui(stdscr, pal, state)
            continue
        
        if ch == 11:  # Ctrl+K
            state.caps_lock = not state.caps_lock
            state.message = "CAPS LOCK ON" if state.caps_lock else "CAPS LOCK OFF"
            draw_tui(stdscr, pal, state)
            continue
        
        # Edit configuration
        if ch in (ord('e'), ord('E')):
            edit_resizer_popup(stdscr, pal, state)
            draw_tui(stdscr, pal, state)
            continue
        
        # Run resizer
        if ch in (ord('r'), ord('R')):
            run_resizer_with_config(stdscr, state)
            draw_tui(stdscr, pal, state)
            continue
        
        # Tools menu activation
        if ch in (10, 13) and state.focus == "menu" and state.menu_index == 5:
            run_resizer_with_config(stdscr, state)
            draw_tui(stdscr, pal, state)
            continue
        
        # Progress demo
        if ch in (ord('p'), ord('P')):
            state.progress = (state.progress + 5) % 105
            state.message = f"Progress demo → {state.progress}%"
            draw_tui(stdscr, pal, state)
            continue
        
        # Menu navigation
        if ch == curses.KEY_LEFT and state.focus == "menu":
            state.menu_index = (state.menu_index - 1) % len(MENUS)
            draw_tui(stdscr, pal, state)
            continue
        
        if ch == curses.KEY_RIGHT and state.focus == "menu":
            state.menu_index = (state.menu_index + 1) % len(MENUS)
            draw_tui(stdscr, pal, state)
            continue
        
        # Switch focus
        if ch == 9:  # Tab
            if state.focus == "main":
                state.focus = "menu"
                curses.curs_set(0)
            else:
                state.focus = "main"
                curses.curs_set(1)
            draw_tui(stdscr, pal, state)
            continue
        
        draw_tui(stdscr, pal, state)

def selftest():
    """Test curses functionality"""
    try:
        stdscr = curses.initscr()
        curses.start_color()
        has_colors = curses.has_colors()
        rows, cols = stdscr.getmaxyx()
        curses.endwin()
        print(f"✅ Curses selftest OK: {cols}x{rows}, colors={has_colors}")
        
        # Test resizer script availability
        script_exists = os.path.exists("resizer_claude.py")
        print(f"📁 Resizer script: {'Found' if script_exists else 'Not found'}")
        
        return 0
    except Exception as e:
        try: 
            curses.endwin()
        except: 
            pass
        print(f"❌ Curses selftest failed: {e}")
        return 1

def check_dependencies():
    """Check if required dependencies are available"""
    missing = []
    
    try:
        import PIL
        print("✅ PIL/Pillow: Available")
    except ImportError:
        missing.append("PIL/Pillow")
        print("❌ PIL/Pillow: Missing")
    
    try:
        import psutil
        print("✅ psutil: Available (optional)")
    except ImportError:
        print("⚠️  psutil: Missing (optional - will use basic CPU detection)")
    
    if missing:
        print(f"\n📦 To install missing dependencies:")
        for dep in missing:
            if dep == "PIL/Pillow":
                print("   pip install Pillow")
        print()
    
    return len(missing) == 0

def run():
    """Main entry point"""
    try:
        curses.wrapper(main)
    except KeyboardInterrupt:
        print("\n👋 Goodbye!")
        pass
    except Exception as e:
        print(f"❌ Unexpected error: {e}")
        import traceback
        traceback.print_exc()

if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "--selftest":
        raise SystemExit(selftest())
    
    if len(sys.argv) > 1 and sys.argv[1] == "--check-deps":
        raise SystemExit(0 if check_dependencies() else 1)
    
    # Platform-specific setup
    if sys.platform.startswith("win"):
        try: 
            import curses  # noqa: F401
        except ImportError:
            print("❌ On Windows, you need to install windows-curses:")
            print("   pip install windows-curses")
            sys.exit(1)
    
    print("🖼️  QBasic-style TUI Image Resizer")
    print("="*40)
    
    # Quick dependency check
    deps_ok = check_dependencies()
    if not deps_ok:
        print("⚠️  Some dependencies are missing but TUI will still work")
        print("   Install missing packages for full functionality")
    
    print("\n🎯 Starting TUI interface...")
    print("   Press Ctrl+C anytime to exit")
    
    run()