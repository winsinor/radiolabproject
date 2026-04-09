"""
PLCPanel — QWidget that displays live PLC tag values and provides write controls.

Accepts normalised tag dicts ({"tag": "...", "label": "...", optional icon fields}).
Call on_tags_updated(dict) from the main thread to refresh all displays.

Layout (3-column horizontal strip):
  ┌─────────────────────┬──────────────────────┬──────────────────────┐
  │  Digital Bits       │  Integer Values       │  String Values       │
  │  [●] Label  ON  [T] │  Label  [LCD] [v][W] │  Label [val] [in][W] │
  │  [●] Label OFF  [T] │  …                    │  …                   │
  │  …                  │                       │                      │
  └─────────────────────┴──────────────────────┴──────────────────────┘

Each column is independently scrollable.
"""

import logging
import os
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import Qt
from PyQt5.QtGui import QPixmap
from PyQt5.QtWidgets import (
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLCDNumber,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

logger = logging.getLogger("hmi.plc_panel")

# Icon size for bit indicators when image icons are used
ICON_SIZE = 24


class PLCPanel(QWidget):
    def __init__(
        self,
        bit_dicts: List[dict],
        dint_dicts: List[dict],
        string_dicts: List[dict],
        write_callback: Callable[[str, Any], None],
        project_root: str = "",
        parent=None,
    ):
        super().__init__(parent)
        self._write = write_callback
        self._project_root = project_root

        # State caches keyed by tag name
        self._bit_state: Dict[str, bool] = {d["tag"]: False for d in bit_dicts}

        # Widget registries keyed by tag name
        self._bit_led: Dict[str, QLabel] = {}
        self._bit_icon_on: Dict[str, Optional[QPixmap]] = {}
        self._bit_icon_off: Dict[str, Optional[QPixmap]] = {}
        self._bit_val: Dict[str, QLabel] = {}
        self._bit_toggle: Dict[str, QPushButton] = {}

        self._dint_lcd: Dict[str, QLCDNumber] = {}
        self._dint_spin: Dict[str, QSpinBox] = {}

        self._str_display: Dict[str, QLineEdit] = {}
        self._str_input: Dict[str, QLineEdit] = {}

        # ── Build UI ──────────────────────────────────────────────────────
        outer = QVBoxLayout(self)
        outer.setContentsMargins(6, 4, 6, 4)
        outer.setSpacing(0)

        columns = QHBoxLayout()
        columns.setSpacing(8)

        for build_fn, data in [
            (self._build_bits_group,    bit_dicts),
            (self._build_dints_group,   dint_dicts),
            (self._build_strings_group, string_dicts),
        ]:
            if data:
                group = build_fn(data)
                col_scroll = QScrollArea()
                col_scroll.setWidget(group)
                col_scroll.setWidgetResizable(True)
                col_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
                columns.addWidget(col_scroll, 1)

        outer.addLayout(columns)

    # ------------------------------------------------------------------
    # Group builders
    # ------------------------------------------------------------------

    def _load_pixmap(self, path: str) -> Optional[QPixmap]:
        """Load a pixmap relative to project root. Returns None on failure."""
        if not path:
            return None
        full = os.path.join(self._project_root, "hmi", "resources", path) \
            if not os.path.isabs(path) else path
        if not os.path.isfile(full):
            full = os.path.join(self._project_root, path)
        if not os.path.isfile(full):
            return None
        pm = QPixmap(full)
        if pm.isNull():
            return None
        return pm.scaled(ICON_SIZE, ICON_SIZE, Qt.KeepAspectRatio, Qt.SmoothTransformation)

    def _build_bits_group(self, tag_dicts: List[dict]) -> QGroupBox:
        group = QGroupBox("Digital Bits (BOOL)")
        vbox = QVBoxLayout(group)
        vbox.setSpacing(4)
        vbox.setContentsMargins(6, 6, 6, 6)

        for d in tag_dicts:
            tag   = d["tag"]
            label = d.get("label", tag.split(".")[-1])
            row   = QHBoxLayout()
            row.setSpacing(8)

            # Indicator: image icon if configured, else CSS LED dot
            led = QLabel()
            icon_on_pm  = self._load_pixmap(d.get("icon_on",  ""))
            icon_off_pm = self._load_pixmap(d.get("icon_off", ""))
            self._bit_icon_on[tag]  = icon_on_pm
            self._bit_icon_off[tag] = icon_off_pm

            if icon_off_pm:
                led.setPixmap(icon_off_pm)
                led.setFixedSize(ICON_SIZE, ICON_SIZE)
            else:
                led.setObjectName("bit_off")
                led.setFixedSize(20, 20)
            self._bit_led[tag] = led

            name_label = QLabel(label)
            name_label.setObjectName("tag_label")
            name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            name_label.setToolTip(tag)

            val_label = QLabel("OFF")
            val_label.setObjectName("value_label")
            val_label.setFixedWidth(38)
            val_label.setAlignment(Qt.AlignCenter)
            self._bit_val[tag] = val_label

            toggle_btn = QPushButton("Toggle")
            toggle_btn.setObjectName("toggle_btn_off")
            toggle_btn.setFixedWidth(60)
            toggle_btn.clicked.connect(lambda checked, t=tag: self._toggle_bit(t))
            self._bit_toggle[tag] = toggle_btn

            row.addWidget(led)
            row.addWidget(name_label, 1)
            row.addWidget(val_label)
            row.addWidget(toggle_btn)
            vbox.addLayout(row)

        vbox.addStretch()
        return group

    def _build_dints_group(self, tag_dicts: List[dict]) -> QGroupBox:
        group = QGroupBox("Integer Values (DINT)")
        vbox = QVBoxLayout(group)
        vbox.setSpacing(4)
        vbox.setContentsMargins(6, 6, 6, 6)

        for d in tag_dicts:
            tag   = d["tag"]
            label = d.get("label", tag.split(".")[-1])
            row   = QHBoxLayout()
            row.setSpacing(8)

            name_label = QLabel(label)
            name_label.setObjectName("tag_label")
            name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            name_label.setToolTip(tag)

            lcd = QLCDNumber(8)
            lcd.setSegmentStyle(QLCDNumber.Flat)
            lcd.setFixedHeight(30)
            lcd.setMinimumWidth(80)
            lcd.display(0)
            self._dint_lcd[tag] = lcd

            spin = QSpinBox()
            spin.setRange(-2_147_483_648, 2_147_483_647)
            spin.setFixedWidth(90)
            spin.setToolTip("Enter value to write")
            self._dint_spin[tag] = spin

            write_btn = QPushButton("Write")
            write_btn.setObjectName("write_btn")
            write_btn.setFixedWidth(55)
            write_btn.clicked.connect(lambda checked, t=tag: self._write_dint(t))

            row.addWidget(name_label, 1)
            row.addWidget(lcd)
            row.addWidget(spin)
            row.addWidget(write_btn)
            vbox.addLayout(row)

        vbox.addStretch()
        return group

    def _build_strings_group(self, tag_dicts: List[dict]) -> QGroupBox:
        group = QGroupBox("String Values (STRING)")
        vbox = QVBoxLayout(group)
        vbox.setSpacing(4)
        vbox.setContentsMargins(6, 6, 6, 6)

        for d in tag_dicts:
            tag   = d["tag"]
            label = d.get("label", tag.split(".")[-1])
            row   = QHBoxLayout()
            row.setSpacing(8)

            name_label = QLabel(label)
            name_label.setObjectName("tag_label")
            name_label.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
            name_label.setToolTip(tag)

            display = QLineEdit()
            display.setReadOnly(True)
            display.setMinimumWidth(100)
            display.setPlaceholderText("—")
            self._str_display[tag] = display

            inp = QLineEdit()
            inp.setMinimumWidth(100)
            inp.setMaxLength(82)  # AB STRING max is 82 chars
            inp.setPlaceholderText("Write…")
            self._str_input[tag] = inp

            write_btn = QPushButton("Write")
            write_btn.setObjectName("write_btn")
            write_btn.setFixedWidth(55)
            write_btn.clicked.connect(lambda checked, t=tag: self._write_string(t))

            row.addWidget(name_label, 1)
            row.addWidget(display)
            row.addWidget(inp)
            row.addWidget(write_btn)
            vbox.addLayout(row)

        vbox.addStretch()
        return group

    # ------------------------------------------------------------------
    # Slot: called by PLCPoller signal on each poll
    # ------------------------------------------------------------------

    def on_tags_updated(self, tag_values: Dict[str, Any]) -> None:
        for tag, led in self._bit_led.items():
            val   = tag_values.get(tag)
            state = bool(val) if val is not None else False
            prev  = self._bit_state.get(tag)

            # Skip all widget updates if the state hasn't changed.
            # unpolish/polish on every 500ms poll (even with no change) causes
            # continuous repaint pressure that contributes to visible flicker.
            if state == prev:
                continue

            self._bit_state[tag] = state

            icon_on  = self._bit_icon_on.get(tag)
            icon_off = self._bit_icon_off.get(tag)

            if icon_on or icon_off:
                pm = (icon_on if state else icon_off) or (icon_off if not state else icon_on)
                if pm:
                    led.setPixmap(pm)
            else:
                led.setObjectName("bit_on" if state else "bit_off")
                led.style().unpolish(led)
                led.style().polish(led)

            self._bit_val[tag].setText("ON" if state else "OFF")
            self._bit_toggle[tag].setObjectName(
                "toggle_btn_on" if state else "toggle_btn_off"
            )
            self._bit_toggle[tag].style().unpolish(self._bit_toggle[tag])
            self._bit_toggle[tag].style().polish(self._bit_toggle[tag])

        for tag, lcd in self._dint_lcd.items():
            val = tag_values.get(tag)
            if val is not None:
                lcd.display(int(val))

        for tag, display in self._str_display.items():
            val = tag_values.get(tag)
            if val is not None:
                display.setText(str(val))

    # ------------------------------------------------------------------
    # Write actions
    # ------------------------------------------------------------------

    def _toggle_bit(self, tag: str) -> None:
        current = self._bit_state.get(tag, False)
        new_val = not current
        logger.info("Toggle bit %s: %s -> %s", tag, current, new_val)
        self._write(tag, new_val)

    def _write_dint(self, tag: str) -> None:
        val = self._dint_spin[tag].value()
        logger.info("Write DINT %s = %d", tag, val)
        self._write(tag, val)

    def _write_string(self, tag: str) -> None:
        val = self._str_input[tag].text()
        logger.info("Write STRING %s = %r", tag, val)
        self._write(tag, val)
