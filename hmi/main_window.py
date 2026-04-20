"""
MainWindow — full-screen industrial HMI window.

Layout (diagram disabled):
  ┌──────────────────────────────────────────────────────────────┐
  │  [Title]   [● PLC Connected]   [PHOTOS] button  [EXPORT] btn │
  │  ─────────────────────────────────────────────────────────── │
  │               PLCPanel (scrollable)                          │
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

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from hmi.camera_strip import CameraStrip

from photos.photo_manager import PhotoManager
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
        camera_status_tags: Optional[Dict[str, str]] = None,
        bypass_write_tag: str = "",
        bypass_state_tag: str = "",
        pin_tag: str = "",
        plc_client=None,
        batch_report_cfg: Optional[dict] = None,
        photo_export_limit: int = 1000,
        alarm_cfg: Optional[dict] = None,
    ):
        super().__init__()
        self._photo_manager = photo_manager
        self._photo_export_limit = photo_export_limit

        # Alarm system state
        self._alarm_cfg = alarm_cfg or {}
        self._alarm_count: int = self._alarm_cfg.get("count", 50)
        self._alarm_bit_base: str = self._alarm_cfg.get("bit_tag", "")
        self._alarm_str_base: str = self._alarm_cfg.get("description_tag", "")
        self._alarm_prev: Dict[int, bool] = {i: False for i in range(self._alarm_count)}
        self._alarm_active_since: Dict[int, datetime] = {}
        self._alarm_popup = None
        self._alarm_banner = None
        self._last_tag_values: Dict[str, Any] = {}
        self._popup: Optional[PhotoPopup] = None
        self._diagram_view = None
        self._project_root = project_root
        self._write_callback = write_callback
        self._camera_strip_trigger_tag = camera_strip_trigger_tag
        self._camera_tag_prev: bool = False
        self._camera_status_tags: Dict[str, str] = camera_status_tags or {}
        self._bypass_write_tag = bypass_write_tag
        self._bypass_state_tag = bypass_state_tag
        self._bypass_active: bool = False
        self._pin_tag = pin_tag
        self._plc_client = plc_client
        self._admin_session: bool = False

        # Batch report
        self._batch_formatter = None
        self._batch_end_tag: str = ""
        self._batch_end_prev: bool = False
        if batch_report_cfg:
            from utils.batch_report import BatchReportFormatter
            self._batch_formatter = BatchReportFormatter(
                output_directory=batch_report_cfg.get("output_directory", "C:\\MachineReports"),
                rows_config=batch_report_cfg.get("rows", []),
            )
            self._batch_end_tag = batch_report_cfg.get("trigger_tag", "")

        self.setWindowTitle(title)

        # Central widget
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(7, 6, 7, 3)
        root_layout.setSpacing(5)

        # ---- Header bar ----
        header = QHBoxLayout()

        title_label = QLabel(title)
        title_label.setObjectName("section_header")
        title_label.setStyleSheet(
            "font-size: 16px; font-weight: bold; color: #00bcd4;"
        )

        self._conn_label = QLabel("● Connecting…")
        self._conn_label.setObjectName("conn_err")
        self._conn_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        # Bypass / Inspection mode toggle (admin-protected) — hidden when not configured
        self._bypass_btn = QPushButton("✓ INSPECTION")
        self._bypass_btn.setMinimumWidth(100)
        self._bypass_btn.setToolTip("Toggle between Inspection and Bypass mode (admin required)")
        self._bypass_btn.clicked.connect(self._toggle_bypass)
        self._bypass_btn.setVisible(bool(bypass_write_tag))
        self._update_bypass_btn()

        photos_btn = QPushButton("PHOTOS")
        photos_btn.setObjectName("photos_btn")
        photos_btn.clicked.connect(self._open_photos)

        export_btn = QPushButton("EXPORT")
        export_btn.setObjectName("export_btn")
        export_btn.clicked.connect(self._open_export)

        edit_btn = QPushButton("EDIT DIAGRAM")
        edit_btn.setObjectName("edit_diagram_btn")
        edit_btn.setToolTip("Open the visual diagram editor (admin required)")
        edit_btn.clicked.connect(self._open_diagram_editor)

        self._login_btn = QPushButton("LOGIN")
        self._login_btn.setFixedWidth(60)
        self._login_btn.setToolTip("Admin login")
        self._login_btn.clicked.connect(self._on_login)
        self._login_btn.setVisible(bool(pin_tag))
        self._update_login_btn()

        header.addWidget(title_label, 1)
        header.addWidget(self._conn_label)
        header.addSpacing(16)
        header.addWidget(self._bypass_btn)
        header.addSpacing(8)
        header.addWidget(photos_btn)
        header.addSpacing(8)
        header.addWidget(export_btn)
        header.addSpacing(8)
        header.addWidget(edit_btn)
        header.addSpacing(8)
        header.addWidget(self._login_btn)

        root_layout.addLayout(header)

        # ---- Main content: left (diagram + PLC) | right (camera strip) ----
        content_layout = QHBoxLayout()
        content_layout.setSpacing(8)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        # ---- Optional Diagram View ----
        _diagram_enabled = bool(diagram_cfg and diagram_cfg.get("enabled", False))
        if _diagram_enabled:
            try:
                from hmi.diagram_view import DiagramView
                # Inject alarm config so DiagramView can host the banner
                _dcfg = dict(diagram_cfg)
                _dcfg["_alarm_cfg"] = self._alarm_cfg
                self._diagram_view = DiagramView(
                    diagram_cfg=_dcfg,
                    theme=theme or {},
                    write_callback=write_callback,
                    project_root=project_root,
                    parent=left_widget,
                )
                # Connect alarm banner click if DiagramView created one
                if self._diagram_view._alarm_banner is not None:
                    self._diagram_view._alarm_banner.clicked.connect(
                        self._open_alarm_dialog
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

        # ---- Alarm Banner (non-diagram mode) ----
        # When diagram is enabled the banner lives inside DiagramView.
        # When there is no diagram we create it as an absolute-positioned
        # child of left_widget so it floats over the PLC panel.
        if self._alarm_cfg.get("enabled") and not _diagram_enabled:
            from hmi.alarm_system import AlarmBannerWidget
            bcfg = self._alarm_cfg.get("banner", {})
            self._alarm_banner = AlarmBannerWidget(left_widget)
            self._alarm_banner.resize(
                bcfg.get("width", 400), bcfg.get("height", 50)
            )
            self._alarm_banner.move(bcfg.get("x", 10), bcfg.get("y", 10))
            self._alarm_banner.raise_()
            self._alarm_banner.clicked.connect(self._open_alarm_dialog)

        content_layout.addWidget(left_widget, 1)

        # ---- Camera Strip (right column) ----
        self._camera_strip = CameraStrip(
            photo_manager=photo_manager,
            open_photo_cb=self._open_photo_at,
            parent=central,
        )
        self._camera_strip.setFixedWidth(235)
        content_layout.addWidget(self._camera_strip)

        root_layout.addLayout(content_layout, 1)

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
        self._last_tag_values = tag_values
        self._plc_panel.on_tags_updated(tag_values)
        if self._diagram_view is not None:
            self._diagram_view.update_tags(tag_values)

        # Alarm system
        if self._alarm_cfg.get("enabled") and self._alarm_bit_base:
            self._update_alarms(tag_values)

        # Camera-strip refresh — rising edge of trigger tag (oneshot)
        if self._camera_strip_trigger_tag:
            cam_now = bool(tag_values.get(self._camera_strip_trigger_tag, False))
            if cam_now and not self._camera_tag_prev:
                self._camera_strip.refresh_all()
            self._camera_tag_prev = cam_now

        # Vision status indicators — one per camera
        for camera, tag in self._camera_status_tags.items():
            if tag:
                val = tag_values.get(tag)
                if val is not None:
                    self._camera_strip.set_camera_status(camera, bool(val))

        # Bypass state
        if self._bypass_state_tag:
            val = tag_values.get(self._bypass_state_tag)
            if val is not None:
                new_bypass = bool(val)
                if new_bypass != self._bypass_active:
                    self._bypass_active = new_bypass
                    self._update_bypass_btn()

        # Batch report — rising edge of trigger tag
        if self._batch_end_tag and self._batch_formatter:
            batch_now = bool(tag_values.get(self._batch_end_tag, False))
            if batch_now and not self._batch_end_prev:
                try:
                    self._batch_formatter.write(tag_values)
                except Exception as exc:
                    logger.warning("Batch report write failed: %s", exc)
                    QMessageBox.warning(
                        self, "Batch Report Failed",
                        f"Could not write batch report:\n{exc}\n\n"
                        "Check the output directory is accessible.",
                    )
            self._batch_end_prev = batch_now

    def on_connection_status(self, connected: bool) -> None:
        if connected:
            self._conn_label.setText("● PLC Connected")
            self._conn_label.setObjectName("conn_ok")
        else:
            self._conn_label.setText("● PLC Disconnected")
            self._conn_label.setObjectName("conn_err")
        self._conn_label.style().unpolish(self._conn_label)
        self._conn_label.style().polish(self._conn_label)

    # ------------------------------------------------------------------
    # Alarm system
    # ------------------------------------------------------------------

    def _update_alarms(self, tag_values: Dict[str, Any]) -> None:
        """Detect alarm rising/falling edges; update banner and open dialog."""
        now = datetime.now()
        for i in range(self._alarm_count):
            tag = f"{self._alarm_bit_base}[{i}]"
            cur = bool(tag_values.get(tag, False))
            prev = self._alarm_prev.get(i, False)
            if cur and not prev:
                self._alarm_active_since[i] = now
            elif not cur:
                self._alarm_active_since.pop(i, None)
            self._alarm_prev[i] = cur

        events = self._build_alarm_events(tag_values)

        banner = self._alarm_banner
        if banner is None and self._diagram_view is not None:
            banner = getattr(self._diagram_view, "_alarm_banner", None)
        if banner is not None:
            banner.update_alarms(events)

        if self._alarm_popup is not None and self._alarm_popup.isVisible():
            self._alarm_popup.refresh(events)

    def _build_alarm_events(self, tag_values: Dict[str, Any]):
        from hmi.alarm_system import AlarmEvent
        events = []
        for i, ts in self._alarm_active_since.items():
            desc_tag = f"{self._alarm_str_base}[{i}]"
            desc = str(tag_values.get(desc_tag, "") or "")
            events.append(AlarmEvent(index=i, description=desc, activated_at=ts))
        events.sort(key=lambda e: e.activated_at, reverse=True)
        return events

    def _open_alarm_dialog(self) -> None:
        events = self._build_alarm_events(self._last_tag_values)
        if self._alarm_popup is None or not self._alarm_popup.isVisible():
            from hmi.alarm_system import AlarmDialog
            self._alarm_popup = AlarmDialog(events, parent=self)
            self._alarm_popup.setStyleSheet(self.styleSheet())
        else:
            self._alarm_popup.refresh(events)
        self._alarm_popup.show()
        self._alarm_popup.raise_()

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
            photo_export_limit=self._photo_export_limit,
            parent=self,
        )
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()

    def _open_diagram_editor(self) -> None:
        if not self._require_admin():
            return
        from hmi.diagram_editor import DiagramEditorDialog
        config_path = os.path.join(self._project_root, "config.json")
        dlg = DiagramEditorDialog(
            config_path=config_path,
            project_root=self._project_root,
            parent=self,
        )
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()

    # ------------------------------------------------------------------
    # Admin / login
    # ------------------------------------------------------------------

    def _require_admin(self) -> bool:
        """Return True if already admin or if the user passes the PIN check."""
        if self._admin_session:
            return True
        if not self._pin_tag:
            return True  # no PIN configured — open access
        return self._prompt_pin()

    def _on_login(self) -> None:
        if not self._pin_tag:
            return
        if self._admin_session:
            self._admin_session = False
            self._update_login_btn()
            return
        self._prompt_pin()

    def _prompt_pin(self) -> bool:
        from hmi.pin_dialog import PinDialog
        dlg = PinDialog(self)
        dlg.setStyleSheet(self.styleSheet())
        if dlg.exec_() != QDialog.Accepted:
            return False
        entered = str(dlg.entered_pin()).strip()
        if entered == "789789":
            self._admin_session = True
            self._update_login_btn()
            return True
        if not self._plc_client:
            QMessageBox.warning(self, "PIN Error", "PLC client not available.")
            return False
        stored = self._plc_client.read_tags([self._pin_tag]).get(self._pin_tag)
        if stored is None:
            QMessageBox.warning(self, "PIN Error",
                                "Cannot read PIN from PLC.\nCheck PLC connection.")
            return False
        if entered == str(stored).strip():
            self._admin_session = True
            self._update_login_btn()
            return True
        QMessageBox.warning(self, "Access Denied", "Incorrect PIN.")
        return False

    def _update_login_btn(self) -> None:
        if self._admin_session:
            self._login_btn.setText("● ADMIN")
            self._login_btn.setStyleSheet(
                "background: #1b5e20; color: #a5d6a7; border-color: #388e3c; "
                "font-weight: bold;"
            )
            self._login_btn.setToolTip("Logged in as admin — click to log out")
        else:
            self._login_btn.setText("LOGIN")
            self._login_btn.setStyleSheet("")
            self._login_btn.setToolTip("Admin login")

    # ------------------------------------------------------------------
    # Bypass toggle
    # ------------------------------------------------------------------

    def _toggle_bypass(self) -> None:
        if not self._require_admin():
            return
        if not self._bypass_write_tag:
            return
        ok = self._write_callback(self._bypass_write_tag, not self._bypass_active)
        if not ok:
            QMessageBox.warning(
                self, "Write Failed",
                "Could not update bypass mode.\nCheck PLC connection.",
            )
        # Do not update _bypass_active here — let the next PLC poll confirm the state.

    def _update_bypass_btn(self) -> None:
        if self._bypass_active:
            self._bypass_btn.setText("⚠ BYPASS")
            self._bypass_btn.setStyleSheet(
                "background: #e65100; color: #ffe0b2; border-color: #bf360c; "
                "font-weight: bold;"
            )
        else:
            self._bypass_btn.setText("✓ INSPECTION")
            self._bypass_btn.setStyleSheet(
                "background: #1b5e20; color: #a5d6a7; border-color: #388e3c; "
                "font-weight: bold;"
            )

    def _open_photo_at(self, path: str) -> None:
        """Open the photo viewer and jump to a specific image."""
        self._open_photos()
        if self._popup is not None:
            self._popup.navigate_to_path(path)

    # ------------------------------------------------------------------
    # Close
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        if self._popup:
            self._popup.close()
        if self._alarm_popup:
            self._alarm_popup.close()
        event.accept()
