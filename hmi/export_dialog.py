"""
ExportDialog — export photos and/or CSV files to a USB removable drive.

Filters available
─────────────────
  Date / time range   : start datetime ↔ end datetime
  Filename substring  : case-insensitive string match on the bare filename
  Camera / Occasion   : All | IV3 | VS  (derived from parsed filename camera field)
  File type           : Photos only | CSVs only | Both

USB target
──────────
  Dropdown populated from currently attached removable drives.
  Auto-selects the only drive when exactly one is present.
  [Refresh] button re-scans drives without reopening the dialog.

Export destination
──────────────────
  Files are copied to:
    <drive>\<subfolder>\<original filename>
  Subfolder defaults to "HMI_Export_<YYYYMMDD_HHMMSS>" but is editable.

Progress
────────
  A QProgressBar and status label update during the copy.
  A final summary shows how many files were copied / skipped / failed.
"""

import logging
import os
import shutil
from datetime import datetime
from typing import List, Optional, Tuple

from PyQt5.QtCore import QDateTime, Qt, QThread, pyqtSignal
from PyQt5.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateTimeEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from photos.photo_manager import PhotoManager
from utils.usb_detector import DriveInfo, get_removable_drives

logger = logging.getLogger("hmi.export_dialog")

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".bmp", ".png", ".tif", ".tiff"}
CSV_EXTENSIONS   = {".csv"}

CAMERA_CHOICES = ["All cameras", "IV3", "VS"]


# ──────────────────────────────────────────────────────────────────────
# Background copy worker
# ──────────────────────────────────────────────────────────────────────

class _CopyWorker(QThread):
    progress     = pyqtSignal(int, int)   # (files_done, total)
    file_copied  = pyqtSignal(str)        # filename just copied
    finished_ok  = pyqtSignal(int, int, int)  # (copied, skipped, failed)
    error        = pyqtSignal(str)

    def __init__(self, files: List[str], dest_dir: str):
        super().__init__()
        self._files    = files
        self._dest_dir = dest_dir
        self._abort    = False

    def run(self) -> None:
        copied = skipped = failed = 0
        total = len(self._files)

        try:
            os.makedirs(self._dest_dir, exist_ok=True)
        except OSError as exc:
            self.error.emit(f"Cannot create destination folder:\n{exc}")
            return

        for idx, src in enumerate(self._files):
            if self._abort:
                break

            filename = os.path.basename(src)
            dest     = os.path.join(self._dest_dir, filename)

            # If file already exists at destination and has same size, skip
            if os.path.exists(dest) and os.path.getsize(dest) == os.path.getsize(src):
                skipped += 1
                self.progress.emit(idx + 1, total)
                continue

            try:
                shutil.copy2(src, dest)
                copied += 1
                self.file_copied.emit(filename)
            except Exception as exc:
                failed += 1
                logger.warning("Failed to copy %s: %s", src, exc)

            self.progress.emit(idx + 1, total)

        self.finished_ok.emit(copied, skipped, failed)

    def abort(self) -> None:
        self._abort = True


# ──────────────────────────────────────────────────────────────────────
# Export Dialog
# ──────────────────────────────────────────────────────────────────────

