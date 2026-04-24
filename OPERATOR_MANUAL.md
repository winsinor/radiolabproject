# Operator Manual — PIBA Inspection HMI

---

## Screen Layout

```
┌─────────────────────────────────────────────────────────────────────┐
│  PIBA Inspection  [START BATCH] [END BATCH]  ● PLC Connected        │
│                   [PHOTOS] [EXPORT] [RECIPES] [SETTINGS] [LOGIN]    │
├─────────────────────────────────────────────────────────────────────┤
│                                                                     │
│   Machine Diagram                        │  Camera Strip           │
│   (live status indicators & buttons)     │  IV3  VS1  VS2          │
│                                          │  [latest image each]    │
│   [ No Alarms Active ]                   │                         │
│                                                                     │
├─────────────────────────────────────────────────────────────────────┤
│   Digital Bits  │  Integer Values  │  String Values                │
└─────────────────────────────────────────────────────────────────────┘
```

---

## PLC Connection

The indicator in the header shows the connection status at all times.

| Indicator | Meaning |
|-----------|---------|
| **● PLC Connected** (white) | Live data — readings are current |
| **● PLC Disconnected** (red) | No communication — values shown may be stale |

If disconnected, check that the PLC is powered on and the network cable is seated. The HMI reconnects automatically — no restart needed.

---

## Alarms

The alarm banner sits on the diagram. Its colour tells you the current state at a glance.

**No alarms — green banner:**
> No Alarms Active

**One or more alarms — red flashing banner:**
> ⚠  3 ACTIVE ALARMS

**To view alarm details:** tap the banner. A window opens listing each active alarm, its description, and the time it first activated. The list updates live. Close it when done — it does not clear the alarms.

Alarms clear automatically when the PLC condition is resolved.

---

## Logging In

Some actions require you to be logged in with the right role. The **LOGIN** button is in the top-right corner.

1. Tap **LOGIN**.
2. Enter your username and password on the touch keyboard.
3. Tap **OK**.

When logged in, the button changes to show your username (e.g. **● jsmith**).

**To log out:** tap your username button → tap **Logout**.

The system logs you out automatically after a period of inactivity. Any changes you made during the session are saved to a report in `C:\MachineReports` when you log out.

### Access levels

| Role | Who uses it | What they can do |
|------|-------------|------------------|
| Default | No login required | View all data, view photos |
| **Supervisor** | Shift leads | Load recipes, start and end batches |
| **Mechanic** | Technicians | Edit and save recipe values |
| **Admin** | Engineers | Edit diagram layout, manage users, adjust settings, exit to desktop |

---

## Starting and Ending a Batch

Batch reporting requires **Supervisor** access or higher.

### Start a new batch

1. Log in as Supervisor or higher.
2. Tap **START BATCH** in the header.
3. Confirm when prompted. The audit log is cleared and timing begins.

### End a batch

1. Tap **END BATCH** in the header.
2. Confirm when prompted.
3. A CSV report is saved to `C:\MachineReports` containing production totals, reject rate, and a full log of every change made during the batch.

The report is also triggered automatically if the PLC sends a batch-end signal.

---

## Recipes

The Recipes button is visible when recipes are enabled. **Loading** a recipe requires **Supervisor** access. **Editing** recipe values requires **Mechanic** access.

### Loading a recipe

1. Tap **RECIPES**.
2. Select the desired recipe from the list on the left. The right panel shows its current values.
3. Tap **LOAD RECIPE**. The PLC switches to the selected recipe on the next scan.

### Editing a recipe

1. Open Recipes and select the recipe to edit.
2. Tap any field to open the touch keyboard or number pad.
3. Enter the new value and tap **OK**.
4. Tap **SAVE CHANGES** when all fields are correct.

> **Note:** navigating away to a different recipe without saving will discard any unsaved changes.

---

## Photos

The **camera strip** on the right side of the screen shows the most recent image from each camera (IV3, VS1, VS2). A green dot on a camera tile means the camera is online; red means offline.

**To view a photo full-size:** tap any thumbnail in the strip.

**In the photo viewer:**
- Use **← Prev** and **Next →** to step through the history for that camera.
- Use the camera checkboxes at the top to show or hide each camera's images.
- Tap **Close** or the ✕ to return to the main screen.

You can also open the full viewer at any time by tapping **PHOTOS** in the header.

---

## Exporting Files to USB

The Export dialog copies photos and batch report CSVs to a USB drive or any folder you choose.

1. Insert a USB drive.
2. Tap **EXPORT** in the header.
3. Set the **date/time range** to cover the files you want.
4. Use **Filename contains** to narrow results if needed (leave blank for all).
5. Check **Photos** and/or **CSV result files** as needed. Both are unchecked by default — you must select what you want each time.
6. The **Destination** section should auto-detect your USB drive. If it doesn't appear, tap **Refresh**. You can also tap **Browse…** to pick any folder manually.
7. The preview line shows how many files match. Tap **Export** and confirm.

A summary shows how many files were copied, skipped (already on the drive), or failed.

> **Tip:** CSV batch and session reports are stored in `C:\MachineReports`. Make sure **CSV result files** is checked to include them in the export.

---

## PLC Panel (bottom of screen)

The panel below the diagram shows all configured PLC tags in three columns.

| Column | What it shows | What you can do |
|--------|--------------|-----------------|
| **Digital Bits** | ON/OFF indicator with label and optional icon | Toggle the bit (writes to PLC) |
| **Integer Values** | Numeric LCD display | Enter a new value using the numpad |
| **String Values** | Text display | Enter new text using the touch keyboard |

All writes to the PLC are recorded in the audit log if you are logged in.

---

## Inspection / Bypass Mode

If configured, a **✓ INSPECTION** or **⚠ BYPASS** button appears in the header. This requires **Admin** access to toggle.

| Button state | Meaning |
|---|---|
| **✓ INSPECTION** (green) | Vision system is active — normal production mode |
| **⚠ BYPASS** (orange) | Vision system is bypassed — use only for maintenance |

Always confirm with your supervisor before switching to Bypass mode.

---

## Troubleshooting

| Symptom | Likely cause | What to do |
|---------|-------------|------------|
| Values not updating | PLC disconnected | Check network; wait for auto-reconnect |
| "Access Denied" message | Insufficient role | Ask a Supervisor or Admin to log in |
| Alarm banner won't clear | PLC condition still active | Resolve the fault at the machine; the alarm clears automatically |
| Photos not showing | Camera offline or wrong watch folder | Check camera software and `C:\MachinePhotos` path in config |
| CSV not found in Export | Wrong date range selected | Widen the date range; ensure CSV checkbox is ticked |
| Screen goes to LOGIN unexpectedly | Auto-logout triggered by inactivity | Log in again; your session report was saved automatically |
