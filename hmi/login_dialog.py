"""
LoginDialog — touch-friendly username + password login dialog.

Both fields open the virtual keyboard on tap since the HMI runs on a
PC with no physical keyboard.
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog, QHBoxLayout, QLabel, QPushButton, QVBoxLayout,
)


class LoginDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Login")
        self.setModal(True)
        self.setMinimumWidth(440)
        self.setWindowFlags(self.windowFlags() & ~Qt.WindowContextHelpButtonHint)

        self._username_value = ""
        self._password_value = ""

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.setContentsMargins(20, 20, 20, 20)

        layout.addWidget(self._make_label("Username"))
        self._user_btn = self._make_field_btn("Tap to enter username")
        self._user_btn.clicked.connect(self._enter_username)
        layout.addWidget(self._user_btn)

        layout.addSpacing(4)
        layout.addWidget(self._make_label("Password"))
        self._pass_btn = self._make_field_btn("Tap to enter password")
        self._pass_btn.clicked.connect(self._enter_password)
        layout.addWidget(self._pass_btn)

        layout.addSpacing(8)
        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumHeight(52)
        cancel_btn.setStyleSheet(
            "QPushButton { font-size: 13px; background: #2a1a1a; color: #ef9a9a;"
            " border: 1px solid #556; border-radius: 4px; }"
            "QPushButton:pressed { background: #b71c1c; color: #fff; }"
        )
        cancel_btn.clicked.connect(self.reject)

        login_btn = QPushButton("Login")
        login_btn.setMinimumHeight(52)
        login_btn.setStyleSheet(
            "QPushButton { font-size: 14px; font-weight: bold;"
            " background: #1b5e20; color: #a5d6a7; border-color: #388e3c;"
            " border-radius: 4px; }"
            "QPushButton:pressed { background: #2e7d32; }"
        )
        login_btn.clicked.connect(self.accept)

        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(login_btn)
        layout.addLayout(btn_row)

    # ------------------------------------------------------------------

    def _make_label(self, text: str) -> QLabel:
        lbl = QLabel(text)
        lbl.setStyleSheet("font-size: 11px; color: #888;")
        return lbl

    def _make_field_btn(self, placeholder: str) -> QPushButton:
        btn = QPushButton(placeholder)
        btn.setMinimumHeight(52)
        btn.setStyleSheet(self._empty_style())
        return btn

    @staticmethod
    def _empty_style() -> str:
        return (
            "QPushButton { background: #0a0a1a; color: #555;"
            " border: 1px solid #333; border-radius: 4px;"
            " text-align: left; padding-left: 12px; font-size: 14px; }"
            "QPushButton:pressed { border-color: #00bcd4; }"
        )

    @staticmethod
    def _filled_style() -> str:
        return (
            "QPushButton { background: #0a0a1a; color: #e0e0e0;"
            " border: 1px solid #445; border-radius: 4px;"
            " text-align: left; padding-left: 12px; font-size: 14px; }"
            "QPushButton:pressed { border-color: #00bcd4; }"
        )

    def _enter_username(self) -> None:
        from hmi.virtual_keyboard import VirtualKeyboardDialog
        dlg = VirtualKeyboardDialog("Username", self._username_value, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        if dlg.exec_() == QDialog.Accepted:
            self._username_value = dlg.result_value() or ""
        if self._username_value:
            self._user_btn.setText(self._username_value)
            self._user_btn.setStyleSheet(self._filled_style())
        else:
            self._user_btn.setText("Tap to enter username")
            self._user_btn.setStyleSheet(self._empty_style())

    def _enter_password(self) -> None:
        from hmi.virtual_keyboard import VirtualKeyboardDialog
        dlg = VirtualKeyboardDialog("Password", self._password_value,
                                    parent=self, mask_display=True)
        dlg.setStyleSheet(self.styleSheet())
        if dlg.exec_() == QDialog.Accepted:
            self._password_value = dlg.result_value() or ""
        if self._password_value:
            self._pass_btn.setText("●" * len(self._password_value))
            self._pass_btn.setStyleSheet(self._filled_style())
        else:
            self._pass_btn.setText("Tap to enter password")
            self._pass_btn.setStyleSheet(self._empty_style())

    # ------------------------------------------------------------------

    def username(self) -> str:
        return self._username_value.strip()

    def password(self) -> str:
        return self._password_value
