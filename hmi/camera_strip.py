"""
CameraStrip — three stacked camera thumbnail panels on the right side of the HMI.

Each panel shows the most recent image from one camera sub-folder of the watch
directory (IV3, VS1, VS2).  Clicking a panel opens the full-size photo viewer
scrolled to that image.

Images are decoded in a background QThread so loading a large BMP/JPG never
blocks the GUI event loop (which previously caused partial "half-gray" renders).
"""

import os
import time
from typing import Callable, Dict, Optional

from PyQt5.QtCore import Qt, QThread, pyqtSignal, pyqtSlot
from PyQt5.QtGui import QImage, QPixmap
from PyQt5.QtWidgets import QHBoxLayout, QLabel, QSizePolicy, QVBoxLayout, QWidget

from photos.photo_manager import PhotoInfo, PhotoManager

# Sub-folder names inside the watch directory, one per camera
CAMERAS = ["IV3", "VS1", "VS2"]


def _wait_for_file_stable(path: str, interval: float = 0.2, max_wait: float = 5.0) -> None:
    """
    Block (in a background thread) until the file size stops changing.

    Cameras write BMP/JPG files sequentially.  Reading an incomplete file
    produces a partial image with correct top rows and gray zeros below.
    Polling the file size is the most reliable cross-platform way to detect
    write completion without requiring exclusive file locking.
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


class _ImageLoader(QThread):
    """Loads a QImage from disk on a background thread, then emits it."""

    loaded = pyqtSignal(str, QImage)  # path, image

    def __init__(self, path: str, parent=None):
        super().__init__(parent)
        self._path = path

    def run(self) -> None:
        if _needs_stability_check(self._path):
            _wait_for_file_stable(self._path)
        self.loaded.emit(self._path, QImage(self._path))


class _FolderScanner(QThread):
    """Finds the next image to display for a camera folder on a background thread.

    When *after_mtime* is given, calls PhotoManager.next_after() to find the
    oldest image newer than that timestamp (sequential feed).  Otherwise calls
    latest_in() for the initial load.  Both methods scan only the newest leaf
    subdirectory — O(leaf_size), never O(total_files).
    """

    result = pyqtSignal(object)  # emits PhotoInfo | None

    def __init__(
        self,
        photo_manager: PhotoManager,
        folder: str,
        after_mtime: Optional[float] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._photo_manager = photo_manager
        self._folder = folder
        self._after_mtime = after_mtime

    def run(self) -> None:
        if self._after_mtime is not None:
            info = self._photo_manager.next_after(self._folder, self._after_mtime)
        else:
            info = self._photo_manager.latest_in(self._folder)
        self.result.emit(info)


class _ClickableLabel(QLabel):
    """QLabel that emits *clicked* on left-button press."""

    clicked = pyqtSignal()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class CameraThumbPanel(QWidget):
    """Displays a title and the most recent image for one camera folder."""

    def __init__(
        self,
        camera_name: str,
        folder: str,
        photo_manager: PhotoManager,
        open_photo_cb: Callable[[str], None],
        parent=None,
    ):
        super().__init__(parent)
        self._camera_name = camera_name
        self._folder = folder
        self._photo_manager = photo_manager
        self._open_photo_cb = open_photo_cb
        self._current_photo: Optional[PhotoInfo] = None
        self._raw_pixmap: Optional[QPixmap] = None
        self._loader: Optional[_ImageLoader] = None
        # Queue-of-one for the image loader: new requests are buffered rather
        # than cancelling the in-flight load.
        self._loader_busy: bool = False
        self._queued_info: Optional[PhotoInfo] = None
        # Queue-of-one for the folder scanner: a second refresh request while
        # a scan is running just sets this flag; the scan restarts on completion.
        self._scanner: Optional[_FolderScanner] = None
        self._scan_busy: bool = False   # True while _FolderScanner thread is alive
        self._scan_pending: bool = False
        # Sequential tracking: advance one frame at a time instead of always
        # jumping to the current latest (which would skip images mid-load).
        self._last_shown_mtime: Optional[float] = None   # mtime of last displayed image
        self._last_queued_mtime: Optional[float] = None  # mtime of last queued image

        self.setAutoFillBackground(True)
        self.setStyleSheet(
            "CameraThumbPanel { background-color: #0d0d1a; "
            "border: 1px solid #2a2a3e; border-radius: 4px; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        # ---- Header: camera name (left) + vision status (right) ----
        header_w = QWidget()
        header_w.setFixedHeight(22)
        header_w.setStyleSheet("background: transparent;")
        header_layout = QHBoxLayout(header_w)
        header_layout.setContentsMargins(0, 0, 0, 0)
        header_layout.setSpacing(4)

        title = QLabel(camera_name)
        title.setStyleSheet(
            "font-weight: bold; font-size: 13px; color: #00bcd4; "
            "background: transparent; border: none;"
        )

        self._status_label = QLabel("● --")
        self._status_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)
        self._status_label.setStyleSheet(
            "font-size: 11px; color: #666666; background: transparent; border: none;"
        )

        header_layout.addWidget(title)
        header_layout.addStretch()
        header_layout.addWidget(self._status_label)

        self._img_label = _ClickableLabel("No image")
        self._img_label.setAlignment(Qt.AlignCenter)
        self._img_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._img_label.setCursor(Qt.PointingHandCursor)
        self._img_label.setStyleSheet(
            "color: #666; font-size: 12px; background: transparent; border: none;"
        )
        self._img_label.clicked.connect(self._on_click)

        layout.addWidget(header_w)
        layout.addWidget(self._img_label, 1)

        self.load_latest()

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def set_status(self, is_running: Optional[bool]) -> None:
        """Update the vision-system status indicator for this camera panel."""
        if is_running is True:
            self._status_label.setText("● RUN")
            self._status_label.setStyleSheet(
                "font-size: 11px; color: #00e676; background: transparent; border: none;"
            )
        elif is_running is False:
            self._status_label.setText("● FAULT")
            self._status_label.setStyleSheet(
                "font-size: 11px; color: #ef5350; background: transparent; border: none;"
            )
        else:
            self._status_label.setText("● --")
            self._status_label.setStyleSheet(
                "font-size: 11px; color: #666666; background: transparent; border: none;"
            )

    def load_latest(self) -> None:
        """Start a background scan to find and display the next image in sequence.

        Returns immediately — the scan runs in _FolderScanner so the GUI thread
        is never blocked.  If a scan is already running the request is queued and
        re-started as soon as the current scan finishes.
        """
        if self._scan_busy:
            self._scan_pending = True
            return
        self._scan_busy = True
        self._scan_pending = False
        vals = [v for v in (self._last_shown_mtime, self._last_queued_mtime) if v is not None]
        after = max(vals) if vals else None
        self._scanner = _FolderScanner(self._photo_manager, self._folder, after, self)
        self._scanner.result.connect(self._on_scan_done)
        self._scanner.finished.connect(self._scanner.deleteLater)
        self._scanner.start()

    @pyqtSlot(object)
    def _on_scan_done(self, info) -> None:
        """Receive the next-photo result from _FolderScanner (GUI thread)."""
        self._scan_busy = False
        self._scanner = None
        if info is not None:
            try:
                self._last_queued_mtime = os.path.getmtime(info.path)
            except OSError:
                pass
            self._show(info)
        elif self._last_shown_mtime is None:
            # Initial scan found no images at all
            self._current_photo = None
            self._raw_pixmap = None
            self._img_label.setPixmap(QPixmap())
            self._img_label.setText("No image")
        # else: no new image since last shown — keep existing thumbnail
        if self._scan_pending:
            self._scan_pending = False
            self.load_latest()

    def show_photo(self, info: PhotoInfo) -> None:
        """Display a specific photo immediately."""
        self._show(info)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _show(self, info: PhotoInfo) -> None:
        """Start a background load for *info*; update display when done.

        If a load is already in progress, the request is queued and started
        automatically when the current load finishes — the previous queued
        request (if any) is replaced, so only the most recent photo is shown.
        """
        if self._loader_busy:
            self._queued_info = info  # overwrite any earlier pending request
            return
        self._queued_info = None
        self._current_photo = info
        self._loader_busy = True
        self._loader = _ImageLoader(info.path, self)
        self._loader.loaded.connect(self._on_image_loaded)
        self._loader.finished.connect(self._loader.deleteLater)
        self._loader.start()

    @pyqtSlot(str, QImage)
    def _on_image_loaded(self, path: str, img: QImage) -> None:
        self._loader_busy = False

        if self._current_photo is None or self._current_photo.path != path:
            # Stale result (shouldn't happen with queue-of-one, but guard anyway)
            self._start_queued()
            return

        if img.isNull():
            self._raw_pixmap = None
            self._img_label.setText(f"Cannot load\n{os.path.basename(path)}")
        else:
            # Cap the working pixmap at 2× the strip width so _rescale() never
            # has to scale a 6 MP image on every resize event.
            _MAX_WORKING_PX = 700
            if img.width() > _MAX_WORKING_PX or img.height() > _MAX_WORKING_PX:
                img = img.scaled(
                    _MAX_WORKING_PX, _MAX_WORKING_PX,
                    Qt.KeepAspectRatio, Qt.SmoothTransformation,
                )
            self._raw_pixmap = QPixmap.fromImage(img)
            self._img_label.setText("")
            self._rescale()
            try:
                self._last_shown_mtime = os.path.getmtime(path)
            except OSError:
                pass

        self._start_queued()

    def _start_queued(self) -> None:
        """If a photo was queued while the last load was running, start it now."""
        if self._queued_info is not None:
            next_info, self._queued_info = self._queued_info, None
            self._show(next_info)

    def _rescale(self) -> None:
        if self._raw_pixmap is None:
            return
        w = self._img_label.width()
        h = self._img_label.height()
        if w <= 0 or h <= 0:
            return
        scaled = self._raw_pixmap.scaled(
            w, h, Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self._img_label.setPixmap(scaled)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._rescale()

    def _on_click(self) -> None:
        if self._current_photo is not None:
            self._open_photo_cb(self._current_photo.path)


class CameraStrip(QWidget):
    """Vertical strip containing one CameraThumbPanel per camera, fixed 350 px wide."""

    def __init__(
        self,
        photo_manager: PhotoManager,
        open_photo_cb: Callable[[str], None],
        parent=None,
    ):
        super().__init__(parent)
        self._photo_manager = photo_manager
        self._panels: Dict[str, CameraThumbPanel] = {}

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(4)

        watch_dir = photo_manager.watch_directory
        for camera in CAMERAS:
            folder = os.path.join(watch_dir, camera)
            panel = CameraThumbPanel(
                camera_name=camera,
                folder=folder,
                photo_manager=photo_manager,
                open_photo_cb=open_photo_cb,
                parent=self,
            )
            layout.addWidget(panel, 1)
            self._panels[camera] = panel

    def refresh_all(self) -> None:
        """Re-scan every camera folder and display the most recent image.

        Clears the PhotoManager's latest-file cache first so that photos
        placed in subdirectories (whose parent mtime doesn't change on Windows)
        are always detected.
        """
        self._photo_manager._latest_cache.clear()
        for panel in self._panels.values():
            panel.load_latest()

    def set_camera_status(self, camera: str, is_running: Optional[bool]) -> None:
        """Update the vision-status indicator for one camera panel."""
        panel = self._panels.get(camera)
        if panel is not None:
            panel.set_status(is_running)
