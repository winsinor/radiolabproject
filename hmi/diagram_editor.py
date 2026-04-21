"""
DiagramEditorDialog — visual drag-and-drop editor for the HMI diagram layout.

Layout:
  ┌────────────────────────────────────────────────────────────────────┐
  │ [Load Image]  [Clear Image]  [Clear All]    [Diagram:ON] [Save]   │  ← toolbar
  ├──────────┬─────────────────────────────────────┬───────────────────┤
  │ PALETTE  │            CANVAS                   │   PROPERTIES      │
  │          │                                     │                   │
  │ ┌──────┐ │  background image (to scale)        │ Tag: [         ]  │
  │ │  ●   │ │  + draggable indicator overlays     │ X:   [spin]       │
  │ │ Ind. │ │  + draggable button overlays         │ Y:   [spin]       │
  │ └──────┘ │  + draggable text-label overlays     │ Size:[spin]       │
  │ ┌──────┐ │                                     │                   │
  │ │[BTN] │ │  Drag items from palette.            │ [Delete Item]     │
  │ │Button│ │  Click to select; Delete to remove.  │                   │
  │ └──────┘ │  Drag selected item to reposition.  │                   │
  │ ┌──────┐ │                                     │                   │
  │ │ TEXT │ │                                     │                   │
  │ │Label │ │                                     │                   │
  │ └──────┘ │                                     │                   │
  └──────────┴─────────────────────────────────────┴───────────────────┘

Saves indicators, buttons, and text_labels back to config.json.
Restart the HMI to apply changes.
"""

import copy
import json
import logging
import os
import shutil
import sys
from datetime import datetime
from typing import Dict, List, Optional

from PyQt5.QtCore import QMimeData, QPoint, QRect, Qt, QTimer, pyqtSignal
from PyQt5.QtGui import (
    QBrush, QColor, QDrag, QFont, QFontMetrics, QPainter, QPen, QPixmap,
)
from PyQt5.QtWidgets import (
    QApplication, QCheckBox, QColorDialog, QDialog, QFileDialog, QFormLayout, QFrame,
    QHBoxLayout, QLabel, QLineEdit, QMessageBox, QPushButton,
    QScrollArea, QSizePolicy, QSpinBox, QSplitter, QVBoxLayout, QWidget,
)

logger = logging.getLogger("hmi.diagram_editor")

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────
ITEM_INDICATOR      = "indicator"
ITEM_BUTTON         = "button"
ITEM_TEXT_LABEL     = "text_label"
ITEM_NUMERIC        = "numeric_display"
ITEM_MULTISTATE     = "multistate_indicator"
ITEM_NUMERIC_INPUT  = "numeric_input"
ITEM_STRING_DISPLAY = "string_display"
ITEM_STRING_INPUT   = "string_input"
ITEM_ALARM_BANNER   = "alarm_banner"
PALETTE_MIME        = "application/x-diagram-palette"

# Editor-only "_" prefixed keys are stripped when writing to config.json
_DEFAULT_INDICATOR: dict = {
    "type": ITEM_INDICATOR,
    "tag": "",
    "x": 100, "y": 100,
    "size": 30,
    "_color": "#00e676",
}
_DEFAULT_BUTTON: dict = {
    "type": ITEM_BUTTON,
    "label": "Button",
    "x": 100, "y": 100,
    "width": 120, "height": 50,
    "font_size": 12,
    "font_bold": False,
    "color_on": "#00e676",
    "color_off": "#b71c1c",
    "text_color": "#ffffff",
    "write_tag": "",
    "state_tag": "",
}
_DEFAULT_TEXT: dict = {
    "type": ITEM_TEXT_LABEL,
    "text": "Label",
    "x": 100, "y": 100,
    "font_size": 12,
    "bold": False,
    "color": "#ffffff",
}
_DEFAULT_NUMERIC: dict = {
    "type": ITEM_NUMERIC,
    "tag": "",
    "x": 100, "y": 100,
    "width": 140, "height": 52,
    "font_size": 18,
    "label": "",
    "color": "#00bcd4",
    "bg_color": "#0a0a1a",
}
_DEFAULT_MULTISTATE: dict = {
    "type": ITEM_MULTISTATE,
    "tag": "",
    "x": 100, "y": 100,
    "size": 30,
    "states": [
        {"value": 0, "color": "#b71c1c"},
        {"value": 1, "color": "#ffb300"},
        {"value": 2, "color": "#00e676"},
    ],
    "default_color": "#444444",
}
_DEFAULT_NUMERIC_INPUT: dict = {
    "type": ITEM_NUMERIC_INPUT,
    "write_tag": "",
    "display_tag": "",
    "label": "",
    "x": 100, "y": 100,
    "width": 140, "height": 52,
    "font_size": 18,
    "color": "#00bcd4",
    "bg_color": "#0a0a1a",
}
_DEFAULT_STRING_DISPLAY: dict = {
    "type": ITEM_STRING_DISPLAY,
    "tag": "",
    "label": "",
    "x": 100, "y": 100,
    "width": 200, "height": 52,
    "font_size": 14,
    "color": "#00e5ff",
    "bg_color": "#0a0a1a",
}
_DEFAULT_ALARM_BANNER: dict = {
    "type": ITEM_ALARM_BANNER,
    "x": 10, "y": 10,
    "width": 400, "height": 50,
}
_DEFAULT_STRING_INPUT: dict = {
    "type": ITEM_STRING_INPUT,
    "write_tag": "",
    "display_tag": "",
    "label": "",
    "x": 100, "y": 100,
    "width": 200, "height": 52,
    "font_size": 14,
    "color": "#00e5ff",
    "bg_color": "#0a0a1a",
}


# ─────────────────────────────────────────────────────────────────────────────
# Canvas overlay items
# ─────────────────────────────────────────────────────────────────────────────

class OverlayItem(QWidget):
    """
    Base class for draggable, selectable items placed on the EditorCanvas.
    Subclasses must implement _sync_pos_to_cfg() and _refresh_geometry().
    """
    selected_signal = pyqtSignal(object)   # emits self on click
    moved_signal    = pyqtSignal(object)   # emits self after drag step

    _HANDLE = 8  # corner-handle pixel size

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(parent)
        self.cfg = cfg
        self._selected = False
        self._drag_offset = QPoint()
        self._drag_ready = False   # True only after item was already selected on press
        self.setCursor(Qt.ArrowCursor)

    def _get_scale(self) -> float:
        """Return the canvas display scale (original-image px → canvas px)."""
        return getattr(self.parentWidget(), "_scale", 1.0)

    def set_selected(self, val: bool) -> None:
        self._selected = val
        self._update_cursor()
        self.update()

    def _update_cursor(self) -> None:
        """Reflect selection + lock state in the mouse cursor."""
        if self.cfg.get("locked"):
            self.setCursor(Qt.ForbiddenCursor)
        elif self._selected:
            self.setCursor(Qt.SizeAllCursor)
        else:
            self.setCursor(Qt.ArrowCursor)

    # ── mouse ──────────────────────────────────────────────────────────────

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            # Capture state BEFORE emitting so a first click only selects.
            was_selected = self._selected
            self.selected_signal.emit(self)
            self.raise_()
            # Allow dragging only if:
            #   • item was already selected before this click (not a first-click selection)
            #   • item is still selected after the click (Ctrl-deselect must not drag)
            #   • item is not locked
            if was_selected and self._selected and not self.cfg.get("locked"):
                self._drag_offset = event.pos()
                self._drag_ready = True
            else:
                self._drag_ready = False

    def mouseMoveEvent(self, event) -> None:
        if not (event.buttons() & Qt.LeftButton):
            return
        if not self._drag_ready:
            return
        new_pos = self.mapToParent(event.pos() - self._drag_offset)
        parent = self.parentWidget()
        if parent:
            new_pos.setX(max(0, min(new_pos.x(), parent.width()  - self.width())))
            new_pos.setY(max(0, min(new_pos.y(), parent.height() - self.height())))
        delta = new_pos - self.pos()
        self.move(new_pos)
        self._sync_pos_to_cfg()
        # Move every other selected+unlocked overlay by the same pixel delta.
        for other in getattr(parent, "_selection", set()):
            if other is self or other.cfg.get("locked"):
                continue
            op = other.pos() + delta
            op.setX(max(0, min(op.x(), parent.width()  - other.width())))
            op.setY(max(0, min(op.y(), parent.height() - other.height())))
            other.move(op)
            other._sync_pos_to_cfg()
        self.moved_signal.emit(self)

    def mouseReleaseEvent(self, _event) -> None:
        pass

    # ── subclass contract ──────────────────────────────────────────────────

    def _sync_pos_to_cfg(self) -> None:
        """Write current widget position back into self.cfg."""
        raise NotImplementedError

    def _refresh_geometry(self) -> None:
        """Resize and reposition widget to match self.cfg values."""
        raise NotImplementedError

    # ── selection border ───────────────────────────────────────────────────

    def _paint_selection_border(self, painter: QPainter) -> None:
        if not self._selected:
            return
        # Locked items get an orange border to distinguish them from movable items.
        accent = "#ff9800" if self.cfg.get("locked") else "#00bcd4"
        painter.setPen(QPen(QColor(accent), 2, Qt.DashLine))
        painter.setBrush(Qt.NoBrush)
        painter.drawRect(1, 1, self.width() - 2, self.height() - 2)
        h = self._HANDLE
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(accent)))
        for cx, cy in [
            (0, 0), (self.width() - h, 0),
            (0, self.height() - h), (self.width() - h, self.height() - h),
        ]:
            painter.drawRect(cx, cy, h, h)


