"""
PLCPanel — QWidget that displays live PLC tag values and provides write controls.

Layout per tag type:
  BOOL  : [LED indicator]  Tag Name   [Current: ON/OFF]  [Toggle] button
  DINT  : Tag Name   [LCD value display]   [SpinBox]  [Write] button
  STRING: Tag Name   [Read-only display]   [Text input]  [Write] button

The panel is built dynamically from the tag lists passed in __init__.
Call on_tags_updated(dict) from the main thread (connected to PLCPoller signal)
to refresh all displays.
"""

import logging
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import Qt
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


class PLCPanel(QWidget):
    def __init__(
        self,
        bits: List[str],
        dints: List[str],
        strings: List[str],
        write_callback: Callable[[str, Any], None],
        parent=None,
    ):
        super().__init__(parent)
        self._write = write_callback

        # State caches
        self._bit_state: Dict[str, bool] = {t: False for t in bits}

        # Widget registries
        self._bit_led: Dict[str, QLabel] = {}
        self._bit_val: Dict[str, QLabel] = {}
        self._bit_toggle: Dict[str, QPushButton] = {}

        self._dint_lcd: Dict[str, QLCDNumber] = {}
        self._dint_spin: Dict[str, QSpinBox] = {}

        self._str_display: Dict[str, QLineEdit] = {}
        self._str_input: Dict[str, QLineEdit] = {}

        # Build UI
        outer = QVBoxLayout(self)
        outer.setContentsMargins(10, 10, 10, 10)
        outer.setSpacing(12)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        container = QWidget()
        layout = QVBoxLayout(container)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(14)

        if bits:
            layout.addWidget(self._build_bits_group(bits))
        if dints:
            layout.addWidget(self._build_dints_group(dints))
        if strings:
            layout.addWidget(self._build_strings_group(strings))

        layout.addStretch()
        scroll_area.setWidget(container)
        outer.addWidget(scroll_area)

    # ------------------------------------------------------------------
    # Group builders
    # ------------------------------------------------------------------

    def _build_bits_group(self, tags: List[str]) -> QGroupBox:
        group = QGroupBox("Digital Bits (BOOL)")
        vbox = QVBoxLayout(group)
        vbox.setSpacing(6)

        for tag in tags:
            row = QHBoxLayout()
            row.setSpacing(10)

            led = QLabel()
            led.setObjectName("bit_off")
            led.setFixedSize(20, 20)
            self._bit_led[tag] = led

            name_label = QLabel(self._short(tag))
            name_label.setObjectName("tag_label")
            name_label.setMinimumWidth(200)
            name_label.setToolTip(tag)

            val_label = QLabel("OFF")
            val_label.setObjectName("value_label")
            val_label.setMinimumWidth(50)
            self._bit_val[tag] = val_label

            toggle_btn = QPushButton("Toggle")
            toggle_btn.setObjectName("toggle_btn_off")
            toggle_btn.setFixedWidth(70)
            toggle_btn.clicked.connect(lambda checked, t=tag: self._toggle_bit(t))
            self._bit_toggle[tag] = toggle_btn

            row.addWidget(led)
            row.addWidget(name_label, 1)
            row.addWidget(val_label)
            row.addWidget(toggle_btn)
            row.addStretch()
            vbox.addLayout(row)

        return group

    def _build_dints_group(self, tags: List[str]) -> QGroupBox:
        group = QGroupBox("Integer Values (DINT)")
        vbox = QVBoxLayout(group)
        vbox.setSpacing(6)

        for tag in tags:
            row = QHBoxLayout()
            row.setSpacing(10)

            name_label = QLabel(self._short(tag))
            name_label.setObjectName("tag_label")
            name_label.setMinimumWidth(200)
            name_label.setToolTip(tag)

            lcd = QLCDNumber(10)
            lcd.setSegmentStyle(QLCDNumber.Flat)
            lcd.setFixedHeight(36)
            lcd.setMinimumWidth(120)
            lcd.display(0)
            self._dint_lcd[tag] = lcd

            spin = QSpinBox()
            spin.setRange(-2_147_483_648, 2_147_483_647)
            spin.setFixedWidth(120)
            spin.setToolTip("Enter value to write")
            self._dint_spin[tag] = spin

            write_btn = QPushButton("Write")
            write_btn.setObjectName("write_btn")
            write_btn.setFixedWidth(60)
            write_btn.clicked.connect(lambda checked, t=tag: self._write_dint(t))

            row.addWidget(name_label, 1)
            row.addWidget(lcd)
            row.addWidget(spin)
            row.addWidget(write_btn)
            row.addStretch()
            vbox.addLayout(row)

        return group

    def _build_strings_group(self, tags: List[str]) -> QGroupBox:
        group = QGroupBox("String Values (STRING)")
        vbox = QVBoxLayout(group)
        vbox.setSpacing(6)

        for tag in tags:
            row = QHBoxLayout()
            row.setSpacing(10)

            name_label = QLabel(self._short(tag))
            name_label.setObjectName("tag_label")
            name_label.setMinimumWidth(200)
            name_label.setToolTip(tag)

            display = QLineEdit()
            display.setReadOnly(True)
            display.setMinimumWidth(150)
            display.setPlaceholderText("—")
            self._str_display[tag] = display

            inp = QLineEdit()
            inp.setMinimumWidth(150)
            inp.setMaxLength(82)  # AB STRING max is 82 chars
            inp.setPlaceholderText("Value to write…")
            self._str_input[tag] = inp

            write_btn = QPushButton("Write")
            write_btn.setObjectName("write_btn")
            write_btn.setFixedWidth(60)
            write_btn.clicked.connect(lambda checked, t=tag: self._write_string(t))

            row.addWidget(name_label, 1)
            row.addWidget(display)
            row.addWidget(inp)
            row.addWidget(write_btn)
            row.addStretch()
            vbox.addLayout(row)

        return group

    # ------------------------------------------------------------------
    # Slot: called by PLCPoller signal on each poll
    # ------------------------------------------------------------------

    def on_tags_updated(self, tag_values: Dict[str, Any]) -> None:
        for tag, led in self._bit_led.items():
            val = tag_values.get(tag)
            state = bool(val) if val is not None else False
            self._bit_state[tag] = state
            if state:
                led.setObjectName("bit_on")
                self._bit_val[tag].setText("ON")
                self._bit_toggle[tag].setObjectName("toggle_btn_on")
            else:
                led.setObjectName("bit_off")
                self._bit_val[tag].setText("OFF")
                self._bit_toggle[tag].setObjectName("toggle_btn_off")
            # Force style re-evaluation after objectName change
            led.style().unpolish(led)
            led.style().polish(led)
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

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _short(tag: str) -> str:
        """Return just the last segment of a tag path for display."""
        return tag.split(".")[-1] if "." in tag else tag
