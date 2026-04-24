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
    QLabel, QLineEdit, QSpinBox, QDoubleSpinBox, QCheckBox, QPushButton,
    QListWidget, QMessageBox, QColorDialog, QSizePolicy,
    QRadioButton, QScrollArea, QTextEdit,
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


def _scrolled(widget):
    """Wrap a widget in a QScrollArea and return the scroll area."""
    scroll = QScrollArea()
    scroll.setWidgetResizable(True)
    scroll.setWidget(widget)
    return scroll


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


class BatchRowDialog(QDialog):
    """Add / edit a single batch report row (tag | formula | static)."""

    def __init__(self, data=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Row" if data else "Add Row")
        self.setMinimumWidth(480)
        main = QVBoxLayout(self)

        lf = QFormLayout()
        self._label = QLineEdit(data.get("label", "") if data else "")
        lf.addRow("Label *", self._label)
        main.addLayout(lf)

        type_row = QHBoxLayout()
        type_row.addWidget(QLabel("Type:"))
        self._r_tag     = QRadioButton("PLC Tag")
        self._r_formula = QRadioButton("Formula")
        self._r_static  = QRadioButton("Static Text")
        for r in (self._r_tag, self._r_formula, self._r_static):
            type_row.addWidget(r)
        type_row.addStretch()
        main.addLayout(type_row)

        self._tag_grp = QGroupBox("PLC Tag")
        tf = QFormLayout(self._tag_grp)
        self._tag_edit = QLineEdit()
        self._tag_edit.setPlaceholderText("e.g. Program:MainProgram.Total_Inspected")
        tf.addRow("Tag", self._tag_edit)
        main.addWidget(self._tag_grp)

        self._formula_grp = QGroupBox("Formula")
        ff = QFormLayout(self._formula_grp)
        self._formula_edit = QLineEdit()
        self._formula_edit.setPlaceholderText("e.g. round(defects/inspected*100,2) if inspected else 0")
        self._vars_edit = QTextEdit()
        self._vars_edit.setFixedHeight(70)
        self._vars_edit.setPlaceholderText("defects = Program:MainProgram.Defects\ninspected = Program:MainProgram.Inspected")
        self._format_edit = QLineEdit()
        self._format_edit.setPlaceholderText(".2f  (optional)")
        ff.addRow("Formula",   self._formula_edit)
        ff.addRow("Variables", self._vars_edit)
        ff.addRow("Format",    self._format_edit)
        main.addWidget(self._formula_grp)

        self._static_grp = QGroupBox("Static Text")
        sf = QFormLayout(self._static_grp)
        self._static_edit = QLineEdit()
        self._static_edit.setPlaceholderText("Default text or blank")
        sf.addRow("Value", self._static_edit)
        main.addWidget(self._static_grp)

        for r in (self._r_tag, self._r_formula, self._r_static):
            r.toggled.connect(self._sync_visibility)

        if data:
            self._label.setText(data.get("label", ""))
            if "formula" in data:
                self._r_formula.setChecked(True)
                self._formula_edit.setText(data.get("formula", ""))
                self._format_edit.setText(data.get("format", ""))
                self._vars_edit.setPlainText(
                    "\n".join(f"{k} = {v}" for k, v in data.get("vars", {}).items()))
            elif "static" in data:
                self._r_static.setChecked(True)
                self._static_edit.setText(str(data.get("static", "")))
            else:
                self._r_tag.setChecked(True)
                self._tag_edit.setText(data.get("tag", ""))
        else:
            self._r_tag.setChecked(True)
        self._sync_visibility()

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)
        main.addWidget(btns)

    def _sync_visibility(self):
        self._tag_grp.setVisible(self._r_tag.isChecked())
        self._formula_grp.setVisible(self._r_formula.isChecked())
        self._static_grp.setVisible(self._r_static.isChecked())

    def _accept(self):
        if not self._label.text().strip():
            QMessageBox.warning(self, "Required", "Label cannot be empty.")
            return
        self.accept()

    def result_data(self):
        d = {"label": self._label.text().strip()}
        if self._r_formula.isChecked():
            d["formula"] = self._formula_edit.text().strip()
            fmt = self._format_edit.text().strip()
            if fmt:
                d["format"] = fmt
            vars_dict = {}
            for line in self._vars_edit.toPlainText().splitlines():
                if "=" in line:
                    k, _, v = line.partition("=")
                    k, v = k.strip(), v.strip()
                    if k and v:
                        vars_dict[k] = v
            if vars_dict:
                d["vars"] = vars_dict
        elif self._r_static.isChecked():
            d["static"] = self._static_edit.text().strip()
        else:
            d["tag"] = self._tag_edit.text().strip()
        return d


