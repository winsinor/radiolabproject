"""
alarm_system.py — Alarm list dialog.

AlarmDialog : non-modal table listing active alarms (index, description, time).
AlarmEvent  : dataclass carrying one active alarm's data.
"""

from dataclasses import dataclass
from datetime import datetime
from typing import List

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)


@dataclass
class AlarmEvent:
    index: int          # 0-based alarm index
    description: str    # read from PLC string tag
    activated_at: datetime  # when the bit first went True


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
