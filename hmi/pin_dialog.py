"""
PinDialog — touchscreen-friendly PIN entry for admin authentication.

The correct PIN is stored as a DINT or STRING tag in the PLC so the PIN
can be changed via the PLC programme without restarting the HMI.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog,
    QGridLayout,
    QLabel,
    QPushButton,
    QVBoxLayout,
)


class PinDialog(QDialog):
    """Numeric keypad PIN entry dialog.  Call exec_() then entered_pin()."""

    MAX_LEN = 6

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Admin Login")
        self.setModal(True)
        self.setFixedSize(300, 430)
        self.setWindowFlags(Qt.Dialog | Qt.WindowTitleHint)
        self._pin = ""
        self._build_ui()

    # ------------------------------------------------------------------
    # UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 16, 20, 16)

        header = QLabel("Enter Admin PIN")
        header.setAlignment(Qt.AlignCenter)
        header.setStyleSheet(
            "font-size: 16px; font-weight: bold; color: #00bcd4; "
            "background: transparent;"
        )
        layout.addWidget(header)

        self._display = QLabel("─")
        self._display.setAlignment(Qt.AlignCenter)
        self._display.setFixedHeight(52)
        self._display.setStyleSheet(
            "font-size: 28px; letter-spacing: 10px; "
            "background: #0d0d1a; border: 1px solid #333355; "
            "border-radius: 4px; color: #ffffff; padding: 0 12px;"
        )
        layout.addWidget(self._display)

        # Numpad
        grid = QGridLayout()
        grid.setSpacing(8)
        _BTN_H = 64
        _DIGIT_SS = (
            "font-size: 22px; font-weight: bold; background: #16213e; "
            "color: #e0e0e0; border: 1px solid #0f3460; border-radius: 6px;"
        )
        for digit, row, col in [
            ("1", 0, 0), ("2", 0, 1), ("3", 0, 2),
            ("4", 1, 0), ("5", 1, 1), ("6", 1, 2),
            ("7", 2, 0), ("8", 2, 1), ("9", 2, 2),
            ("0", 3, 1),
        ]:
            btn = QPushButton(digit)
            btn.setFixedHeight(_BTN_H)
            btn.setStyleSheet(_DIGIT_SS)
            btn.clicked.connect(lambda _, d=digit: self._append(d))
            grid.addWidget(btn, row, col)

        bksp = QPushButton("⌫")
        bksp.setFixedHeight(_BTN_H)
        bksp.setStyleSheet(
            "font-size: 20px; background: #37474f; color: #e0e0e0; "
            "border: 1px solid #546e7a; border-radius: 6px;"
        )
        bksp.clicked.connect(self._backspace)
        grid.addWidget(bksp, 3, 0)

        ok_btn = QPushButton("✓")
        ok_btn.setFixedHeight(_BTN_H)
        ok_btn.setStyleSheet(
            "font-size: 22px; font-weight: bold; background: #1b5e20; "
            "color: #a5d6a7; border: 1px solid #388e3c; border-radius: 6px;"
        )
        ok_btn.clicked.connect(self.accept)
        grid.addWidget(ok_btn, 3, 2)

        layout.addLayout(grid)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setFixedHeight(44)
        cancel_btn.clicked.connect(self.reject)
        layout.addWidget(cancel_btn)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _append(self, digit: str) -> None:
        if len(self._pin) < self.MAX_LEN:
            self._pin += digit
            self._refresh_display()

    def _backspace(self) -> None:
        self._pin = self._pin[:-1]
        self._refresh_display()

    def _refresh_display(self) -> None:
        self._display.setText("●" * len(self._pin) if self._pin else "─")

    # ------------------------------------------------------------------
    # Public
    # ------------------------------------------------------------------

    def entered_pin(self) -> str:
        """Return the PIN digits typed by the user."""
        return self._pin
