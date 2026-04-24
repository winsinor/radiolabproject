# Thermo Fisher PIBA Inspection HMI

A touchscreen-optimised industrial HMI (Human-Machine Interface) built with Python and PyQt5 for Allen-Bradley PLCs. Designed to run full-screen on a 12" Windows industrial PC, with no keyboard or mouse required.

---

## Features

- **Live PLC data** — polls Allen-Bradley CompactLogix/ControlLogix via pylogix; displays BOOL, DINT, and STRING tags with configurable labels and icons
- **Diagram view** — overlays status indicators and control buttons on a machine background image; drag-and-drop positioning via the built-in editor
- **Alarm system** — monitors up to 50 PLC alarm bits; flashing banner with auto-popup on new alarm, timestamped alarm list
- **Recipe management** — browse, edit, and load up to 50 recipes stored in the PLC; touch-keyboard entry for all fields
- **Batch reporting** — CSV report written to `C:\MachineReports` at end of each batch; includes production counters, reject rate, and full operator audit trail
- **Photo strip** — displays the most recent image from each camera (IV3, VS1, VS2); tap to enlarge and navigate history
- **Export** — copies photos and CSV reports to a USB drive or any chosen folder, with date-range and filename filters; file type selection defaults to unchecked so the operator chooses each time
- **Photo cleanup** — optional background service that automatically deletes old camera images by count (upper/lower watermark) and age; configured per camera folder; disabled by default
- **Settings dialog** — all configuration fields editable from within the HMI via the Settings button (no need to hand-edit config.json); includes PLC tags, camera tags, batch report rows, alarm/recipe settings, and cleanup config
- **User management** — four-tier role system (Default → Supervisor → Mechanic → Admin); audit log records every PLC write with before/after values and the logged-in username
- **Auto-logout** — configurable inactivity timeout; session report written on logout, auto-logout, and application exit
- **Bypass / Inspection toggle** — Admin-gated PLC bit write to switch between inspection and bypass mode
- **Crash recovery** — `start_hmi.bat` restarts the process automatically on unexpected exit; intentional "Exit to Desktop" suppresses the restart

---

## Requirements

- Windows 10/11 (industrial PC or VM)
- Python 3.9 or later
- Allen-Bradley CompactLogix or ControlLogix PLC (pylogix-compatible)

Python packages (installed by `install.bat`):

| Package | Version |
|---------|---------|
| pylogix | 0.9.2 |
| PyQt5 | 5.15.10 |
| Pillow | 12.2.0 |

---

## Installation

1. Copy the project folder to the target PC.
2. Run `install.bat` **as Administrator**. It will:
   - Install Python packages (internet or offline `packages/` folder)
   - Create `C:\MachinePhotos` and `C:\MachineReports`
   - Register `start_hmi.bat` in Windows Task Scheduler to launch at logon

**Offline install:** download wheels on a networked PC, place them in a `packages/` subfolder next to `install.bat`, then run the installer without internet access.

---

## Configuration

All settings are editable from within the HMI via the **Settings** button (Admin required). They can also be edited in `config.json` directly — run `edit_config.bat` to open it in Notepad. Key fields:

| Section | Field | Description |
|---------|-------|-------------|
| `plc` | `ip_address` | PLC IP address |
| `plc` | `slot` | Rack slot (0 for most CompactLogix) |
| `plc.tags` | `bits` / `dints` / `strings` | Tag paths, display labels, and optional icons |
| `hmi` | `title` | Window title / machine name |
| `hmi` | `fullscreen` | `true` for production, `false` for development |
| `hmi.alarms` | `bit_tag` / `description_tag` | Base PLC tags for the alarm array |
| `hmi.recipes` | `base_tag` / `loaded_tag` | PLC tags for the recipe array and active recipe index |
| `hmi.batch_report` | `output_directory` | Where CSV reports are saved (default `C:\MachineReports`) |
| `hmi.batch_report` | `rows` | Tag paths for each row in the batch report |
| `hmi.diagram` | `enabled` / `image` | Enable the diagram view and set the background image filename |
| `photos` | `watch_directory` | Folder the camera software writes images to |
| `photo_cleanup` | `enabled` / `folders` | Auto-delete old camera images; set per-folder watermarks and max age; **disabled by default** |

---

## Running

```bat
start_hmi.bat
```

Or directly:

```bat
python main.py
```

The launcher auto-restarts on unexpected exit. To exit to the Windows desktop without triggering a restart, use **Settings → Exit to Desktop** (Admin required).

---

## Project Structure

```
├── main.py                  # Entry point — config, Qt app, PLC poller
├── config.json              # All runtime configuration
├── start_hmi.bat            # Launcher with auto-restart logic
├── install.bat              # One-time installer (run as Administrator)
├── edit_config.bat          # Opens config.json in Notepad
├── requirements.txt
│
├── hmi/
│   ├── main_window.py       # Top-level window, header bar, alarm routing
│   ├── plc_panel.py         # Scrollable tag display (bits, DINTs, strings)
│   ├── diagram_view.py      # Background image + draggable indicators/buttons
│   ├── diagram_editor.py    # Drag-and-drop layout editor (Admin only)
│   ├── alarm_system.py      # Alarm indicator widget and alarm list dialog
│   ├── recipe_view.py       # Recipe browser and editor dialog
│   ├── camera_strip.py      # Right-side photo thumbnail strip
│   ├── photo_popup.py       # Full-size photo viewer with navigation
│   ├── export_dialog.py     # Export photos and CSVs to USB
│   ├── login_dialog.py      # Username / password entry
│   ├── user_admin_dialog.py # User management (Admin only)
│   ├── virtual_keyboard.py  # Touch-friendly QWERTY and numpad popups
│   └── resources/
│       └── style_template.qss  # Themed dark stylesheet
│
├── plc/
│   ├── client.py            # pylogix wrapper with three-tier tag routing
│   └── poller.py            # Background QThread that polls the PLC
│
├── photos/
│   ├── photo_manager.py     # Scans watch directory, parses filenames
│   └── cleanup.py           # Dual-retention cleanup worker (count + age)
│
├── tools/
│   └── config_editor.py     # Full settings dialog (opened via Settings button)
│
└── utils/
    ├── audit.py             # In-memory audit log (write events + timestamps)
    ├── batch_report.py      # CSV batch and session report writers
    ├── logger.py            # Rotating file logger setup
    ├── user_manager.py      # User accounts, password hashing, roles
    └── usb_detector.py      # Detects removable drives on Windows
```

---

## User Roles

| Role | Level | Permissions |
|------|-------|-------------|
| Default | 0 | View only — no writes |
| Supervisor | 1 | Load recipes, start/end batch |
| Mechanic | 2 | Edit and save recipe values |
| Admin | 3 | Edit diagram, manage users, toggle bypass, exit to desktop |

An emergency bypass PIN (`789789`) grants temporary Admin access and is recorded in the audit log.

---

## Audit Trail

Every PLC write made while a user is logged in is recorded with the username, tag path, old value, and new value. The audit trail is flushed to a CSV in `C:\MachineReports` on:

- Manual logout
- Inactivity auto-logout
- End Batch
- Exit to Desktop (or any application exit)

---

## License

MIT