class ExportDialog(QDialog):
    def __init__(
        self,
        watch_directory: str,
        photo_manager: PhotoManager,
        photo_export_limit: int = 1000,
        csv_directories: Optional[List[str]] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._watch_dir          = watch_directory
        self._photo_manager      = photo_manager
        self._photo_export_limit = photo_export_limit
        self._csv_dirs: List[str] = csv_directories or []
        self._drives: List[DriveInfo] = []
        self._worker: Optional[_CopyWorker] = None
        self._browse_path: str = ""   # set when user browses manually

        self.setWindowTitle("Export Files to USB")
        self.setMinimumWidth(580)
        self.setModal(True)
        self.setWindowFlags(Qt.Dialog | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)

        self._build_ui()
        self.resize(680, 460)
        self._refresh_drives()
        self._update_preview()

    # ──────────────────────────────────────────────────────────────────
    # UI construction
    # ──────────────────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setSpacing(12)
        root.setContentsMargins(14, 14, 14, 14)

        # ---- Filter group ----
        filter_group = QGroupBox("Filter")
        form = QFormLayout(filter_group)
        form.setSpacing(8)

        # Date range
        now   = QDateTime.currentDateTime()
        start = now.addDays(-1)

        self._start_dt = QDateTimeEdit(start)
        self._start_dt.setDisplayFormat("yyyy-MM-dd  HH:mm:ss")
        self._start_dt.setCalendarPopup(True)
        self._start_dt.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._start_dt.dateTimeChanged.connect(self._update_preview)

        self._end_dt = QDateTimeEdit(now)
        self._end_dt.setDisplayFormat("yyyy-MM-dd  HH:mm:ss")
        self._end_dt.setCalendarPopup(True)
        self._end_dt.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._end_dt.dateTimeChanged.connect(self._update_preview)

        dt_row = QHBoxLayout()
        dt_row.addWidget(self._start_dt)
        dt_row.addWidget(QLabel("  to  "))
        dt_row.addWidget(self._end_dt)
        form.addRow("Date / time range:", dt_row)

        # Filename substring
        self._name_filter = QLineEdit()
        self._name_filter.setPlaceholderText("e.g.  PART_A  (leave blank = all)")
        self._name_filter.textChanged.connect(self._update_preview)
        form.addRow("Filename contains:", self._name_filter)

        # Camera / occasion
        self._camera_combo = QComboBox()
        self._camera_combo.addItems(CAMERA_CHOICES)
        self._camera_combo.currentIndexChanged.connect(self._update_preview)
        form.addRow("Select Camera:", self._camera_combo)

        # File type checkboxes
        type_row = QHBoxLayout()
        self._chk_photos = QCheckBox("Photos (JPG / BMP / PNG / TIF)")
        self._chk_photos.setChecked(False)
        self._chk_photos.stateChanged.connect(self._update_preview)
        self._chk_csvs = QCheckBox("CSV result files")
        self._chk_csvs.setChecked(False)
        self._chk_csvs.stateChanged.connect(self._update_preview)
        type_row.addWidget(self._chk_photos)
        type_row.addWidget(self._chk_csvs)
        type_row.addStretch()
        form.addRow("File types:", type_row)

        root.addWidget(filter_group)

        # ---- Preview label ----
        self._preview_label = QLabel("Scanning…")
        self._preview_label.setObjectName("tag_label")
        self._preview_label.setAlignment(Qt.AlignCenter)
        root.addWidget(self._preview_label)

        # ---- Destination group ----
        dest_group = QGroupBox("Destination")
        dest_form  = QFormLayout(dest_group)
        dest_form.setSpacing(8)

        # Row 1: USB drive dropdown + Refresh
        drive_row = QHBoxLayout()
        self._drive_combo = QComboBox()
        self._drive_combo.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self._drive_combo.setMinimumWidth(240)
        self._drive_combo.currentIndexChanged.connect(self._on_drive_selected)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setFixedWidth(72)
        refresh_btn.clicked.connect(self._refresh_drives)

        drive_row.addWidget(self._drive_combo, 1)
        drive_row.addWidget(refresh_btn)
        dest_form.addRow("USB drive:", drive_row)

        # Row 2: Browse fallback — opens a folder picker, overrides the dropdown
        browse_row = QHBoxLayout()
        self._browse_label = QLabel("Not set — using USB drive above")
        self._browse_label.setObjectName("tag_label")
        self._browse_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)

        browse_btn = QPushButton("Browse…")
        browse_btn.setFixedWidth(80)
        browse_btn.setToolTip(
            "Choose any folder as the export destination.\n"
            "Use this if your drive is not detected automatically."
        )
        browse_btn.clicked.connect(self._browse_destination)

        clear_btn = QPushButton("Clear")
        clear_btn.setMinimumWidth(55)
        clear_btn.setToolTip("Remove the custom path and use the USB drive dropdown instead.")
        clear_btn.clicked.connect(self._clear_browse)

        browse_row.addWidget(self._browse_label, 1)
        browse_row.addWidget(browse_btn)
        browse_row.addWidget(clear_btn)
        dest_form.addRow("Or browse to:", browse_row)

        self._subfolder_edit = QLineEdit()
        self._subfolder_edit.setPlaceholderText(
            f"e.g. HMI_Export_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            "  (or leave blank to save to root)"
        )
        dest_form.addRow("Subfolder name:", self._subfolder_edit)

        root.addWidget(dest_group)

        # ---- Progress area ----
        self._progress_bar = QProgressBar()
        self._progress_bar.setVisible(False)
        self._progress_bar.setTextVisible(True)
        root.addWidget(self._progress_bar)

        self._status_label = QLabel("")
        self._status_label.setObjectName("tag_label")
        self._status_label.setAlignment(Qt.AlignCenter)
        self._status_label.setVisible(False)
        root.addWidget(self._status_label)

        # ---- Buttons ----
        self._export_btn = QPushButton("Export")
        self._export_btn.setObjectName("write_btn")
        self._export_btn.setFixedHeight(36)
        self._export_btn.clicked.connect(self._start_export)

        self._cancel_btn = QPushButton("Cancel")
        self._cancel_btn.clicked.connect(self._on_cancel)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(self._export_btn)
        btn_row.addWidget(self._cancel_btn)
        root.addLayout(btn_row)

    # ──────────────────────────────────────────────────────────────────
    # Drive detection + browse destination
    # ──────────────────────────────────────────────────────────────────

    def _refresh_drives(self) -> None:
        self._drives = get_removable_drives()
        self._drive_combo.clear()

        if not self._drives:
            self._drive_combo.addItem("No removable drives detected")
        else:
            for d in self._drives:
                self._drive_combo.addItem(d.display_name)
            if len(self._drives) == 1:
                self._drive_combo.setCurrentIndex(0)

        self._update_export_btn()

    def _on_drive_selected(self, _idx: int) -> None:
        """Selecting from the dropdown clears any manually browsed path."""
        if self._browse_path:
            self._browse_path = ""
            self._browse_label.setText("Not set — using USB drive above")
        self._update_export_btn()

    def _browse_destination(self) -> None:
        """Open a folder picker so the user can point to any drive/folder."""
        start = self._browse_path or "C:\\"
        chosen = QFileDialog.getExistingDirectory(
            self,
            "Select Export Destination Folder",
            start,
            QFileDialog.ShowDirsOnly | QFileDialog.DontResolveSymlinks,
        )
        if chosen:
            self._browse_path = chosen
            self._browse_label.setText(chosen)
            self._update_export_btn()

    def _clear_browse(self) -> None:
        self._browse_path = ""
        self._browse_label.setText("Not set — using USB drive above")
        self._update_export_btn()

    def _update_export_btn(self) -> None:
        """Enable Export only when a valid destination is available."""
        has_dest = bool(self._browse_path) or bool(self._drives)
        self._export_btn.setEnabled(has_dest)

    def _get_destination_root(self) -> Optional[str]:
        """Return the root destination path: browse path takes priority."""
        if self._browse_path:
            return self._browse_path
        idx = self._drive_combo.currentIndex()
        if 0 <= idx < len(self._drives):
            return self._drives[idx].letter
        return None

    def _selected_drive(self) -> Optional[DriveInfo]:
        idx = self._drive_combo.currentIndex()
        if 0 <= idx < len(self._drives):
            return self._drives[idx]
        return None

    # ──────────────────────────────────────────────────────────────────
    # File scanning / filtering
    # ──────────────────────────────────────────────────────────────────

    def _collect_matching_files(self) -> Tuple[List[str], bool]:
        """Return (sorted file list, photo_limit_hit).

        Stops adding photos once photo_export_limit is reached; CSVs are always
        collected in full.  Returns True for photo_limit_hit when the cap fired.
        """
        if not os.path.isdir(self._watch_dir):
            return [], False

        start_ts   = self._start_dt.dateTime().toSecsSinceEpoch()
        end_ts     = self._end_dt.dateTime().toSecsSinceEpoch()
        substr     = self._name_filter.text().strip().lower()
        cam_choice = self._camera_combo.currentText()  # "All cameras" | "IV3" | "VS"
        want_photos = self._chk_photos.isChecked()
        want_csvs   = self._chk_csvs.isChecked()

        photos: List[str] = []
        csvs:   List[str] = []
        photo_limit_hit = False

        for dirpath, _dirs, filenames in os.walk(self._watch_dir):
            if photo_limit_hit and not want_csvs:
                break  # nothing more to collect
            for name in filenames:
                ext      = os.path.splitext(name)[1].lower()
                is_photo = ext in IMAGE_EXTENSIONS
                is_csv   = ext in CSV_EXTENSIONS

                if not is_photo and not is_csv:
                    continue
                if is_photo and not want_photos:
                    continue
                if is_csv and not want_csvs:
                    continue

                # Skip photos once limit is reached (still collect CSVs)
                if is_photo and photo_limit_hit:
                    continue

                full_path = os.path.join(dirpath, name)

                try:
                    mtime = os.path.getmtime(full_path)
                except OSError:
                    continue
                if not (start_ts <= mtime <= end_ts):
                    continue

                if substr and substr not in name.lower():
                    continue

                if is_photo and cam_choice != "All cameras":
                    info = self._photo_manager.parse_filename(full_path)
                    if info.camera.upper() != cam_choice.upper():
                        continue

                if is_photo:
                    photos.append(full_path)
                    if len(photos) >= self._photo_export_limit:
                        photo_limit_hit = True
                else:
                    csvs.append(full_path)

        # Also scan dedicated CSV directories (e.g. C:\MachineReports)
        if want_csvs:
            for csv_dir in self._csv_dirs:
                if not os.path.isdir(csv_dir):
                    continue
                for dirpath, _dirs, filenames in os.walk(csv_dir):
                    for name in filenames:
                        if os.path.splitext(name)[1].lower() not in CSV_EXTENSIONS:
                            continue
                        full_path = os.path.join(dirpath, name)
                        try:
                            mtime = os.path.getmtime(full_path)
                        except OSError:
                            continue
                        if not (start_ts <= mtime <= end_ts):
                            continue
                        if substr and substr not in name.lower():
                            continue
                        csvs.append(full_path)

        photos.sort(key=lambda p: os.path.getmtime(p))
        csvs.sort(key=lambda p: os.path.getmtime(p))
        return photos + csvs, photo_limit_hit

    def _update_preview(self) -> None:
        files, limit_hit = self._collect_matching_files()
        n_photos = sum(1 for f in files if os.path.splitext(f)[1].lower() in IMAGE_EXTENSIONS)
        n_csvs   = sum(1 for f in files if os.path.splitext(f)[1].lower() in CSV_EXTENSIONS)

        parts = []
        if n_photos:
            parts.append(f"{n_photos} photo{'s' if n_photos != 1 else ''}")
        if n_csvs:
            parts.append(f"{n_csvs} CSV file{'s' if n_csvs != 1 else ''}")

        if parts:
            text = f"Ready to export:  {',  '.join(parts)}"
            if limit_hit:
                text += (
                    f"  ⚠ Photo limit of {self._photo_export_limit} reached "
                    f"— increase limit in Edit Diagram → Settings to export more."
                )
            self._preview_label.setText(text)
        else:
            self._preview_label.setText("No files match the current filters.")

    # ──────────────────────────────────────────────────────────────────
    # Export
    # ──────────────────────────────────────────────────────────────────

    def _start_export(self) -> None:
        dest_root = self._get_destination_root()
        if dest_root is None:
            QMessageBox.warning(
                self, "No Destination",
                "No destination selected.\n\n"
                "Either:\n"
                "  • Insert a USB drive and click Refresh, or\n"
                "  • Click 'Browse…' to choose a folder manually.",
            )
            return

        files, limit_hit = self._collect_matching_files()
        if not files:
            QMessageBox.information(self, "Nothing to export",
                                    "No files match the current filters.")
            return

        # Build destination path — blank subfolder means save directly to drive root
        subfolder = self._subfolder_edit.text().strip()
        dest_dir = os.path.join(dest_root, subfolder) if subfolder else dest_root

        # Build confirm message — include free-space info for USB drives
        drive = self._selected_drive()
        space_line = ""
        if not self._browse_path and drive:
            space_line = f"Drive free space: {drive.free_gb:.2f} GB\n\n"

        limit_note = (
            f"⚠ Photo limit of {self._photo_export_limit} reached.\n"
            "Only the first photos found are included.\n\n"
            if limit_hit else ""
        )
        msg = (
            f"Export {len(files)} file(s) to:\n"
            f"  {dest_dir}\n\n"
            f"{space_line}"
            f"{limit_note}"
            "Continue?"
        )
        if QMessageBox.question(self, "Confirm Export", msg) != QMessageBox.Yes:
            return

        # Lock controls during export
        self._set_controls_enabled(False)
        self._progress_bar.setRange(0, len(files))
        self._progress_bar.setValue(0)
        self._progress_bar.setVisible(True)
        self._status_label.setText("Starting export…")
        self._status_label.setVisible(True)

        self._worker = _CopyWorker(files, dest_dir)
        self._worker.progress.connect(self._on_progress)
        self._worker.file_copied.connect(
            lambda fname: self._status_label.setText(f"Copying: {fname}")
        )
        self._worker.finished_ok.connect(self._on_finished)
        self._worker.error.connect(self._on_error)
        self._worker.start()

    def _on_progress(self, done: int, total: int) -> None:
        self._progress_bar.setValue(done)
        pct = int(done / total * 100) if total else 0
        self._progress_bar.setFormat(f"{done} / {total}  ({pct}%)")

    def _on_finished(self, copied: int, skipped: int, failed: int) -> None:
        self._set_controls_enabled(True)
        self._status_label.setText(
            f"Done.  Copied: {copied}   Skipped (already exist): {skipped}   Failed: {failed}"
        )
        dest_root = self._get_destination_root() or "?"
        subfolder = self._subfolder_edit.text().strip()
        dest      = os.path.join(dest_root, subfolder) if subfolder else dest_root
        QMessageBox.information(
            self,
            "Export Complete",
            f"Export finished.\n\n"
            f"  Copied : {copied}\n"
            f"  Skipped: {skipped}\n"
            f"  Failed : {failed}\n\n"
            f"Destination: {dest}",
        )
        self._worker = None

    def _on_error(self, msg: str) -> None:
        self._set_controls_enabled(True)
        self._status_label.setText("Export failed.")
        QMessageBox.critical(self, "Export Error", msg)
        self._worker = None

    def _on_cancel(self) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.abort()
            self._worker.wait(3000)
            self._status_label.setText("Export cancelled.")
        else:
            self.reject()

    def _set_controls_enabled(self, enabled: bool) -> None:
        for w in (
            self._start_dt, self._end_dt, self._name_filter,
            self._camera_combo, self._chk_photos, self._chk_csvs,
            self._drive_combo, self._subfolder_edit, self._export_btn,
        ):
            w.setEnabled(enabled)
        self._cancel_btn.setText("Cancel" if enabled else "Abort")
        # Keep browse buttons enabled during export so user can't accidentally
        # change destination mid-copy, but disable them too for consistency.
        for btn_name in ("_browse_label",):
            w = getattr(self, btn_name, None)
            if w:
                w.setEnabled(enabled)

    # ──────────────────────────────────────────────────────────────────
    # Close guard
    # ──────────────────────────────────────────────────────────────────

    def closeEvent(self, event) -> None:
        if self._worker and self._worker.isRunning():
            self._worker.abort()
            self._worker.wait(3000)
        event.accept()
