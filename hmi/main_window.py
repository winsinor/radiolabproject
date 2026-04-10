"""
MainWindow — full-screen industrial HMI window.

Layout (diagram disabled):
  ┌──────────────────────────────────────────────────────────────┐
  │  [Title]   [● PLC Connected]   [PHOTOS] button  [EXPORT] btn │
  │  ─────────────────────────────────────────────────────────── │
  │               PLCPanel (scrollable)                          │
  │  ─────────────────────────────────────────────────────────── │
  │  Status bar: last updated | FTP connections                   │
  └──────────────────────────────────────────────────────────────┘

Layout (diagram enabled):
  Header bar — same as above
  DiagramView (background image + indicators + buttons)
  PLCPanel    (scrollable, below diagram)

[PHOTOS] opens a PhotoPopup dialog (non-modal).
[EXPORT] opens an ExportDialog to copy filtered files to a USB drive.
"""

import logging
import os
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtWidgets import (
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QStatusBar,
    QVBoxLayout,
    QWidget,
)

from hmi.camera_strip import CameraStrip

from ftp.photo_manager import PhotoManager
from hmi.export_dialog import ExportDialog
from hmi.photo_popup import PhotoPopup
from hmi.plc_panel import PLCPanel

logger = logging.getLogger("hmi.main_window")


