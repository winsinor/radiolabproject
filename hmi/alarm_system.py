"""
alarm_system.py — Alarm banner widget and alarm list dialog.

AlarmBannerWidget : clickable QWidget that shows alarm status (no animation).
AlarmDialog       : non-modal table listing active alarms (index, description, time).
AlarmEvent        : dataclass carrying one active alarm's data.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import List

from PyQt5.QtCore import Qt, pyqtSignal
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


class AlarmBannerWidget(QWidget):
    """Clickable banner showing alarm status. Always visible, no animation."""

    clicked = pyqtSignal()

    # Colors for each state
    _COLORS_OK    = ("#0a1f0a", "#388e3c", "#a5d6a7")  # bg, border, text
    _COLORS_ALARM = ("#3a0000", "#ef5350", "#ffcdd2")

    def __init__(self, parent=None):
        super().__init__(parent)
        self._active = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)

        self._text = QLabel("✓  No Active Alarms")
        f = QFont()
        f.setBold(True)
        f.setPointSize(10)
        self._text.setFont(f)
        # Transparent background so paintEvent background shows through
        self._text.setStyleSheet("background-color: transparent; border: none;")
        self._text.setStyleSheet(
            f"color: {self._COLORS_OK[2]}; background-color: transparent; border: none;"
        )
        layout.addWidget(self._text)
        self.setCursor(Qt.PointingHandCursor)

    def update_alarms(self, events: List[AlarmEvent]) -> None:
        self._active = bool(events)
        if self._active:
            n = len(events)
            self._text.setText(
                f"⚠   {n} ALARM{'S' if n != 1 else ''} ACTIVE — Click to view"
            )
            self._text.setStyleSheet(
                f"color: {self._COLORS_ALARM[2]};"
                " background-color: transparent; border: none;"
            )
        else:
            self._text.setText("✓  No Active Alarms")
            self._text.setStyleSheet(
                f"color: {self._COLORS_OK[2]};"
                " background-color: transparent; border: none;"
            )
        self.update()  # trigger repaint

    def paintEvent(self, event) -> None:
        """Draw background and border directly — avoids QSS inheritance conflicts."""
        bg_hex, border_hex, _ = (
            self._COLORS_ALARM if self._active else self._COLORS_OK
        )
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        rect = self.rect().adjusted(2, 2, -2, -2)
        painter.setBrush(QColor(bg_hex))
        painter.setPen(QPen(QColor(border_hex), 3))
        painter.drawRoundedRect(rect, 5, 5)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class AlarmDialog(QDialog):
    """Non-modal window listing all currently active alarms."""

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
        hdr.setSectionResizeMode(0, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.verticalHeader().setVisible(False)
        self._table.setAlternatingRowColors(True)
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
        for row, ev in enumerate(events):  # caller sorts newest-first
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
