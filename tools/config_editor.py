"""
Config Editor — edit config.json for the HMI.

Can be opened two ways:
  • Standalone: run via edit_config.bat (calls main())
  • Embedded:   from hmi/diagram_editor.py Settings button
                (imports and instantiates ConfigEditorDialog directly)
"""

import copy
import json
import os
import shutil
import sys
from datetime import datetime

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QApplication, QDialog, QDialogButtonBox, QFileDialog,
    QWidget, QTabWidget,
    QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QSpinBox, QCheckBox, QPushButton,
    QListWidget, QMessageBox, QColorDialog, QSizePolicy,
)

# Default path used when running standalone
_DEFAULT_CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config.json")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

class ColorButton(QPushButton):
    """A button that shows a color swatch and opens QColorDialog on click."""

    def __init__(self, hex_color="#ffffff", parent=None):
        super().__init__(parent)
        self._color = hex_color
        self.setFixedWidth(100)
        self._refresh()
        self.clicked.connect(self._pick)

    def _refresh(self):
        self.setText(self._color)
        self.setStyleSheet(
            f"background-color: {self._color}; "
            f"color: {'#000000' if self._is_light() else '#ffffff'}; "
            f"border: 1px solid #888; border-radius: 3px;"
        )

    def _is_light(self):
        c = QColor(self._color)
        return (c.red() * 299 + c.green() * 587 + c.blue() * 114) / 1000 > 128

    def _pick(self):
        c = QColorDialog.getColor(QColor(self._color), self, "Pick Color")
        if c.isValid():
            self._color = c.name()
            self._refresh()

    def color(self):
        return self._color

    def set_color(self, hex_color):
        self._color = hex_color
        self._refresh()


def _browse_dir(parent, line_edit, caption):
    path = QFileDialog.getExistingDirectory(parent, caption, "")
    if path:
        line_edit.setText(path)


def _path_row(parent, caption, is_dir=False):
    """Return (QHBoxLayout, QLineEdit) for a path field with Browse button."""
    row = QHBoxLayout()
    edit = QLineEdit()
    btn = QPushButton("Browse...")
    btn.setFixedWidth(80)
    if is_dir:
        btn.clicked.connect(lambda: _browse_dir(parent, edit, caption))
    row.addWidget(edit)
    row.addWidget(btn)
    return row, edit


def _list_section(title, fmt_fn):
    """Return (QGroupBox, QListWidget, add_btn, edit_btn, rm_btn, refresh_fn)."""
    box = QGroupBox(title)
    vbox = QVBoxLayout(box)

    lst = QListWidget()
    lst.setAlternatingRowColors(True)
    vbox.addWidget(lst)

    btn_row = QHBoxLayout()
    add_btn = QPushButton("Add")
    edit_btn = QPushButton("Edit")
    rm_btn = QPushButton("Remove")
    for b in (add_btn, edit_btn, rm_btn):
        b.setFixedHeight(28)
        btn_row.addWidget(b)
    vbox.addLayout(btn_row)

    def _refresh(items):
        lst.clear()
        for item in items:
            lst.addItem(fmt_fn(item))

    return box, lst, add_btn, edit_btn, rm_btn, _refresh


# ---------------------------------------------------------------------------
# Edit dialogs
# ---------------------------------------------------------------------------

