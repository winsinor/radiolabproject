# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

This is a **Python/Qt5 industrial HMI (Human-Machine Interface) application** for monitoring and controlling manufacturing equipment via Allen-Bradley PLC (Programmable Logic Controller) connections over EtherNet/IP. It runs fullscreen on embedded industrial PCs, is touch-friendly, and supports multi-user role-based access control.

## Development Setup

```bash
pip install -r requirements.txt   # PyQt5, pylogix, Pillow
python main.py                    # Run the application
```

On Windows deployment:
```batch
install.bat       # One-time setup (admin): installs packages, creates dirs, registers Task Scheduler autostart
start_hmi.bat     # Launcher with auto-restart on crash (exit code 2 = intentional shutdown)
edit_config.bat   # Launch standalone config editor
```

There are no automated tests or linting tools configured. The application requires a live PLC connection for most features; the PLC IP is set in `config.json`.

## Architecture

### Startup Sequence (`main.py`)
1. Load and normalize `config.json` (tag definitions are normalized to a uniform dict shape)
2. Initialize `UserManager`, `AuditLogger`, `PhotoManager`
3. Build Qt stylesheet from `hmi/resources/style_template.qss` with theme color token substitution
4. Instantiate `PLCClient` and `MainWindow`
5. Start `PLCPoller` (QThread) — emits `tags_updated(dict)` and `connection_status(bool)` every `poll_interval_ms`
6. Enter Qt event loop; on exit cleanly stop poller and close PLC connection

### Threading Model
- **Main thread:** Qt event loop, all GUI updates, user interactions
- **PLCPoller thread** (`plc/poller.py`): Runs a `QThread` that calls `PLCClient.read_tags()` in a loop and emits signals. Never touch Qt widgets from this thread.
- All PLC data reaches the GUI strictly via Qt signals to avoid race conditions.

### Data Flow

```
PLC ←→ PLCClient (pylogix wrapper, auto-reconnect)
         ↓ QThread
      PLCPoller  ──tags_updated(dict)──→  MainWindow.on_tags_updated()
                                               ├─ PLCPanel       (tag value grid)
                                               ├─ DiagramView    (P&ID overlay)
                                               ├─ AlarmSystem    (alarm indicators)
                                               └─ CameraStrip    (photo trigger)
```

Write path: User action → `MainWindow._audited_write()` (logs audit entry) → `PLCClient.write_tag()` → PLC.

### Configuration-Driven Design
All UI structure is defined in `config.json` — tag names/labels/icons, theme colors, diagram element positions, recipe config, alarm definitions, batch report rows, and photo watch directory. There is no hardcoded UI layout for these elements. `tools/config_editor.py` provides a visual GUI for editing this file.

### Module Responsibilities

| Path | Responsibility |
|------|----------------|
| `main.py` | Bootstrap, config loading/normalization, stylesheet assembly |
| `hmi/main_window.py` | Core fullscreen window, tab layout, signal routing, dialog orchestration |
| `hmi/plc_panel.py` | Three-column tag display grid (bits, DINTs, strings) with inline write controls |
| `hmi/diagram_view.py` | Scalable P&ID diagram with interactive overlays (buttons, indicators, value inputs) |
| `hmi/diagram_editor.py` | ~90KB visual builder for diagram config (the largest file in the codebase) |
| `hmi/alarm_system.py` | Flashing alarm banner and modal alarm list dialog |
| `hmi/camera_strip.py` | Horizontal photo thumbnail strip; triggers on PLC bit |
| `hmi/export_dialog.py` | Photo range export with date filtering and progress |
| `hmi/recipe_view.py` | Recipe selection and PLC tag write for recipe management |
| `hmi/login_dialog.py` + `user_admin_dialog.py` | Authentication and user management UI |
| `plc/client.py` | Thin pylogix wrapper with auto-reconnect and error handling |
| `plc/poller.py` | QThread polling loop; clean stop via threading.Event |
| `photos/photo_manager.py` | File discovery with configurable regex filename parsing |
| `utils/user_manager.py` | Local accounts in `users.json`, SHA-256 passwords, 4-level RBAC |
| `utils/audit.py` | Audit trail dataclass; writes to in-memory log and CSV batch reports |
| `utils/batch_report.py` | CSV report generation; row values support `eval()`-based formulas |
| `utils/logger.py` | Rotating file logger writing to `logs/` |
| `tools/config_editor.py` | Standalone or embedded visual editor for `config.json` |

### Role-Based Access Control
Four roles in ascending privilege: `DEFAULT` (view-only) → `SUPERVISOR` → `MECHANIC` → `ADMIN`. Role determines which write controls are enabled and which dialogs are accessible. Auto-logout after a configurable idle timeout.

### Key Runtime Files (generated, not in repo)
- `users.json` — user accounts with hashed passwords
- `batch_state.json` — current batch number
- `logs/*.log` — rotating application logs

## Key Conventions

### Tag Normalization
`config.json` tags can be defined in multiple shorthand forms. `main.py` normalizes all of them to a uniform dict: `{"tag": "...", "label": "...", "icon": "...", "writable": bool, ...}` before passing to any HMI component. Always work with normalized tags; never assume the raw config format.

### Signals Over Direct Calls
PLC data and status changes travel only via Qt signals (`tags_updated`, `connection_status`). GUI components connect to these signals in their constructors. Do not call widget update methods directly from the poller thread.

### Stylesheet Theming
`hmi/resources/style_template.qss` contains placeholder tokens (e.g. `{BACKGROUND_COLOR}`) that `main.py` replaces with values from `config.json`'s `hmi.theme` block before applying the stylesheet. When modifying styles, edit the template and add any new tokens to the theme config schema.

### Diagram Editor Size
`hmi/diagram_editor.py` is intentionally large (~90KB, ~2500+ lines). It is a self-contained visual tool. When editing it, read only the relevant sections rather than the whole file.
