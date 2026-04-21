"""
LoginDialog — username + password login dialog.
"""

from PyQt5.QtWidgets import (
    QDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QVBoxLayout,
)


class LoginDialog(QDialog):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Login")
        self.setModal(True)
        self.setMinimumWidth(340)

        self._username_edit = QLineEdit()
        self._username_edit.setPlaceholderText("Username")
        self._username_edit.setMinimumHeight(48)

        self._password_edit = QLineEdit()
        self._password_edit.setPlaceholderText("Password")
        self._password_edit.setEchoMode(QLineEdit.Password)
        self._password_edit.setMinimumHeight(48)
        self._password_edit.returnPressed.connect(self.accept)

        login_btn = QPushButton("Login")
        login_btn.setMinimumHeight(48)
        login_btn.setStyleSheet(
            "background: #1b5e20; color: #a5d6a7; border-color: #388e3c;"
            " font-weight: bold;"
        )
        login_btn.clicked.connect(self.accept)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumHeight(48)
        cancel_btn.clicked.connect(self.reject)

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        form.addRow("Username:", self._username_edit)
        form.addRow("Password:", self._password_edit)

        btn_row = QHBoxLayout()
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(login_btn)

        layout = QVBoxLayout(self)
        layout.setSpacing(12)
        layout.addLayout(form)
        layout.addLayout(btn_row)

    def username(self) -> str:
        return self._username_edit.text().strip()

    def password(self) -> str:
        return self._password_edit.text()
