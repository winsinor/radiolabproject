"""
alarm_system.py — Alarm banner widget and alarm list dialog.

AlarmBannerWidget : clickable QWidget that flashes red when alarms are active.
AlarmDialog       : non-modal table listing active alarms (index, description, time).
AlarmEvent        : dataclass carrying one active alarm's data.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import List

from PyQt5.QtCore import Qt, QTimer, pyqtSignal
from PyQt5.QtGui import QFont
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
    """Clickable banner that flashes red when alarms are active."""

    clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAutoFillBackground(False)
        self._flash = False
        self._active = False
        self._timer = QTimer(self)
        self._timer.setInterval(500)
        self._timer.timeout.connect(self._tick)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(8, 4, 8, 4)
        self._text = QLabel("✓  No Active Alarms")
        f = QFont()
        f.setBold(True)
        f.setPointSize(10)
        self._text.setFont(f)
        self._text.setStyleSheet(
            "color: #a5d6a7; background: transparent; border: none;"
        )
        layout.addWidget(self._text)
        self.setCursor(Qt.PointingHandCursor)
        self._update_style()

    def update_alarms(self, events: List[AlarmEvent]) -> None:
        """Refresh banner text and flash state from the current alarm list."""
        self._active = bool(events)
        if self._active:
            n = len(events)
            self._text.setText(
                f"⚠   {n} ALARM{'S' if n != 1 else ''} ACTIVE — Click to view"
            )
            self._text.setStyleSheet(
                "color: #ffcdd2; background: transparent; border: none;"
            )
            if not self._timer.isActive():
                self._timer.start()
        else:
            self._timer.stop()
            self._flash = False
            self._text.setText("✓  No Active Alarms")
            self._text.setStyleSheet(
                "color: #a5d6a7; background: transparent; border: none;"
            )
        self._update_style()

    def _tick(self) -> None:
        self._flash = not self._flash
        self._update_style()

    def _update_style(self) -> None:
        if self._active:
            border_color = "#ef5350" if self._flash else "#7f0000"
            bg = "#3a0000" if self._flash else "#1a0000"
        else:
            border_color = "#388e3c"
            bg = "#0a1f0a"
        self.setStyleSheet(
            f"AlarmBannerWidget {{ background: {bg}; border: 3px solid {border_color};"
            " border-radius: 4px; }}"
        )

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
