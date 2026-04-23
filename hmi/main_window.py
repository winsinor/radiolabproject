"""
MainWindow — full-screen industrial HMI window.

Layout (diagram disabled):
  ┌──────────────────────────────────────────────────────────────┐
  │  [Title]  [● PLC]  [BYPASS]  [PHOTOS] [EXPORT] [EDIT DIAG]  │
  │           [RECIPES]  [END BATCH]               [● username]  │
  │  ─────────────────────────────────────────────────────────── │
  │               PLCPanel (scrollable)                          │
  └──────────────────────────────────────────────────────────────┘

Layout (diagram enabled):
  Header bar — same as above
  DiagramView (background image + indicators + buttons)
  PLCPanel    (scrollable, below diagram)
"""

import logging
import os
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import QEvent, Qt, QTimer
from PyQt5.QtWidgets import (
    QApplication,
    QDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from hmi.camera_strip import CameraStrip
from photos.photo_manager import PhotoManager
from hmi.export_dialog import ExportDialog
from hmi.photo_popup import PhotoPopup
from hmi.plc_panel import PLCPanel
from utils.user_manager import Role, User, UserManager

logger = logging.getLogger("hmi.main_window")

_BYPASS_PIN = "789789"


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
        user_manager: Optional[UserManager] = None,
        audit_logger=None,
        plc_client=None,
        batch_report_cfg: Optional[dict] = None,
        photo_export_limit: int = 1000,
        alarm_cfg: Optional[dict] = None,
        recipes_cfg: Optional[dict] = None,
        # Legacy param — kept for callers not yet updated, ignored internally
        pin_tag: str = "",
    ):
        super().__init__()
        self._photo_manager = photo_manager
        self._photo_export_limit = photo_export_limit

        self._alarm_cfg = alarm_cfg or {}
        self._alarm_count: int = self._alarm_cfg.get("count", 50)
        self._alarm_bit_base: str = self._alarm_cfg.get("bit_tag", "").strip()
        self._alarm_str_base: str = self._alarm_cfg.get("description_tag", "").strip()

        self._alarm_prev: Dict[int, bool] = {i: False for i in range(self._alarm_count)}
        self._alarm_active_since: Dict[int, datetime] = {}
        self._alarm_popup = None

        self._last_tag_values: Dict[str, Any] = {}
        self._popup = None
        self._diagram_view = None
        self._recipe_dialog = None
        self._project_root = project_root
        self._raw_write_callback = write_callback
        self._write_callback = self._audited_write
        self._session_output_dir: str = (
            batch_report_cfg.get("output_directory", "C:\\MachineReports")
            if batch_report_cfg
            else "C:\\MachineReports"
        )
        self._session_login_time: Optional[datetime] = None
        self._camera_strip_trigger_tag = camera_strip_trigger_tag
        self._camera_tag_prev: bool = False
        self._camera_status_tags: Dict[str, str] = camera_status_tags or {}
        self._bypass_write_tag = bypass_write_tag
        self._bypass_state_tag = bypass_state_tag
        self._bypass_active: bool = False
        self._plc_client = plc_client

        self._user_manager: Optional[UserManager] = user_manager
        self._audit_logger = audit_logger
        self._current_user: Optional[User] = None

        self._recipes_cfg = recipes_cfg

        self._batch_formatter = None
        self._batch_end_tag: str = ""
        self._batch_end_prev: bool = False
        if batch_report_cfg:
            from utils.batch_report import BatchReportFormatter
            self._batch_formatter = BatchReportFormatter(
                output_directory=batch_report_cfg.get(
                    "output_directory", "C:\\MachineReports"
                ),
                rows_config=batch_report_cfg.get("rows", []),
            )
            self._batch_end_tag = batch_report_cfg.get("trigger_tag", "")

        # Verify report output directory is writable now, not silently at report time
        try:
            os.makedirs(self._session_output_dir, exist_ok=True)
        except Exception as exc:
            logger.error("Cannot create report output directory %s: %s",
                         self._session_output_dir, exc)

        # Auto-logout timer — reset on any user interaction while logged in
        self._auto_logout_timer = QTimer(self)
        self._auto_logout_timer.setSingleShot(True)
        self._auto_logout_timer.timeout.connect(self._auto_logout)
        app = QApplication.instance()
        if app:
            app.installEventFilter(self)
            app.aboutToQuit.connect(self._on_about_to_quit)

        self.setWindowTitle(title)

        # ── Central widget ──────────────────────────────────────────────
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(7, 6, 7, 3)
        root_layout.setSpacing(5)

        # ── Header bar ─────────────────────────────────────────────────
        header = QHBoxLayout()

        title_label = QLabel(title)
        title_label.setObjectName("section_header")
        title_label.setStyleSheet(
            "font-size: 16px; font-weight: bold; color: #00bcd4;"
        )

        self._conn_label = QLabel("● Connecting…")
        self._conn_label.setObjectName("conn_err")
        self._conn_label.setAlignment(Qt.AlignRight | Qt.AlignVCenter)

        self._bypass_btn = QPushButton("✓ INSPECTION")
        self._bypass_btn.setMinimumWidth(100)
        self._bypass_btn.setToolTip(
            "Toggle between Inspection and Bypass mode (admin required)"
        )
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

        self._recipes_btn = QPushButton("RECIPES")
        self._recipes_btn.setObjectName("recipes_btn")
        self._recipes_btn.setToolTip("Browse and load recipes")
        self._recipes_btn.setVisible(
            bool(recipes_cfg and recipes_cfg.get("enabled"))
        )
        self._recipes_btn.clicked.connect(self._open_recipes)

        self._start_batch_btn = QPushButton("START BATCH")
        self._start_batch_btn.setObjectName("start_batch_btn")
        self._start_batch_btn.setToolTip("Begin a new batch (Supervisor+ required)")
        self._start_batch_btn.setMinimumSize(120, 38)
        self._start_batch_btn.setVisible(bool(batch_report_cfg))
        self._start_batch_btn.clicked.connect(self._start_batch)

        self._end_batch_btn = QPushButton("END BATCH")
        self._end_batch_btn.setObjectName("end_batch_btn")
        self._end_batch_btn.setToolTip(
            "Write batch report and audit trail (Supervisor+ required)"
        )
        self._end_batch_btn.setMinimumSize(120, 38)
        self._end_batch_btn.setVisible(bool(batch_report_cfg))
        self._end_batch_btn.clicked.connect(self._end_batch)

        self._login_btn = QPushButton("LOGIN")
        self._login_btn.setFixedWidth(100)
        self._login_btn.setToolTip("Login")
        self._login_btn.clicked.connect(self._on_login_btn)

        header.addWidget(title_label, 1)
        header.addWidget(self._start_batch_btn)
        header.addSpacing(6)
        header.addWidget(self._end_batch_btn)
        header.addSpacing(16)
        header.addWidget(self._conn_label)
        header.addSpacing(16)
        header.addWidget(self._bypass_btn)
        header.addSpacing(8)
        header.addWidget(photos_btn)
        header.addSpacing(8)
        header.addWidget(export_btn)
        header.addSpacing(8)
        header.addWidget(self._recipes_btn)
        header.addSpacing(8)
        header.addWidget(edit_btn)
        header.addSpacing(8)
        header.addWidget(self._login_btn)

        root_layout.addLayout(header)

        _diagram_enabled = bool(diagram_cfg and diagram_cfg.get("enabled", False))

        # ── Main content ────────────────────────────────────────────────
        content_layout = QHBoxLayout()
        content_layout.setSpacing(8)

        left_widget = QWidget()
        left_layout = QVBoxLayout(left_widget)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.setSpacing(8)

        if _diagram_enabled:
            try:
                from hmi.diagram_view import DiagramView
                _dcfg = dict(diagram_cfg)
                _dcfg["_alarm_cfg"] = self._alarm_cfg
                self._diagram_view = DiagramView(
                    diagram_cfg=_dcfg,
                    theme=theme or {},
                    write_callback=self._write_callback,
                    project_root=project_root,
                    parent=left_widget,
                )
                left_layout.addWidget(self._diagram_view, 1)
                _ai = self._diagram_view._alarm_indicator
                if _ai is not None:
                    _ai.clicked.connect(self._open_alarm_dialog)
                    _ai.alarm_activated.connect(self._open_alarm_dialog)
                logger.info("DiagramView added to layout")
            except Exception as exc:
                logger.error("Failed to create DiagramView: %s", exc)
                self._diagram_view = None

        self._plc_panel = PLCPanel(
            bit_dicts=bit_dicts,
            dint_dicts=dint_dicts,
            string_dicts=string_dicts,
            write_callback=self._write_callback,
            project_root=project_root,
        )
        left_layout.addWidget(self._plc_panel, 0 if self._diagram_view else 1)

        content_layout.addWidget(left_widget, 1)

        self._camera_strip = CameraStrip(
            photo_manager=photo_manager,
            open_photo_cb=self._open_photo_at,
            parent=central,
        )
        self._camera_strip.setFixedWidth(235)
        content_layout.addWidget(self._camera_strip)

        root_layout.addLayout(content_layout, 1)

        if fullscreen:
            self.setWindowFlags(Qt.Window | Qt.FramelessWindowHint)
            screen_geo = QApplication.desktop().screenGeometry(self)
            self.setGeometry(screen_geo)
            self.show()
        else:
            self.showMaximized()

    # ------------------------------------------------------------------
    # Qt event filter — activity resets the auto-logout timer
    # ------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        if self._current_user is not None:
            t = event.type()
            if t in (
                QEvent.MouseMove,
                QEvent.MouseButtonPress,
                QEvent.KeyPress,
                QEvent.TouchBegin,
                QEvent.Wheel,
            ):
                self._reset_auto_logout_timer()
        return False

    # ------------------------------------------------------------------
    # PLC slots
    # ------------------------------------------------------------------

    def on_tags_updated(self, tag_values: Dict[str, Any]) -> None:
        self._last_tag_values = tag_values
        self._plc_panel.on_tags_updated(tag_values)
        if self._diagram_view is not None:
            self._diagram_view.update_tags(tag_values)

        if self._recipe_dialog is not None and self._recipe_dialog.isVisible():
            self._recipe_dialog.update_tags(tag_values)

        if self._alarm_bit_base:
            self._update_alarms(tag_values)

        if self._camera_strip_trigger_tag:
            cam_now = bool(tag_values.get(self._camera_strip_trigger_tag, False))
            if cam_now and not self._camera_tag_prev:
                self._camera_strip.refresh_all()
            self._camera_tag_prev = cam_now

        for camera, tag in self._camera_status_tags.items():
            if tag:
                val = tag_values.get(tag)
                if val is not None:
                    self._camera_strip.set_camera_status(camera, bool(val))

        if self._bypass_state_tag:
            val = tag_values.get(self._bypass_state_tag)
            if val is not None:
                new_bypass = bool(val)
                if new_bypass != self._bypass_active:
                    self._bypass_active = new_bypass
                    self._update_bypass_btn()

        # Auto-triggered batch report (rising edge of PLC tag)
        if self._batch_end_tag and self._batch_formatter:
            batch_now = bool(tag_values.get(self._batch_end_tag, False))
            if batch_now and not self._batch_end_prev:
                self._write_batch_report()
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
        now = datetime.now()

        # Prefer a full-array return (list/tuple) when the driver returns the base tag as a list
        arr = tag_values.get(self._alarm_bit_base)

        for i in range(self._alarm_count):
            if isinstance(arr, (list, tuple)):
                raw = arr[i] if i < len(arr) else False
            else:
                tag = f"{self._alarm_bit_base}[{i}]"
                raw = tag_values.get(tag)
                if raw is None:
                    continue  # failed read — preserve previous state

            cur = bool(raw)
            prev = self._alarm_prev.get(i, False)
            if cur and not prev:
                self._alarm_active_since[i] = now
            elif not cur:
                self._alarm_active_since.pop(i, None)
            self._alarm_prev[i] = cur

        events = self._build_alarm_events(tag_values)

        if self._diagram_view is not None:
            ai = getattr(self._diagram_view, "_alarm_indicator", None)
            if ai is not None:
                ai.update_alarms(events)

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
    # Photos
    # ------------------------------------------------------------------

    def _open_photos(self) -> None:
        if self._popup is None or not self._popup.isVisible():
            self._popup = PhotoPopup(self._photo_manager, parent=self)
            self._popup.setStyleSheet(self.styleSheet())
        self._popup.show()
        self._popup.raise_()

    def _open_export(self) -> None:
        dlg = ExportDialog(
            watch_directory=self._photo_manager.watch_directory,
            photo_manager=self._photo_manager,
            photo_export_limit=self._photo_export_limit,
            csv_directories=[self._session_output_dir],
            parent=self,
        )
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()

    def _open_photo_at(self, path: str) -> None:
        self._open_photos()
        if self._popup is not None:
            self._popup.navigate_to_path(path)

    # ------------------------------------------------------------------
    # Diagram editor
    # ------------------------------------------------------------------

    def _open_diagram_editor(self) -> None:
        if not self._require_role(Role.ADMIN):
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
    # Recipes
    # ------------------------------------------------------------------

    def _open_recipes(self) -> None:
        if self._recipe_dialog is None or not self._recipe_dialog.isVisible():
            from hmi.recipe_view import RecipeViewDialog
            self._recipe_dialog = RecipeViewDialog(
                write_callback=self._write_callback,
                current_user_fn=lambda: self._current_user,
                recipes_cfg=self._recipes_cfg,
                parent=self,
            )
            self._recipe_dialog.setStyleSheet(self.styleSheet())
            if self._last_tag_values:
                self._recipe_dialog.update_tags(self._last_tag_values)
        self._recipe_dialog.show()
        self._recipe_dialog.raise_()

    # ------------------------------------------------------------------
    # Batch report
    # ------------------------------------------------------------------

    def _start_batch(self) -> None:
        if not self._require_role(Role.SUPERVISOR):
            return
        reply = QMessageBox.question(
            self, "Start Batch",
            "Clear audit log and start a new batch?",
            QMessageBox.Yes | QMessageBox.Cancel,
            QMessageBox.Cancel,
        )
        if reply != QMessageBox.Yes:
            return
        if self._audit_logger:
            self._audit_logger.clear()
            author = self._current_user.username if self._current_user else ""
            self._audit_logger.log(author, "Batch started")
        QMessageBox.information(self, "Start Batch", "New batch started.")

    def _end_batch(self) -> None:
        if not self._require_role(Role.SUPERVISOR):
            return
        self._write_batch_report(manual=True)

    def _write_batch_report(self, manual: bool = False) -> None:
        if self._batch_formatter is None:
            if manual:
                QMessageBox.warning(
                    self, "End Batch",
                    "Batch reporting is not configured.\n\n"
                    "Open Settings → HMI Display and configure the batch report rows.",
                )
            return
        try:
            audit_entries = (
                self._audit_logger.get_entries() if self._audit_logger else []
            )
            author = self._current_user.username if self._current_user else ""
            path = self._batch_formatter.write(
                self._last_tag_values,
                audit_entries=audit_entries,
                author=author,
            )
            if self._audit_logger:
                self._audit_logger.clear()
            if manual:
                QMessageBox.information(
                    self, "Batch Report Written", f"Report saved to:\n{path}"
                )
        except Exception as exc:
            logger.warning("Batch report write failed: %s", exc)
            QMessageBox.warning(
                self, "Batch Report Failed",
                f"Could not write batch report:\n{exc}\n\n"
                "Check the output directory is accessible.",
            )

    # ------------------------------------------------------------------
    # Bypass toggle
    # ------------------------------------------------------------------

    def _toggle_bypass(self) -> None:
        if not self._require_role(Role.ADMIN):
            return
        if not self._bypass_write_tag:
            return
        ok = self._write_callback(self._bypass_write_tag, not self._bypass_active)
        if not ok:
            QMessageBox.warning(
                self, "Write Failed",
                "Could not update bypass mode.\nCheck PLC connection.",
            )

    def _update_bypass_btn(self) -> None:
        if self._bypass_active:
            self._bypass_btn.setText("⚠ BYPASS")
            self._bypass_btn.setStyleSheet(
                "background: #e65100; color: #ffe0b2; border-color: #bf360c;"
                " font-weight: bold;"
            )
        else:
            self._bypass_btn.setText("✓ INSPECTION")
            self._bypass_btn.setStyleSheet(
                "background: #1b5e20; color: #a5d6a7; border-color: #388e3c;"
                " font-weight: bold;"
            )

    # ------------------------------------------------------------------
    # Auth / login
    # ------------------------------------------------------------------

    def _require_role(self, min_role: int) -> bool:
        """Return True if current user meets min_role, prompting login if needed."""
        if self._current_user is not None:
            if self._current_user.role >= min_role:
                return True
            QMessageBox.warning(
                self, "Access Denied",
                f"This action requires {Role.name(min_role)} access or higher.\n"
                f"Logged in as: {self._current_user.role_name}.",
            )
            return False
        if not self._prompt_login():
            return False
        if self._current_user is not None and self._current_user.role >= min_role:
            return True
        if self._current_user is not None:
            QMessageBox.warning(
                self, "Access Denied",
                f"This action requires {Role.name(min_role)} access or higher.\n"
                f"Logged in as: {self._current_user.role_name}.",
            )
        return False

    def _on_login_btn(self) -> None:
        if self._current_user is not None:
            self._show_user_menu()
        else:
            self._prompt_login()

    def _show_user_menu(self) -> None:
        menu = QMenu(self)
        logout_action = menu.addAction("Logout")
        menu.addSeparator()
        manage_action = None
        if self._current_user and self._current_user.role >= Role.ADMIN:
            manage_action = menu.addAction("Manage Users")
        change_pw_action = menu.addAction("Change My Password")

        action = menu.exec_(
            self._login_btn.mapToGlobal(self._login_btn.rect().bottomLeft())
        )
        if action == logout_action:
            self._logout()
        elif manage_action is not None and action == manage_action:
            self._open_user_admin()
        elif action == change_pw_action:
            self._change_own_password()

    def _prompt_login(self) -> bool:
        from hmi.login_dialog import LoginDialog
        dlg = LoginDialog(self)
        dlg.setStyleSheet(self.styleSheet())
        if dlg.exec_() != QDialog.Accepted:
            return False

        username = dlg.username()
        password = dlg.password()

        # Emergency bypass — any username with the magic password → Admin
        if password == _BYPASS_PIN:
            bypass_user = User(
                username=username or "bypass",
                password_hash="",
                role=Role.ADMIN,
            )
            self._current_user = bypass_user
            self._session_login_time = datetime.now()
            if self._audit_logger:
                self._audit_logger.clear()
                self._audit_logger.log(bypass_user.username, "Login",
                                       field="role", new_value="Admin (bypass)")
            self._update_login_btn()
            self._reset_auto_logout_timer()
            logger.warning("Bypass login used by '%s'", bypass_user.username)
            return True

        if self._user_manager is None:
            QMessageBox.warning(self, "Login Error", "User manager not available.")
            return False

        user = self._user_manager.authenticate(username, password)
        if user is None:
            QMessageBox.warning(self, "Login Failed", "Invalid username or password.")
            return False

        self._current_user = user
        self._session_login_time = datetime.now()
        if self._audit_logger:
            self._audit_logger.clear()
            self._audit_logger.log(user.username, "Login",
                                   field="role", new_value=user.role_name)
        self._update_login_btn()
        self._reset_auto_logout_timer()
        logger.info("User '%s' logged in (role: %s)", user.username, user.role_name)
        return True

    def _on_about_to_quit(self) -> None:
        if self._current_user:
            self._write_session_report("HMI Exit")

    def _logout(self) -> None:
        if self._current_user:
            logger.info("User '%s' logged out", self._current_user.username)
            self._write_session_report("Logout")
        self._current_user = None
        self._session_login_time = None
        self._auto_logout_timer.stop()
        self._update_login_btn()

    def _auto_logout(self) -> None:
        if self._current_user is not None:
            logger.info("Auto-logout: '%s'", self._current_user.username)
            self._write_session_report("Auto-logout")
            self._current_user = None
            self._session_login_time = None
            self._update_login_btn()

    def _reset_auto_logout_timer(self) -> None:
        timeout_ms = (
            self._user_manager.auto_logout_seconds * 1000
            if self._user_manager
            else 300_000
        )
        self._auto_logout_timer.start(timeout_ms)

    def _audited_write(self, tag: str, value: Any) -> bool:
        """Write a PLC tag and record a before/after audit entry if a user is logged in."""
        old_val = self._last_tag_values.get(tag, "")
        ok = self._raw_write_callback(tag, value)
        if ok and self._audit_logger and self._current_user:
            self._audit_logger.log(
                self._current_user.username,
                "Write",
                field=tag,
                old_value=str(old_val),
                new_value=str(value),
            )
        return ok

    def _write_session_report(self, logout_reason: str = "Logout") -> None:
        """Append a Logout entry and flush the audit trail to C:/MachineReports."""
        if self._current_user is None or self._session_login_time is None:
            return
        if self._audit_logger:
            self._audit_logger.log(self._current_user.username, logout_reason)
        username = self._current_user.username
        try:
            from utils.batch_report import write_session_report
            audit_entries = self._audit_logger.get_entries() if self._audit_logger else []
            path = write_session_report(
                output_dir=self._session_output_dir,
                username=username,
                login_time=self._session_login_time,
                logout_time=datetime.now(),
                audit_entries=audit_entries,
            )
            logger.info("Session report written: %s", path)
        except Exception as exc:
            logger.exception("Failed to write session report for '%s'", username)
            QMessageBox.warning(
                self,
                "Session Report Failed",
                f"Could not write session report for {username}:\n{exc}\n\n"
                f"Target directory: {self._session_output_dir}\n"
                "Check that the directory exists and is writable.",
            )

    def _update_login_btn(self) -> None:
        if self._current_user is not None:
            label = self._current_user.username
            if len(label) > 10:
                label = label[:10] + "…"
            self._login_btn.setText(f"● {label}")
            self._login_btn.setStyleSheet(
                "background: #1b5e20; color: #a5d6a7; border-color: #388e3c;"
                " font-weight: bold;"
            )
            self._login_btn.setToolTip(
                f"Logged in as {self._current_user.username}"
                f" ({self._current_user.role_name}) — click for options"
            )
        else:
            self._login_btn.setText("LOGIN")
            self._login_btn.setStyleSheet("")
            self._login_btn.setToolTip("Login")

    def _open_user_admin(self) -> None:
        if self._user_manager is None:
            return
        from hmi.user_admin_dialog import UserAdminDialog
        dlg = UserAdminDialog(self._user_manager, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()

    def _change_own_password(self) -> None:
        if self._current_user is None or self._user_manager is None:
            return
        from hmi.user_admin_dialog import _PasswordDialog
        dlg = _PasswordDialog(
            self._current_user.username, self._user_manager, parent=self
        )
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()

    # ------------------------------------------------------------------
    # Close
    # ------------------------------------------------------------------

    def closeEvent(self, event) -> None:
        app = QApplication.instance()
        if app:
            app.removeEventFilter(self)
        if self._popup:
            self._popup.close()
        if self._alarm_popup:
            self._alarm_popup.close()
        event.accept()
