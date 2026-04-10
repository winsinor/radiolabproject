"""
Config Editor — standalone tool to edit config.json for the HMI.
Run via edit_config.bat from the project root.
"""

import json
import os
import shutil
import sys
from datetime import datetime

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QColor
from PyQt5.QtWidgets import (
    QApplication, QMainWindow, QWidget, QTabWidget,
    QVBoxLayout, QHBoxLayout, QFormLayout, QGroupBox,
    QLabel, QLineEdit, QSpinBox, QCheckBox, QPushButton,
    QListWidget, QDialog, QDialogButtonBox, QFileDialog,
    QMessageBox, QColorDialog, QSizePolicy, QStatusBar,
)

# Path to config.json relative to this file's location (one level up)
CONFIG_PATH = os.path.join(os.path.dirname(__file__), "..", "config.json")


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


def _browse_file(parent, line_edit, caption, file_filter="Images (*.png *.jpg *.bmp)"):
    path, _ = QFileDialog.getOpenFileName(parent, caption, "", file_filter)
    if path:
        line_edit.setText(path)


def _browse_dir(parent, line_edit, caption):
    path = QFileDialog.getExistingDirectory(parent, caption, "")
    if path:
        line_edit.setText(path)


def _path_row(parent, label_text, caption, is_dir=False, file_filter="Images (*.png *.jpg *.bmp)"):
    """Return (QHBoxLayout, QLineEdit) for a path field with Browse button."""
    row = QHBoxLayout()
    edit = QLineEdit()
    btn = QPushButton("Browse...")
    btn.setFixedWidth(80)
    if is_dir:
        btn.clicked.connect(lambda: _browse_dir(parent, edit, caption))
    else:
        btn.clicked.connect(lambda: _browse_file(parent, edit, caption, file_filter))
    row.addWidget(edit)
    row.addWidget(btn)
    return row, edit


def _list_section(title, fmt_fn):
    """Return (QGroupBox, QListWidget, add_btn, edit_btn, rm_btn)."""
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
            icon_on_row, self._icon_on_edit = _path_row(self, "Icon (ON state)", "Select ON icon")
            icon_off_row, self._icon_off_edit = _path_row(self, "Icon (OFF state)", "Select OFF icon")
            if data:
                self._icon_on_edit.setText(data.get("icon_on", ""))
                self._icon_off_edit.setText(data.get("icon_off", ""))
            form.addRow("Icon ON (optional)", icon_on_row)
            form.addRow("Icon OFF (optional)", icon_off_row)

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
            on = self._icon_on_edit.text().strip()
            off = self._icon_off_edit.text().strip()
            if on:
                d["icon_on"] = on
            if off:
                d["icon_off"] = off
        return d


class IndicatorEditDialog(QDialog):
    """Add / edit a diagram indicator."""

    def __init__(self, data=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Indicator" if data else "Add Indicator")
        self.setMinimumWidth(320)

        form = QFormLayout()

        self.tag_edit = QLineEdit(data.get("tag", "") if data else "")
        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 9999)
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 9999)
        self.size_spin = QSpinBox(); self.size_spin.setRange(4, 200)
        self.size_spin.setValue(30)

        if data:
            self.x_spin.setValue(data.get("x", 0))
            self.y_spin.setValue(data.get("y", 0))
            self.size_spin.setValue(data.get("size", 30))

        form.addRow("Tag *", self.tag_edit)
        form.addRow("X position", self.x_spin)
        form.addRow("Y position", self.y_spin)
        form.addRow("Size (px)", self.size_spin)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _accept(self):
        if not self.tag_edit.text().strip():
            QMessageBox.warning(self, "Required", "Tag cannot be empty.")
            return
        self.accept()

    def result_data(self):
        return {
            "tag": self.tag_edit.text().strip(),
            "x": self.x_spin.value(),
            "y": self.y_spin.value(),
            "size": self.size_spin.value(),
        }


