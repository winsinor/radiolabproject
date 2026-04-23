"""
alarm_system.py — Alarm indicator widget and alarm list dialog.

AlarmIndicatorWidget : free-positioned QWidget placed on the diagram.
                       Green / "No Alarms Active" at rest; flashing red
                       border when any alarm bit is active.  Clicking it
                       (or receiving the alarm_activated signal) opens
                       AlarmDialog.
AlarmDialog          : non-modal table listing active alarms (newest first).
AlarmEvent           : dataclass carrying one active alarm's data.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import List

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QColor, QFont, QPainter, QPen
from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)


@dataclass
class AlarmEvent:
    index: int          # 0-based alarm index
    description: str    # read from PLC string tag
    activated_at: datetime  # when the bit first went True


class AlarmIndicatorWidget(QWidget):
    """Alarm status indicator for placement on the diagram canvas.

    - Green background + "No Alarms Active" when all clear.
    - Flashing red border + alarm count when one or more alarms are active.
    - Emits clicked so the caller can open AlarmDialog.
    - Emits alarm_activated on the 0→1+ transition so the dialog can be
      opened automatically while the main screen is visible.
    """

    clicked = pyqtSignal()
    alarm_activated = pyqtSignal()

    _BG_OK        = "#0a2010"
    _BORDER_OK    = "#388e3c"
    _TEXT_OK      = "#a5d6a7"
    _BG_ALARM     = "#2a0000"
    _BORDER_ALARM = "#ef5350"
    _TEXT_ALARM   = "#ffcdd2"

    def __init__(self, parent=None):
        super().__init__(parent)
        self._events: List[AlarmEvent] = []
        self._flash_on = True

        # Block the global QWidget { background-color: ... } rule from painting
        # an opaque rect over our custom rounded-rect paintEvent.
        self.setStyleSheet("AlarmIndicatorWidget { background: transparent; }")

        self._flash_timer = QTimer(self)
        self._flash_timer.setInterval(500)
        self._flash_timer.timeout.connect(self._tick_flash)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)

        self._label = QLabel("No Alarms Active")
        font = QFont()
        font.setBold(True)
        font.setPointSize(10)
        self._label.setFont(font)
        self._label.setAlignment(Qt.AlignCenter)
        self._label.setStyleSheet(
            f"color: {self._TEXT_OK}; background-color: transparent; border: none;"
        )
        layout.addWidget(self._label)
        self.setCursor(Qt.PointingHandCursor)

    def update_alarms(self, events: List[AlarmEvent]) -> None:
        was_active = bool(self._events)
        self._events = events
        now_active = bool(events)

        if now_active:
            n = len(events)
            self._label.setText(
                f"⚠  {n} ACTIVE ALARM{'S' if n != 1 else ''}"
            )
            self._label.setStyleSheet(
                f"color: {self._TEXT_ALARM}; background-color: transparent; border: none;"
            )
            if not self._flash_timer.isActive():
                self._flash_timer.start()
            if not was_active:
                self.alarm_activated.emit()
        else:
            self._label.setText("No Alarms Active")
            self._label.setStyleSheet(
                f"color: {self._TEXT_OK}; background-color: transparent; border: none;"
            )
            self._flash_timer.stop()
            self._flash_on = True

        self.update()

    def _tick_flash(self) -> None:
        self._flash_on = not self._flash_on
        self.update()

    def paintEvent(self, event) -> None:
        super().paintEvent(event)  # let Qt clear/style the background first
        active = bool(self._events)
        bg     = self._BG_ALARM    if active else self._BG_OK
        border = self._BORDER_ALARM if active else self._BORDER_OK
        # Thick border flashes on/off; thin border when inactive
        pen_w  = (4 if self._flash_on else 1) if active else 2
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(bg))
        painter.setPen(QPen(QColor(border), pen_w))
        painter.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 5, 5)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class AlarmDialog(QDialog):
    """Non-modal window listing all currently active alarms (newest first)."""

    def __init__(self, events: List[AlarmEvent], parent=None):
        super().__init__(parent)
        self.setWindowTitle("Active Alarms")
        self.setModal(False)
        self.setWindowFlags(Qt.Tool | Qt.WindowTitleHint | Qt.WindowCloseButtonHint)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.resize(660, 420)
        self._build_ui()
        self.refresh(events)

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 12, 12, 12)
        layout.setSpacing(8)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Alarm #", "Description", "Time Active"])
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Fixed)
        hdr.resizeSection(0, 80)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.Fixed)
        hdr.resizeSection(2, 175)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.NoSelection)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(False)
        self._table.setShowGrid(False)
        layout.addWidget(self._table, 1)

        close_btn = QPushButton("Close")
        close_btn.clicked.connect(self.close)
        btn_row = QHBoxLayout()
        btn_row.addStretch()
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

    def refresh(self, events: List[AlarmEvent]) -> None:
        """Replace table contents with the given alarm list (newest first)."""
        self._table.clearSpans()
        if not events:
            self._table.setRowCount(1)
            item = QTableWidgetItem("No active alarms")
            item.setForeground(Qt.gray)
            self._table.setItem(0, 0, item)
            self._table.setSpan(0, 0, 1, 3)
            return

        self._table.setRowCount(len(events))
        for row, ev in enumerate(events):
            num_item = QTableWidgetItem(str(ev.index + 1))
            num_item.setTextAlignment(Qt.AlignCenter)
            desc_item = QTableWidgetItem(ev.description or "—")
            if not ev.description:
                desc_item.setForeground(Qt.gray)
            time_item = QTableWidgetItem(
                ev.activated_at.strftime("%Y-%m-%d  %H:%M:%S")
            )
            time_item.setTextAlignment(Qt.AlignCenter)
            self._table.setItem(row, 0, num_item)
            self._table.setItem(row, 1, desc_item)
            self._table.setItem(row, 2, time_item)
