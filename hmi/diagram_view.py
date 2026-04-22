"""
DiagramView — optional P&ID / machine diagram overlay widget.

Enabled when config["hmi"]["diagram"]["enabled"] is true.

The widget always fills the space given to it by the layout and scales
all content (image, indicators, buttons, labels, numeric displays) to
fit without scrollbars.  Config coordinates are always original-image
pixels; the runtime scale factor is recomputed on every resize.

Button config fields (all in config["hmi"]["diagram"]["buttons"]):
  label       : str   — button text
  x, y        : int   — top-left position on canvas (original-image px)
  width,height: int   — button size (original-image px)
  font_size   : int   — text size in pt (default: 13)
  font_bold   : bool  — bold text (default: False)
  color_on    : str   — background hex when state_tag is True
  color_off   : str   — background hex when state_tag is False
  text_color  : str   — text color (default: #ffffff)
  write_tag   : str   — PLC bit written on click/press
  state_tag   : str   — PLC bit controlling color (defaults to write_tag)
  momentary   : bool  — if True, writes 1 on press and 0 on release;
                        if False (default), toggles the bit on click

Indicator config fields (config["hmi"]["diagram"]["indicators"]):
  tag  : str  — PLC bit tag name
  x, y : int  — centre position (original-image px)
  size : int  — diameter (original-image px)
"""

import logging
import os
import time
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import Qt, QRect, QTimer
from PyQt5.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)

logger = logging.getLogger("hmi.diagram_view")


class NumPadDialog(QDialog):
    """Touch-friendly integer number pad popup."""

    def __init__(self, tag_name: str, current_value=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Enter Value")
        self.setModal(True)
        self.setMinimumWidth(190)
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)

        self._result: Optional[int] = None

        root = QVBoxLayout(self)
        root.setSpacing(6)

        # Tag name label
        tag_lbl = QLabel(tag_name)
        tag_lbl.setStyleSheet("font-size: 10px; color: #888;")
        root.addWidget(tag_lbl)

        # Display
        self._display = QLineEdit(str(current_value) if current_value is not None else "")
        self._display.setReadOnly(True)
        self._display.setAlignment(Qt.AlignRight)
        self._display.setStyleSheet(
            "font-size: 20px; font-weight: bold; padding: 4px;"
            " background: #0a0a1a; color: #00bcd4; border: 1px solid #00bcd4;"
            " border-radius: 4px;"
        )
        self._display.setMinimumHeight(40)
        root.addWidget(self._display)

        # Grid of number buttons
        grid = QGridLayout()
        grid.setSpacing(4)

        def mk_btn(text, cb):
            b = QPushButton(text)
            b.setMinimumSize(43, 37)
            b.setStyleSheet(
                "QPushButton { font-size: 14px; font-weight: bold;"
                " background: #1a2a3a; color: #e0e0e0; border: 1px solid #445;"
                " border-radius: 4px; }"
                "QPushButton:pressed { background: #00bcd4; color: #000; }"
            )
            b.clicked.connect(cb)
            return b

        for i, digit in enumerate("789456123"):
            r, c = divmod(i, 3)
            grid.addWidget(mk_btn(digit, lambda _, d=digit: self._push(d)), r, c)

        # Bottom row: ± | 0 | ⌫
        grid.addWidget(mk_btn("±",  self._toggle_sign), 3, 0)
        grid.addWidget(mk_btn("0",  lambda: self._push("0")), 3, 1)
        grid.addWidget(mk_btn("⌫", self._backspace), 3, 2)

        # Right column: C (clear) and OK
        clear_btn = mk_btn("C", self._clear)
        clear_btn.setStyleSheet(
            "QPushButton { font-size: 13px; background: #37474f; color: #ffb300;"
            " border: 1px solid #556; border-radius: 4px; }"
            "QPushButton:pressed { background: #ffb300; color: #000; }"
        )

        ok_btn = mk_btn("OK", self._confirm)
        ok_btn.setStyleSheet(
            "QPushButton { font-size: 13px; background: #00695c; color: #fff;"
            " border: 1px solid #00897b; border-radius: 4px; }"
            "QPushButton:pressed { background: #00e676; color: #000; }"
        )
        ok_btn.setMinimumHeight(79)  # spans 2 rows

        grid.addWidget(clear_btn, 0, 3)
        grid.addWidget(ok_btn,    1, 3, 2, 1)  # span 2 rows

        cancel_btn = mk_btn("Cancel", self.reject)
        cancel_btn.setStyleSheet(
            "QPushButton { font-size: 12px; background: #2a1a1a; color: #ef9a9a;"
            " border: 1px solid #556; border-radius: 4px; }"
            "QPushButton:pressed { background: #b71c1c; color: #fff; }"
        )
        grid.addWidget(cancel_btn, 3, 3)

        root.addLayout(grid)

    def _push(self, digit: str) -> None:
        current = self._display.text().lstrip("0") or ""
        # Handle negative prefix
        if current.startswith("-"):
            sign = "-"
            num = current[1:]
        else:
            sign = ""
            num = current
        num = (num + digit).lstrip("0") or "0"
        self._display.setText(sign + num)

    def _backspace(self) -> None:
        t = self._display.text()
        self._display.setText(t[:-1] if len(t) > 1 else "0")

    def _clear(self) -> None:
        self._display.setText("0")

    def _toggle_sign(self) -> None:
        t = self._display.text()
        if t.startswith("-"):
            self._display.setText(t[1:])
        else:
            self._display.setText("-" + t)

    def _confirm(self) -> None:
        try:
            self._result = int(self._display.text())
            self.accept()
        except ValueError:
            pass  # Non-numeric input — keep dialog open, user must correct it

    def result_value(self) -> Optional[int]:
        return self._result


