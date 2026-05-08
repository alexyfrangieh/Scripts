# Ingest Commander (`manager.py`)

`manager.py` is the operator TUI for the ingest suite. It is now menu-first and audit-action aware.

## Launch

```bash
cd ~/Scripts/ingest
python3 manager.py
```

Wrapper entrypoint:

```bash
python3 ingest_manager.py
```

## Current Interaction Model

### Global keys

- `F9`: open/close menu.
- `F5`: run active command (or refresh Audit view).
- `D`: toggle dry-run mode.
- `R`: configure scale sizes (when Scale is active).
- `F8`: configure scale workers.
- `Backspace`: go up one directory.
- `Q` / `F10`: quit.

### Menu behavior (menu-first)

- Commands are selected from menu categories.
- `Left/Right` opens menu and navigates categories/commands.
- `Up/Down` switches menu focus row (category row vs command row) when menu is open.
- `Enter` selects highlighted command and closes menu.
- Legacy direct shortcut selection for commands is no longer the primary path.

## Menu Structure

- `Setup`: `Config`
- `Import`: `Import`
- `Structure`: `Scaffold`, `Hash`, `EXIF`, `Validate`, `Audit`, `DBAudit`
- `Process`: `HashBatch`, `HistoBatch`, `Histo`, `Weather`, `Scale`, `Astro`, `Yolo`, `OpenCV`

## Command Targeting Rules

Project-scoped commands normalize the selected path to the project root automatically.

Implications:

- If you highlight a nested path (for example inside `10SRC/...`) and run `Hash`/`EXIF`/`Histo`/`Weather`/`Scale`, the command runs on project root.
- `Validate` auto-selects mode:
  - project target: `validator.py <project_root> --mode self`
  - root target: `validator.py <root> --mode children`

This removes accidental runs against the wrong scope.

## Import Wizard Rules

When `Import` is selected from the menu, the wizard enforces:

- explicit project selection: `existing` or `new`.
- `new` path scaffolding before pipeline execution.
- optional coordinates for `new` projects (blank keeps scaffold defaults).
- import mode prompt: `link`, `copy`, or `skip`.
- copy policy prompt when mode is `copy`: `incremental` (default) or `strict`.
- when mode is `copy`, manager enforces `--existing-file-policy skip` (existing destination filenames are not overwritten).

## Audit View (Discrepancy Remediation)

When `Audit` is active:

- `Up/Down`: select audit rows.
- `Enter`: jump to selected project in browser and preselect next missing pipeline.
- `P`: run next missing pipeline for selected row directly.
- `F5`: refresh audit data.

Pipeline priority for `P` is currently: `Hash` -> `EXIF` -> `Histo` -> `Weather` -> `Scale`.

## Availability Behavior

Commands whose scripts are missing remain visible in the menu but show unavailable at runtime.

Current placeholder/missing scripts:

- `yolo.py`
- `opencv.py`

## Operator Handoff (TUI Path)

1. Open `Audit` and refresh (`F5`).
2. Use `Up/Down` to select a discrepant project.
3. Press `P` to apply next missing pipeline.
4. Repeat until row indicators are complete.
5. Press `Enter` on row when you need to inspect the project directly.
6. Run `Validate` on selected project (auto `--mode self`).
7. Run `DBAudit` for parity before handoff.

## Notes for Maintainers

- Command definitions live in `COMMAND_DEFINITIONS`.
- Menu mapping lives in `MENU_STRUCTURE`.
- Project root normalization and validate mode selection are handled in `run_current_command`.
- Audit row selection and actions are implemented in `_draw_audit_view`, `_jump_to_selected_audit_project`, and `_run_next_missing_audit_pipeline`.
