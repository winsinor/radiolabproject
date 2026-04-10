"""
CameraStrip — three stacked camera thumbnail panels on the right side of the HMI.

Each panel shows the most recent image from one camera sub-folder of the FTP root
(IV3, VS1, VS2).  Clicking a panel opens the full-size photo viewer scrolled to
that image.  When the FTP server delivers a new file the matching panel updates
immediately without a full directory scan.
"""

import os
from typing import Callable, Dict, Optional

from PyQt5.QtCore import Qt, pyqtSignal
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import QLabel, QSizePolicy, QVBoxLayout, QWidget

from ftp.photo_manager import PhotoInfo, PhotoManager

# Sub-folder names inside the FTP root, one per camera
CAMERAS = ["IV3", "VS1", "VS2"]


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

        self.setAutoFillBackground(True)
        self.setStyleSheet(
            "CameraThumbPanel { background-color: #0d0d1a; "
            "border: 1px solid #2a2a3e; border-radius: 4px; }"
        )

        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 4, 4, 4)
        layout.setSpacing(2)

        title = QLabel(camera_name)
        title.setAlignment(Qt.AlignCenter)
        title.setFixedHeight(22)
        title.setStyleSheet(
            "font-weight: bold; font-size: 13px; color: #00bcd4; "
            "background: transparent; border: none;"
        )

        self._img_label = _ClickableLabel("No image")
        self._img_label.setAlignment(Qt.AlignCenter)
        self._img_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self._img_label.setCursor(Qt.PointingHandCursor)
        self._img_label.setStyleSheet(
            "color: #666; font-size: 12px; background: transparent; border: none;"
        )
        self._img_label.clicked.connect(self._on_click)

        layout.addWidget(title)
        layout.addWidget(self._img_label, 1)

        self.load_latest()

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def load_latest(self) -> None:
        """Scan the camera folder and display the most recent image."""
        info = self._photo_manager.latest_in(self._folder)
        if info:
            self._show(info)
        else:
            self._current_photo = None
            self._raw_pixmap = None
            self._img_label.setPixmap(QPixmap())
            self._img_label.setText("No image")

    def show_photo(self, info: PhotoInfo) -> None:
        """Display a specific photo immediately (e.g. just received via FTP)."""
        self._show(info)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _show(self, info: PhotoInfo) -> None:
        self._current_photo = info
        px = QPixmap(info.path)
        if px.isNull():
            self._raw_pixmap = None
            self._img_label.setPixmap(QPixmap())
            self._img_label.setText(f"Cannot load\n{info.filename}")
            return
        self._raw_pixmap = px
        self._img_label.setText("")
        self._rescale()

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

    def notify_new_photo(self, path: str) -> None:
        """Called when FTP delivers a new file.  Updates the matching camera panel."""
        norm = os.path.normcase(os.path.normpath(path))
        for camera, panel in self._panels.items():
            cam_dir = os.path.normcase(
                os.path.normpath(
                    os.path.join(self._photo_manager.watch_directory, camera)
                )
            )
            # Match if the file is anywhere inside this camera's sub-folder
            if norm.startswith(cam_dir + os.sep) or norm == cam_dir:
                info = self._photo_manager.parse_filename(path)
                panel.show_photo(info)
                return
        # Unknown camera folder — refresh all panels from disk
        for panel in self._panels.values():
            panel.load_latest()

    def refresh_all(self) -> None:
        """Re-scan every camera folder and display the most recent image."""
        for panel in self._panels.values():
            panel.load_latest()