class VirtualKeyboardDialog(QDialog):
    """Touch-friendly virtual keyboard popup for string input."""

    _ROWS = [
        "1234567890",
        "QWERTYUIOP",
        "ASDFGHJKL",
        "ZXCVBNM",
    ]

    def __init__(self, tag_name: str, current_value: str = "", parent=None):
        super().__init__(parent)
        self.setWindowTitle("Enter Text")
        self.setModal(True)
        self.setMinimumWidth(390)
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)

        self._caps = True
        self._result: Optional[str] = None

        root = QVBoxLayout(self)
        root.setSpacing(4)

        tag_lbl = QLabel(tag_name)
        tag_lbl.setStyleSheet("font-size: 10px; color: #888;")
        root.addWidget(tag_lbl)

        self._display = QLineEdit(current_value)
        self._display.setStyleSheet(
            "font-size: 14px; padding: 4px;"
            " background: #0a0a1a; color: #00e5ff; border: 1px solid #00e5ff;"
            " border-radius: 4px;"
        )
        self._display.setMinimumHeight(34)
        self._display.setMaxLength(82)
        root.addWidget(self._display)

        # Key rows
        self._key_buttons: list = []
        for row_chars in self._ROWS:
            row_w = QWidget()
            row_l = QHBoxLayout(row_w)
            row_l.setSpacing(3)
            row_l.setContentsMargins(0, 0, 0, 0)
            for ch in row_chars:
                b = QPushButton(ch)
                b.setFixedSize(34, 32)
                b.setStyleSheet(
                    "QPushButton { font-size: 11px; font-weight: bold;"
                    " background: #1a2a3a; color: #e0e0e0; border: 1px solid #445;"
                    " border-radius: 4px; }"
                    "QPushButton:pressed { background: #00bcd4; color: #000; }"
                )
                b.clicked.connect(lambda _, c=ch: self._type_char(c))
                row_l.addWidget(b)
                self._key_buttons.append((b, ch))
            row_l.addStretch()
            root.addWidget(row_w)

        # Bottom control row
        ctrl = QHBoxLayout()
        ctrl.setSpacing(6)

        def ctrl_btn(text, cb, w=None, style=None):
            b = QPushButton(text)
            if w:
                b.setFixedWidth(w)
            b.setFixedHeight(32)
            default_style = (
                "QPushButton { font-size: 11px; background: #263238; color: #ccc;"
                " border: 1px solid #445; border-radius: 4px; }"
                "QPushButton:pressed { background: #00bcd4; color: #000; }"
            )
            b.setStyleSheet(style or default_style)
            b.clicked.connect(cb)
            return b

        self._caps_btn = ctrl_btn("CAPS ▲", self._toggle_caps, w=54)
        ctrl.addWidget(self._caps_btn)

        ctrl.addWidget(ctrl_btn(".",  lambda: self._type_char("."), w=30))
        ctrl.addWidget(ctrl_btn(",",  lambda: self._type_char(","), w=30))
        ctrl.addWidget(ctrl_btn("-",  lambda: self._type_char("-"), w=30))
        ctrl.addWidget(ctrl_btn("_",  lambda: self._type_char("_"), w=30))

        space_btn = ctrl_btn("SPACE", lambda: self._type_char(" "))
        space_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        ctrl.addWidget(space_btn)

        ctrl.addWidget(ctrl_btn("⌫", self._backspace, w=36))
        ctrl.addWidget(ctrl_btn("CLEAR", self._clear, w=51,
            style="QPushButton { font-size: 11px; background: #37474f; color: #ffb300;"
                  " border: 1px solid #556; border-radius: 4px; }"
                  "QPushButton:pressed { background: #ffb300; color: #000; }"))

        root.addLayout(ctrl)

        # OK / Cancel
        bottom = QHBoxLayout()
        bottom.setSpacing(8)
        cancel_b = ctrl_btn("Cancel", self.reject, style=
            "QPushButton { font-size: 11px; background: #2a1a1a; color: #ef9a9a;"
            " border: 1px solid #556; border-radius: 4px; }"
            "QPushButton:pressed { background: #b71c1c; color: #fff; }")
        cancel_b.setFixedHeight(34)
        ok_b = ctrl_btn("OK", self._confirm, style=
            "QPushButton { font-size: 12px; font-weight: bold; background: #00695c;"
            " color: #fff; border: 1px solid #00897b; border-radius: 4px; }"
            "QPushButton:pressed { background: #00e676; color: #000; }")
        ok_b.setFixedHeight(34)
        bottom.addWidget(cancel_b)
        bottom.addWidget(ok_b)
        root.addLayout(bottom)

    def _type_char(self, ch: str) -> None:
        if ch.isalpha():
            self._display.insert(ch.upper() if self._caps else ch.lower())
        else:
            self._display.insert(ch)

    def _backspace(self) -> None:
        t = self._display.text()
        self._display.setText(t[:-1])

    def _clear(self) -> None:
        self._display.clear()

    def _toggle_caps(self) -> None:
        self._caps = not self._caps
        arrow = "▲" if self._caps else "▼"
        self._caps_btn.setText(f"CAPS {arrow}")
        for btn, ch in self._key_buttons:
            btn.setText(ch.upper() if self._caps else ch.lower())

    def _confirm(self) -> None:
        self._result = self._display.text()
        self.accept()

    def result_value(self) -> Optional[str]:
        return self._result


