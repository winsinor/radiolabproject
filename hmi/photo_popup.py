"""
PhotoPopup — QDialog showing a scrollable photo browser.

Left panel : QListWidget with thumbnail + filename (auto-refreshes via QFileSystemWatcher)
Right panel: Full-size image view + parsed filename metadata table
Navigation : arrow keys, Prev/Next buttons
"""

import logging
import os
from typing import List, Optional

from PyQt5.QtCore import QFileSystemWatcher, QSize, Qt, pyqtSlot
from PyQt5.QtGui import QIcon, QImage, QKeyEvent, QPixmap
from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QFileSystemModel,
    QFrame,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from photos.photo_manager import PhotoInfo, PhotoManager

logger = logging.getLogger("hmi.photo_popup")

THUMBNAIL_SIZE = QSize(80, 60)
MAX_DISPLAY_PX = 900  # max edge length for full-size preview


class PhotoPopup(QDialog):
    def __init__(self, photo_manager: PhotoManager, parent=None):
        super().__init__(parent)
        self._manager = photo_manager
        self._photos: List[PhotoInfo] = []
        self._current_index: int = -1

        self.setWindowTitle("Camera Photos")
        self.setMinimumSize(1100, 700)
        self.setModal(False)

        # Open at a size that comfortably fits the largest camera image
        # (VS1/VS2 at 2048×1536 → 900×675 at MAX_DISPLAY_PX=900) plus the
        # photo list (300 px), toolbar (~44 px), and metadata table (160 px).
        # Use the available screen area so we don't overflow on smaller screens.
        from PyQt5.QtWidgets import QDesktopWidget
        avail = QDesktopWidget().availableGeometry(self)
        self.resize(
            min(1500, avail.width()  - 80),
            min(980,  avail.height() - 80),
        )

        # Qt.Tool: floating utility window that does NOT deactivate the parent.
        # A plain QDialog uses Qt.Dialog which participates in the parent's
        # Win32 activation context — every focus transition between the popup
        # and the main window sends WM_NCACTIVATE to the main window, which
        # causes it to repaint its non-client area and can trigger a DWM
        # compositor reset visible as a "screen disconnected" flash.
        # WA_ShowWithoutActivating: show() never steals focus, so the main
        # window stays active even when the popup first appears.
        self.setWindowFlags(Qt.Tool | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

        self._build_ui()
        self._setup_watcher()
        self._refresh_list()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        # Top controls
        toolbar = QHBoxLayout()
        self._prev_btn = QPushButton("◀  Prev")
        self._prev_btn.setFixedWidth(90)
        self._prev_btn.clicked.connect(self._go_prev)

        self._next_btn = QPushButton("Next  ▶")
        self._next_btn.setFixedWidth(90)
        self._next_btn.clicked.connect(self._go_next)

        self._counter_label = QLabel("No photos")
        self._counter_label.setAlignment(Qt.AlignCenter)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setFixedWidth(80)
        refresh_btn.clicked.connect(self._refresh_list)

        self._chk_iv3 = QCheckBox("IV3")
        self._chk_vs1 = QCheckBox("VS1")
        self._chk_vs2 = QCheckBox("VS2")
        for chk in (self._chk_iv3, self._chk_vs1, self._chk_vs2):
            chk.setChecked(True)
            chk.stateChanged.connect(self._refresh_list)

        toolbar.addWidget(self._prev_btn)
        toolbar.addWidget(self._next_btn)
        toolbar.addWidget(self._counter_label, 1)
        toolbar.addWidget(refresh_btn)
        toolbar.addSpacing(16)
        toolbar.addWidget(QLabel("Show:"))
        toolbar.addWidget(self._chk_iv3)
        toolbar.addWidget(self._chk_vs1)
        toolbar.addWidget(self._chk_vs2)

        # Splitter: list on left, preview on right
        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(4)

        # --- Left: photo list ---
        self._list_widget = QListWidget()
        self._list_widget.setIconSize(THUMBNAIL_SIZE)
        self._list_widget.setSpacing(2)
        self._list_widget.currentRowChanged.connect(self._on_row_changed)
        splitter.addWidget(self._list_widget)

        # --- Right: image + metadata ---
        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(4, 0, 0, 0)

        self._image_label = QLabel()
        self._image_label.setAlignment(Qt.AlignCenter)
        self._image_label.setMinimumHeight(400)
        self._image_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._image_label.setText("Select a photo")

        self._meta_table = QTableWidget(0, 2)
        self._meta_table.setHorizontalHeaderLabels(["Field", "Value"])
        self._meta_table.horizontalHeader().setStretchLastSection(True)
        self._meta_table.verticalHeader().setVisible(False)
        self._meta_table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._meta_table.setFixedHeight(160)

        right_layout.addWidget(self._image_label, 1)
        right_layout.addWidget(self._meta_table)

        splitter.addWidget(right_widget)
        splitter.setSizes([300, 800])

        root.addLayout(toolbar)
        root.addWidget(splitter, 1)

    def _setup_watcher(self) -> None:
        self._watcher = QFileSystemWatcher()
        watch_dir = self._manager.watch_directory
        if os.path.isdir(watch_dir):
            self._watcher.addPath(watch_dir)
        self._watcher.directoryChanged.connect(self._on_directory_changed)

    # ------------------------------------------------------------------
    # Refresh logic
    # ------------------------------------------------------------------

    def _camera_of(self, path: str) -> str:
        """Return the camera folder name (IV3/VS1/VS2) the photo belongs to, or ''."""
        norm = os.path.normcase(os.path.normpath(path))
        for cam in ("IV3", "VS1", "VS2"):
            prefix = os.path.normcase(
                os.path.normpath(os.path.join(self._manager.watch_directory, cam))
            )
            if norm.startswith(prefix + os.sep):
                return cam
        return ""

    def _enabled_cameras(self) -> set:
        """Return set of camera folder names whose checkbox is checked."""
        result = set()
        for name, chk in (
            ("IV3", self._chk_iv3),
            ("VS1", self._chk_vs1),
            ("VS2", self._chk_vs2),
        ):
            if chk.isChecked():
                result.add(name)
        return result

    @pyqtSlot()
    def _refresh_list(self) -> None:
        all_photos = self._manager.scan()
        enabled = self._enabled_cameras()
        self._photos = [
            p for p in all_photos
            if self._camera_of(p.path) not in ("IV3", "VS1", "VS2")
            or self._camera_of(p.path) in enabled
        ]
        self._list_widget.clear()

        for info in self._photos:
            thumb = self._make_thumbnail(info.path)
            item = QListWidgetItem(thumb, info.display_name)
            item.setToolTip(info.path)
            self._list_widget.addItem(item)

        count = len(self._photos)
        self._counter_label.setText(f"{count} photo{'s' if count != 1 else ''}")

        if self._photos and self._current_index < 0:
            self._list_widget.setCurrentRow(0)
        elif self._photos:
            row = min(self._current_index, count - 1)
            self._list_widget.setCurrentRow(row)

        self._update_nav_buttons()

    @pyqtSlot(str)
    def _on_directory_changed(self, _path: str) -> None:
        self._refresh_list()

    # ------------------------------------------------------------------
    # Navigation
    # ------------------------------------------------------------------

    def _go_prev(self) -> None:
        if self._current_index > 0:
            self._list_widget.setCurrentRow(self._current_index - 1)

    def _go_next(self) -> None:
        if self._current_index < len(self._photos) - 1:
            self._list_widget.setCurrentRow(self._current_index + 1)

    @pyqtSlot(int)
    def _on_row_changed(self, row: int) -> None:
        if row < 0 or row >= len(self._photos):
            return
        self._current_index = row
        self._show_photo(self._photos[row])
        self._update_nav_buttons()
        self._counter_label.setText(
            f"{row + 1} / {len(self._photos)}"
        )

    def _update_nav_buttons(self) -> None:
        self._prev_btn.setEnabled(self._current_index > 0)
        self._next_btn.setEnabled(self._current_index < len(self._photos) - 1)

    def keyPressEvent(self, event: QKeyEvent) -> None:
        if event.key() == Qt.Key_Left:
            self._go_prev()
        elif event.key() == Qt.Key_Right:
            self._go_next()
        else:
            super().keyPressEvent(event)

    # ------------------------------------------------------------------
    # Photo display
    # ------------------------------------------------------------------

    def _show_photo(self, info: PhotoInfo) -> None:
        # Load and scale image
        pixmap = QPixmap(info.path)
        if pixmap.isNull():
            self._image_label.setText(f"Cannot load: {info.filename}")
        else:
            scaled = pixmap.scaled(
                MAX_DISPLAY_PX,
                MAX_DISPLAY_PX,
                Qt.KeepAspectRatio,
                Qt.SmoothTransformation,
            )
            self._image_label.setPixmap(scaled)

        # Populate metadata table
        self._meta_table.setRowCount(0)
        fields = [
            ("Filename", info.filename),
            ("Camera",   info.camera),
            ("Date",     info.date),
            ("Time",     info.time),
            ("Part ID",  info.part),
        ]
        for key, val in info.extra.items():
            fields.append((key.title(), val))

        for label, value in fields:
            if not value:
                continue
            row = self._meta_table.rowCount()
            self._meta_table.insertRow(row)
            self._meta_table.setItem(row, 0, QTableWidgetItem(label))
            self._meta_table.setItem(row, 1, QTableWidgetItem(value))

        # Add datetime formatted row if available
        if info.datetime_str:
            row = self._meta_table.rowCount()
            self._meta_table.insertRow(row)
            self._meta_table.setItem(row, 0, QTableWidgetItem("Timestamp"))
            self._meta_table.setItem(row, 1, QTableWidgetItem(info.datetime_str))

    # ------------------------------------------------------------------
    # Thumbnail helper
    # ------------------------------------------------------------------

    @staticmethod
    def _make_thumbnail(path: str) -> QIcon:
        pixmap = QPixmap(path)
        if pixmap.isNull():
            return QIcon()
        thumb = pixmap.scaled(
            THUMBNAIL_SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        return QIcon(thumb)

    # ------------------------------------------------------------------
    # Public: refresh when a new photo is added
    # ------------------------------------------------------------------

    def notify_new_photo(self, path: str) -> None:
        """Thread-safe: just trigger a refresh (watcher may not catch it fast enough)."""
        self._refresh_list()

    def navigate_to_path(self, path: str) -> None:
        """Select the photo at *path* in the list, refreshing first if not found."""
        norm = os.path.normcase(os.path.normpath(path))

        def _find() -> int:
            for i, info in enumerate(self._photos):
                if os.path.normcase(os.path.normpath(info.path)) == norm:
                    return i
            return -1

        idx = _find()
        if idx < 0:
            self._refresh_list()
            idx = _find()
        if idx >= 0:
            self._list_widget.setCurrentRow(idx)
