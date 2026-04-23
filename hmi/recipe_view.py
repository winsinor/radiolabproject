"""
RecipeViewDialog — touchscreen-friendly recipe browser and editor (12" display).

Layout:
  Currently loaded: [02]  Line 1          ● LOADED 2
  ┌──────────────────┬──────────────────────────────────────┐
  │ [00]  Bypass     │  Name:          [________________]   │
  │ [01]  Standard   │  Number:        [_______]            │
  │ [02]  Line 1     │  IV3 Program:   [_______]            │
  │ ...              │  VS1 Program:   [_______]            │
  │                  │  VS2 Program:   [_______]            │
  └──────────────────┴──────────────────────────────────────┘
  [  LOAD RECIPE  ]   [  SAVE CHANGES  ]              [Close]
"""

import logging
from typing import Any, Callable, Dict, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QAbstractSpinBox, QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QListWidget, QListWidgetItem, QMessageBox, QPushButton,
    QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

from utils.user_manager import Role, User

logger = logging.getLogger("hmi.recipe_view")


class RecipeViewDialog(QDialog):
    def __init__(
        self,
        write_callback: Callable[[str, Any], bool],
        current_user_fn: Callable[[], Optional[User]],
        recipes_cfg: Optional[dict] = None,
        parent=None,
    ):
        super().__init__(parent)
        self._write = write_callback
        self._current_user = current_user_fn

        rcfg = recipes_cfg or {}
        self._base = rcfg.get("base_tag", "Program:MainProgram.Recipes")
        self._loaded_tag = rcfg.get("loaded_tag", "Program:MainProgram.LoadedRecipe")
        self._count = int(rcfg.get("count", 50))

        self._tag_values: Dict[str, Any] = {}
        self._loaded_index: int = -1
        self._selected_index: int = 0
        self._dirty: bool = False  # True while user has unsaved edits in the form

        self.setWindowTitle("Recipes")
        self.setModal(True)
        self.setMinimumSize(720, 520)

        # ---- Status row ----
        self._loaded_label = QLabel("Currently loaded: —")
        self._loaded_label.setStyleSheet("font-size: 13px;")

        self._loaded_indicator = QLabel("● —")
        self._loaded_indicator.setStyleSheet(
            "font-size: 13px; font-weight: bold; color: #9e9e9e;"
        )

        status_row = QHBoxLayout()
        status_row.addWidget(self._loaded_label, 1)
        status_row.addWidget(self._loaded_indicator)

        # ---- Left: recipe list ----
        self._list = QListWidget()
        self._list.setMinimumWidth(220)
        self._list.setStyleSheet(
            "QListWidget::item { min-height: 52px; font-size: 14px;"
            " padding-left: 8px; }"
            "QListWidget::item:selected { background: #01579b; color: #e3f2fd; }"
        )
        for i in range(self._count):
            self._list.addItem(QListWidgetItem(self._item_text(i, "")))
        self._list.setCurrentRow(0)
        self._list.currentRowChanged.connect(self._on_select)

        # ---- Right: detail form ----
        form_widget = QWidget()
        form = QFormLayout(form_widget)
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        form.setSpacing(10)
        form.setContentsMargins(14, 10, 14, 10)

        def _spin(lo=0, hi=9999) -> QSpinBox:
            s = QSpinBox()
            s.setRange(lo, hi)
            s.setMinimumHeight(48)
            return s

        self._name_edit = QLineEdit()
        self._name_edit.setMinimumHeight(48)
        self._name_edit.setPlaceholderText("Recipe name")

        self._number_spin = _spin()
        self._iv3_spin    = _spin()
        self._vs1_spin    = _spin()
        self._vs2_spin    = _spin()

        for sp in (self._number_spin, self._iv3_spin, self._vs1_spin, self._vs2_spin):
            sp.valueChanged.connect(self._mark_dirty)

        form.addRow("Name:",         self._name_edit)
        form.addRow("Number:",       self._number_spin)
        form.addRow("IV3 Program:",  self._iv3_spin)
        form.addRow("VS1 Program:",  self._vs1_spin)
        form.addRow("VS2 Program:",  self._vs2_spin)

        # ---- Splitter ----
        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(self._list)
        splitter.addWidget(form_widget)
        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setSizes([220, 500])

        # ---- Bottom action bar ----
        self._load_btn = QPushButton("LOAD RECIPE")
        self._load_btn.setMinimumHeight(56)
        self._load_btn.setStyleSheet(
            "background: #01579b; color: #e3f2fd; font-weight: bold;"
            " font-size: 15px; border-color: #0277bd;"
        )
        self._load_btn.setToolTip(
            "Write LoadedRecipe index to PLC (Supervisor+ required)"
        )
        self._load_btn.clicked.connect(self._load_recipe)

        self._save_btn = QPushButton("SAVE CHANGES")
        self._save_btn.setMinimumHeight(56)
        self._save_btn.setStyleSheet(
            "background: #1b5e20; color: #a5d6a7; font-weight: bold;"
            " font-size: 15px; border-color: #388e3c;"
        )
        self._save_btn.setToolTip(
            "Write edited fields to PLC recipe array (Mechanic+ required)"
        )
        self._save_btn.clicked.connect(self._save_changes)

        close_btn = QPushButton("Close")
        close_btn.setMinimumHeight(56)
        close_btn.clicked.connect(self.accept)

        action_row = QHBoxLayout()
        action_row.addWidget(self._load_btn)
        action_row.addSpacing(8)
        action_row.addWidget(self._save_btn)
        action_row.addStretch()
        action_row.addWidget(close_btn)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.addLayout(status_row)
        layout.addWidget(splitter, 1)
        layout.addLayout(action_row)

        self._install_keyboard_triggers()

    # ------------------------------------------------------------------
    # Public — called from MainWindow.on_tags_updated
    # ------------------------------------------------------------------

    def update_tags(self, tag_values: Dict[str, Any]) -> None:
        self._tag_values = tag_values

        loaded = tag_values.get(self._loaded_tag)
        if loaded is not None:
            try:
                idx = int(loaded)
            except (ValueError, TypeError):
                idx = -1
            if idx != self._loaded_index:
                self._loaded_index = idx
                self._refresh_loaded_label()

        for i in range(self._count):
            name = str(tag_values.get(f"{self._base}[{i}].Name", "") or "")
            item = self._list.item(i)
            if item is not None:
                item.setText(self._item_text(i, name))

        # Only repopulate the form when the user is not actively editing it.
        # If _dirty is set, the user has typed something since the last
        # _populate_form call; overwriting would discard their input.
        if not self._dirty:
            self._populate_form(self._selected_index)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    @staticmethod
    def _item_text(index: int, name: str) -> str:
        label = name.strip() if name.strip() else f"Recipe {index}"
        return f"[{index:02d}]  {label}"

    def _refresh_loaded_label(self) -> None:
        idx = self._loaded_index
        if 0 <= idx < self._count:
            name = str(self._tag_values.get(f"{self._base}[{idx}].Name", "") or "")
            disp = name.strip() if name.strip() else f"Recipe {idx}"
            self._loaded_label.setText(f"Currently loaded: [{idx:02d}]  {disp}")
            self._loaded_indicator.setText(f"● LOADED {idx}")
            self._loaded_indicator.setStyleSheet(
                "font-size: 13px; font-weight: bold; color: #ffd54f;"
            )
        else:
            self._loaded_label.setText("Currently loaded: —")
            self._loaded_indicator.setText("● —")
            self._loaded_indicator.setStyleSheet(
                "font-size: 13px; font-weight: bold; color: #9e9e9e;"
            )

    def _mark_dirty(self) -> None:
        self._dirty = True

    def _install_keyboard_triggers(self) -> None:
        """Make every form field open a touch keyboard on tap instead of
        accepting native text input (which doesn't exist on a touchscreen HMI)."""
        from hmi.virtual_keyboard import NumPadDialog, VirtualKeyboardDialog

        self._name_edit.setReadOnly(True)
        self._name_edit.setCursor(Qt.PointingHandCursor)

        def _name_press(e):
            dlg = VirtualKeyboardDialog("Name", self._name_edit.text(), parent=self)
            if dlg.exec_() == QDialog.Accepted and dlg.result_value() is not None:
                self._name_edit.setText(dlg.result_value())
                self._mark_dirty()

        self._name_edit.mousePressEvent = _name_press

        for spin, label in [
            (self._number_spin, "Number"),
            (self._iv3_spin,    "IV3 Program"),
            (self._vs1_spin,    "VS1 Program"),
            (self._vs2_spin,    "VS2 Program"),
        ]:
            spin.setReadOnly(True)
            spin.setButtonSymbols(QAbstractSpinBox.NoButtons)
            spin.setCursor(Qt.PointingHandCursor)

            def _make_spin_handler(s=spin, l=label):
                def handler(e):
                    dlg = NumPadDialog(l, s.value(), parent=self)
                    if dlg.exec_() == QDialog.Accepted and dlg.result_value() is not None:
                        s.setValue(dlg.result_value())
                        # also triggers valueChanged → _mark_dirty
                return handler

            spin.mousePressEvent = _make_spin_handler()

    def _on_select(self, row: int) -> None:
        if row < 0:
            return
        self._selected_index = row
        self._dirty = False  # navigating to a new row discards unsaved edits
        self._populate_form(row)

    def _populate_form(self, idx: int) -> None:
        if not self._tag_values:
            return
        b = self._base
        name   = str(self._tag_values.get(f"{b}[{idx}].Name",        "") or "")
        number = int(self._tag_values.get(f"{b}[{idx}].Number",       0) or 0)
        iv3    = int(self._tag_values.get(f"{b}[{idx}].IV3_Program",  0) or 0)
        vs1    = int(self._tag_values.get(f"{b}[{idx}].VS1_Program",  0) or 0)
        vs2    = int(self._tag_values.get(f"{b}[{idx}].VS2_Program",  0) or 0)

        for widget in (self._name_edit, self._number_spin,
                       self._iv3_spin, self._vs1_spin, self._vs2_spin):
            widget.blockSignals(True)

        self._name_edit.setText(name)
        self._number_spin.setValue(number)
        self._iv3_spin.setValue(iv3)
        self._vs1_spin.setValue(vs1)
        self._vs2_spin.setValue(vs2)

        for widget in (self._name_edit, self._number_spin,
                       self._iv3_spin, self._vs1_spin, self._vs2_spin):
            widget.blockSignals(False)

    def _load_recipe(self) -> None:
        user = self._current_user()
        if user is None or user.role < Role.SUPERVISOR:
            QMessageBox.warning(
                self, "Access Denied",
                "Loading a recipe requires Supervisor access or higher.",
            )
            return
        idx = self._selected_index
        ok = self._write(self._loaded_tag, idx)
        if ok:
            QMessageBox.information(
                self, "Recipe Loaded",
                f"Recipe {idx} written to PLC.\n"
                "The PLC will activate it on the next scan.",
            )
        else:
            QMessageBox.warning(
                self, "Write Failed",
                "Could not write to PLC.\nCheck PLC connection.",
            )

    def _save_changes(self) -> None:
        user = self._current_user()
        if user is None or user.role < Role.MECHANIC:
            QMessageBox.warning(
                self, "Access Denied",
                "Saving recipe changes requires Mechanic access or higher.",
            )
            return
        idx = self._selected_index
        b = self._base
        writes = [
            (f"{b}[{idx}].Name",       self._name_edit.text()),
            (f"{b}[{idx}].Number",      self._number_spin.value()),
            (f"{b}[{idx}].IV3_Program", self._iv3_spin.value()),
            (f"{b}[{idx}].VS1_Program", self._vs1_spin.value()),
            (f"{b}[{idx}].VS2_Program", self._vs2_spin.value()),
        ]
        failed = [tag for tag, val in writes if not self._write(tag, val)]
        if failed:
            QMessageBox.warning(
                self, "Write Failed",
                "Some writes failed:\n" + "\n".join(failed)
                + "\n\nCheck PLC connection.",
            )
        else:
            self._dirty = False
            QMessageBox.information(
                self, "Recipe Saved",
                f"Recipe {idx} updated in PLC.",
            )