class DiagramView(QWidget):
    def __init__(
        self,
        diagram_cfg: dict,
        theme: dict,
        write_callback: Callable[[str, Any], None],
        project_root: str,
        parent=None,
    ):
        super().__init__(parent)

        self._write = write_callback
        self._on_color = theme.get("on_color", "#00e676")
        self._off_color = theme.get("off_color", "#b71c1c")

        self._indicators: List[dict] = diagram_cfg.get("indicators", [])
        self._button_configs: List[dict] = diagram_cfg.get("buttons", [])
        self._text_labels: List[dict] = diagram_cfg.get("text_labels", [])
        self._numeric_displays: List[dict] = diagram_cfg.get("numeric_displays", [])
        self._multistate_indicators: List[dict] = diagram_cfg.get("multistate_indicators", [])
        self._numeric_inputs:   List[dict] = diagram_cfg.get("numeric_inputs",  [])
        self._string_displays:  List[dict] = diagram_cfg.get("string_displays", [])
        self._string_inputs:    List[dict] = diagram_cfg.get("string_inputs",   [])
        self._alarm_indicator_cfg: dict = diagram_cfg.get("alarm_indicator", {})

        # tag name → current bool state
        self._tag_states: Dict[str, bool] = {}
        # tag name → raw value (for numeric displays and multistate)
        self._tag_values: Dict[str, Any] = {}

        # write_tag → (QPushButton, config_dict)
        self._buttons: Dict[str, tuple] = {}

        # write_tag or tag → (QPushButton, config_dict) for input widgets
        self._input_buttons: Dict[str, tuple] = {}

        # Momentary button minimum-pulse tracking
        self._momentary_press_times: Dict[str, float] = {}  # write_tag → press monotonic time
        self._momentary_timers: Dict[str, QTimer] = {}      # write_tag → pending release timer

        # Load background image — do NOT call setFixedSize; the layout sizes us.
        self._bg_pixmap: Optional[QPixmap] = None
        image_path = diagram_cfg.get("image", "")
        if image_path:
            full_path = os.path.join(project_root, image_path)
            if os.path.isfile(full_path):
                self._bg_pixmap = QPixmap(full_path)
                if self._bg_pixmap.isNull():
                    self._bg_pixmap = None
                    logger.warning("Failed to load diagram image: %s", full_path)
                else:
                    logger.info("Loaded diagram image: %s", full_path)
            else:
                logger.warning("Diagram image not found: %s", full_path)

        # Expand to fill whatever space the layout gives us
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.setMinimumSize(1, 1)

        # Alarm indicator — free-positioned child widget
        self._alarm_indicator = None
        _alarm_cfg = diagram_cfg.get("_alarm_cfg", {})
        if self._alarm_indicator_cfg and _alarm_cfg.get("enabled"):
            from hmi.alarm_system import AlarmIndicatorWidget
            self._alarm_indicator = AlarmIndicatorWidget(self)
            self._alarm_indicator.raise_()

        # Build button widgets (positioned by _reposition_buttons)
        self._build_buttons()
        self._build_input_buttons()

        # Re-raise after all child button widgets are created so the indicator
        # stays on top regardless of child creation order.
        if self._alarm_indicator is not None:
            self._alarm_indicator.raise_()

        self.setAttribute(Qt.WA_OpaquePaintEvent, False)

    # ------------------------------------------------------------------
    # Scale helpers
    # ------------------------------------------------------------------

    def _get_scale(self) -> float:
        """Scale factor: original-image pixels → current widget pixels."""
        if not self._bg_pixmap or self._bg_pixmap.isNull():
            return 1.0
        iw = self._bg_pixmap.width()
        ih = self._bg_pixmap.height()
        w, h = self.width(), self.height()
        if iw <= 0 or ih <= 0 or w <= 0 or h <= 0:
            return 1.0
        return min(w / iw, h / ih)

    # ------------------------------------------------------------------
    # Build / style buttons
    # ------------------------------------------------------------------

    def _build_buttons(self) -> None:
        for btn_cfg in self._button_configs:
            write_tag = btn_cfg.get("write_tag")
            if not write_tag:
                logger.warning("Diagram button missing 'write_tag', skipping: %s", btn_cfg)
                continue
            btn = QPushButton(btn_cfg.get("label", write_tag), parent=self)
            self._apply_button_style(btn, btn_cfg, state=False)
            if btn_cfg.get("momentary"):
                btn.pressed.connect(lambda t=write_tag: self._on_button_pressed(t))
                btn.released.connect(lambda t=write_tag: self._on_button_released(t))
            else:
                btn.clicked.connect(lambda checked, t=write_tag: self._on_button_clicked(t))
            self._buttons[write_tag] = (btn, btn_cfg)
        # Position at scale 1.0 for now; resizeEvent corrects when widget is sized
        self._reposition_buttons()

    def _reposition_buttons(self) -> None:
        """Move and resize all button children to match the current scale."""
        s = self._get_scale()
        for btn, cfg in self._buttons.values():
            btn.move(round(cfg.get("x", 0) * s),
                     round(cfg.get("y", 0) * s))
            btn.resize(round(cfg.get("width", 100) * s),
                       round(cfg.get("height", 40) * s))
            font = btn.font()
            font.setPointSize(max(6, round(cfg.get("font_size", 13) * s)))
            font.setBold(bool(cfg.get("font_bold", False)))
            btn.setFont(font)
        if self._alarm_indicator is not None and self._alarm_indicator_cfg:
            c = self._alarm_indicator_cfg
            self._alarm_indicator.move(
                round(c.get("x", 10) * s), round(c.get("y", 10) * s)
            )
            self._alarm_indicator.resize(
                round(c.get("width", 300) * s), round(c.get("height", 60) * s)
            )
            self._alarm_indicator.raise_()

    def _apply_button_style(self, btn: QPushButton, cfg: dict, state: bool) -> None:
        color = cfg.get(
            "color_on" if state else "color_off",
            self._on_color if state else self._off_color,
        )
        text_col = cfg.get("text_color", "#ffffff")
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {color}; color: {text_col}; "
            f"border: none; border-radius: 4px; }}"
            f"QPushButton:pressed {{ background-color: #ffffff; color: #000000; }}"
        )

    def _build_input_buttons(self) -> None:
        """Create QPushButton overlays for numeric_input and string_input items."""
        for nd in self._numeric_inputs:
            write_tag = nd.get("write_tag", "")
            if not write_tag:
                continue
            btn = QPushButton(parent=self)
            self._style_input_btn(btn, nd, value=None)
            btn.clicked.connect(
                lambda _, cfg=nd: self._open_numpad(cfg)
            )
            self._input_buttons[write_tag] = (btn, nd)

        for si in self._string_inputs:
            write_tag = si.get("write_tag", "")
            if not write_tag:
                continue
            btn = QPushButton(parent=self)
            self._style_input_btn(btn, si, value=None)
            btn.clicked.connect(
                lambda _, cfg=si: self._open_keyboard(cfg)
            )
            self._input_buttons[write_tag] = (btn, si)

        self._reposition_input_buttons()

    def _reposition_input_buttons(self) -> None:
        s = self._get_scale()
        for btn, cfg in self._input_buttons.values():
            btn.move(round(cfg.get("x", 0) * s), round(cfg.get("y", 0) * s))
            btn.resize(round(cfg.get("width", 140) * s), round(cfg.get("height", 52) * s))
            font = btn.font()
            font.setPointSize(max(6, round(cfg.get("font_size", 14) * s)))
            btn.setFont(font)

    def _style_input_btn(self, btn: QPushButton, cfg: dict, value) -> None:
        """Style a QPushButton to look like a numeric/string display box."""
        fg = cfg.get("color", "#00bcd4")
        bg = cfg.get("bg_color", "#0a0a1a")
        val_str = "—" if value is None else str(value)
        btn.setText(val_str)
        btn.setStyleSheet(
            f"QPushButton {{ background-color: {bg}; color: {fg};"
            f" border: 1px solid {fg}; border-radius: 4px;"
            f" text-align: center; }}"
            f"QPushButton:hover {{ border: 2px solid {fg}; }}"
            f"QPushButton:pressed {{ background-color: {fg}; color: #000; }}"
        )

    # ------------------------------------------------------------------
    # Resize — reposition buttons whenever the widget is resized
    # ------------------------------------------------------------------

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reposition_buttons()
        self._reposition_input_buttons()

    # ------------------------------------------------------------------
    # Public API — called on each PLC poll
    # ------------------------------------------------------------------

    def update_tags(self, tag_values: Dict[str, Any]) -> None:
        """Refresh indicator colors, button appearance, and numeric displays."""
        self._tag_states.update(
            {k: bool(v) for k, v in tag_values.items() if v is not None}
        )
        self._tag_values.update(
            {k: v for k, v in tag_values.items() if v is not None}
        )

        for write_tag, (btn, cfg) in self._buttons.items():
            state_tag = cfg.get("state_tag", write_tag)
            state = self._tag_states.get(state_tag, False)
            self._apply_button_style(btn, cfg, state)

        # Update input button displays
        for write_tag, (btn, cfg) in self._input_buttons.items():
            display_tag = cfg.get("display_tag", "")
            raw = self._tag_values.get(display_tag) if display_tag else None
            self._style_input_btn(btn, cfg, raw)

        self.update()  # triggers paintEvent for indicators / text / numeric

    # ------------------------------------------------------------------
    # Paint — everything scaled to current widget size
    # ------------------------------------------------------------------

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        s = self._get_scale()

        # Background image — stretched to the scaled image area
        if self._bg_pixmap and not self._bg_pixmap.isNull():
            iw = self._bg_pixmap.width()
            ih = self._bg_pixmap.height()
            painter.drawPixmap(
                QRect(0, 0, round(iw * s), round(ih * s)),
                self._bg_pixmap,
            )
        else:
            painter.fillRect(self.rect(), QColor("#1a1a2e"))

        painter.setRenderHint(QPainter.Antialiasing)

        # ── Bool indicators ───────────────────────────────────────────
        for ind in self._indicators:
            tag = ind.get("tag", "")
            state = self._tag_states.get(tag, False)
            color = QColor(self._on_color if state else self._off_color)
            painter.setBrush(QBrush(color))
            painter.setPen(Qt.NoPen)
            size = round(ind.get("size", 20) * s)
            r = size // 2
            x = round(ind.get("x", 0) * s)
            y = round(ind.get("y", 0) * s)
            painter.drawEllipse(x - r, y - r, size, size)

        # ── Multistate indicators ─────────────────────────────────────
        for ms in self._multistate_indicators:
            tag = ms.get("tag", "")
            raw_val = self._tag_values.get(tag)
            states = ms.get("states", [])
            default_color = ms.get("default_color", "#444444")
            color_str = default_color
            if raw_val is not None:
                int_val = int(raw_val)
                for st in states:
                    if st.get("value") == int_val:
                        color_str = st.get("color", default_color)
                        break
            painter.setBrush(QBrush(QColor(color_str)))
            painter.setPen(Qt.NoPen)
            size = round(ms.get("size", 20) * s)
            r = size // 2
            x = round(ms.get("x", 0) * s)
            y = round(ms.get("y", 0) * s)
            painter.drawEllipse(x - r, y - r, size, size)

        # ── Text labels ───────────────────────────────────────────────
        for txt in self._text_labels:
            text = txt.get("text", "")
            if not text:
                continue
            f = QFont()
            f.setPointSize(max(6, round(txt.get("font_size", 12) * s)))
            f.setBold(bool(txt.get("bold", False)))
            painter.setFont(f)
            painter.setPen(QColor(txt.get("color", "#ffffff")))
            fm = painter.fontMetrics()
            x = round(txt.get("x", 0) * s)
            y = round(txt.get("y", 0) * s)
            w = fm.horizontalAdvance(text) + 10
            h = fm.height() + 4
            painter.drawText(QRect(x, y, w, h), Qt.AlignLeft | Qt.AlignVCenter, text)

        # ── Numeric displays ──────────────────────────────────────────
        PAD = 5
        for nd in self._numeric_displays:
            tag = nd.get("tag", "")
            raw = self._tag_values.get(tag)
            val_text = "—" if raw is None else str(raw)
            x = round(nd.get("x", 0) * s)
            y = round(nd.get("y", 0) * s)
            w = round(nd.get("width", 140) * s)
            h = round(nd.get("height", 52) * s)
            fg = QColor(nd.get("color",    "#00bcd4"))
            bg = QColor(nd.get("bg_color", "#0a0a1a"))
            base_fs = nd.get("font_size", 18)

            painter.setBrush(QBrush(bg))
            painter.setPen(QPen(fg, 1))
            painter.drawRoundedRect(x, y, w, h, 4, 4)

            vf = QFont()
            vf.setPointSize(max(6, round(base_fs * s)))
            vf.setBold(True)
            painter.setFont(vf)
            painter.setPen(fg)
            painter.drawText(QRect(x + PAD, y, w - PAD * 2, h), Qt.AlignCenter, val_text)

        # ── String displays ───────────────────────────────────────────
        for sd in self._string_displays:
            tag = sd.get("tag", "")
            raw = self._tag_values.get(tag)
            val_text = "—" if raw is None else str(raw)
            x = round(sd.get("x", 0) * s)
            y = round(sd.get("y", 0) * s)
            w = round(sd.get("width", 200) * s)
            h = round(sd.get("height", 52) * s)
            fg = QColor(sd.get("color",    "#00e5ff"))
            bg = QColor(sd.get("bg_color", "#0a0a1a"))
            base_fs = sd.get("font_size", 14)

            painter.setBrush(QBrush(bg))
            painter.setPen(QPen(fg, 1))
            painter.drawRoundedRect(x, y, w, h, 4, 4)

            vf = QFont()
            vf.setPointSize(max(6, round(base_fs * s)))
            painter.setFont(vf)
            painter.setPen(fg)
            painter.drawText(QRect(x + PAD, y, w - PAD * 2, h), Qt.AlignCenter, val_text)

    # ------------------------------------------------------------------
    # Button click handler
    # ------------------------------------------------------------------

    def _on_button_clicked(self, write_tag: str) -> None:
        current = self._tag_states.get(write_tag, False)
        new_val = not current
        logger.info("DiagramView button: toggle %s %s → %s", write_tag, current, new_val)
        self._write(write_tag, new_val)

    _MOMENTARY_MIN_MS = 200  # minimum pulse width guaranteed to the PLC

    def _on_button_pressed(self, write_tag: str) -> None:
        # Cancel any pending release timer so re-pressing before it fires
        # doesn't accidentally write False mid-hold.
        timer = self._momentary_timers.pop(write_tag, None)
        if timer is not None:
            timer.stop()
        self._momentary_press_times[write_tag] = time.monotonic()
        logger.info("DiagramView button: momentary press %s → 1", write_tag)
        self._write(write_tag, True)

    def _on_button_released(self, write_tag: str) -> None:
        press_t = self._momentary_press_times.pop(write_tag, None)
        elapsed_ms = (time.monotonic() - press_t) * 1000 if press_t is not None else self._MOMENTARY_MIN_MS
        remaining_ms = self._MOMENTARY_MIN_MS - elapsed_ms
        if remaining_ms <= 0:
            # Held long enough — release immediately.
            logger.info("DiagramView button: momentary release %s → 0", write_tag)
            self._write(write_tag, False)
        else:
            # Too short — delay the False write so the PLC sees at least 200 ms of True.
            timer = QTimer(self)
            timer.setSingleShot(True)
            timer.timeout.connect(lambda t=write_tag: self._momentary_expire(t))
            self._momentary_timers[write_tag] = timer
            timer.start(round(remaining_ms))
            logger.info("DiagramView button: momentary release %s, holding %.0f ms more",
                        write_tag, remaining_ms)

    def _momentary_expire(self, write_tag: str) -> None:
        """Called by QTimer when the minimum hold time has elapsed after a quick tap."""
        self._momentary_timers.pop(write_tag, None)
        logger.info("DiagramView button: momentary expire %s → 0", write_tag)
        self._write(write_tag, False)

    def _open_numpad(self, cfg: dict) -> None:
        write_tag   = cfg.get("write_tag", "")
        display_tag = cfg.get("display_tag", write_tag)
        current = self._tag_values.get(display_tag)
        dlg = NumPadDialog(
            tag_name=write_tag,
            current_value=current,
            parent=self.window(),
        )
        if dlg.exec_() == QDialog.Accepted:
            val = dlg.result_value()
            if val is not None:
                self._write(write_tag, val)

    def _open_keyboard(self, cfg: dict) -> None:
        write_tag   = cfg.get("write_tag", "")
        display_tag = cfg.get("display_tag", write_tag)
        current = self._tag_values.get(display_tag, "")
        dlg = VirtualKeyboardDialog(
            tag_name=write_tag,
            current_value=str(current) if current is not None else "",
            parent=self.window(),
        )
        if dlg.exec_() == QDialog.Accepted:
            val = dlg.result_value()
            if val is not None:
                self._write(write_tag, val)