class TagEditDialog(QDialog):
    """Add / edit a single tag entry. tag_type: 'bit' | 'dint' | 'string'"""

    def __init__(self, tag_type, data=None, parent=None):
        super().__init__(parent)
        self.tag_type = tag_type
        self.setWindowTitle(f"{'Edit' if data else 'Add'} {tag_type.capitalize()} Tag")
        self.setMinimumWidth(420)

        form = QFormLayout()

        self.tag_edit = QLineEdit(data.get("tag", "") if data else "")
        self.label_edit = QLineEdit(data.get("label", "") if data else "")
        form.addRow("Tag Name *", self.tag_edit)
        form.addRow("Display Label *", self.label_edit)

        self._icon_on_edit = None
        self._icon_off_edit = None

        if tag_type == "bit":
            ion_row = QHBoxLayout()
            self._icon_on_edit = QLineEdit(data.get("icon_on", "") if data else "")
            ion_row.addWidget(self._icon_on_edit)
            ioff_row = QHBoxLayout()
            self._icon_off_edit = QLineEdit(data.get("icon_off", "") if data else "")
            ioff_row.addWidget(self._icon_off_edit)
            form.addRow("Icon ON (optional)", ion_row)
            form.addRow("Icon OFF (optional)", ioff_row)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _accept(self):
        if not self.tag_edit.text().strip():
            QMessageBox.warning(self, "Required", "Tag Name cannot be empty.")
            return
        if not self.label_edit.text().strip():
            QMessageBox.warning(self, "Required", "Display Label cannot be empty.")
            return
        self.accept()

    def result_data(self):
        d = {
            "tag": self.tag_edit.text().strip(),
            "label": self.label_edit.text().strip(),
        }
        if self.tag_type == "bit":
            on = self._icon_on_edit.text().strip() if self._icon_on_edit else ""
            off = self._icon_off_edit.text().strip() if self._icon_off_edit else ""
            if on:
                d["icon_on"] = on
            if off:
                d["icon_off"] = off
        return d


# ---------------------------------------------------------------------------
# Main dialog class
# ---------------------------------------------------------------------------

