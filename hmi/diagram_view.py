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
  write_tag   : str   — PLC bit toggled on click
  state_tag   : str   — PLC bit controlling color (defaults to write_tag)

Indicator config fields (config["hmi"]["diagram"]["indicators"]):
  tag  : str  — PLC bit tag name
  x, y : int  — centre position (original-image px)
  size : int  — diameter (original-image px)
"""

import logging
import os
from typing import Any, Callable, Dict, List, Optional

from PyQt5.QtCore import Qt, QRect
from PyQt5.QtGui import QBrush, QColor, QFont, QPainter, QPen, QPixmap
from PyQt5.QtWidgets import QPushButton, QSizePolicy, QWidget

logger = logging.getLogger("hmi.diagram_view")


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

        # tag name → current bool state
        self._tag_states: Dict[str, bool] = {}
        # tag name → raw value (for numeric displays and multistate)
        self._tag_values: Dict[str, Any] = {}

        # write_tag → (QPushButton, config_dict)
        self._buttons: Dict[str, tuple] = {}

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

        # Build button widgets (positioned by _reposition_buttons)
        self._build_buttons()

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
            btn.clicked.connect(
                lambda checked, t=write_tag: self._on_button_clicked(t)
            )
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

    # ------------------------------------------------------------------
    # Resize — reposition buttons whenever the widget is resized
    # ------------------------------------------------------------------

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._reposition_buttons()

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

            val_rect = QRect(x + PAD, y, w - PAD * 2, h)
            label = nd.get("label", "")
            if label:
                lf = QFont()
                lf.setPointSize(max(6, round(max(7, base_fs - 7) * s)))
                painter.setFont(lf)
                label_h = painter.fontMetrics().height() + 2
                painter.setPen(fg.lighter(150))
                painter.drawText(
                    QRect(x + PAD, y + 3, w - PAD * 2, label_h),
                    Qt.AlignLeft | Qt.AlignTop, label,
                )
                val_rect = QRect(x + PAD, y + 3 + label_h,
                                 w - PAD * 2, h - label_h - 6)

            vf = QFont()
            vf.setPointSize(max(6, round(base_fs * s)))
            vf.setBold(True)
            painter.setFont(vf)
            painter.setPen(fg)
            painter.drawText(val_rect, Qt.AlignCenter, val_text)

    # ------------------------------------------------------------------
    # Button click handler
    # ------------------------------------------------------------------

    def _on_button_clicked(self, write_tag: str) -> None:
        current = self._tag_states.get(write_tag, False)
        new_val = not current
        logger.info("DiagramView button: toggle %s %s → %s", write_tag, current, new_val)
        self._write(write_tag, new_val)
