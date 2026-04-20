"""
PhotoPopup — QDialog showing a scrollable photo browser.

Left panel : QListWidget with thumbnail + filename.
             Thumbnails load in a background thread; the list appears
             instantly with text entries and icons fill in progressively.
Right panel: Full-size image view + parsed filename metadata table.
             Image decoding runs off the GUI thread so the UI stays
             responsive while large BMP/JPG files are decoded.
Navigation : arrow keys, Prev/Next buttons.
"""

import logging
import os
import queue
import time
from typing import Dict, List, Optional

from PyQt5.QtCore import QFileSystemWatcher, QSize, QThread, Qt, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QColor, QIcon, QImage, QKeyEvent, QPixmap
from PyQt5.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QListWidget,
    QListWidgetItem,
    QPushButton,
    QSizePolicy,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from photos.photo_manager import PhotoInfo, PhotoManager

logger = logging.getLogger("hmi.photo_popup")

THUMBNAIL_SIZE = QSize(55, 42)
MAX_DISPLAY_PX = 600  # max edge length for full-size preview


# ──────────────────────────────────────────────────────────────────────
# Shared helper
# ──────────────────────────────────────────────────────────────────────

def _wait_for_file_stable(path: str, interval: float = 0.5, max_wait: float = 5.0) -> None:
    """
    Block (in a background thread) until the file size stops changing.

    Cameras write files sequentially.  Reading an incomplete BMP/JPG
    produces a partial image with correct pixels at the top and gray
    zeros below.  Polling the file size detects write completion without
    requiring exclusive file locking.
    """
    prev_size = -1
    deadline = time.monotonic() + max_wait
    while time.monotonic() < deadline:
        try:
            size = os.path.getsize(path)
        except OSError:
            time.sleep(interval)
            continue
        if size > 0 and size == prev_size:
            return  # stable
        prev_size = size
        time.sleep(interval)


def _needs_stability_check(path: str, max_age: float = 3.0) -> bool:
    """Return True only if the file was modified recently enough to still be mid-write."""
    try:
        return (time.time() - os.path.getmtime(path)) < max_age
    except OSError:
        return True  # can't stat → be safe


# ──────────────────────────────────────────────────────────────────────
# Background image loaders
# ──────────────────────────────────────────────────────────────────────

class _ThumbnailLoader(QThread):
    """
    Single background thread that drains a queue of (generation, index, path)
    tuples and emits thumb_ready for each one.

    Using one thread (rather than a QRunnable pool) avoids the PyQt5 lifetime
    pitfall where a QRunnable's inner QObject signals can be GC-collected before
    the queued event is delivered to the GUI thread.
    """

    thumb_ready = pyqtSignal(int, int, str, QIcon)  # gen, index, path, icon

    def __init__(self, parent=None):
        super().__init__(parent)
        self._q: queue.Queue = queue.Queue()

    def enqueue(self, gen: int, index: int, path: str) -> None:
        self._q.put((gen, index, path))
        if not self.isRunning():
            self.start()

    def clear(self) -> None:
        """Drain pending items (called before a new list build)."""
        while True:
            try:
                self._q.get_nowait()
            except queue.Empty:
                break

    def run(self) -> None:
        while True:
            try:
                gen, index, path = self._q.get(timeout=0.5)
            except queue.Empty:
                break  # nothing left — thread exits; start() will restart it

            if _needs_stability_check(path):
                _wait_for_file_stable(path)
            img = QImage(path)
            if img.isNull():
                icon = QIcon()
            else:
                img = img.scaled(
                    THUMBNAIL_SIZE.width(), THUMBNAIL_SIZE.height(),
                    Qt.KeepAspectRatio, Qt.FastTransformation,
                )
                icon = QIcon(QPixmap.fromImage(img))

            self.thumb_ready.emit(gen, index, path, icon)