class MainWindow(QMainWindow):
    def __init__(
        self,
        bit_dicts: List[dict],
        dint_dicts: List[dict],
        string_dicts: List[dict],
        write_callback: Callable[[str, Any], None],
        photo_manager: PhotoManager,
        title: str = "Machine HMI",
        fullscreen: bool = True,
        diagram_cfg: Optional[dict] = None,
        theme: Optional[dict] = None,
        project_root: str = "",
        camera_strip_trigger_tag: str = "",
    ):
        super().__init__()
        self._photo_manager = photo_manager
        self._popup: Optional[PhotoPopup] = None
        self._ftp_connection_count = 0
        self._diagram_view = None
        self._project_root = project_root
        self._camera_strip_trigger_tag = camera_strip_trigger_tag
        self._camera_tag_prev: bool = False

        self.setWindowTitle(title)

        # Central widget
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(10, 8, 10, 4)
        root_layout.setSpacing(8)

        # ---- Header bar ----
        header = QHBoxLayout()

        title_label = QLabel(title)
        title_label.setObjectName("section_header")
        title_label.setStyleSheet(
            "font-size: 22px; font-weight: bold; color: #00bcd4;"
        )

        self._conn_label = QLabel("● Connecting…")
        self._conn_label.setObjectName("conn_err")
        self._conn_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        photos_btn = QPushButton("PHOTOS")
        photos_btn.setObjectName("photos_btn")
        photos_btn.clicked.connect(self._open_photos)

        export_btn = QPushButton("EXPORT")
        export_btn.setObjectName("export_btn")
        export_btn.clicked.connect(self._open_export)

        edit_btn = QPushButton("EDIT DIAGRAM")
        edit_btn.setObjectName("edit_diagram_btn")
        edit_btn.setToolTip("Open the visual diagram editor")
        edit_btn.clicked.connect(self._open_diagram_editor)

        header.addWidget(title_label, 1)
        header.addWidget(self._conn_label)
        header.addSpacing(16)
        header.addWidget(photos_btn)
        header.addSpacing(8)
        header.addWidget(export_btn)
        header.addSpacing(8)
        header.addWidget(edit_btn)

        root_layout.addLayout(header)

        # ---- Main content: left (diagram + PLC) | right (camera strip) ----
        content_layout = QHBoxLayout()
        content_layout.setSpacing(8)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        # ---- Optional Diagram View ----
        if diagram_cfg and diagram_cfg.get("enabled", False):
            try:
                from hmi.diagram_view import DiagramView
                self._diagram_view = DiagramView(
                    diagram_cfg=diagram_cfg,
                    theme=theme or {},
                    write_callback=write_callback,
                    project_root=project_root,
                    parent=left_widget,
                )
                # DiagramView scales its content to fit — no scroll area needed
                left_layout.addWidget(self._diagram_view, 1)
                logger.info("DiagramView added to layout")
            except Exception as exc:
                logger.error("Failed to create DiagramView: %s", exc)
                self._diagram_view = None

        # ---- PLC Panel ----
        self._plc_panel = PLCPanel(
            bit_dicts=bit_dicts,
            dint_dicts=dint_dicts,
            string_dicts=string_dicts,
            write_callback=write_callback,
            project_root=project_root,
        )
        # With a diagram view present: PLCPanel is compact (no stretch) and
        # DiagramView (stretch=1) expands to fill the remaining vertical space.
        # Without a diagram: PLCPanel takes the full left column (stretch=1).
        left_layout.addWidget(self._plc_panel, 0 if self._diagram_view else 1)

        content_layout.addWidget(left_widget, 1)

        # ---- Camera Strip (right column) ----
        self._camera_strip = CameraStrip(
            photo_manager=photo_manager,
            open_photo_cb=self._open_photo_at,
            parent=central,
        )
        self._camera_strip.setFixedWidth(350)
        content_layout.addWidget(self._camera_strip)

        root_layout.addLayout(content_layout, 1)

        # ---- Status bar ----
        self._status_bar = QStatusBar()
        self.setStatusBar(self._status_bar)
        self._status_bar.showMessage("Starting…")

        self._status_timer = QTimer(self)
        self._status_timer.timeout.connect(self._update_status_bar)
        self._status_timer.start(1000)

        if fullscreen:
            # FramelessWindowHint fills the screen without a title bar.
            # showMaximized() (not showFullScreen()) keeps the window in the
            # normal composited desktop mode so dialogs overlay without causing
            # any GPU context switch or "monitor disconnected" flash.
            # WindowStaysOnTopHint is intentionally omitted — it causes
            # additional z-order management overhead that can trigger repaints.
            self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
            self.showMaximized()
        else:
            self.showMaximized()

    # ------------------------------------------------------------------
    # Slots connected by main.py
    # ------------------------------------------------------------------

    def on_tags_updated(self, tag_values: Dict[str, Any]) -> None:
        self._plc_panel.on_tags_updated(tag_values)
        if self._diagram_view is not None:
            self._diagram_view.update_tags(tag_values)
        self._last_update = datetime.now()

        # Camera-strip refresh — rising edge of trigger tag (oneshot)
        if self._camera_strip_trigger_tag:
            cam_now = bool(tag_values.get(self._camera_strip_trigger_tag, False))
            if cam_now and not self._camera_tag_prev:
                self._camera_strip.refresh_all()
            self._camera_tag_prev = cam_now

    def on_connection_status(self, connected: bool) -> None:
        if connected:
            self._conn_label.setText("● PLC Connected")
            self._conn_label.setObjectName("conn_ok")
        else:
            self._conn_label.setText("● PLC Disconnected")
            self._conn_label.setObjectName("conn_err")
        self._conn_label.style().unpolish(self._conn_label)
        self._conn_label.style().polish(self._conn_label)

    def on_ftp_connection_count(self, count: int) -> None:
        self._ftp_connection_count = count

    # ------------------------------------------------------------------
    # Photos popup
    # ------------------------------------------------------------------

    def _open_photos(self) -> None:
        if self._popup is None or not self._popup.isVisible():
            self._popup = PhotoPopup(self._photo_manager, parent=self)
            self._popup.setStyleSheet(self.styleSheet())
        self._popup.show()
        self._popup.raise_()
        # Do NOT call activateWindow() — it hands focus to the popup, which
        # deactivates the main window and triggers the screen flash.

    def _open_export(self) -> None:
        dlg = ExportDialog(
            watch_directory=self._photo_manager.watch_directory,
            photo_manager=self._photo_manager,
            parent=self,
        )
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()

    def _open_diagram_editor(self) -> None:
        from hmi.diagram_editor import DiagramEditorDialog
        config_path = os.path.join(self._project_root, "config.json")
        dlg = DiagramEditorDialog(
            config_path=config_path,
            project_root=self._project_root,
            parent=self,
        )
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()

    def notify_new_photo(self, path: str) -> None:
        """Called (via signal) when FTP server receives a new photo."""
        if self._popup is not None and self._popup.isVisible():
            self._popup.notify_new_photo(path)
        self._camera_strip.notify_new_photo(path)

    def _open_photo_at(self, path: str) -> None:
        """Open the photo viewer and jump to a specific image."""
        self._open_photos()
        if self._popup is not None:
            self._popup.navigate_to_path(path)

    # ------------------------------------------------------------------
    # Status bar
    # ------------------------------------------------------------------

    def _update_status_bar(self) -> None:
        ts = getattr(self, "_last_update", None)
        if ts:
            msg = (
                f"Last PLC update: {ts.strftime('%H:%M:%S')}   |   "
                f"FTP connections: {self._ftp_connection_count}"
            )
        else:
            msg = "Waiting for PLC data…"
        self._status_bar.showMessage(msg)

    # ------------------------------------------------------------------
    # Close
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        if self._popup:
            self._popup.close()
        event.accept()