class ConfigEditorDialog(QDialog):
    """
    Full config.json editor presented as a modal dialog.

    Parameters
    ----------
    config_path : str
        Absolute path to the config.json file to edit.
    parent : QWidget, optional
    """

    def __init__(self, config_path: str, parent=None):
        super().__init__(parent)
        self._config_path = os.path.abspath(config_path)
        self.setWindowTitle("HMI Settings")
        self.setMinimumSize(700, 620)
        self._dirty = False
        self._config = {}

        self._bits: list = []
        self._dints: list = []
        self._strings: list = []

        central = QWidget()
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 4)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs)

        self._tabs.addTab(self._build_plc_tab(), "PLC")
        self._tabs.addTab(self._build_hmi_tab(), "HMI Display")
        self._tabs.addTab(self._build_photos_tab(), "Photos")

        # Bottom bar
        bottom = QHBoxLayout()
        self._status_label = QLabel("")
        self._status_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        save_btn = QPushButton("Save")
        save_btn.setFixedWidth(90)
        save_btn.clicked.connect(self.save_config)
        close_btn = QPushButton("Close")
        close_btn.setFixedWidth(90)
        close_btn.clicked.connect(self.close)
        bottom.addWidget(self._status_label)
        bottom.addWidget(save_btn)
        bottom.addWidget(close_btn)
        root.addLayout(bottom)

        self.load_config()

    # ------------------------------------------------------------------
    # Tab builders
    # ------------------------------------------------------------------

    def _build_plc_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        conn_group = QGroupBox("Connection")
        form = QFormLayout(conn_group)
        self._plc_ip = QLineEdit()
        self._plc_slot = QSpinBox()
        self._plc_slot.setRange(0, 15)
        self._plc_poll = QSpinBox()
        self._plc_poll.setRange(50, 60000)
        self._plc_poll.setSuffix(" ms")
        form.addRow("IP Address", self._plc_ip)
        form.addRow("Slot", self._plc_slot)
        form.addRow("Poll Interval", self._plc_poll)
        vbox.addWidget(conn_group)

        bits_box, self._bits_list, b_add, b_edit, b_rm, self._bits_refresh = \
            _list_section("Digital Bits (BOOL)",
                          lambda d: f"{d.get('label', '')}  ({d.get('tag', '')})")
        b_add.clicked.connect(lambda: self._tag_add("bit"))
        b_edit.clicked.connect(lambda: self._tag_edit("bit"))
        b_rm.clicked.connect(lambda: self._tag_remove("bit"))
        self._bits_list.doubleClicked.connect(lambda: self._tag_edit("bit"))
        vbox.addWidget(bits_box)

        dints_box, self._dints_list, d_add, d_edit, d_rm, self._dints_refresh = \
            _list_section("Integer Values (DINT)",
                          lambda d: f"{d.get('label', '')}  ({d.get('tag', '')})")
        d_add.clicked.connect(lambda: self._tag_add("dint"))
        d_edit.clicked.connect(lambda: self._tag_edit("dint"))
        d_rm.clicked.connect(lambda: self._tag_remove("dint"))
        self._dints_list.doubleClicked.connect(lambda: self._tag_edit("dint"))
        vbox.addWidget(dints_box)

        strings_box, self._strings_list, s_add, s_edit, s_rm, self._strings_refresh = \
            _list_section("String Values (STRING)",
                          lambda d: f"{d.get('label', '')}  ({d.get('tag', '')})")
        s_add.clicked.connect(lambda: self._tag_add("string"))
        s_edit.clicked.connect(lambda: self._tag_edit("string"))
        s_rm.clicked.connect(lambda: self._tag_remove("string"))
        self._strings_list.doubleClicked.connect(lambda: self._tag_edit("string"))
        vbox.addWidget(strings_box)

        vbox.addStretch()
        return w

    def _build_hmi_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        disp_group = QGroupBox("Display")
        form = QFormLayout(disp_group)
        self._hmi_title = QLineEdit()
        self._hmi_fullscreen = QCheckBox()
        self._hmi_poll = QSpinBox()
        self._hmi_poll.setRange(50, 60000)
        self._hmi_poll.setSuffix(" ms")
        self._camera_trigger_tag = QLineEdit()
        self._camera_trigger_tag.setPlaceholderText("e.g. Program.UpdateCameraStrip")
        form.addRow("Window Title", self._hmi_title)
        form.addRow("Fullscreen", self._hmi_fullscreen)
        form.addRow("Display Poll Interval", self._hmi_poll)
        form.addRow("Camera Strip Trigger Tag", self._camera_trigger_tag)
        vbox.addWidget(disp_group)

        theme_group = QGroupBox("Theme Colors")
        theme_form = QFormLayout(theme_group)
        self._theme_bg     = ColorButton()
        self._theme_accent = ColorButton()
        self._theme_on     = ColorButton()
        self._theme_off    = ColorButton()
        self._theme_text   = ColorButton()
        self._theme_panel  = ColorButton()
        theme_form.addRow("Background",    self._theme_bg)
        theme_form.addRow("Accent",        self._theme_accent)
        theme_form.addRow("ON Color",      self._theme_on)
        theme_form.addRow("OFF Color",     self._theme_off)
        theme_form.addRow("Text",          self._theme_text)
        theme_form.addRow("Panel Background", self._theme_panel)
        for btn in (self._theme_bg, self._theme_accent, self._theme_on,
                    self._theme_off, self._theme_text, self._theme_panel):
            btn.clicked.connect(self._mark_dirty)
        vbox.addWidget(theme_group)

        vbox.addStretch()
        return w

    def _build_photos_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        group = QGroupBox("Photo Settings")
        form = QFormLayout(group)
        watch_row, self._photos_watch = _path_row(w, "Select watch folder", is_dir=True)
        self._photos_max = QSpinBox()
        self._photos_max.setRange(1, 10000)
        self._photos_export_limit = QSpinBox()
        self._photos_export_limit.setRange(1, 100000)
        self._photos_export_limit.setSuffix("  photos")
        self._photos_pattern = QLineEdit()
        self._photos_pattern.setMinimumWidth(350)

        form.addRow("Watch Directory", watch_row)
        form.addRow("Max Photos Displayed", self._photos_max)
        form.addRow("Photo Export Limit", self._photos_export_limit)
        form.addRow("Filename Pattern (regex)", self._photos_pattern)
        vbox.addWidget(group)
        vbox.addStretch()
        return w

    # ------------------------------------------------------------------
    # Tag list actions
    # ------------------------------------------------------------------

    def _tag_list_and_data(self, tag_type):
        if tag_type == "bit":
            return self._bits_list, self._bits, self._bits_refresh
        elif tag_type == "dint":
            return self._dints_list, self._dints, self._dints_refresh
        else:
            return self._strings_list, self._strings, self._strings_refresh

    def _tag_add(self, tag_type):
        dlg = TagEditDialog(tag_type, parent=self)
        if dlg.exec_() == QDialog.Accepted:
            lst, data, refresh = self._tag_list_and_data(tag_type)
            data.append(dlg.result_data())
            refresh(data)
            self._mark_dirty()

    def _tag_edit(self, tag_type):
        lst, data, refresh = self._tag_list_and_data(tag_type)
        row = lst.currentRow()
        if row < 0:
            return
        dlg = TagEditDialog(tag_type, data=data[row], parent=self)
        if dlg.exec_() == QDialog.Accepted:
            data[row] = dlg.result_data()
            refresh(data)
            self._mark_dirty()

    def _tag_remove(self, tag_type):
        lst, data, refresh = self._tag_list_and_data(tag_type)
        row = lst.currentRow()
        if row < 0:
            return
        if QMessageBox.question(self, "Remove", "Remove this tag?") == QMessageBox.Yes:
            data.pop(row)
            refresh(data)
            self._mark_dirty()

    # ------------------------------------------------------------------
    # Load / Save
    # ------------------------------------------------------------------

    def load_config(self):
        if not os.path.exists(self._config_path):
            QMessageBox.critical(self, "Error",
                                 f"config.json not found at:\n{self._config_path}")
            return

        with open(self._config_path, "r", encoding="utf-8") as f:
            self._config = json.load(f)

        plc = self._config.get("plc", {})
        self._plc_ip.setText(plc.get("ip_address", ""))
        self._plc_slot.setValue(plc.get("slot", 0))
        self._plc_poll.setValue(plc.get("poll_interval_ms", 500))

        tags = plc.get("tags", {})
        self._bits    = [self._normalise(t) for t in tags.get("bits",    [])]
        self._dints   = [self._normalise(t) for t in tags.get("dints",   [])]
        self._strings = [self._normalise(t) for t in tags.get("strings", [])]
        self._bits_refresh(self._bits)
        self._dints_refresh(self._dints)
        self._strings_refresh(self._strings)

        hmi = self._config.get("hmi", {})
        self._hmi_title.setText(hmi.get("title", ""))
        self._hmi_fullscreen.setChecked(hmi.get("fullscreen", True))
        self._hmi_poll.setValue(hmi.get("poll_display_interval_ms", 500))
        self._camera_trigger_tag.setText(hmi.get("camera_strip_trigger_tag", ""))
        theme = hmi.get("theme", {})
        self._theme_bg.set_color(theme.get("background", "#1a1a2e"))
        self._theme_accent.set_color(theme.get("accent", "#00bcd4"))
        self._theme_on.set_color(theme.get("on_color", "#00e676"))
        self._theme_off.set_color(theme.get("off_color", "#b71c1c"))
        self._theme_text.set_color(theme.get("text", "#e0e0e0"))
        self._theme_panel.set_color(theme.get("panel_bg", "#0d0d1a"))

        photos = self._config.get("photos", {})
        self._photos_watch.setText(photos.get("watch_directory", ""))
        self._photos_max.setValue(photos.get("max_photos_displayed", 200))
        self._photos_export_limit.setValue(photos.get("photo_export_limit", 1000))
        self._photos_pattern.setText(photos.get("filename_pattern", ""))

        self._dirty = False
        self._status_label.setText("")
        self._connect_change_signals()

    def _connect_change_signals(self):
        for w in (self._plc_ip, self._hmi_title,
                  self._camera_trigger_tag,
                  self._photos_pattern):
            try:
                w.textChanged.connect(self._mark_dirty)
            except RuntimeError:
                pass
        for w in (self._plc_slot, self._plc_poll, self._hmi_poll,
                  self._photos_max, self._photos_export_limit):
            try:
                w.valueChanged.connect(self._mark_dirty)
            except RuntimeError:
                pass
        try:
            self._hmi_fullscreen.stateChanged.connect(self._mark_dirty)
        except RuntimeError:
            pass

    def collect_config(self):
        """Return a copy of the full config with edited fields applied.

        Only the fields exposed in the UI are overwritten; all other keys
        (alarms, recipes, batch_report, diagram, camera_status_tags, etc.)
        are preserved from the last-loaded config.
        """
        cfg = copy.deepcopy(self._config)

        # PLC — update connection + tags, keep any extra keys
        cfg.setdefault("plc", {})
        cfg["plc"]["ip_address"]      = self._plc_ip.text().strip()
        cfg["plc"]["slot"]             = self._plc_slot.value()
        cfg["plc"]["poll_interval_ms"] = self._plc_poll.value()
        cfg["plc"].setdefault("tags", {})
        cfg["plc"]["tags"]["bits"]    = list(self._bits)
        cfg["plc"]["tags"]["dints"]   = list(self._dints)
        cfg["plc"]["tags"]["strings"] = list(self._strings)

        # HMI — update only what we expose; all other keys are preserved
        cfg.setdefault("hmi", {})
        cfg["hmi"]["title"]                   = self._hmi_title.text().strip()
        cfg["hmi"]["fullscreen"]              = self._hmi_fullscreen.isChecked()
        cfg["hmi"]["poll_display_interval_ms"] = self._hmi_poll.value()
        cfg["hmi"]["camera_strip_trigger_tag"] = self._camera_trigger_tag.text().strip()
        cfg["hmi"]["theme"] = {
            "background": self._theme_bg.color(),
            "accent":     self._theme_accent.color(),
            "on_color":   self._theme_on.color(),
            "off_color":  self._theme_off.color(),
            "text":       self._theme_text.color(),
            "panel_bg":   self._theme_panel.color(),
        }

        # Photos — update what we expose, keep photo_export_limit and other keys
        cfg.setdefault("photos", {})
        cfg["photos"]["watch_directory"]    = self._photos_watch.text().strip()
        cfg["photos"]["max_photos_displayed"] = self._photos_max.value()
        cfg["photos"]["photo_export_limit"]   = self._photos_export_limit.value()
        cfg["photos"]["filename_pattern"]     = self._photos_pattern.text()

        return cfg

    def _write_backup(self) -> None:
        if not os.path.isfile(self._config_path):
            return
        backup_dir = os.path.join(os.path.dirname(self._config_path), "backups")
        os.makedirs(backup_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        dest = os.path.join(backup_dir, f"config_{ts}.json")
        try:
            shutil.copy2(self._config_path, dest)
        except Exception as exc:
            import logging
            logging.getLogger("hmi.config_editor").warning("Backup failed: %s", exc)

    def save_config(self):
        if not self._plc_ip.text().strip():
            QMessageBox.warning(self, "Validation", "PLC IP Address cannot be empty.")
            return

        self._write_backup()
        cfg = self.collect_config()
        with open(self._config_path, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
            f.write("\n")

        self._dirty = False
        self._status_label.setText("Saved.")

    def _mark_dirty(self, *_):
        self._dirty = True
        self._status_label.setText("Unsaved changes")

    def closeEvent(self, event):
        if self._dirty:
            reply = QMessageBox.question(
                self, "Unsaved Changes",
                "You have unsaved changes. Save before closing?",
                QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            )
            if reply == QMessageBox.Save:
                self.save_config()
                event.accept()
            elif reply == QMessageBox.Discard:
                event.accept()
            else:
                event.ignore()
        else:
            event.accept()

    @staticmethod
    def _normalise(entry):
        if isinstance(entry, str):
            return {"tag": entry, "label": entry.split(".")[-1]}
        entry.setdefault("label", entry["tag"].split(".")[-1])
        return entry


# Alias so existing code that imports ConfigEditor still works
ConfigEditor = ConfigEditorDialog


# ---------------------------------------------------------------------------
# Entry point (standalone via edit_config.bat)
# ---------------------------------------------------------------------------

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    dlg = ConfigEditorDialog(os.path.abspath(_DEFAULT_CONFIG_PATH))
    dlg.setWindowTitle("HMI Config Editor")
    dlg.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