class _PreviewLoader(QThread):
    """Loads the full-size preview image off the GUI thread."""

    loaded = pyqtSignal(str, QImage)  # path, image

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self._path = path

    def run(self) -> None:
        if _needs_stability_check(self._path):
            _wait_for_file_stable(self._path)
        img = QImage(self._path)
        if not img.isNull() and (img.width() > MAX_DISPLAY_PX or img.height() > MAX_DISPLAY_PX):
            img = img.scaled(
                MAX_DISPLAY_PX, MAX_DISPLAY_PX,
                Qt.KeepAspectRatio, Qt.SmoothTransformation,
            )
        self.loaded.emit(self._path, img)


class _ScanWorker(QThread):
    """Runs PhotoManager.scan() off the GUI thread so the popup never freezes."""

    done = pyqtSignal(list)  # List[PhotoInfo]

    def __init__(self, manager: PhotoManager, parent=None):
        super().__init__(parent)
        self._manager = manager

    def run(self) -> None:
        self.done.emit(self._manager.scan())


# ──────────────────────────────────────────────────────────────────────
# PhotoPopup
# ──────────────────────────────────────────────────────────────────────

class PhotoPopup(QDialog):
    def __init__(self, photo_manager: PhotoManager, parent=None):
        super().__init__(parent)
        self._manager = photo_manager
        self._all_photos: List[PhotoInfo] = []   # full scan result (cached)
        self._photos: List[PhotoInfo] = []        # after camera filter
        self._current_index: int = -1
        self._current_path: Optional[str] = None  # path of selected photo (stable across rebuilds)
        self._thumb_cache: Dict[str, QIcon] = {}  # path → icon (persistent across rebuilds)
        self._load_gen: int = 0                   # incremented on each list rebuild
        self._rescan_pending: bool = False         # second scan requested while one is running

        self.setWindowTitle("Camera Photos")
        self.setMinimumSize(720, 460)
        self.setModal(False)

        from PyQt5.QtWidgets import QDesktopWidget
        avail = QDesktopWidget().availableGeometry(self)
        self.resize(
            min(1000, avail.width()  - 60),
            min(660,  avail.height() - 60),
        )

        # Qt.Tool: floating utility window that does NOT deactivate the parent.
        self.setWindowFlags(Qt.Tool | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)

        self._thumb_loader = _ThumbnailLoader(self)
        self._thumb_loader.thumb_ready.connect(self._on_thumb_ready)

        self._scanner = _ScanWorker(photo_manager, self)
        self._scanner.done.connect(self._on_scan_done)

        self._build_ui()
        self._setup_watcher()
        self._scan_and_filter()

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        toolbar = QHBoxLayout()
        self._prev_btn = QPushButton("◀  Prev")
        self._prev_btn.setFixedWidth(76)
        self._prev_btn.clicked.connect(self._go_prev)

        self._next_btn = QPushButton("Next  ▶")
        self._next_btn.setFixedWidth(76)
        self._next_btn.clicked.connect(self._go_next)

        self._counter_label = QLabel("No photos")
        self._counter_label.setAlignment(Qt.AlignCenter)

        refresh_btn = QPushButton("Refresh")
        refresh_btn.setMinimumWidth(72)
        refresh_btn.clicked.connect(self._scan_and_filter)

        self._chk_iv3 = QCheckBox("IV3")
        self._chk_vs1 = QCheckBox("VS1")
        self._chk_vs2 = QCheckBox("VS2")
        for chk in (self._chk_iv3, self._chk_vs1, self._chk_vs2):
            chk.setChecked(True)
            chk.stateChanged.connect(self._apply_filter)

        toolbar.addWidget(self._prev_btn)
        toolbar.addWidget(self._next_btn)
        toolbar.addWidget(self._counter_label, 1)
        toolbar.addWidget(refresh_btn)
        toolbar.addSpacing(16)
        toolbar.addWidget(QLabel("Show:"))
        toolbar.addWidget(self._chk_iv3)
        toolbar.addWidget(self._chk_vs1)
        toolbar.addWidget(self._chk_vs2)

        splitter = QSplitter(Qt.Horizontal)
        splitter.setHandleWidth(4)

        self._list_widget = QListWidget()
        self._list_widget.setIconSize(THUMBNAIL_SIZE)
        self._list_widget.setSpacing(2)
        self._list_widget.currentRowChanged.connect(self._on_row_changed)
        splitter.addWidget(self._list_widget)

        right_widget = QWidget()
        right_layout = QVBoxLayout(right_widget)
        right_layout.setContentsMargins(4, 0, 0, 0)

        self._image_label = QLabel()
        self._image_label.setAlignment(Qt.AlignCenter)
        self._image_label.setMinimumHeight(270)
        self._image_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._image_label.setText("Select a photo")

        self._meta_label = QLabel()
        self._meta_label.setAlignment(Qt.AlignTop | Qt.AlignLeft)
        self._meta_label.setWordWrap(True)
        self._meta_label.setTextFormat(Qt.RichText)
        self._meta_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._meta_label.setMinimumHeight(90)
        self._meta_label.setStyleSheet(
            "background: #0d0d1a; border: 1px solid #333355; "
            "border-radius: 4px; padding: 4px 6px; "
            "color: #e0e0e0; font-size: 11px;"
        )

        right_layout.addWidget(self._image_label, 1)
        right_layout.addWidget(self._meta_label)

        splitter.addWidget(right_widget)
        splitter.setSizes([200, 535])

        root.addLayout(toolbar)
        root.addWidget(splitter, 1)

    def _setup_watcher(self) -> None:
        self._watcher = QFileSystemWatcher()
        watch_dir = self._manager.watch_directory
        if os.path.isdir(watch_dir):
            self._watcher.addPath(watch_dir)
        self._watcher.directoryChanged.connect(self._on_directory_changed)

    # ------------------------------------------------------------------
    # Scan / filter helpers
    # ------------------------------------------------------------------

    def _camera_of(self, path: str) -> str:
        """Return the camera folder name (IV3/VS1/VS2) the photo lives under, or ''."""
        norm = os.path.normcase(os.path.normpath(path))
        for cam in ("IV3", "VS1", "VS2"):
            prefix = os.path.normcase(
                os.path.normpath(os.path.join(self._manager.watch_directory, cam))
            )
            if norm.startswith(prefix + os.sep):
                return cam
        return ""

    def _enabled_cameras(self) -> set:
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
    def _scan_and_filter(self) -> None:
        """Start a background disk scan. If one is already running, flag a re-scan."""
        if self._scanner.isRunning():
            self._rescan_pending = True
            return
        self._rescan_pending = False
        self._scanner.start()

    @pyqtSlot(list)
    def _on_scan_done(self, photos: list) -> None:
        """Called on the GUI thread when the background scan completes."""
        self._all_photos = photos
        self._apply_filter()
        if self._rescan_pending:
            self._rescan_pending = False
            self._scanner.start()

    @pyqtSlot()
    def _apply_filter(self) -> None:
        """Re-apply camera checkboxes to the cached scan — no disk I/O."""
        enabled = self._enabled_cameras()
        self._photos = [
            p for p in self._all_photos
            if (cam := self._camera_of(p.path)) not in ("IV3", "VS1", "VS2")
            or cam in enabled
        ]
        self._rebuild_list()

    def _rebuild_list(self) -> None:
        """Repopulate the QListWidget; serve cached thumbnails instantly, queue misses."""
        self._load_gen += 1
        gen = self._load_gen

        # Clear the background queue so stale jobs don't run
        self._thumb_loader.clear()

        self._list_widget.blockSignals(True)
        self._list_widget.clear()

        for i, info in enumerate(self._photos):
            cached = self._thumb_cache.get(info.path)
            if cached is not None:
                item = QListWidgetItem(cached, info.display_name)
            else:
                item = QListWidgetItem(info.display_name)
                self._thumb_loader.enqueue(gen, i, info.path)
            if info.result == "NG":
                item.setForeground(QColor("#ef5350"))
            elif info.result == "OK":
                item.setForeground(QColor("#66bb6a"))
            item.setToolTip(info.path)
            self._list_widget.addItem(item)

        self._list_widget.blockSignals(False)

        count = len(self._photos)
        self._counter_label.setText(f"{count} photo{'s' if count != 1 else ''}")

        if self._photos:
            if self._current_path is not None:
                # Restore the same photo by path — index may have shifted if new
                # photos were prepended/appended since the last build.
                for i, info in enumerate(self._photos):
                    if info.path == self._current_path:
                        self._list_widget.setCurrentRow(i)
                        break
                else:
                    self._list_widget.setCurrentRow(0)
            else:
                self._list_widget.setCurrentRow(0)

        self._update_nav_buttons()

    @pyqtSlot(int, int, str, QIcon)
    def _on_thumb_ready(self, gen: int, index: int, path: str, icon: QIcon) -> None:
        if gen != self._load_gen:
            return  # stale result from a previous list build
        if len(self._thumb_cache) >= 200:
            self._thumb_cache.clear()
        self._thumb_cache[path] = icon
        item = self._list_widget.item(index)
        if item and item.toolTip() == path:
            item.setIcon(icon)

    @pyqtSlot(str)
    def _on_directory_changed(self, _path: str) -> None:
        self._scan_and_filter()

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
        self._current_path = self._photos[row].path
        self._show_photo(self._photos[row])
        self._update_nav_buttons()
        self._counter_label.setText(f"{row + 1} / {len(self._photos)}")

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
    # Photo display (off-thread decode)
    # ------------------------------------------------------------------

    def _show_photo(self, info: PhotoInfo) -> None:
        self._image_label.setText("Loading…")

        loader = _PreviewLoader(info.path, self)
        loader.loaded.connect(self._on_preview_loaded)
        loader.finished.connect(loader.deleteLater)
        loader.start()

        # Populate metadata immediately (no I/O needed)
        lines = [
            f"<b>Filename:</b> {info.filename}",
            f"<b>Path:</b> {info.path}",
        ]
        if info.result:
            color = "#ef5350" if info.result == "NG" else "#66bb6a"
            lines.append(
                f"<b>Result:</b> <span style='color:{color};font-weight:bold'>{info.result}</span>"
            )
        if info.datetime_str:
            lines.append(f"<b>Date/Time:</b> {info.datetime_str}")
        if info.camera:
            lines.append(f"<b>Camera:</b> {info.camera}")
        if info.part:
            lines.append(f"<b>Part ID:</b> {info.part}")
        for key, val in info.extra.items():
            if val:
                lines.append(f"<b>{key.title()}:</b> {val}")
        self._meta_label.setText("<br>".join(lines))

    @pyqtSlot(str, QImage)
    def _on_preview_loaded(self, path: str, img: QImage) -> None:
        # Discard if the user has already navigated to a different photo
        try:
            current = self._photos[self._current_index]
        except IndexError:
            return
        if current.path != path:
            return
        if img.isNull():
            self._image_label.setText(f"Cannot load: {os.path.basename(path)}")
            return
        self._image_label.setPixmap(QPixmap.fromImage(img))

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def notify_new_photo(self, path: str) -> None:
        """Trigger a re-scan when a new photo arrives."""
        self._scan_and_filter()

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
            self._scan_and_filter()
            idx = _find()
        if idx >= 0:
            self._list_widget.setCurrentRow(idx)

    def closeEvent(self, event) -> None:
        self._thumb_loader.clear()
        # Brief waits to avoid signal delivery to a deleted object
        if self._scanner.isRunning():
            self._scanner.wait(500)
        event.accept()