class ButtonEditDialog(QDialog):
    """Add / edit a diagram button."""

    def __init__(self, data=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Button" if data else "Add Button")
        self.setMinimumWidth(440)

        d = data or {}
        form = QFormLayout()

        self.label_edit = QLineEdit(d.get("label", ""))
        self.write_tag_edit = QLineEdit(d.get("write_tag", ""))
        self.state_tag_edit = QLineEdit(d.get("state_tag", ""))

        self.x_spin = QSpinBox(); self.x_spin.setRange(0, 9999); self.x_spin.setValue(d.get("x", 0))
        self.y_spin = QSpinBox(); self.y_spin.setRange(0, 9999); self.y_spin.setValue(d.get("y", 0))
        self.w_spin = QSpinBox(); self.w_spin.setRange(20, 2000); self.w_spin.setValue(d.get("width", 120))
        self.h_spin = QSpinBox(); self.h_spin.setRange(20, 500); self.h_spin.setValue(d.get("height", 50))
        self.font_spin = QSpinBox(); self.font_spin.setRange(6, 72); self.font_spin.setValue(d.get("font_size", 13))
        self.bold_check = QCheckBox(); self.bold_check.setChecked(d.get("font_bold", False))

        self.color_on_btn = ColorButton(d.get("color_on", "#00e676"))
        self.color_off_btn = ColorButton(d.get("color_off", "#b71c1c"))
        self.text_color_btn = ColorButton(d.get("text_color", "#ffffff"))

        form.addRow("Label *", self.label_edit)
        form.addRow("Write Tag *", self.write_tag_edit)
        form.addRow("State Tag (optional)", self.state_tag_edit)
        form.addRow("X position", self.x_spin)
        form.addRow("Y position", self.y_spin)
        form.addRow("Width (px)", self.w_spin)
        form.addRow("Height (px)", self.h_spin)
        form.addRow("Font Size", self.font_spin)
        form.addRow("Bold", self.bold_check)
        form.addRow("Color ON", self.color_on_btn)
        form.addRow("Color OFF", self.color_off_btn)
        form.addRow("Text Color", self.text_color_btn)

        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(buttons)

    def _accept(self):
        if not self.label_edit.text().strip():
            QMessageBox.warning(self, "Required", "Label cannot be empty.")
            return
        if not self.write_tag_edit.text().strip():
            QMessageBox.warning(self, "Required", "Write Tag cannot be empty.")
            return
        self.accept()

    def result_data(self):
        d = {
            "label": self.label_edit.text().strip(),
            "write_tag": self.write_tag_edit.text().strip(),
            "x": self.x_spin.value(),
            "y": self.y_spin.value(),
            "width": self.w_spin.value(),
            "height": self.h_spin.value(),
            "font_size": self.font_spin.value(),
            "font_bold": self.bold_check.isChecked(),
            "color_on": self.color_on_btn.color(),
            "color_off": self.color_off_btn.color(),
            "text_color": self.text_color_btn.color(),
        }
        st = self.state_tag_edit.text().strip()
        if st:
            d["state_tag"] = st
        return d


# ---------------------------------------------------------------------------
# Main editor window
# ---------------------------------------------------------------------------

class ConfigEditor(QMainWindow):

    def __init__(self):
        super().__init__()
        self.setWindowTitle("HMI Config Editor")
        self.resize(700, 620)
        self._dirty = False
        self._config = {}

        # In-memory lists for the three tag types and diagram items
        self._bits = []
        self._dints = []
        self._strings = []
        self._indicators = []
        self._diagram_buttons = []

        central = QWidget()
        self.setCentralWidget(central)
        root = QVBoxLayout(central)
        root.setContentsMargins(8, 8, 8, 4)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs)

        self._tabs.addTab(self._build_plc_tab(), "PLC")
        self._tabs.addTab(self._build_hmi_tab(), "HMI Display")
        self._tabs.addTab(self._build_diagram_tab(), "Diagram")
        self._tabs.addTab(self._build_ftp_tab(), "FTP")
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
        self._plc_slot = QSpinBox(); self._plc_slot.setRange(0, 15)
        self._plc_poll = QSpinBox(); self._plc_poll.setRange(50, 60000); self._plc_poll.setSuffix(" ms")
        form.addRow("IP Address", self._plc_ip)
        form.addRow("Slot", self._plc_slot)
        form.addRow("Poll Interval", self._plc_poll)
        vbox.addWidget(conn_group)

        # Bits
        bits_box, self._bits_list, b_add, b_edit, b_rm, self._bits_refresh = \
            _list_section("Digital Bits (BOOL)", lambda d: f"{d.get('label', '')}  ({d.get('tag', '')})")
        b_add.clicked.connect(lambda: self._tag_add("bit"))
        b_edit.clicked.connect(lambda: self._tag_edit("bit"))
        b_rm.clicked.connect(lambda: self._tag_remove("bit"))
        self._bits_list.doubleClicked.connect(lambda: self._tag_edit("bit"))
        vbox.addWidget(bits_box)

        # DINTs
        dints_box, self._dints_list, d_add, d_edit, d_rm, self._dints_refresh = \
            _list_section("Integer Values (DINT)", lambda d: f"{d.get('label', '')}  ({d.get('tag', '')})")
        d_add.clicked.connect(lambda: self._tag_add("dint"))
        d_edit.clicked.connect(lambda: self._tag_edit("dint"))
        d_rm.clicked.connect(lambda: self._tag_remove("dint"))
        self._dints_list.doubleClicked.connect(lambda: self._tag_edit("dint"))
        vbox.addWidget(dints_box)

        # Strings
        strings_box, self._strings_list, s_add, s_edit, s_rm, self._strings_refresh = \
            _list_section("String Values (STRING)", lambda d: f"{d.get('label', '')}  ({d.get('tag', '')})")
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
        self._hmi_poll = QSpinBox(); self._hmi_poll.setRange(50, 60000); self._hmi_poll.setSuffix(" ms")
        form.addRow("Window Title", self._hmi_title)
        form.addRow("Fullscreen", self._hmi_fullscreen)
        form.addRow("Display Poll Interval", self._hmi_poll)
        vbox.addWidget(disp_group)

        theme_group = QGroupBox("Theme Colors")
        theme_form = QFormLayout(theme_group)
        self._theme_bg = ColorButton()
        self._theme_accent = ColorButton()
        self._theme_on = ColorButton()
        self._theme_off = ColorButton()
        self._theme_text = ColorButton()
        self._theme_panel = ColorButton()
        theme_form.addRow("Background", self._theme_bg)
        theme_form.addRow("Accent", self._theme_accent)
        theme_form.addRow("ON Color", self._theme_on)
        theme_form.addRow("OFF Color", self._theme_off)
        theme_form.addRow("Text", self._theme_text)
        theme_form.addRow("Panel Background", self._theme_panel)

        for btn in (self._theme_bg, self._theme_accent, self._theme_on,
                    self._theme_off, self._theme_text, self._theme_panel):
            btn.clicked.connect(self._mark_dirty)

        vbox.addWidget(theme_group)
        vbox.addStretch()
        return w

    def _build_diagram_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        settings_group = QGroupBox("Settings")
        form = QFormLayout(settings_group)
        self._diag_enabled = QCheckBox()
        img_row, self._diag_image = _path_row(w, "Background Image", "Select diagram image")
        form.addRow("Enabled", self._diag_enabled)
        form.addRow("Background Image", img_row)
        vbox.addWidget(settings_group)

        # Indicators
        ind_box, self._ind_list, i_add, i_edit, i_rm, self._ind_refresh = \
            _list_section("Indicators", lambda d: f"{d.get('tag', '')}  x={d.get('x',0)} y={d.get('y',0)} size={d.get('size',30)}")
        i_add.clicked.connect(self._ind_add)
        i_edit.clicked.connect(self._ind_edit)
        i_rm.clicked.connect(self._ind_remove)
        self._ind_list.doubleClicked.connect(self._ind_edit)
        vbox.addWidget(ind_box)

        # Buttons
        btn_box, self._dbtn_list, db_add, db_edit, db_rm, self._dbtn_refresh = \
            _list_section("Buttons", lambda d: f"{d.get('label', '')}  x={d.get('x',0)} y={d.get('y',0)}  write={d.get('write_tag','')}")
        db_add.clicked.connect(self._dbtn_add)
        db_edit.clicked.connect(self._dbtn_edit)
        db_rm.clicked.connect(self._dbtn_remove)
        self._dbtn_list.doubleClicked.connect(self._dbtn_edit)
        vbox.addWidget(btn_box)

        vbox.addStretch()
        return w

    def _build_ftp_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        group = QGroupBox("FTP Server")
        form = QFormLayout(group)
        self._ftp_port = QSpinBox(); self._ftp_port.setRange(1, 65535)
        root_row, self._ftp_root = _path_row(w, "FTP Root Directory", "Select FTP root folder", is_dir=True)
        self._ftp_pass_min = QSpinBox(); self._ftp_pass_min.setRange(1024, 65535)
        self._ftp_pass_max = QSpinBox(); self._ftp_pass_max.setRange(1024, 65535)
        self._ftp_max_conn = QSpinBox(); self._ftp_max_conn.setRange(1, 200)

        pass_row = QHBoxLayout()
        pass_row.addWidget(self._ftp_pass_min)
        pass_row.addWidget(QLabel("—"))
        pass_row.addWidget(self._ftp_pass_max)
        pass_row.addStretch()

        form.addRow("Port", self._ftp_port)
        form.addRow("Root Directory", root_row)
        form.addRow("Passive Ports", pass_row)
        form.addRow("Max Connections", self._ftp_max_conn)
        vbox.addWidget(group)
        vbox.addStretch()
        return w

    def _build_photos_tab(self):
        w = QWidget()
        vbox = QVBoxLayout(w)

        group = QGroupBox("Photo Settings")
        form = QFormLayout(group)
        watch_row, self._photos_watch = _path_row(w, "Watch Directory", "Select watch folder", is_dir=True)
        self._photos_max = QSpinBox(); self._photos_max.setRange(1, 10000)
        self._photos_pattern = QLineEdit()
        self._photos_pattern.setMinimumWidth(350)

        form.addRow("Watch Directory", watch_row)
        form.addRow("Max Photos Displayed", self._photos_max)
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
    # Indicator list actions
    # ------------------------------------------------------------------

    def _ind_add(self):
        dlg = IndicatorEditDialog(parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._indicators.append(dlg.result_data())
            self._ind_refresh(self._indicators)
            self._mark_dirty()

    def _ind_edit(self):
        row = self._ind_list.currentRow()
        if row < 0:
            return
        dlg = IndicatorEditDialog(data=self._indicators[row], parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._indicators[row] = dlg.result_data()
            self._ind_refresh(self._indicators)
            self._mark_dirty()

    def _ind_remove(self):
        row = self._ind_list.currentRow()
        if row < 0:
            return
        if QMessageBox.question(self, "Remove", "Remove this indicator?") == QMessageBox.Yes:
            self._indicators.pop(row)
            self._ind_refresh(self._indicators)
            self._mark_dirty()

    # ------------------------------------------------------------------
    # Diagram button list actions
    # ------------------------------------------------------------------

    def _dbtn_add(self):
        dlg = ButtonEditDialog(parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._diagram_buttons.append(dlg.result_data())
            self._dbtn_refresh(self._diagram_buttons)
            self._mark_dirty()

    def _dbtn_edit(self):
        row = self._dbtn_list.currentRow()
        if row < 0:
            return
        dlg = ButtonEditDialog(data=self._diagram_buttons[row], parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._diagram_buttons[row] = dlg.result_data()
            self._dbtn_refresh(self._diagram_buttons)
            self._mark_dirty()

    def _dbtn_remove(self):
        row = self._dbtn_list.currentRow()
        if row < 0:
            return
        if QMessageBox.question(self, "Remove", "Remove this button?") == QMessageBox.Yes:
            self._diagram_buttons.pop(row)
            self._dbtn_refresh(self._diagram_buttons)
            self._mark_dirty()

    # ------------------------------------------------------------------
    # Load / Save
    # ------------------------------------------------------------------

    def load_config(self):
        config_path = os.path.abspath(CONFIG_PATH)
        if not os.path.exists(config_path):
            QMessageBox.critical(self, "Error", f"config.json not found at:\n{config_path}")
            return

        with open(config_path, "r", encoding="utf-8") as f:
            self._config = json.load(f)

        plc = self._config.get("plc", {})
        self._plc_ip.setText(plc.get("ip_address", ""))
        self._plc_slot.setValue(plc.get("slot", 0))
        self._plc_poll.setValue(plc.get("poll_interval_ms", 500))

        tags = plc.get("tags", {})
        self._bits = [self._normalise(t) for t in tags.get("bits", [])]
        self._dints = [self._normalise(t) for t in tags.get("dints", [])]
        self._strings = [self._normalise(t) for t in tags.get("strings", [])]
        self._bits_refresh(self._bits)
        self._dints_refresh(self._dints)
        self._strings_refresh(self._strings)

        hmi = self._config.get("hmi", {})
        self._hmi_title.setText(hmi.get("title", ""))
        self._hmi_fullscreen.setChecked(hmi.get("fullscreen", True))
        self._hmi_poll.setValue(hmi.get("poll_display_interval_ms", 500))
        theme = hmi.get("theme", {})
        self._theme_bg.set_color(theme.get("background", "#1a1a2e"))
        self._theme_accent.set_color(theme.get("accent", "#00bcd4"))
        self._theme_on.set_color(theme.get("on_color", "#00e676"))
        self._theme_off.set_color(theme.get("off_color", "#b71c1c"))
        self._theme_text.set_color(theme.get("text", "#e0e0e0"))
        self._theme_panel.set_color(theme.get("panel_bg", "#0d0d1a"))

        diag = hmi.get("diagram", {})
        self._diag_enabled.setChecked(diag.get("enabled", False))
        self._diag_image.setText(diag.get("image", ""))
        self._indicators = list(diag.get("indicators", []))
        self._diagram_buttons = list(diag.get("buttons", []))
        self._ind_refresh(self._indicators)
        self._dbtn_refresh(self._diagram_buttons)

        ftp = self._config.get("ftp", {})
        self._ftp_port.setValue(ftp.get("port", 21))
        self._ftp_root.setText(ftp.get("root_directory", ""))
        passive = ftp.get("passive_ports", [60000, 60100])
        self._ftp_pass_min.setValue(passive[0] if passive else 60000)
        self._ftp_pass_max.setValue(passive[1] if len(passive) > 1 else 60100)
        self._ftp_max_conn.setValue(ftp.get("max_connections", 10))

        photos = self._config.get("photos", {})
        self._photos_watch.setText(photos.get("watch_directory", ""))
        self._photos_max.setValue(photos.get("max_photos_displayed", 200))
        self._photos_pattern.setText(photos.get("filename_pattern", ""))

        self._dirty = False
        self._status_label.setText("")

        # Connect change signals after loading so they don't fire during load
        self._connect_change_signals()

    def _connect_change_signals(self):
        for widget in (self._plc_ip, self._hmi_title, self._diag_image,
                       self._ftp_root, self._photos_watch, self._photos_pattern):
            try:
                widget.textChanged.connect(self._mark_dirty)
            except RuntimeError:
                pass
        for widget in (self._plc_slot, self._plc_poll, self._hmi_poll,
                       self._ftp_port, self._ftp_pass_min, self._ftp_pass_max,
                       self._ftp_max_conn, self._photos_max):
            try:
                widget.valueChanged.connect(self._mark_dirty)
            except RuntimeError:
                pass
        for widget in (self._hmi_fullscreen, self._diag_enabled):
            try:
                widget.stateChanged.connect(self._mark_dirty)
            except RuntimeError:
                pass

    def collect_config(self):
        cfg = dict(self._config)  # preserve any keys we don't edit

        cfg["plc"] = {
            "ip_address": self._plc_ip.text().strip(),
            "slot": self._plc_slot.value(),
            "poll_interval_ms": self._plc_poll.value(),
            "tags": {
                "bits": list(self._bits),
                "dints": list(self._dints),
                "strings": list(self._strings),
            },
        }

        # Preserve all diagram keys that the diagram editor manages
        # (text_labels, numeric_displays, multistate_indicators, etc.)
        # We only own "enabled", "image", "indicators", and "buttons" here.
        existing_diagram = dict(self._config.get("hmi", {}).get("diagram", {}))
        existing_diagram.update({
            "enabled":    self._diag_enabled.isChecked(),
            "image":      self._diag_image.text().strip(),
            "indicators": list(self._indicators),
            "buttons":    list(self._diagram_buttons),
        })

        cfg["hmi"] = {
            "fullscreen": self._hmi_fullscreen.isChecked(),
            "title": self._hmi_title.text().strip(),
            "poll_display_interval_ms": self._hmi_poll.value(),
            "theme": {
                "background": self._theme_bg.color(),
                "accent": self._theme_accent.color(),
                "on_color": self._theme_on.color(),
                "off_color": self._theme_off.color(),
                "text": self._theme_text.color(),
                "panel_bg": self._theme_panel.color(),
            },
            "diagram": existing_diagram,
        }

        cfg["ftp"] = {
            "port": self._ftp_port.value(),
            "root_directory": self._ftp_root.text().strip(),
            "passive_ports": [self._ftp_pass_min.value(), self._ftp_pass_max.value()],
            "max_connections": self._ftp_max_conn.value(),
        }

        cfg["photos"] = {
            "watch_directory": self._photos_watch.text().strip(),
            "max_photos_displayed": self._photos_max.value(),
            "filename_pattern": self._photos_pattern.text(),
        }

        return cfg

    def _write_backup(self) -> None:
        """Copy the current config.json to backups/ with a timestamp suffix."""
        config_path = os.path.abspath(CONFIG_PATH)
        if not os.path.isfile(config_path):
            return
        backup_dir = os.path.join(os.path.dirname(config_path), "backups")
        os.makedirs(backup_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        dest = os.path.join(backup_dir, f"config_{ts}.json")
        try:
            shutil.copy2(config_path, dest)
        except Exception:
            pass  # Backup failure should not block saving

    def save_config(self):
        if not self._plc_ip.text().strip():
            QMessageBox.warning(self, "Validation", "PLC IP Address cannot be empty.")
            return

        self._write_backup()

        cfg = self.collect_config()
        config_path = os.path.abspath(CONFIG_PATH)
        with open(config_path, "w", encoding="utf-8") as f:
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


# ---------------------------------------------------------------------------
# Entry point
# ---------------------------------------------------------------------------

def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = ConfigEditor()
    window.show()
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