class FolderCleanupDialog(QDialog):
    """Add / edit a per-folder photo cleanup config."""

    def __init__(self, data=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edit Folder" if data else "Add Folder")
        self.setMinimumWidth(380)
        form = QFormLayout()

        self._name = QLineEdit(data.get("_folder_name", "") if data else "")
        self._name.setPlaceholderText("Subfolder name, e.g.  cam1  or  IV3")
        self._enabled = QCheckBox()
        self._enabled.setChecked(data.get("enabled", True) if data else True)

        self._target = QSpinBox(); self._target.setRange(1, 1_000_000)
        self._upper  = QSpinBox(); self._upper.setRange(1, 1_000_000)
        self._lower  = QSpinBox(); self._lower.setRange(1, 1_000_000)
        self._target.setValue(data.get("target", 500) if data else 500)
        self._upper.setValue(data.get("upper",  550) if data else 550)
        self._lower.setValue(data.get("lower",  450) if data else 450)

        self._max_age = QDoubleSpinBox()
        self._max_age.setRange(0.0, 8760.0)
        self._max_age.setDecimals(1)
        self._max_age.setSuffix(" h")
        self._max_age.setSpecialValueText("Disabled")
        self._max_age.setValue(data.get("max_age_hours", 24.0) if data else 24.0)

        self._max_del = QSpinBox(); self._max_del.setRange(1, 100_000)
        self._max_del.setValue(data.get("max_delete_per_cycle", 200) if data else 200)

        form.addRow("Folder Name *",        self._name)
        form.addRow("Enabled",              self._enabled)
        form.addRow("Target Count",         self._target)
        form.addRow("Upper Limit (trigger)", self._upper)
        form.addRow("Lower Limit (delete to)", self._lower)
        form.addRow("Max Age",              self._max_age)
        form.addRow("Max Delete / Cycle",   self._max_del)

        note = QLabel("Folder name is relative to the photo watch directory.")
        note.setWordWrap(True)

        btns = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        btns.accepted.connect(self._accept)
        btns.rejected.connect(self.reject)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(note)
        lay.addWidget(btns)

    def _accept(self):
        if not self._name.text().strip():
            QMessageBox.warning(self, "Required", "Folder name cannot be empty.")
            return
        self.accept()

    def result_data(self):
        return {
            "_folder_name":       self._name.text().strip(),
            "enabled":            self._enabled.isChecked(),
            "target":             self._target.value(),
            "upper":              self._upper.value(),
            "lower":              self._lower.value(),
            "max_age_hours":      self._max_age.value(),
            "max_delete_per_cycle": self._max_del.value(),
        }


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
        self.setMinimumSize(760, 660)
        self._dirty = False
        self._config = {}

        self._bits: list = []
        self._dints: list = []
        self._strings: list = []
        self._batch_rows: list = []
        self._cleanup_folders: list = []

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 4)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs)

        self._tabs.addTab(self._build_plc_tab(),     "PLC")
        self._tabs.addTab(self._build_hmi_tab(),     "HMI Display")
        self._tabs.addTab(self._build_photos_tab(),  "Photos")
        self._tabs.addTab(self._build_camera_tab(),  "Camera & Batch")
        self._tabs.addTab(self._build_cleanup_tab(), "Cleanup")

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
        inner = QWidget()
        vbox = QVBoxLayout(inner)

        disp_group = QGroupBox("Display")
        form = QFormLayout(disp_group)
        self._hmi_title = QLineEdit()
        self._hmi_fullscreen = QCheckBox()
        self._hmi_poll = QSpinBox()
        self._hmi_poll.setRange(50, 60000)
        self._hmi_poll.setSuffix(" ms")
        form.addRow("Window Title", self._hmi_title)
        form.addRow("Fullscreen", self._hmi_fullscreen)
        form.addRow("Display Poll Interval", self._hmi_poll)
        vbox.addWidget(disp_group)

        theme_group = QGroupBox("Theme Colors")
        theme_form = QFormLayout(theme_group)
        self._theme_bg     = ColorButton()
        self._theme_accent = ColorButton()
        self._theme_on     = ColorButton()
        self._theme_off    = ColorButton()
        self._theme_text   = ColorButton()
        self._theme_panel  = ColorButton()
        theme_form.addRow("Background",       self._theme_bg)
        theme_form.addRow("Accent",           self._theme_accent)
        theme_form.addRow("ON Color",         self._theme_on)
        theme_form.addRow("OFF Color",        self._theme_off)
        theme_form.addRow("Text",             self._theme_text)
        theme_form.addRow("Panel Background", self._theme_panel)
        for btn in (self._theme_bg, self._theme_accent, self._theme_on,
                    self._theme_off, self._theme_text, self._theme_panel):
            btn.clicked.connect(self._mark_dirty)
        vbox.addWidget(theme_group)

        sys_group = QGroupBox("System Tags")
        sys_form = QFormLayout(sys_group)
        self._bypass_write_tag = QLineEdit()
        self._bypass_write_tag.setPlaceholderText("e.g. Program:MainProgram.BypassWrite")
        self._bypass_state_tag = QLineEdit()
        self._bypass_state_tag.setPlaceholderText("e.g. Program:MainProgram.BypassState")
        self._admin_pin_tag = QLineEdit()
        self._admin_pin_tag.setPlaceholderText("e.g. Program:MainProgram.AdminPIN  (or leave blank)")
        sys_form.addRow("Bypass Write Tag", self._bypass_write_tag)
        sys_form.addRow("Bypass State Tag", self._bypass_state_tag)
        sys_form.addRow("Admin PIN Tag",    self._admin_pin_tag)
        vbox.addWidget(sys_group)

        alarms_group = QGroupBox("Alarms")
        alarms_form = QFormLayout(alarms_group)
        self._alarms_enabled  = QCheckBox()
        self._alarms_bit_tag  = QLineEdit()
        self._alarms_bit_tag.setPlaceholderText("e.g. Program:MainProgram.Alarm")
        self._alarms_desc_tag = QLineEdit()
        self._alarms_desc_tag.setPlaceholderText("e.g. Program:MainProgram.AlarmDescription")
        self._alarms_count    = QSpinBox(); self._alarms_count.setRange(1, 500)
        alarms_form.addRow("Enabled",          self._alarms_enabled)
        alarms_form.addRow("Alarm Bit Tag",    self._alarms_bit_tag)
        alarms_form.addRow("Description Tag",  self._alarms_desc_tag)
        alarms_form.addRow("Alarm Count",      self._alarms_count)
        vbox.addWidget(alarms_group)

        rec_group = QGroupBox("Recipes")
        rec_form = QFormLayout(rec_group)
        self._recipes_enabled    = QCheckBox()
        self._recipes_base_tag   = QLineEdit()
        self._recipes_base_tag.setPlaceholderText("e.g. Program:MainProgram.Recipes")
        self._recipes_loaded_tag = QLineEdit()
        self._recipes_loaded_tag.setPlaceholderText("e.g. Program:MainProgram.LoadedRecipe")
        self._recipes_count      = QSpinBox(); self._recipes_count.setRange(1, 500)
        rec_form.addRow("Enabled",       self._recipes_enabled)
        rec_form.addRow("Base Tag",      self._recipes_base_tag)
        rec_form.addRow("Loaded Tag",    self._recipes_loaded_tag)
        rec_form.addRow("Recipe Count",  self._recipes_count)
        vbox.addWidget(rec_group)

        vbox.addStretch()
        return _scrolled(inner)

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

    def _build_camera_tab(self):
        inner = QWidget()
        vbox = QVBoxLayout(inner)

        cam_group = QGroupBox("Camera Strip")
        cam_form = QFormLayout(cam_group)
        self._camera_trigger_tag = QLineEdit()
        self._camera_trigger_tag.setPlaceholderText("e.g. Program:MainProgram.UpdateCameraStrip")
        self._camera_iv3_tag = QLineEdit()
        self._camera_iv3_tag.setPlaceholderText("e.g. Program:MainProgram.IV3_status_tag")
        self._camera_vs1_tag = QLineEdit()
        self._camera_vs1_tag.setPlaceholderText("e.g. Program:MainProgram.VS1_status_tag")
        self._camera_vs2_tag = QLineEdit()
        self._camera_vs2_tag.setPlaceholderText("e.g. Program:MainProgram.VS2_status_tag")
        cam_form.addRow("Strip Trigger Tag", self._camera_trigger_tag)
        cam_form.addRow("IV3 Status Tag",    self._camera_iv3_tag)
        cam_form.addRow("VS1 Status Tag",    self._camera_vs1_tag)
        cam_form.addRow("VS2 Status Tag",    self._camera_vs2_tag)
        vbox.addWidget(cam_group)

        batch_group = QGroupBox("Batch Report")
        batch_vbox = QVBoxLayout(batch_group)
        batch_form = QFormLayout()
        batch_dir_row, self._batch_output_dir = _path_row(inner, "Select output folder", is_dir=True)
        self._batch_trigger_tag = QLineEdit()
        self._batch_trigger_tag.setPlaceholderText("e.g. Program:MainProgram.batch_report_trigger")
        batch_form.addRow("Output Directory", batch_dir_row)
        batch_form.addRow("Trigger Tag",      self._batch_trigger_tag)
        batch_vbox.addLayout(batch_form)
        rows_box, self._batch_rows_list, br_add, br_edit, br_rm, self._batch_rows_refresh = \
            _list_section("Report Rows", self._fmt_batch_row)
        br_add.clicked.connect(self._batch_row_add)
        br_edit.clicked.connect(self._batch_row_edit)
        br_rm.clicked.connect(self._batch_row_remove)
        self._batch_rows_list.doubleClicked.connect(self._batch_row_edit)
        batch_vbox.addWidget(rows_box)
        vbox.addWidget(batch_group)

        vbox.addStretch()
        return _scrolled(inner)

    def _build_cleanup_tab(self):
        inner = QWidget()
        vbox = QVBoxLayout(inner)

        cfg_group = QGroupBox("Photo Cleanup")
        cfg_form = QFormLayout(cfg_group)
        self._cleanup_enabled  = QCheckBox()
        self._cleanup_interval = QSpinBox(); self._cleanup_interval.setRange(5, 3600); self._cleanup_interval.setSuffix(" s")
        self._cleanup_min_age  = QDoubleSpinBox(); self._cleanup_min_age.setRange(1.0, 60.0); self._cleanup_min_age.setDecimals(1); self._cleanup_min_age.setSuffix(" s")
        cfg_form.addRow("Enabled",                self._cleanup_enabled)
        cfg_form.addRow("Cleanup Interval",        self._cleanup_interval)
        cfg_form.addRow("Min File Age (FTP safe)", self._cleanup_min_age)
        vbox.addWidget(cfg_group)

        folders_box, self._cleanup_list, cf_add, cf_edit, cf_rm, self._cleanup_refresh = \
            _list_section("Camera Folders", self._fmt_cleanup_folder)
        cf_add.clicked.connect(self._cleanup_folder_add)
        cf_edit.clicked.connect(self._cleanup_folder_edit)
        cf_rm.clicked.connect(self._cleanup_folder_remove)
        self._cleanup_list.doubleClicked.connect(self._cleanup_folder_edit)
        vbox.addWidget(folders_box)

        vbox.addStretch()
        return _scrolled(inner)

    # ------------------------------------------------------------------
    # Batch row actions
    # ------------------------------------------------------------------

    @staticmethod
    def _fmt_batch_row(d):
        label = d.get("label", "")
        if "formula" in d:
            return f"{label}  [formula]"
        if "static" in d:
            return f"{label}  [static]"
        return f"{label}  ({d.get('tag', '')})"

    def _batch_row_add(self):
        dlg = BatchRowDialog(parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._batch_rows.append(dlg.result_data())
            self._batch_rows_refresh(self._batch_rows)
            self._mark_dirty()

    def _batch_row_edit(self):
        row = self._batch_rows_list.currentRow()
        if row < 0:
            return
        dlg = BatchRowDialog(data=self._batch_rows[row], parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._batch_rows[row] = dlg.result_data()
            self._batch_rows_refresh(self._batch_rows)
            self._mark_dirty()

    def _batch_row_remove(self):
        row = self._batch_rows_list.currentRow()
        if row < 0:
            return
        if QMessageBox.question(self, "Remove", "Remove this report row?") == QMessageBox.Yes:
            self._batch_rows.pop(row)
            self._batch_rows_refresh(self._batch_rows)
            self._mark_dirty()

    # ------------------------------------------------------------------
    # Cleanup folder actions
    # ------------------------------------------------------------------

    @staticmethod
    def _fmt_cleanup_folder(d):
        name = d.get("_folder_name", "?")
        upper = d.get("upper", "?")
        lower = d.get("lower", "?")
        age = d.get("max_age_hours", 0)
        age_str = f"{age}h" if age else "no age limit"
        suffix = "" if d.get("enabled", True) else "  [disabled]"
        return f"{name}  — trigger>{upper}, delete to {lower}, {age_str}{suffix}"

    def _cleanup_folder_add(self):
        dlg = FolderCleanupDialog(parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._cleanup_folders.append(dlg.result_data())
            self._cleanup_refresh(self._cleanup_folders)
            self._mark_dirty()

    def _cleanup_folder_edit(self):
        row = self._cleanup_list.currentRow()
        if row < 0:
            return
        dlg = FolderCleanupDialog(data=self._cleanup_folders[row], parent=self)
        if dlg.exec_() == QDialog.Accepted:
            self._cleanup_folders[row] = dlg.result_data()
            self._cleanup_refresh(self._cleanup_folders)
            self._mark_dirty()

    def _cleanup_folder_remove(self):
        row = self._cleanup_list.currentRow()
        if row < 0:
            return
        if QMessageBox.question(self, "Remove", "Remove this folder config?") == QMessageBox.Yes:
            self._cleanup_folders.pop(row)
            self._cleanup_refresh(self._cleanup_folders)
            self._mark_dirty()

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
        self._bypass_write_tag.setText(hmi.get("bypass_write_tag", ""))
        self._bypass_state_tag.setText(hmi.get("bypass_state_tag", ""))
        self._admin_pin_tag.setText(hmi.get("admin_pin_tag", ""))

        alarms = hmi.get("alarms", {})
        self._alarms_enabled.setChecked(alarms.get("enabled", True))
        self._alarms_bit_tag.setText(alarms.get("bit_tag", ""))
        self._alarms_desc_tag.setText(alarms.get("description_tag", ""))
        self._alarms_count.setValue(int(alarms.get("count", 50)))

        recipes = hmi.get("recipes", {})
        self._recipes_enabled.setChecked(recipes.get("enabled", True))
        self._recipes_base_tag.setText(recipes.get("base_tag", ""))
        self._recipes_loaded_tag.setText(recipes.get("loaded_tag", ""))
        self._recipes_count.setValue(int(recipes.get("count", 50)))

        theme = hmi.get("theme", {})
        self._theme_bg.set_color(theme.get("background", "#1a1a2e"))
        self._theme_accent.set_color(theme.get("accent", "#00bcd4"))
        self._theme_on.set_color(theme.get("on_color", "#00e676"))
        self._theme_off.set_color(theme.get("off_color", "#b71c1c"))
        self._theme_text.set_color(theme.get("text", "#e0e0e0"))
        self._theme_panel.set_color(theme.get("panel_bg", "#0d0d1a"))

        self._camera_trigger_tag.setText(hmi.get("camera_strip_trigger_tag", ""))
        cam_status = hmi.get("camera_status_tags", {})
        self._camera_iv3_tag.setText(cam_status.get("IV3", ""))
        self._camera_vs1_tag.setText(cam_status.get("VS1", ""))
        self._camera_vs2_tag.setText(cam_status.get("VS2", ""))

        batch = hmi.get("batch_report", {})
        self._batch_output_dir.setText(batch.get("output_directory", "C:\\MachineReports"))
        self._batch_trigger_tag.setText(batch.get("trigger_tag", ""))
        self._batch_rows = list(batch.get("rows", []))
        self._batch_rows_refresh(self._batch_rows)

        photos = self._config.get("photos", {})
        self._photos_watch.setText(photos.get("watch_directory", ""))
        self._photos_max.setValue(photos.get("max_photos_displayed", 200))
        self._photos_export_limit.setValue(photos.get("photo_export_limit", 1000))
        self._photos_pattern.setText(photos.get("filename_pattern", ""))

        cleanup = self._config.get("photo_cleanup", {})
        self._cleanup_enabled.setChecked(cleanup.get("enabled", False))
        self._cleanup_interval.setValue(int(cleanup.get("interval_seconds", 15)))
        self._cleanup_min_age.setValue(float(cleanup.get("min_age_seconds", 4.0)))
        self._cleanup_folders = [
            {"_folder_name": name, **cfg}
            for name, cfg in cleanup.get("folders", {}).items()
        ]
        self._cleanup_refresh(self._cleanup_folders)

        self._dirty = False
        self._status_label.setText("")
        self._connect_change_signals()

    def _connect_change_signals(self):
        text_edits = (
            self._plc_ip, self._hmi_title, self._photos_pattern,
            self._bypass_write_tag, self._bypass_state_tag, self._admin_pin_tag,
            self._alarms_bit_tag, self._alarms_desc_tag,
            self._recipes_base_tag, self._recipes_loaded_tag,
            self._camera_trigger_tag,
            self._camera_iv3_tag, self._camera_vs1_tag, self._camera_vs2_tag,
            self._batch_output_dir, self._batch_trigger_tag,
            self._photos_watch,
        )
        for w in text_edits:
            try:
                w.textChanged.connect(self._mark_dirty)
            except RuntimeError:
                pass
        spin_boxes = (
            self._plc_slot, self._plc_poll, self._hmi_poll,
            self._photos_max, self._photos_export_limit,
            self._alarms_count, self._recipes_count,
            self._cleanup_interval,
        )
        for w in spin_boxes:
            try:
                w.valueChanged.connect(self._mark_dirty)
            except RuntimeError:
                pass
        try:
            self._cleanup_min_age.valueChanged.connect(self._mark_dirty)
        except RuntimeError:
            pass
        for w in (self._hmi_fullscreen, self._alarms_enabled,
                  self._recipes_enabled, self._cleanup_enabled):
            try:
                w.stateChanged.connect(self._mark_dirty)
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

        # HMI
        cfg.setdefault("hmi", {})
        cfg["hmi"]["title"]                    = self._hmi_title.text().strip()
        cfg["hmi"]["fullscreen"]               = self._hmi_fullscreen.isChecked()
        cfg["hmi"]["poll_display_interval_ms"] = self._hmi_poll.value()
        cfg["hmi"]["bypass_write_tag"]         = self._bypass_write_tag.text().strip()
        cfg["hmi"]["bypass_state_tag"]         = self._bypass_state_tag.text().strip()
        cfg["hmi"]["admin_pin_tag"]            = self._admin_pin_tag.text().strip()
        cfg["hmi"]["camera_strip_trigger_tag"] = self._camera_trigger_tag.text().strip()
        cfg["hmi"]["camera_status_tags"] = {
            "IV3": self._camera_iv3_tag.text().strip(),
            "VS1": self._camera_vs1_tag.text().strip(),
            "VS2": self._camera_vs2_tag.text().strip(),
        }
        cfg["hmi"]["theme"] = {
            "background": self._theme_bg.color(),
            "accent":     self._theme_accent.color(),
            "on_color":   self._theme_on.color(),
            "off_color":  self._theme_off.color(),
            "text":       self._theme_text.color(),
            "panel_bg":   self._theme_panel.color(),
        }
        cfg["hmi"].setdefault("alarms", {})
        cfg["hmi"]["alarms"]["enabled"]         = self._alarms_enabled.isChecked()
        cfg["hmi"]["alarms"]["bit_tag"]         = self._alarms_bit_tag.text().strip()
        cfg["hmi"]["alarms"]["description_tag"] = self._alarms_desc_tag.text().strip()
        cfg["hmi"]["alarms"]["count"]           = self._alarms_count.value()
        cfg["hmi"].setdefault("recipes", {})
        cfg["hmi"]["recipes"]["enabled"]     = self._recipes_enabled.isChecked()
        cfg["hmi"]["recipes"]["base_tag"]    = self._recipes_base_tag.text().strip()
        cfg["hmi"]["recipes"]["loaded_tag"]  = self._recipes_loaded_tag.text().strip()
        cfg["hmi"]["recipes"]["count"]       = self._recipes_count.value()
        cfg["hmi"].setdefault("batch_report", {})
        cfg["hmi"]["batch_report"]["output_directory"] = self._batch_output_dir.text().strip()
        cfg["hmi"]["batch_report"]["trigger_tag"]      = self._batch_trigger_tag.text().strip()
        cfg["hmi"]["batch_report"]["rows"]             = list(self._batch_rows)

        # Photos
        cfg.setdefault("photos", {})
        cfg["photos"]["watch_directory"]      = self._photos_watch.text().strip()
        cfg["photos"]["max_photos_displayed"] = self._photos_max.value()
        cfg["photos"]["photo_export_limit"]   = self._photos_export_limit.value()
        cfg["photos"]["filename_pattern"]     = self._photos_pattern.text()

        # Cleanup
        cfg["photo_cleanup"] = {
            "enabled":          self._cleanup_enabled.isChecked(),
            "interval_seconds": self._cleanup_interval.value(),
            "min_age_seconds":  self._cleanup_min_age.value(),
            "folders": {
                d["_folder_name"]: {k: v for k, v in d.items() if k != "_folder_name"}
                for d in self._cleanup_folders
            },
        }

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