class IndicatorOverlay(OverlayItem):
    """Filled circle representing a PLC indicator."""
    _PAD = 16

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        d = self.width()
        self.cfg["x"] = round((self.x() + d // 2) / scale)
        self.cfg["y"] = round((self.y() + d // 2) / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        size = self.cfg.get("size", 20)
        d = round((size + self._PAD * 2) * scale)
        self.resize(d, d)
        self.move(
            round(self.cfg.get("x", 0) * scale) - d // 2,
            round(self.cfg.get("y", 0) * scale) - d // 2,
        )

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        scale = self._get_scale()
        size = round(self.cfg.get("size", 20) * scale)
        r  = size // 2
        cx, cy = self.width() // 2, self.height() // 2
        # Drop shadow
        painter.setBrush(QBrush(QColor(0, 0, 0, 60)))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(cx - r + 2, cy - r + 2, size, size)
        # Circle
        painter.setBrush(QBrush(QColor(self.cfg.get("_color", "#00e676"))))
        painter.drawEllipse(cx - r, cy - r, size, size)
        self._paint_selection_border(painter)


class ButtonOverlay(OverlayItem):
    """Rectangle representing a clickable button."""

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        self.cfg["x"] = round(self.x() / scale)
        self.cfg["y"] = round(self.y() / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        self.resize(round(self.cfg.get("width",  100) * scale),
                    round(self.cfg.get("height",  40) * scale))
        self.move(round(self.cfg.get("x", 0) * scale),
                  round(self.cfg.get("y", 0) * scale))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        scale = self._get_scale()
        painter.setBrush(QBrush(QColor(self.cfg.get("color_off", "#b71c1c"))))
        painter.setPen(QPen(QColor("#ffffff"), 1))
        painter.drawRoundedRect(1, 1, self.width() - 2, self.height() - 2, 4, 4)
        f = QFont()
        f.setPointSize(max(6, round(self.cfg.get("font_size", 12) * scale)))
        f.setBold(bool(self.cfg.get("font_bold", False)))
        painter.setFont(f)
        painter.setPen(QColor(self.cfg.get("text_color", "#ffffff")))
        painter.drawText(self.rect(), Qt.AlignCenter, self.cfg.get("label", "Button"))
        self._paint_selection_border(painter)


class AlarmBannerOverlay(OverlayItem):
    """Draggable rectangle representing the alarm banner position."""

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        self.cfg["x"] = round(self.x() / scale)
        self.cfg["y"] = round(self.y() / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        self.resize(round(self.cfg.get("width", 400) * scale),
                    round(self.cfg.get("height", 50) * scale))
        self.move(round(self.cfg.get("x", 10) * scale),
                  round(self.cfg.get("y", 10) * scale))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QBrush(QColor("#1a0000")))
        painter.setPen(QPen(QColor("#ef5350"), 3))
        painter.drawRoundedRect(2, 2, self.width() - 4, self.height() - 4, 4, 4)
        f = QFont()
        f.setPointSize(max(7, round(10 * self._get_scale())))
        f.setBold(True)
        painter.setFont(f)
        painter.setPen(QColor("#ffcdd2"))
        painter.drawText(self.rect(), Qt.AlignCenter, "⚠  ALARM BANNER")
        self._paint_selection_border(painter)


class TextLabelOverlay(OverlayItem):
    """Static text label drawn on the diagram."""
    _PAD = 8

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        self.cfg["x"] = round(self.x() / scale)
        self.cfg["y"] = round(self.y() / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        scaled_pt = max(6, round(self.cfg.get("font_size", 12) * scale))
        f = QFont()
        f.setPointSize(scaled_pt)
        f.setBold(bool(self.cfg.get("bold", False)))
        fm = QFontMetrics(f)
        text = self.cfg.get("text", "")
        w = fm.horizontalAdvance(text) + self._PAD * 2 + 16
        h = fm.height() + self._PAD * 2 + 8
        self.resize(max(60, w), max(28, h))
        self.move(round(self.cfg.get("x", 0) * scale),
                  round(self.cfg.get("y", 0) * scale))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.TextAntialiasing)
        if self._selected:
            painter.fillRect(self.rect(), QColor(0, 0, 0, 70))
        scale = self._get_scale()
        f = QFont()
        f.setPointSize(max(6, round(self.cfg.get("font_size", 12) * scale)))
        f.setBold(bool(self.cfg.get("bold", False)))
        painter.setFont(f)
        painter.setPen(QColor(self.cfg.get("color", "#ffffff")))
        painter.drawText(self.rect(), Qt.AlignCenter, self.cfg.get("text", ""))
        self._paint_selection_border(painter)


class NumericDisplayOverlay(OverlayItem):
    """Read-only display box that shows a live numeric tag value."""
    _PAD = 5

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        self.cfg["x"] = round(self.x() / scale)
        self.cfg["y"] = round(self.y() / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        self.resize(round(self.cfg.get("width",  140) * scale),
                    round(self.cfg.get("height",  52) * scale))
        self.move(round(self.cfg.get("x", 0) * scale),
                  round(self.cfg.get("y", 0) * scale))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        scale = self._get_scale()
        fg = QColor(self.cfg.get("color", "#00bcd4"))
        bg = QColor(self.cfg.get("bg_color", "#0a0a1a"))
        w, h = self.width(), self.height()

        # Background + border
        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(fg, 1))
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 4, 4)

        base_fs = self.cfg.get("font_size", 18)
        scaled_fs = max(6, round(base_fs * scale))
        label = self.cfg.get("label", "")
        val_rect = QRect(self._PAD, 0, w - self._PAD * 2, h)

        if label:
            # Small label line at top
            lf = QFont()
            lf.setPointSize(max(6, round(max(7, base_fs - 7) * scale)))
            painter.setFont(lf)
            label_h = painter.fontMetrics().height() + 2
            painter.setPen(fg.lighter(150))
            painter.drawText(QRect(self._PAD, 3, w - self._PAD * 2, label_h),
                             Qt.AlignLeft | Qt.AlignTop, label)
            val_rect = QRect(self._PAD, 3 + label_h, w - self._PAD * 2, h - label_h - 6)

        # Value (shows "—" in editor since no live data)
        vf = QFont()
        vf.setPointSize(scaled_fs)
        vf.setBold(True)
        painter.setFont(vf)
        painter.setPen(fg)
        painter.drawText(val_rect, Qt.AlignCenter, "—")
        self._paint_selection_border(painter)


class MultiStateOverlay(OverlayItem):
    """
    Circle indicator driven by a DINT tag.
    Each state maps an integer value to a display color (FactoryTalk-style).
    Rendered as a pie chart of all defined state colors in the editor.
    """
    _PAD = 16

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        d = self.width()
        self.cfg["x"] = round((self.x() + d // 2) / scale)
        self.cfg["y"] = round((self.y() + d // 2) / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        size = self.cfg.get("size", 20)
        d = round((size + self._PAD * 2) * scale)
        self.resize(d, d)
        self.move(
            round(self.cfg.get("x", 0) * scale) - d // 2,
            round(self.cfg.get("y", 0) * scale) - d // 2,
        )

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        scale = self._get_scale()
        size = round(self.cfg.get("size", 20) * scale)
        r = size // 2
        cx, cy = self.width() // 2, self.height() // 2
        states = self.cfg.get("states", [])

        # Drop shadow
        painter.setBrush(QBrush(QColor(0, 0, 0, 60)))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(cx - r + 2, cy - r + 2, size, size)

        if not states:
            painter.setBrush(QBrush(QColor(self.cfg.get("default_color", "#444444"))))
            painter.drawEllipse(cx - r, cy - r, size, size)
        elif len(states) == 1:
            painter.setBrush(QBrush(QColor(states[0].get("color", "#444444"))))
            painter.drawEllipse(cx - r, cy - r, size, size)
        else:
            # Pie-chart segments — one per state — so the editor is self-documenting
            n = len(states)
            span = round(5760 / n)   # Qt angle units: 1/16 degree; 5760 = 360°
            pie_rect = QRect(cx - r, cy - r, size, size)
            for i, state in enumerate(states):
                painter.setBrush(QBrush(QColor(state.get("color", "#444444"))))
                painter.drawPie(pie_rect, i * span, span)

        # Thin white outline to distinguish from the solid-color indicator
        painter.setBrush(Qt.NoBrush)
        painter.setPen(QPen(QColor(255, 255, 255, 130), max(1, round(scale * 1.5))))
        painter.drawEllipse(cx - r, cy - r, size, size)

        self._paint_selection_border(painter)


class NumericInputOverlay(OverlayItem):
    """Write-capable display box for a DINT tag — shows pencil indicator in editor."""
    _PAD = 5

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        self.cfg["x"] = round(self.x() / scale)
        self.cfg["y"] = round(self.y() / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        self.resize(round(self.cfg.get("width",  140) * scale),
                    round(self.cfg.get("height",  52) * scale))
        self.move(round(self.cfg.get("x", 0) * scale),
                  round(self.cfg.get("y", 0) * scale))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        scale = self._get_scale()
        fg = QColor(self.cfg.get("color", "#00bcd4"))
        bg = QColor(self.cfg.get("bg_color", "#0a0a1a"))
        w, h = self.width(), self.height()

        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(fg, 1))
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 4, 4)

        base_fs = self.cfg.get("font_size", 18)
        scaled_fs = max(6, round(base_fs * scale))
        label = self.cfg.get("label", "")
        val_rect = QRect(self._PAD, 0, w - self._PAD * 2, h)

        if label:
            lf = QFont()
            lf.setPointSize(max(6, round(max(7, base_fs - 7) * scale)))
            painter.setFont(lf)
            label_h = painter.fontMetrics().height() + 2
            painter.setPen(fg.lighter(150))
            painter.drawText(QRect(self._PAD, 3, w - self._PAD * 2, label_h),
                             Qt.AlignLeft | Qt.AlignTop, label)
            val_rect = QRect(self._PAD, 3 + label_h, w - self._PAD * 2, h - label_h - 6)

        vf = QFont()
        vf.setPointSize(scaled_fs)
        vf.setBold(True)
        painter.setFont(vf)
        painter.setPen(fg)
        painter.drawText(val_rect, Qt.AlignCenter, "—")

        # Pencil indicator (top-right corner)
        pf = QFont()
        pf.setPointSize(max(6, round(8 * scale)))
        painter.setFont(pf)
        painter.setPen(fg.lighter(130))
        painter.drawText(QRect(w - round(16 * scale), 2, round(14 * scale), round(14 * scale)),
                         Qt.AlignRight | Qt.AlignTop, "✎")

        self._paint_selection_border(painter)


class StringDisplayOverlay(OverlayItem):
    """Read-only display box for a STRING tag."""
    _PAD = 5

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        self.cfg["x"] = round(self.x() / scale)
        self.cfg["y"] = round(self.y() / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        self.resize(round(self.cfg.get("width",  200) * scale),
                    round(self.cfg.get("height",  52) * scale))
        self.move(round(self.cfg.get("x", 0) * scale),
                  round(self.cfg.get("y", 0) * scale))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        scale = self._get_scale()
        fg = QColor(self.cfg.get("color", "#00e5ff"))
        bg = QColor(self.cfg.get("bg_color", "#0a0a1a"))
        w, h = self.width(), self.height()

        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(fg, 1))
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 4, 4)

        base_fs = self.cfg.get("font_size", 14)
        scaled_fs = max(6, round(base_fs * scale))
        label = self.cfg.get("label", "")
        val_rect = QRect(self._PAD, 0, w - self._PAD * 2, h)

        if label:
            lf = QFont()
            lf.setPointSize(max(6, round(max(7, base_fs - 4) * scale)))
            painter.setFont(lf)
            label_h = painter.fontMetrics().height() + 2
            painter.setPen(fg.lighter(150))
            painter.drawText(QRect(self._PAD, 3, w - self._PAD * 2, label_h),
                             Qt.AlignLeft | Qt.AlignTop, label)
            val_rect = QRect(self._PAD, 3 + label_h, w - self._PAD * 2, h - label_h - 6)

        vf = QFont()
        vf.setPointSize(scaled_fs)
        painter.setFont(vf)
        painter.setPen(fg)
        painter.drawText(val_rect, Qt.AlignCenter, "—")

        # "ABC" type indicator (top-right corner)
        pf = QFont()
        pf.setPointSize(max(6, round(7 * scale)))
        painter.setFont(pf)
        painter.setPen(fg.lighter(130))
        painter.drawText(QRect(w - round(22 * scale), 2, round(20 * scale), round(12 * scale)),
                         Qt.AlignRight | Qt.AlignTop, "ABC")

        self._paint_selection_border(painter)


class StringInputOverlay(OverlayItem):
    """Write-capable display box for a STRING tag — shows pencil indicator in editor."""
    _PAD = 5

    def __init__(self, cfg: dict, parent: QWidget):
        super().__init__(cfg, parent)
        self._refresh_geometry()

    def _sync_pos_to_cfg(self) -> None:
        scale = self._get_scale()
        self.cfg["x"] = round(self.x() / scale)
        self.cfg["y"] = round(self.y() / scale)

    def _refresh_geometry(self) -> None:
        scale = self._get_scale()
        self.resize(round(self.cfg.get("width",  200) * scale),
                    round(self.cfg.get("height",  52) * scale))
        self.move(round(self.cfg.get("x", 0) * scale),
                  round(self.cfg.get("y", 0) * scale))

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        scale = self._get_scale()
        fg = QColor(self.cfg.get("color", "#00e5ff"))
        bg = QColor(self.cfg.get("bg_color", "#0a0a1a"))
        w, h = self.width(), self.height()

        painter.setBrush(QBrush(bg))
        painter.setPen(QPen(fg, 1))
        painter.drawRoundedRect(1, 1, w - 2, h - 2, 4, 4)

        base_fs = self.cfg.get("font_size", 14)
        scaled_fs = max(6, round(base_fs * scale))
        label = self.cfg.get("label", "")
        val_rect = QRect(self._PAD, 0, w - self._PAD * 2, h)

        if label:
            lf = QFont()
            lf.setPointSize(max(6, round(max(7, base_fs - 4) * scale)))
            painter.setFont(lf)
            label_h = painter.fontMetrics().height() + 2
            painter.setPen(fg.lighter(150))
            painter.drawText(QRect(self._PAD, 3, w - self._PAD * 2, label_h),
                             Qt.AlignLeft | Qt.AlignTop, label)
            val_rect = QRect(self._PAD, 3 + label_h, w - self._PAD * 2, h - label_h - 6)

        vf = QFont()
        vf.setPointSize(scaled_fs)
        painter.setFont(vf)
        painter.setPen(fg)
        painter.drawText(val_rect, Qt.AlignCenter, "—")

        # "ABC" type indicator (top-right corner)
        pf = QFont()
        pf.setPointSize(max(6, round(7 * scale)))
        painter.setFont(pf)
        painter.setPen(fg.lighter(130))
        painter.drawText(QRect(w - round(36 * scale), 2, round(34 * scale), round(12 * scale)),
                         Qt.AlignRight | Qt.AlignTop, "ABC ✎")

        self._paint_selection_border(painter)


# ─────────────────────────────────────────────────────────────────────────────
# Palette
# ─────────────────────────────────────────────────────────────────────────────

class _PaletteIcon(QWidget):
    """Miniature preview drawn for each palette item."""

    def __init__(self, item_type: str, parent=None):
        super().__init__(parent)
        self._type = item_type
        self.setFixedSize(48, 48)

    def paintEvent(self, _event) -> None:
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        w, h = self.width(), self.height()
        if self._type == ITEM_INDICATOR:
            r = w // 2 - 6
            p.setBrush(QBrush(QColor("#00e676")))
            p.setPen(QPen(QColor("#00e676").darker(140), 1))
            p.drawEllipse(w // 2 - r, h // 2 - r, r * 2, r * 2)
        elif self._type == ITEM_BUTTON:
            p.setBrush(QBrush(QColor("#b71c1c")))
            p.setPen(QPen(QColor("#ef9a9a"), 1))
            p.drawRoundedRect(4, h // 3, w - 8, h // 3, 4, 4)
            p.setPen(QColor("#ffffff"))
            f = QFont()
            f.setPointSize(8)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, "BTN")
        elif self._type == ITEM_TEXT_LABEL:
            p.setPen(QColor("#e0e0e0"))
            f = QFont()
            f.setPointSize(11)
            f.setBold(True)
            p.setFont(f)
            p.drawText(self.rect(), Qt.AlignCenter, "T")
        elif self._type == ITEM_NUMERIC:
            p.setBrush(QBrush(QColor("#0a0a1a")))
            p.setPen(QPen(QColor("#00bcd4"), 1))
            p.drawRoundedRect(4, h // 4, w - 8, h // 2, 3, 3)
            p.setPen(QColor("#00bcd4"))
            f = QFont()
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRect(4, h // 4, w - 8, h // 2), Qt.AlignCenter, "123")
        elif self._type == ITEM_MULTISTATE:
            r = w // 2 - 6
            colors = ["#b71c1c", "#00e676", "#ffb300"]
            span = 5760 // 3
            pie_rect = QRect(w // 2 - r, h // 2 - r, r * 2, r * 2)
            p.setPen(Qt.NoPen)
            for i, color in enumerate(colors):
                p.setBrush(QBrush(QColor(color)))
                p.drawPie(pie_rect, i * span, span)
            p.setBrush(Qt.NoBrush)
            p.setPen(QPen(QColor(200, 200, 200, 180), 1))
            p.drawEllipse(w // 2 - r, h // 2 - r, r * 2, r * 2)
        elif self._type == ITEM_NUMERIC_INPUT:
            p.setBrush(QBrush(QColor("#0a0a1a")))
            p.setPen(QPen(QColor("#00bcd4"), 1))
            p.drawRoundedRect(4, h // 4, w - 8, h // 2, 3, 3)
            p.setPen(QColor("#00bcd4"))
            f = QFont()
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRect(4, h // 4, w - 14, h // 2), Qt.AlignCenter, "123")
            f2 = QFont()
            f2.setPointSize(7)
            p.setFont(f2)
            p.drawText(QRect(w - 14, h // 4 + 2, 12, 12), Qt.AlignRight | Qt.AlignTop, "✎")
        elif self._type == ITEM_STRING_DISPLAY:
            p.setBrush(QBrush(QColor("#0a0a1a")))
            p.setPen(QPen(QColor("#00e5ff"), 1))
            p.drawRoundedRect(4, h // 4, w - 8, h // 2, 3, 3)
            p.setPen(QColor("#00e5ff"))
            f = QFont()
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRect(4, h // 4, w - 8, h // 2), Qt.AlignCenter, "ABC")
        elif self._type == ITEM_STRING_INPUT:
            p.setBrush(QBrush(QColor("#0a0a1a")))
            p.setPen(QPen(QColor("#00e5ff"), 1))
            p.drawRoundedRect(4, h // 4, w - 8, h // 2, 3, 3)
            p.setPen(QColor("#00e5ff"))
            f = QFont()
            f.setPointSize(9)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRect(4, h // 4, w - 14, h // 2), Qt.AlignCenter, "ABC")
            f2 = QFont()
            f2.setPointSize(7)
            p.setFont(f2)
            p.drawText(QRect(w - 14, h // 4 + 2, 12, 12), Qt.AlignRight | Qt.AlignTop, "✎")
        elif self._type == ITEM_ALARM_BANNER:
            p.setBrush(QBrush(QColor("#3a0000")))
            p.setPen(QPen(QColor("#ef5350"), 2))
            p.drawRoundedRect(3, h // 3, w - 6, h // 3, 3, 3)
            p.setPen(QColor("#ffcdd2"))
            f = QFont()
            f.setPointSize(7)
            f.setBold(True)
            p.setFont(f)
            p.drawText(QRect(3, h // 3, w - 6, h // 3), Qt.AlignCenter, "⚠ ALM")


class PaletteItemWidget(QFrame):
    """Draggable palette item that initiates a Qt drag operation."""

    def __init__(self, item_type: str, label: str, parent=None):
        super().__init__(parent)
        self.item_type = item_type
        self.setFixedSize(84, 92)
        self.setFrameShape(QFrame.StyledPanel)
        self.setCursor(Qt.OpenHandCursor)
        self.setToolTip(f"Drag onto canvas to place a {label}")
        self.setStyleSheet(
            "QFrame { background: #1a1a2e; border: 1px solid #444; border-radius: 4px; }"
            "QFrame:hover { border-color: #00bcd4; background: #212140; }"
        )
        lay = QVBoxLayout(self)
        lay.setSpacing(2)
        lay.setContentsMargins(4, 6, 4, 4)
        icon = _PaletteIcon(item_type)
        lbl  = QLabel(label)
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setWordWrap(True)
        lbl.setStyleSheet(
            "font-size: 10px; color: #ccc; border: none; background: transparent;"
        )
        lay.addWidget(icon, 0, Qt.AlignCenter)
        lay.addWidget(lbl,  0, Qt.AlignCenter)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self._start = event.pos()

    def mouseMoveEvent(self, event) -> None:
        if not (event.buttons() & Qt.LeftButton):
            return
        drag = QDrag(self)
        mime = QMimeData()
        mime.setData(PALETTE_MIME, self.item_type.encode())
        drag.setMimeData(mime)
        px = QPixmap(self.size())
        self.render(px)
        drag.setPixmap(px)
        drag.setHotSpot(event.pos())
        drag.exec_(Qt.CopyAction)


# ─────────────────────────────────────────────────────────────────────────────
# Editor canvas
# ─────────────────────────────────────────────────────────────────────────────

class EditorCanvas(QWidget):
    """
    Canvas displaying the background image to scale with draggable overlay items.
    Accepts drops from PaletteItemWidget.
    """
    item_selected = pyqtSignal(object)   # OverlayItem or None
    items_changed = pyqtSignal()
    zoom_changed  = pyqtSignal()         # emitted whenever _scale changes

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFocusPolicy(Qt.StrongFocus)
        self._bg_pixmap: Optional[QPixmap] = None
        self._display_pixmap: Optional[QPixmap] = None   # scaled for display
        self._scale: float = 1.0
        self._overlays: List[OverlayItem] = []
        self._selected: Optional[OverlayItem] = None   # focus item (single, for properties)
        self._selection: set = set()                   # all currently selected overlays
        self.setMinimumSize(400, 300)

    # ── image ──────────────────────────────────────────────────────────────

    def load_image(self, path: str, max_size=None) -> bool:
        px = QPixmap(path)
        if px.isNull():
            return False
        self._bg_pixmap = px
        iw, ih = px.width(), px.height()
        if max_size:
            mw, mh = max_size
            scale = min(mw / iw, mh / ih, 1.0)   # auto-fit: never upscale
        else:
            scale = 1.0
        self._apply_scale(scale)
        return True

    def get_scale(self) -> float:
        return self._scale

    def get_zoom_pct(self) -> int:
        return round(self._scale * 100)

    def _apply_scale(self, scale: float) -> None:
        """Internal: set _scale, rebuild display pixmap, refresh overlays, emit signal."""
        self._scale = max(0.1, min(5.0, scale))
        if self._bg_pixmap:
            iw, ih = self._bg_pixmap.width(), self._bg_pixmap.height()
            s = self._scale
            self._display_pixmap = self._bg_pixmap.scaled(
                max(1, round(iw * s)), max(1, round(ih * s)),
                Qt.KeepAspectRatio, Qt.SmoothTransformation,
            )
            self.setFixedSize(self._display_pixmap.size())
        for overlay in self._overlays:
            overlay._refresh_geometry()
        self.update()
        self.zoom_changed.emit()

    def set_zoom(self, scale: float) -> None:
        """Explicitly set zoom to scale in [0.1, 5.0]."""
        if self._bg_pixmap:
            self._apply_scale(scale)

    def zoom_in(self) -> None:
        new_pct = min(500, round(self._scale * 100) + 10)
        self.set_zoom(new_pct / 100)

    def zoom_out(self) -> None:
        new_pct = max(10, round(self._scale * 100) - 10)
        self.set_zoom(new_pct / 100)

    def rescale(self, max_size: tuple) -> None:
        """Auto-fit: recompute scale from _bg_pixmap to fill max_size (never upscale)."""
        if not self._bg_pixmap:
            return
        iw, ih = self._bg_pixmap.width(), self._bg_pixmap.height()
        mw, mh = max_size
        self._apply_scale(min(mw / iw, mh / ih, 1.0))

    def clear_image(self) -> None:
        self._bg_pixmap = None
        self._display_pixmap = None
        self._scale = 1.0
        self.setMinimumSize(400, 300)
        self.setMaximumSize(16777215, 16777215)
        self.resize(400, 300)
        self.update()
        self.zoom_changed.emit()

    # ── overlays ───────────────────────────────────────────────────────────

    def add_overlay(self, overlay: OverlayItem) -> None:
        overlay.setParent(self)
        overlay.selected_signal.connect(self._select)
        overlay.moved_signal.connect(lambda _: self.items_changed.emit())
        overlay.show()
        self._overlays.append(overlay)
        self.items_changed.emit()

    def remove_overlay(self, overlay: OverlayItem) -> None:
        if overlay in self._overlays:
            self._overlays.remove(overlay)
        self._selection.discard(overlay)
        if self._selected is overlay:
            self._selected = next(iter(self._selection), None)
        if len(self._selection) == 1:
            self.item_selected.emit(self._selected)
        else:
            self.item_selected.emit(None)
        overlay.hide()
        overlay.deleteLater()
        self.items_changed.emit()

    def clear_overlays(self) -> None:
        for ov in list(self._overlays):
            ov.hide()
            ov.deleteLater()
        self._overlays.clear()
        self._selection.clear()
        self._selected = None
        self.item_selected.emit(None)

    def get_overlays(self) -> List[OverlayItem]:
        return list(self._overlays)

    def _select(self, overlay: OverlayItem, force_single: bool = False) -> None:
        """Select an overlay, supporting Ctrl+click multi-select.

        *force_single* bypasses the Ctrl check (used when creating new items).
        """
        ctrl = (not force_single) and bool(
            QApplication.keyboardModifiers() & Qt.ControlModifier
        )
        if ctrl:
            if overlay in self._selection:
                # Ctrl-click on selected item → deselect it
                self._selection.discard(overlay)
                overlay.set_selected(False)
                self._selected = next(iter(self._selection), None)
            else:
                # Ctrl-click on unselected item → add to selection
                self._selection.add(overlay)
                overlay.set_selected(True)
                self._selected = overlay
        else:
            # Regular click → replace selection with just this item
            for ov in self._selection:
                if ov is not overlay:
                    ov.set_selected(False)
            self._selection = {overlay}
            self._selected = overlay
            overlay.set_selected(True)

        # Emit single overlay for properties panel only when exactly one is selected
        if len(self._selection) == 1:
            self.item_selected.emit(self._selected)
        else:
            self.item_selected.emit(None)
        self.setFocus()

    def deselect_all(self) -> None:
        for ov in self._selection:
            ov.set_selected(False)
        self._selection.clear()
        self._selected = None
        self.item_selected.emit(None)

    # ── drag-and-drop from palette ─────────────────────────────────────────

    def dragEnterEvent(self, event) -> None:
        if event.mimeData().hasFormat(PALETTE_MIME):
            event.acceptProposedAction()

    def dragMoveEvent(self, event) -> None:
        if event.mimeData().hasFormat(PALETTE_MIME):
            event.acceptProposedAction()

    def dropEvent(self, event) -> None:
        if not event.mimeData().hasFormat(PALETTE_MIME):
            return
        item_type = bytes(event.mimeData().data(PALETTE_MIME)).decode()
        self._create_at(item_type, event.pos().x(), event.pos().y())
        event.acceptProposedAction()

    def _create_at(self, item_type: str, x: int, y: int) -> None:
        # x, y are canvas (scaled) pixels — convert to original-image pixels for cfg
        s = self._scale
        ox, oy = round(x / s), round(y / s)
        if item_type == ITEM_INDICATOR:
            cfg = copy.deepcopy(_DEFAULT_INDICATOR)
            cfg["x"], cfg["y"] = ox, oy
            overlay: OverlayItem = IndicatorOverlay(cfg, self)
        elif item_type == ITEM_MULTISTATE:
            cfg = copy.deepcopy(_DEFAULT_MULTISTATE)
            cfg["x"], cfg["y"] = ox, oy
            overlay = MultiStateOverlay(cfg, self)
        elif item_type == ITEM_BUTTON:
            cfg = copy.deepcopy(_DEFAULT_BUTTON)
            cfg["x"] = round((x - cfg["width"]  * s / 2) / s)
            cfg["y"] = round((y - cfg["height"] * s / 2) / s)
            overlay = ButtonOverlay(cfg, self)
        elif item_type == ITEM_TEXT_LABEL:
            cfg = copy.deepcopy(_DEFAULT_TEXT)
            cfg["x"], cfg["y"] = ox, oy
            overlay = TextLabelOverlay(cfg, self)
        elif item_type == ITEM_NUMERIC:
            cfg = copy.deepcopy(_DEFAULT_NUMERIC)
            cfg["x"] = round((x - cfg["width"]  * s / 2) / s)
            cfg["y"] = round((y - cfg["height"] * s / 2) / s)
            overlay = NumericDisplayOverlay(cfg, self)
        elif item_type == ITEM_NUMERIC_INPUT:
            cfg = copy.deepcopy(_DEFAULT_NUMERIC_INPUT)
            cfg["x"] = round((x - cfg["width"]  * s / 2) / s)
            cfg["y"] = round((y - cfg["height"] * s / 2) / s)
            overlay = NumericInputOverlay(cfg, self)
        elif item_type == ITEM_STRING_DISPLAY:
            cfg = copy.deepcopy(_DEFAULT_STRING_DISPLAY)
            cfg["x"] = round((x - cfg["width"]  * s / 2) / s)
            cfg["y"] = round((y - cfg["height"] * s / 2) / s)
            overlay = StringDisplayOverlay(cfg, self)
        elif item_type == ITEM_STRING_INPUT:
            cfg = copy.deepcopy(_DEFAULT_STRING_INPUT)
            cfg["x"] = round((x - cfg["width"]  * s / 2) / s)
            cfg["y"] = round((y - cfg["height"] * s / 2) / s)
            overlay = StringInputOverlay(cfg, self)
        elif item_type == ITEM_ALARM_BANNER:
            # Only one alarm banner allowed — remove any existing one first
            for existing in list(self._overlays):
                if existing.cfg.get("type") == ITEM_ALARM_BANNER:
                    self.remove_overlay(existing)
            cfg = copy.deepcopy(_DEFAULT_ALARM_BANNER)
            cfg["x"] = round((x - cfg["width"]  * s / 2) / s)
            cfg["y"] = round((y - cfg["height"] * s / 2) / s)
            overlay = AlarmBannerOverlay(cfg, self)
        else:
            return
        self.add_overlay(overlay)
        self._select(overlay, force_single=True)

    # ── click on empty canvas → deselect; keyboard → arrow-key nudge ──────

    def mousePressEvent(self, event) -> None:
        self.deselect_all()
        self.setFocus()

    def keyPressEvent(self, event) -> None:
        key = event.key()
        if key not in (Qt.Key_Left, Qt.Key_Right, Qt.Key_Up, Qt.Key_Down):
            super().keyPressEvent(event)
            return
        step = 10 if event.modifiers() & Qt.ShiftModifier else 1
        dx = (-step if key == Qt.Key_Left  else
               step if key == Qt.Key_Right else 0)
        dy = (-step if key == Qt.Key_Up    else
               step if key == Qt.Key_Down  else 0)
        moved = False
        for ov in self._selection:
            if ov.cfg.get("locked"):
                continue
            ov.cfg["x"] = ov.cfg.get("x", 0) + dx
            ov.cfg["y"] = ov.cfg.get("y", 0) + dy
            ov._refresh_geometry()
            ov.update()
            moved = True
        if moved:
            self.items_changed.emit()

    # ── paint ─────────────────────────────────────────────────────────────

    def paintEvent(self, _event) -> None:
        painter = QPainter(self)
        if self._display_pixmap and not self._display_pixmap.isNull():
            painter.drawPixmap(self.rect(), self._display_pixmap)
        else:
            painter.fillRect(self.rect(), QColor("#1a1a2e"))
            painter.setPen(QColor("#555577"))
            painter.drawText(
                self.rect(), Qt.AlignCenter,
                "No background image\nLoad an image via the toolbar above",
            )

    # ── Ctrl+scroll zoom ──────────────────────────────────────────────────

    def wheelEvent(self, event) -> None:
        if event.modifiers() & Qt.ControlModifier:
            steps = event.angleDelta().y() / 120   # ±1 per notch
            new_pct = max(10, min(500, round(self._scale * 100) + round(steps * 10)))
            self.set_zoom(new_pct / 100)
            event.accept()
        else:
            super().wheelEvent(event)


# ─────────────────────────────────────────────────────────────────────────────
# Properties panel
# ─────────────────────────────────────────────────────────────────────────────

class PropertiesPanel(QWidget):
    """Right-side panel showing editable fields for the selected overlay item."""
    properties_changed = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self._overlay: Optional[OverlayItem] = None
        self._widgets: Dict[str, QWidget] = {}
        self._blocking = False

        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)
        root.setSpacing(6)

        hdr = QLabel("Properties")
        hdr.setStyleSheet("font-weight: bold; font-size: 13px;")
        root.addWidget(hdr)

        self._form_parent = QWidget()
        self._form = QFormLayout(self._form_parent)
        self._form.setContentsMargins(0, 4, 0, 0)
        self._form.setSpacing(6)
        root.addWidget(self._form_parent)

        self.delete_btn = QPushButton("Delete Item")
        self.delete_btn.setStyleSheet(
            "QPushButton { background: #c62828; color: #fff; border-radius: 4px;"
            " padding: 4px; }"
            "QPushButton:hover { background: #ef5350; }"
        )
        self.delete_btn.hide()
        root.addWidget(self.delete_btn)

        self.convert_btn = QPushButton("→ Switch to Multi-State")
        self.convert_btn.setStyleSheet(
            "QPushButton { background: #1565c0; color: #fff; border-radius: 4px;"
            " padding: 4px; }"
            "QPushButton:hover { background: #1976d2; }"
        )
        self.convert_btn.setToolTip(
            "Replace this indicator with a Multi-State indicator,\n"
            "keeping the same tag, position, and size."
        )
        self.convert_btn.hide()
        root.addWidget(self.convert_btn)
        root.addStretch()

        self._show_placeholder()

    # ── public API ─────────────────────────────────────────────────────────

    def set_overlay(self, overlay: Optional[OverlayItem]) -> None:
        """Rebuild the form for the given overlay (or show placeholder if None)."""
        self._overlay = overlay
        self._clear_form()
        if overlay is None:
            self._show_placeholder()
            self.delete_btn.hide()
            self.convert_btn.hide()
            return

        self.delete_btn.show()
        cfg = overlay.cfg
        t   = cfg.get("type", "")

        if t == ITEM_INDICATOR:
            self._row_str("tag",      "Tag:",        cfg.get("tag",    ""))
            self._row_int("x",        "X:",           cfg.get("x",    0))
            self._row_int("y",        "Y:",           cfg.get("y",    0))
            self._row_int("size",     "Size (px):",   cfg.get("size", 20))
            self._row_bool("locked",  "Lock Position:", cfg.get("locked", False))
            self.convert_btn.show()

        elif t == ITEM_BUTTON:
            self._row_str("label",      "Label:",       cfg.get("label",     "Button"))
            self._row_str("write_tag",  "Write Tag:",   cfg.get("write_tag", ""))
            self._row_str("state_tag",  "State Tag:",   cfg.get("state_tag", ""))
            self._row_int("x",          "X:",           cfg.get("x",      0))
            self._row_int("y",          "Y:",           cfg.get("y",      0))
            self._row_int("width",      "Width:",       cfg.get("width",  100))
            self._row_int("height",     "Height:",      cfg.get("height",  40))
            self._row_int("font_size",  "Font Size:",   cfg.get("font_size", 12))
            self._row_color("color_on",   "Color ON:",    cfg.get("color_on",   "#00e676"))
            self._row_color("color_off",  "Color OFF:",   cfg.get("color_off",  "#b71c1c"))
            self._row_color("text_color", "Text Color:",  cfg.get("text_color", "#ffffff"))
            self._row_bool("momentary",   "Momentary:",   cfg.get("momentary",  False))
            self._row_bool("locked",      "Lock Position:", cfg.get("locked", False))

        elif t == ITEM_TEXT_LABEL:
            self._row_str("text",      "Text:",        cfg.get("text",  "Label"))
            self._row_int("x",         "X:",           cfg.get("x",    0))
            self._row_int("y",         "Y:",           cfg.get("y",    0))
            self._row_int("font_size", "Font Size:",   cfg.get("font_size", 12))
            self._row_color("color",   "Color:",       cfg.get("color", "#ffffff"))
            self._row_bool("locked",   "Lock Position:", cfg.get("locked", False))

        elif t == ITEM_NUMERIC:
            self._row_str("tag",       "Tag:",         cfg.get("tag",   ""))
            self._row_str("label",     "Label:",       cfg.get("label", ""))
            self._row_int("x",         "X:",           cfg.get("x",    0))
            self._row_int("y",         "Y:",           cfg.get("y",    0))
            self._row_int("width",     "Width:",       cfg.get("width",  140))
            self._row_int("height",    "Height:",      cfg.get("height",  52))
            self._row_int("font_size", "Font Size:",   cfg.get("font_size", 18))
            self._row_color("color",   "Color:",       cfg.get("color",    "#00bcd4"))
            self._row_color("bg_color","Background:",  cfg.get("bg_color", "#0a0a1a"))
            self._row_bool("locked",   "Lock Position:", cfg.get("locked", False))

        elif t == ITEM_MULTISTATE:
            self._row_str("tag",           "Tag (DINT):",   cfg.get("tag",  ""))
            self._row_int("x",             "X:",            cfg.get("x",    0))
            self._row_int("y",             "Y:",            cfg.get("y",    0))
            self._row_int("size",          "Size (px):",    cfg.get("size", 30))
            self._row_color("default_color","Default Color:",cfg.get("default_color","#444444"))
            self._row_states(cfg)
            self._row_bool("locked",       "Lock Position:", cfg.get("locked", False))
            self.convert_btn.hide()

        elif t == ITEM_NUMERIC_INPUT:
            self._row_str("write_tag",  "Write Tag:",   cfg.get("write_tag",  ""))
            self._row_str("display_tag","Display Tag:",  cfg.get("display_tag",""))
            self._row_str("label",      "Label:",        cfg.get("label", ""))
            self._row_int("x",          "X:",            cfg.get("x",    0))
            self._row_int("y",          "Y:",            cfg.get("y",    0))
            self._row_int("width",      "Width:",        cfg.get("width",  140))
            self._row_int("height",     "Height:",       cfg.get("height",  52))
            self._row_int("font_size",  "Font Size:",    cfg.get("font_size", 18))
            self._row_color("color",    "Color:",        cfg.get("color",    "#00bcd4"))
            self._row_color("bg_color", "Background:",   cfg.get("bg_color", "#0a0a1a"))
            self._row_bool("locked",    "Lock Position:", cfg.get("locked", False))
            self.convert_btn.hide()

        elif t == ITEM_STRING_DISPLAY:
            self._row_str("tag",        "Tag:",          cfg.get("tag",  ""))
            self._row_str("label",      "Label:",        cfg.get("label", ""))
            self._row_int("x",          "X:",            cfg.get("x",    0))
            self._row_int("y",          "Y:",            cfg.get("y",    0))
            self._row_int("width",      "Width:",        cfg.get("width",  200))
            self._row_int("height",     "Height:",       cfg.get("height",  52))
            self._row_int("font_size",  "Font Size:",    cfg.get("font_size", 14))
            self._row_color("color",    "Color:",        cfg.get("color",    "#00e5ff"))
            self._row_color("bg_color", "Background:",   cfg.get("bg_color", "#0a0a1a"))
            self._row_bool("locked",    "Lock Position:", cfg.get("locked", False))
            self.convert_btn.hide()

        elif t == ITEM_STRING_INPUT:
            self._row_str("write_tag",  "Write Tag:",    cfg.get("write_tag",  ""))
            self._row_str("display_tag","Display Tag:",  cfg.get("display_tag",""))
            self._row_str("label",      "Label:",        cfg.get("label", ""))
            self._row_int("x",          "X:",            cfg.get("x",    0))
            self._row_int("y",          "Y:",            cfg.get("y",    0))
            self._row_int("width",      "Width:",        cfg.get("width",  200))
            self._row_int("height",     "Height:",       cfg.get("height",  52))
            self._row_int("font_size",  "Font Size:",    cfg.get("font_size", 14))
            self._row_color("color",    "Color:",        cfg.get("color",    "#00e5ff"))
            self._row_color("bg_color", "Background:",   cfg.get("bg_color", "#0a0a1a"))
            self._row_bool("locked",    "Lock Position:", cfg.get("locked", False))
            self.convert_btn.hide()

        else:
            self.convert_btn.hide()

    def sync_from_overlay(self) -> None:
        """Update numeric/text field values from overlay.cfg (e.g. after drag)."""
        if not self._overlay:
            return
        cfg = self._overlay.cfg
        self._blocking = True
        try:
            for key, widget in self._widgets.items():
                val = cfg.get(key)
                if val is None:
                    continue
                if isinstance(widget, QSpinBox):
                    widget.setValue(int(val))
                elif isinstance(widget, QLineEdit):
                    widget.setText(str(val))
                elif isinstance(widget, QCheckBox):
                    widget.setChecked(bool(val))
        finally:
            self._blocking = False

    # ── form building helpers ──────────────────────────────────────────────

    def _show_placeholder(self) -> None:
        lbl = QLabel("Select an item\non the canvas")
        lbl.setAlignment(Qt.AlignCenter)
        lbl.setStyleSheet("color: #777;")
        self._form.addRow(lbl)

    def _clear_form(self) -> None:
        count = self._form.rowCount()
        for _ in range(count):
            self._form.removeRow(0)
        self._widgets.clear()

    def _row_bool(self, key: str, label: str, value: bool) -> None:
        w = QCheckBox()
        w.setChecked(bool(value))
        w.toggled.connect(lambda v, k=key: self._on_bool(k, v))
        self._form.addRow(label, w)
        self._widgets[key] = w

    def _row_str(self, key: str, label: str, value: str) -> None:
        w = QLineEdit(str(value))
        w.textChanged.connect(lambda v, k=key: self._on_str(k, v))
        self._form.addRow(label, w)
        self._widgets[key] = w

    def _row_int(self, key: str, label: str, value: int) -> None:
        w = QSpinBox()
        w.setRange(-9999, 9999)
        w.setValue(int(value))
        w.valueChanged.connect(lambda v, k=key: self._on_int(k, v))
        self._form.addRow(label, w)
        self._widgets[key] = w

    def _row_color(self, key: str, label: str, value: str) -> None:
        btn = QPushButton(value)
        btn.setFixedHeight(24)
        btn.setStyleSheet(
            f"QPushButton {{ background: {value}; color: #fff;"
            f" border: 1px solid #666; border-radius: 3px; font-size: 10px; }}"
        )
        btn.clicked.connect(lambda _, k=key, b=btn: self._on_color(k, b))
        self._form.addRow(label, btn)
        self._widgets[key] = btn

    def _row_states(self, cfg: dict) -> None:
        """Build the state-list editor for a multistate indicator."""
        outer = QWidget()
        outer_v = QVBoxLayout(outer)
        outer_v.setContentsMargins(0, 4, 0, 2)
        outer_v.setSpacing(3)

        hdr = QLabel("States  (value → color):")
        hdr.setStyleSheet("color: #888; font-size: 10px; font-weight: bold;")
        outer_v.addWidget(hdr)

        rows_widget = QWidget()
        rows_vbox = QVBoxLayout(rows_widget)
        rows_vbox.setContentsMargins(0, 0, 0, 0)
        rows_vbox.setSpacing(2)
        outer_v.addWidget(rows_widget)

        def rebuild_rows() -> None:
            # Remove all existing row widgets
            while rows_vbox.count():
                item = rows_vbox.takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
            # Re-create one row per state
            for idx, state in enumerate(cfg.get("states", [])):
                row = QWidget()
                rl = QHBoxLayout(row)
                rl.setContentsMargins(0, 0, 0, 0)
                rl.setSpacing(4)

                spin = QSpinBox()
                spin.setRange(-2_147_483_648, 2_147_483_647)
                spin.setValue(int(state.get("value", idx)))
                spin.setFixedWidth(60)
                spin.setToolTip("Integer value that triggers this color")
                rl.addWidget(spin)

                clr = state.get("color", "#888888")
                color_btn = QPushButton(clr)
                color_btn.setFixedHeight(22)
                color_btn.setStyleSheet(
                    f"QPushButton {{ background: {clr}; color: #fff;"
                    f" border: 1px solid #666; border-radius: 2px; font-size: 9px; }}"
                )
                rl.addWidget(color_btn, 1)

                del_btn = QPushButton("×")
                del_btn.setFixedSize(22, 22)
                del_btn.setStyleSheet(
                    "QPushButton { font-size: 14px; color: #ef5350; border: none;"
                    " background: transparent; }"
                )
                rl.addWidget(del_btn)
                rows_vbox.addWidget(row)

                def on_value(v, i=idx):
                    if not self._blocking and self._overlay:
                        cfg.setdefault("states", [])[i]["value"] = v
                        self._overlay.update()
                        self.properties_changed.emit()

                def on_color_click(i, b):
                    if not self._overlay:
                        return
                    states = cfg.setdefault("states", [])
                    c = QColorDialog.getColor(QColor(states[i].get("color", "#fff")),
                                              self, "Choose state color")
                    if c.isValid():
                        h = c.name()
                        states[i]["color"] = h
                        b.setText(h)
                        b.setStyleSheet(
                            f"QPushButton {{ background: {h}; color: #fff;"
                            f" border: 1px solid #666; border-radius: 2px; font-size: 9px; }}"
                        )
                        self._overlay.update()
                        self.properties_changed.emit()

                def on_delete(i):
                    if self._overlay:
                        states = cfg.setdefault("states", [])
                        if 0 <= i < len(states):
                            states.pop(i)
                        self._overlay.update()
                        self.properties_changed.emit()
                    rebuild_rows()

                spin.valueChanged.connect(on_value)
                # clicked emits a 'checked' bool — use lambdas to discard it
                # so the captured index is not overwritten by False (= 0)
                color_btn.clicked.connect(lambda _, i=idx, b=color_btn: on_color_click(i, b))
                del_btn.clicked.connect(lambda _, i=idx: on_delete(i))

        rebuild_rows()

        add_btn = QPushButton("+ Add State")
        add_btn.setFixedHeight(24)
        add_btn.setStyleSheet("font-size: 10px;")

        def on_add():
            if not self._overlay:
                return
            states = cfg.setdefault("states", [])
            next_val = max((s.get("value", 0) for s in states), default=-1) + 1
            states.append({"value": next_val, "color": "#888888"})
            self._overlay.update()
            self.properties_changed.emit()
            rebuild_rows()

        add_btn.clicked.connect(on_add)
        outer_v.addWidget(add_btn)

        self._form.addRow(outer)

    # ── change handlers ────────────────────────────────────────────────────

    def _on_bool(self, key: str, value: bool) -> None:
        if self._overlay and not self._blocking:
            self._overlay.cfg[key] = value
            self._overlay._update_cursor()
            self._overlay.update()
            self.properties_changed.emit()

    def _on_str(self, key: str, value: str) -> None:
        if self._overlay and not self._blocking:
            self._overlay.cfg[key] = value
            self._overlay._refresh_geometry()
            self._overlay.update()
            self.properties_changed.emit()

    def _on_int(self, key: str, value: int) -> None:
        if self._overlay and not self._blocking:
            self._overlay.cfg[key] = value
            self._overlay._refresh_geometry()
            self._overlay.update()
            self.properties_changed.emit()

    def _on_color(self, key: str, btn: QPushButton) -> None:
        if not self._overlay:
            return
        current = self._overlay.cfg.get(key, "#ffffff")
        color = QColorDialog.getColor(QColor(current), self, f"Choose {key}")
        if color.isValid():
            h = color.name()
            btn.setText(h)
            btn.setStyleSheet(
                f"QPushButton {{ background: {h}; color: #fff;"
                f" border: 1px solid #666; border-radius: 3px; font-size: 10px; }}"
            )
            self._overlay.cfg[key] = h
            self._overlay.update()
            self.properties_changed.emit()


# ─────────────────────────────────────────────────────────────────────────────
# Main editor dialog
# ─────────────────────────────────────────────────────────────────────────────

class DiagramEditorDialog(QDialog):
    """
    Modal visual editor for the HMI diagram layout.

    Opens from MainWindow via the "Edit Diagram" button.
    Saves directly to config.json; restart the HMI to apply changes.
    """

    def __init__(self, config_path: str, project_root: str, parent=None):
        super().__init__(parent)
        self._config_path  = config_path
        self._project_root = project_root
        self._image_path   = ""

        self.setWindowTitle("Diagram Editor")
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        self.resize(1200, 800)
        self.setMinimumSize(900, 600)

        self._build_ui()
        self._load()

    # ── UI construction ────────────────────────────────────────────────────

    def _build_ui(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)
        root.addWidget(self._make_toolbar())

        splitter = QSplitter(Qt.Horizontal)

        splitter.addWidget(self._make_palette())

        # Canvas in scroll area (signals connected after _props is created)
        self._canvas = EditorCanvas()
        scroll = QScrollArea()
        scroll.setWidget(self._canvas)
        scroll.setWidgetResizable(False)
        scroll.setAlignment(Qt.AlignCenter)
        scroll.setStyleSheet("QScrollArea { background: #111; }")
        self._scroll = scroll
        splitter.addWidget(scroll)

        # Properties
        self._props = PropertiesPanel()
        self._props.properties_changed.connect(self._mark_dirty)
        self._props.delete_btn.clicked.connect(self._delete_selected)
        self._props.convert_btn.clicked.connect(self._convert_indicator_to_multistate)
        self._props.setMinimumWidth(200)
        self._props.setMaximumWidth(280)
        splitter.addWidget(self._props)

        # Wire canvas signals now that both _canvas and _props exist
        self._canvas.item_selected.connect(self._on_item_selected)
        self._canvas.items_changed.connect(self._mark_dirty)
        self._canvas.items_changed.connect(self._sync_props)
        self._canvas.zoom_changed.connect(self._update_zoom_ui)

        splitter.setStretchFactor(0, 0)
        splitter.setStretchFactor(1, 1)
        splitter.setStretchFactor(2, 0)
        splitter.setSizes([100, 860, 240])

        root.addWidget(splitter, 1)

        # Debounce timer for dynamic canvas rescaling on window resize
        self._resize_timer = QTimer(self)
        self._resize_timer.setSingleShot(True)
        self._resize_timer.timeout.connect(self._on_resize_timeout)

    def _make_toolbar(self) -> QWidget:
        bar = QWidget()
        bar.setFixedHeight(50)
        bar.setStyleSheet("background: #0d0d1a; border-bottom: 1px solid #333;")
        lay = QHBoxLayout(bar)
        lay.setContentsMargins(10, 6, 10, 6)
        lay.setSpacing(8)

        def btn(text, cb, tip=""):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(cb)
            return b

        lay.addWidget(btn("Load Image…", self._load_image,
                          "Load a PNG/JPG as the background diagram image\n"
                          "(auto-scaled to fit; use +/− to zoom)"))
        lay.addWidget(btn("Clear Image",  self._clear_image,
                          "Remove the background image"))
        lay.addWidget(btn("Clear All",    self._clear_all,
                          "Remove all indicators, buttons, and text labels"))
        lay.addStretch()

        # ── Zoom controls: [Reset 100%] [−] [50%] [+] ──
        # Reset sits to the left of −; always occupies fixed space so − never moves.
        self._reset_zoom_btn = QPushButton("Reset 100%")
        self._reset_zoom_btn.setFixedSize(90, 28)
        self._reset_zoom_btn.setToolTip("Reset to original image size (1:1 pixels)")
        self._reset_zoom_btn.setEnabled(False)
        self._reset_zoom_btn.setStyleSheet(
            "QPushButton { background: transparent; color: transparent; border: none; }"
        )
        self._reset_zoom_btn.clicked.connect(lambda: self._canvas.set_zoom(1.0))
        lay.addWidget(self._reset_zoom_btn)

        zoom_out_btn = QPushButton("−")
        zoom_out_btn.setFixedSize(32, 28)
        zoom_out_btn.setStyleSheet(
            "QPushButton { font-size: 16px; font-weight: bold; padding: 0px; }"
        )
        zoom_out_btn.setToolTip("Zoom out 10%  (Ctrl+Scroll)")
        zoom_out_btn.clicked.connect(lambda: self._canvas.zoom_out())
        lay.addWidget(zoom_out_btn)

        self._zoom_lbl = QLabel("100%")
        self._zoom_lbl.setFixedWidth(52)
        self._zoom_lbl.setAlignment(Qt.AlignCenter)
        self._zoom_lbl.setStyleSheet("color: #ccc; font-size: 11px;")
        lay.addWidget(self._zoom_lbl)

        zoom_in_btn = QPushButton("+")
        zoom_in_btn.setFixedSize(32, 28)
        zoom_in_btn.setStyleSheet(
            "QPushButton { font-size: 16px; font-weight: bold; padding: 0px; }"
        )
        zoom_in_btn.setToolTip("Zoom in 10%  (Ctrl+Scroll)")
        zoom_in_btn.clicked.connect(lambda: self._canvas.zoom_in())
        lay.addWidget(zoom_in_btn)

        self._img_size_lbl = QLabel("")
        self._img_size_lbl.setStyleSheet("color: #555; font-size: 10px;")
        lay.addWidget(self._img_size_lbl)

        lay.addSpacing(8)
        self._dirty_lbl = QLabel("")
        self._dirty_lbl.setStyleSheet("color: #ffb300; font-size: 11px;")
        lay.addWidget(self._dirty_lbl)

        lay.addSpacing(16)
        self._enable_btn = QPushButton("Diagram: OFF")
        self._enable_btn.setCheckable(True)
        self._enable_btn.setToolTip("Toggle diagram enabled flag in config.json")
        self._enable_btn.toggled.connect(self._on_enable_toggled)
        lay.addWidget(self._enable_btn)

        settings_btn = btn("Settings…", self._open_settings,
                           "Edit general HMI settings (photo export limit, etc.)")
        settings_btn.setStyleSheet(
            "QPushButton { background: #1a237e; color: #c5cae9;"
            " border-radius: 4px; padding: 4px 12px; }"
            "QPushButton:hover { background: #283593; }"
        )
        lay.addWidget(settings_btn)

        load_backup_btn = btn("Load Backup…", self._load_backup,
                              "Restore config.json from a previous backup")
        load_backup_btn.setStyleSheet(
            "QPushButton { background: #37474f; color: #ccc;"
            " border-radius: 4px; padding: 4px 12px; }"
            "QPushButton:hover { background: #546e7a; }"
        )
        lay.addWidget(load_backup_btn)

        save_btn = btn("Save to config.json", self._save,
                       "Write layout to config.json (restart HMI to apply)")
        save_btn.setStyleSheet(
            "QPushButton { background: #00695c; color: #fff;"
            " border-radius: 4px; padding: 4px 12px; }"
            "QPushButton:hover { background: #00897b; }"
        )
        lay.addWidget(save_btn)

        lay.addSpacing(16)
        exit_btn = btn("Exit to Desktop", self._exit_to_desktop,
                       "Close the HMI and return to the Windows desktop")
        exit_btn.setStyleSheet(
            "QPushButton { background: #7f0000; color: #ffcdd2;"
            " border-radius: 4px; padding: 4px 12px; font-weight: bold; }"
            "QPushButton:hover { background: #b71c1c; }"
        )
        lay.addWidget(exit_btn)
        return bar

    def _make_palette(self) -> QWidget:
        w = QWidget()
        w.setFixedWidth(108)
        w.setStyleSheet("background: #0d0d1a; border-right: 1px solid #333;")
        lay = QVBoxLayout(w)
        lay.setContentsMargins(8, 12, 8, 8)
        lay.setSpacing(10)
        lay.setAlignment(Qt.AlignTop)

        title = QLabel("Palette")
        title.setAlignment(Qt.AlignCenter)
        title.setStyleSheet("color: #aaa; font-size: 11px; font-weight: bold;")
        lay.addWidget(title)

        for itype, label in [
            (ITEM_INDICATOR,     "Indicator"),
            (ITEM_MULTISTATE,    "Multi-State"),
            (ITEM_BUTTON,        "Button"),
            (ITEM_TEXT_LABEL,    "Text"),
            (ITEM_NUMERIC,       "Numeric Display"),
            (ITEM_NUMERIC_INPUT, "Numeric Input"),
            (ITEM_STRING_DISPLAY,"String Display"),
            (ITEM_STRING_INPUT,  "String Input"),
            (ITEM_ALARM_BANNER,  "Alarm Banner"),
        ]:
            lay.addWidget(PaletteItemWidget(itype, label))
        lay.addStretch()
        return w

    # ── config I/O ─────────────────────────────────────────────────────────

    def _load(self) -> None:
        try:
            with open(self._config_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as exc:
            QMessageBox.warning(self, "Load Error",
                                f"Could not load config.json:\n{exc}")
            return

        diagram = cfg.get("hmi", {}).get("diagram", {})
        enabled = diagram.get("enabled", False)
        self._enable_btn.setChecked(enabled)
        self._enable_btn.setText("Diagram: ON" if enabled else "Diagram: OFF")

        rel = diagram.get("image", "")
        if rel:
            full = os.path.join(self._project_root, rel)
            if os.path.isfile(full):
                self._image_path = rel
                self._canvas.load_image(full, max_size=self._get_canvas_max_size())
                self._update_zoom_ui()

        self._canvas.clear_overlays()

        for ind in diagram.get("indicators", []):
            c = copy.deepcopy(ind)
            c["type"]   = ITEM_INDICATOR
            c["_color"] = "#00e676"
            self._canvas.add_overlay(IndicatorOverlay(c, self._canvas))

        for b in diagram.get("buttons", []):
            c = copy.deepcopy(b)
            c["type"] = ITEM_BUTTON
            self._canvas.add_overlay(ButtonOverlay(c, self._canvas))

        for t in diagram.get("text_labels", []):
            c = copy.deepcopy(t)
            c["type"] = ITEM_TEXT_LABEL
            self._canvas.add_overlay(TextLabelOverlay(c, self._canvas))

        for n in diagram.get("numeric_displays", []):
            c = copy.deepcopy(n)
            c["type"] = ITEM_NUMERIC
            self._canvas.add_overlay(NumericDisplayOverlay(c, self._canvas))

        for ms in diagram.get("multistate_indicators", []):
            c = copy.deepcopy(ms)
            c["type"] = ITEM_MULTISTATE
            self._canvas.add_overlay(MultiStateOverlay(c, self._canvas))

        for ni in diagram.get("numeric_inputs", []):
            c = copy.deepcopy(ni)
            c["type"] = ITEM_NUMERIC_INPUT
            self._canvas.add_overlay(NumericInputOverlay(c, self._canvas))

        for sd in diagram.get("string_displays", []):
            c = copy.deepcopy(sd)
            c["type"] = ITEM_STRING_DISPLAY
            self._canvas.add_overlay(StringDisplayOverlay(c, self._canvas))

        for si in diagram.get("string_inputs", []):
            c = copy.deepcopy(si)
            c["type"] = ITEM_STRING_INPUT
            self._canvas.add_overlay(StringInputOverlay(c, self._canvas))

        alarm_banner = cfg.get("hmi", {}).get("alarms", {}).get("banner")
        if alarm_banner:
            c = dict(alarm_banner)
            c["type"] = ITEM_ALARM_BANNER
            self._canvas.add_overlay(AlarmBannerOverlay(c, self._canvas))

        self._dirty_lbl.setText("")

    def _write_backup(self) -> None:
        """Copy the current config.json to backups/ with a timestamp suffix."""
        if not os.path.isfile(self._config_path):
            return
        backup_dir = os.path.join(self._project_root, "backups")
        os.makedirs(backup_dir, exist_ok=True)
        ts = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        dest = os.path.join(backup_dir, f"config_{ts}.json")
        try:
            shutil.copy2(self._config_path, dest)
            logger.info("Config backup written: %s", dest)
        except Exception as exc:
            logger.warning("Could not write config backup: %s", exc)

    def _save(self) -> None:
        try:
            with open(self._config_path, "r", encoding="utf-8") as f:
                on_disk = json.load(f)
        except Exception as exc:
            QMessageBox.critical(self, "Save Error",
                                 f"Could not read config.json:\n{exc}")
            return

        self._write_backup()

        on_disk.setdefault("hmi", {}).setdefault("diagram", {})
        d = on_disk["hmi"]["diagram"]
        d["enabled"] = self._enable_btn.isChecked()
        if self._image_path:
            d["image"] = self._image_path

        indicators, buttons, text_labels, numeric_displays, multistate_indicators = \
            [], [], [], [], []
        numeric_inputs, string_displays, string_inputs = [], [], []
        alarm_banner_cfg = None
        for ov in self._canvas.get_overlays():
            # Strip editor-only "_" keys and the "type" sentinel before saving
            c = {k: v for k, v in ov.cfg.items()
                 if not k.startswith("_") and k != "type"}
            t = ov.cfg.get("type", "")
            if t == ITEM_INDICATOR:
                indicators.append(c)
            elif t == ITEM_BUTTON:
                buttons.append(c)
            elif t == ITEM_TEXT_LABEL:
                text_labels.append(c)
            elif t == ITEM_NUMERIC:
                numeric_displays.append(c)
            elif t == ITEM_MULTISTATE:
                multistate_indicators.append(c)
            elif t == ITEM_NUMERIC_INPUT:
                numeric_inputs.append(c)
            elif t == ITEM_STRING_DISPLAY:
                string_displays.append(c)
            elif t == ITEM_STRING_INPUT:
                string_inputs.append(c)
            elif t == ITEM_ALARM_BANNER:
                alarm_banner_cfg = c

        d["indicators"]            = indicators
        d["buttons"]               = buttons
        d["text_labels"]           = text_labels
        d["numeric_displays"]      = numeric_displays
        d["multistate_indicators"] = multistate_indicators
        d["numeric_inputs"]        = numeric_inputs
        d["string_displays"]       = string_displays
        d["string_inputs"]         = string_inputs

        # Alarm banner position lives in hmi.alarms.banner (not the diagram arrays)
        if alarm_banner_cfg is not None:
            on_disk.setdefault("hmi", {}).setdefault("alarms", {})["banner"] = alarm_banner_cfg

        try:
            with open(self._config_path, "w", encoding="utf-8") as f:
                json.dump(on_disk, f, indent=2)
            self._dirty_lbl.setText("")
            msg = QMessageBox(self)
            msg.setWindowTitle("Saved")
            msg.setText("config.json updated.")
            msg.setInformativeText("Restart the HMI to apply diagram changes.")
            msg.addButton(QMessageBox.Ok)
            restart_btn = msg.addButton("Restart Now", QMessageBox.ActionRole)
            msg.exec_()
            if msg.clickedButton() is restart_btn:
                self._restart_hmi()
        except Exception as exc:
            QMessageBox.critical(self, "Save Error",
                                 f"Could not write config.json:\n{exc}")

    def _open_settings(self) -> None:
        """Open a small dialog for editing general config settings."""
        try:
            with open(self._config_path, "r", encoding="utf-8") as f:
                cfg = json.load(f)
        except Exception as exc:
            QMessageBox.warning(self, "Load Error", f"Could not read config.json:\n{exc}")
            return

        current_limit = cfg.get("photos", {}).get("photo_export_limit", 1000)

        dlg = QDialog(self)
        dlg.setWindowTitle("HMI Settings")
        dlg.setWindowFlags(dlg.windowFlags() & ~Qt.WindowContextHelpButtonHint)
        dlg.setMinimumWidth(320)
        layout = QVBoxLayout(dlg)
        layout.setSpacing(12)
        layout.setContentsMargins(16, 16, 16, 16)

        form = QFormLayout()
        form.setSpacing(8)

        spin = QSpinBox()
        spin.setRange(1, 100000)
        spin.setValue(current_limit)
        spin.setSuffix("  photos")
        spin.setToolTip(
            "Maximum number of photos included in a single export.\n"
            "CSVs are always exported in full regardless of this limit.\n"
            "Increase this value to export more photos at once."
        )
        form.addRow("Photo export limit:", spin)
        layout.addLayout(form)

        note = QLabel(
            "Changes take effect immediately when the\n"
            "Export dialog is next opened."
        )
        note.setStyleSheet("color: #888; font-size: 10px;")
        layout.addWidget(note)

        btn_row = QHBoxLayout()
        btn_row.addStretch()
        ok_btn = QPushButton("Save")
        ok_btn.setDefault(True)
        cancel_btn = QPushButton("Cancel")
        ok_btn.clicked.connect(dlg.accept)
        cancel_btn.clicked.connect(dlg.reject)
        btn_row.addWidget(ok_btn)
        btn_row.addWidget(cancel_btn)
        layout.addLayout(btn_row)

        if dlg.exec_() != QDialog.Accepted:
            return

        new_limit = spin.value()
        if new_limit == current_limit:
            return

        try:
            with open(self._config_path, "r", encoding="utf-8") as f:
                on_disk = json.load(f)
        except Exception as exc:
            QMessageBox.critical(self, "Save Error", f"Could not read config.json:\n{exc}")
            return

        self._write_backup()
        on_disk.setdefault("photos", {})["photo_export_limit"] = new_limit
        try:
            with open(self._config_path, "w", encoding="utf-8") as f:
                json.dump(on_disk, f, indent=2)
            QMessageBox.information(
                self, "Saved",
                f"Photo export limit updated to {new_limit}.\n"
                "Restart the HMI to apply."
            )
        except Exception as exc:
            QMessageBox.critical(self, "Save Error", f"Could not write config.json:\n{exc}")

    def _exit_to_desktop(self) -> None:
        """Close the HMI entirely and return to the Windows desktop."""
        reply = QMessageBox.question(
            self,
            "Exit to Desktop",
            "Close the HMI and return to the Windows desktop?\n\n"
            "The HMI will not restart automatically until the next login\n"
            "or until start_hmi.bat is run manually.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            self.accept()
            QApplication.instance().exit(2)

    # ── helpers ────────────────────────────────────────────────────────────

    def _load_backup(self) -> None:
        """Open a backup config file and reload the editor from it."""
        backup_dir = os.path.join(self._project_root, "backups")
        os.makedirs(backup_dir, exist_ok=True)
        path, _ = QFileDialog.getOpenFileName(
            self, "Load Backup Config", backup_dir,
            "JSON backups (*.json)",
        )
        if not path:
            return
        reply = QMessageBox.question(
            self, "Load Backup",
            f"Replace the current diagram with:\n{os.path.basename(path)}\n\n"
            "This will overwrite config.json (a backup of the current state will be saved first).",
            QMessageBox.Yes | QMessageBox.Cancel,
        )
        if reply != QMessageBox.Yes:
            return
        # Backup the current state before overwriting
        self._write_backup()
        try:
            shutil.copy2(path, self._config_path)
        except Exception as exc:
            QMessageBox.critical(self, "Error", f"Could not restore backup:\n{exc}")
            return
        # Reload the editor from the restored config
        self._load()
        self._dirty_lbl.setText("")
        QMessageBox.information(
            self, "Backup Loaded",
            f"Loaded: {os.path.basename(path)}\n\nRestart the HMI to apply changes.",
        )

    def _get_canvas_max_size(self) -> tuple:
        """Available canvas area based on current dialog size minus chrome."""
        avail_w = max(400, self.width()  - 100 - 240 - 30)  # palette + props + handles
        avail_h = max(300, self.height() -  50 -  30)        # toolbar + margins
        return (avail_w, avail_h)

    def _update_zoom_ui(self) -> None:
        pct = self._canvas.get_zoom_pct()
        self._zoom_lbl.setText(f"{pct}%")
        if pct != 100:
            self._reset_zoom_btn.setEnabled(True)
            self._reset_zoom_btn.setStyleSheet(
                "QPushButton { background: #37474f; color: #ccc;"
                " border: 1px solid #555; border-radius: 3px; font-size: 10px; }"
                "QPushButton:hover { background: #546e7a; }"
            )
        else:
            self._reset_zoom_btn.setEnabled(False)
            self._reset_zoom_btn.setStyleSheet(
                "QPushButton { background: transparent; color: transparent; border: none; }"
            )
        bg = self._canvas._bg_pixmap
        if bg:
            self._img_size_lbl.setText(f"({bg.width()}×{bg.height()} px)")
        else:
            self._img_size_lbl.setText("")

    # ── toolbar actions ────────────────────────────────────────────────────

    def _load_image(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Select Background Image", self._project_root,
            "Images (*.png *.jpg *.jpeg *.bmp)",
        )
        if not path:
            return
        vp = self._scroll.viewport().size()
        max_size = (vp.width() - 10, vp.height() - 10)
        if self._canvas.load_image(path, max_size=max_size):
            try:
                rel = os.path.relpath(path, self._project_root).replace("\\", "/")
            except ValueError:
                rel = path
            self._image_path = rel
            self._update_zoom_ui()
            self._mark_dirty()
        else:
            QMessageBox.warning(self, "Error", "Could not load the selected image.")

    def _clear_image(self) -> None:
        self._canvas.clear_image()
        self._image_path = ""
        self._mark_dirty()

    def _clear_all(self) -> None:
        if (QMessageBox.question(
                self, "Clear All",
                "Remove all indicators, buttons, and text labels?",
                QMessageBox.Yes | QMessageBox.No) == QMessageBox.Yes):
            self._canvas.clear_overlays()
            self._props.set_overlay(None)

    def _on_enable_toggled(self, on: bool) -> None:
        self._enable_btn.setText("Diagram: ON" if on else "Diagram: OFF")
        self._mark_dirty()

    # ── item selection / deletion ──────────────────────────────────────────

    def _on_item_selected(self, overlay: Optional[OverlayItem]) -> None:
        self._props.set_overlay(overlay)

    def _sync_props(self) -> None:
        self._props.sync_from_overlay()

    def _delete_selected(self) -> None:
        ov = self._props._overlay
        if ov:
            self._canvas.remove_overlay(ov)
            self._props.set_overlay(None)

    def _convert_indicator_to_multistate(self) -> None:
        ov = self._props._overlay
        if ov is None or ov.cfg.get("type") != ITEM_INDICATOR:
            return
        old = ov.cfg
        new_cfg = copy.deepcopy(_DEFAULT_MULTISTATE)
        new_cfg["tag"]  = old.get("tag",  "")
        new_cfg["x"]    = old.get("x",    100)
        new_cfg["y"]    = old.get("y",    100)
        new_cfg["size"] = old.get("size", 30)
        self._canvas.remove_overlay(ov)
        new_ov = MultiStateOverlay(new_cfg, self._canvas)
        self._canvas.add_overlay(new_ov)
        self._canvas._select(new_ov)
        self._mark_dirty()

    def _restart_hmi(self) -> None:
        """Close the dialog and replace the current process with a fresh instance."""
        self.accept()
        os.execv(sys.executable, [sys.executable] + sys.argv)

    def _mark_dirty(self) -> None:
        self._dirty_lbl.setText("Unsaved changes")

    # ── dynamic resize ─────────────────────────────────────────────────────

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._resize_timer.start(150)

    def _on_resize_timeout(self) -> None:
        if self._canvas._bg_pixmap:
            vp = self._scroll.viewport().size()
            max_size = (max(400, vp.width() - 10), max(300, vp.height() - 10))
            self._canvas.rescale(max_size)
            # zoom_changed signal already updates _update_zoom_ui via connection

    def exec_(self) -> int:
        """Show maximized before entering the event loop."""
        self.showMaximized()
        return super().exec_()

    # ── keyboard shortcuts ─────────────────────────────────────────────────

    def keyPressEvent(self, event) -> None:
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            self._delete_selected()
        elif event.key() == Qt.Key_Escape:
            self._canvas.deselect_all()
        else:
            super().keyPressEvent(event)
