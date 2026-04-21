"""
UserAdminDialog — CRUD interface for user accounts (Admin role required).
"""

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QComboBox, QDialog, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QSpinBox, QTableWidget,
    QTableWidgetItem, QVBoxLayout,
)

from utils.user_manager import Role, UserManager


class UserAdminDialog(QDialog):
    def __init__(self, user_manager: UserManager, parent=None):
        super().__init__(parent)
        self._um = user_manager
        self.setWindowTitle("User Management")
        self.setMinimumSize(620, 460)
        self.setModal(True)

        # ---- Table ----
        self._table = QTableWidget()
        self._table.setColumnCount(3)
        self._table.setHorizontalHeaderLabels(["Username", "Role", "Created"])
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.verticalHeader().setDefaultSectionSize(42)
        self._table.setStyleSheet("font-size: 14px;")
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        hdr.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(2, QHeaderView.ResizeToContents)

        # ---- Action buttons ----
        add_btn = QPushButton("Add User")
        add_btn.setMinimumHeight(44)
        add_btn.clicked.connect(self._add_user)

        self._del_btn = QPushButton("Delete User")
        self._del_btn.setMinimumHeight(44)
        self._del_btn.clicked.connect(self._delete_user)

        self._pw_btn = QPushButton("Change Password")
        self._pw_btn.setMinimumHeight(44)
        self._pw_btn.clicked.connect(self._change_password)

        self._role_btn = QPushButton("Change Role")
        self._role_btn.setMinimumHeight(44)
        self._role_btn.clicked.connect(self._change_role)

        btn_row = QHBoxLayout()
        btn_row.addWidget(add_btn)
        btn_row.addWidget(self._del_btn)
        btn_row.addWidget(self._pw_btn)
        btn_row.addWidget(self._role_btn)
        btn_row.addStretch()

        # ---- Auto-logout setting ----
        self._logout_spin = QSpinBox()
        self._logout_spin.setRange(60, 3600)
        self._logout_spin.setSingleStep(60)
        self._logout_spin.setSuffix(" s")
        self._logout_spin.setMinimumHeight(44)
        self._logout_spin.setValue(user_manager.auto_logout_seconds)

        save_settings_btn = QPushButton("Save Settings")
        save_settings_btn.setMinimumHeight(44)
        save_settings_btn.clicked.connect(self._save_settings)

        settings_row = QHBoxLayout()
        settings_row.addWidget(QLabel("Auto-logout timeout:"))
        settings_row.addWidget(self._logout_spin)
        settings_row.addWidget(save_settings_btn)
        settings_row.addStretch()

        close_btn = QPushButton("Close")
        close_btn.setMinimumHeight(44)
        close_btn.clicked.connect(self.accept)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(QLabel("Users:"))
        layout.addWidget(self._table, 1)
        layout.addLayout(btn_row)
        layout.addLayout(settings_row)
        layout.addWidget(close_btn, 0, Qt.AlignRight)

        self._refresh_table()

    # ------------------------------------------------------------------

    def _refresh_table(self) -> None:
        users = self._um.get_all_users()
        self._table.setRowCount(len(users))
        for row, u in enumerate(users):
            self._table.setItem(row, 0, QTableWidgetItem(u.username))
            self._table.setItem(row, 1, QTableWidgetItem(u.role_name))
            self._table.setItem(row, 2, QTableWidgetItem(u.created_at))

    def _selected_username(self) -> str:
        if self._table.currentRow() < 0:
            return ""
        item = self._table.item(self._table.currentRow(), 0)
        return item.text() if item else ""

    def _add_user(self) -> None:
        dlg = _UserFormDialog(self._um, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()
        self._refresh_table()

    def _delete_user(self) -> None:
        name = self._selected_username()
        if not name:
            QMessageBox.information(self, "Delete User", "Select a user first.")
            return
        reply = QMessageBox.question(
            self, "Delete User",
            f"Delete user '{name}'? This cannot be undone.",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No,
        )
        if reply == QMessageBox.Yes:
            if not self._um.delete_user(name):
                QMessageBox.warning(self, "Delete User", f"Could not delete '{name}'.")
            self._refresh_table()

    def _change_password(self) -> None:
        name = self._selected_username()
        if not name:
            QMessageBox.information(self, "Change Password", "Select a user first.")
            return
        dlg = _PasswordDialog(name, self._um, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        dlg.exec_()

    def _change_role(self) -> None:
        name = self._selected_username()
        if not name:
            QMessageBox.information(self, "Change Role", "Select a user first.")
            return
        dlg = _RoleDialog(name, self._um, parent=self)
        dlg.setStyleSheet(self.styleSheet())
        if dlg.exec_() == QDialog.Accepted:
            self._refresh_table()

    def _save_settings(self) -> None:
        self._um.auto_logout_seconds = self._logout_spin.value()
        QMessageBox.information(self, "Settings", "Auto-logout timeout saved.")


# ── Private sub-dialogs ───────────────────────────────────────────────────────

class _UserFormDialog(QDialog):
    def __init__(self, user_manager: UserManager, parent=None):
        super().__init__(parent)
        self._um = user_manager
        self.setWindowTitle("Add User")
        self.setModal(True)
        self.setMinimumWidth(320)

        self._user_edit = QLineEdit()
        self._user_edit.setMinimumHeight(48)
        self._user_edit.setPlaceholderText("Username")

        self._pw_edit = QLineEdit()
        self._pw_edit.setMinimumHeight(48)
        self._pw_edit.setEchoMode(QLineEdit.Password)
        self._pw_edit.setPlaceholderText("Password (8–32 chars)")

        self._pw2_edit = QLineEdit()
        self._pw2_edit.setMinimumHeight(48)
        self._pw2_edit.setEchoMode(QLineEdit.Password)
        self._pw2_edit.setPlaceholderText("Confirm password")

        self._role_combo = QComboBox()
        self._role_combo.setMinimumHeight(48)
        for name in Role.all_names():
            self._role_combo.addItem(name)

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        form.addRow("Username:", self._user_edit)
        form.addRow("Password:", self._pw_edit)
        form.addRow("Confirm:", self._pw2_edit)
        form.addRow("Role:", self._role_combo)

        create_btn = QPushButton("Create")
        create_btn.setMinimumHeight(48)
        create_btn.setStyleSheet(
            "background: #1b5e20; color: #a5d6a7; font-weight: bold;"
        )
        create_btn.clicked.connect(self._create)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumHeight(48)
        cancel_btn.clicked.connect(self.reject)

        btn_row = QHBoxLayout()
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(create_btn)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(form)
        layout.addLayout(btn_row)

    def _create(self) -> None:
        pw = self._pw_edit.text()
        if pw != self._pw2_edit.text():
            QMessageBox.warning(self, "Add User", "Passwords do not match.")
            return
        err = self._um.add_user(
            self._user_edit.text().strip(), pw, self._role_combo.currentIndex()
        )
        if err:
            QMessageBox.warning(self, "Add User", err)
        else:
            self.accept()


class _PasswordDialog(QDialog):
    def __init__(self, username: str, user_manager: UserManager, parent=None):
        super().__init__(parent)
        self._um = user_manager
        self._username = username
        self.setWindowTitle(f"Change Password — {username}")
        self.setModal(True)
        self.setMinimumWidth(320)

        self._pw_edit = QLineEdit()
        self._pw_edit.setMinimumHeight(48)
        self._pw_edit.setEchoMode(QLineEdit.Password)
        self._pw_edit.setPlaceholderText("New password (8–32 chars)")

        self._pw2_edit = QLineEdit()
        self._pw2_edit.setMinimumHeight(48)
        self._pw2_edit.setEchoMode(QLineEdit.Password)
        self._pw2_edit.setPlaceholderText("Confirm new password")

        form = QFormLayout()
        form.setRowWrapPolicy(QFormLayout.WrapAllRows)
        form.addRow("New Password:", self._pw_edit)
        form.addRow("Confirm:", self._pw2_edit)

        save_btn = QPushButton("Save")
        save_btn.setMinimumHeight(48)
        save_btn.setStyleSheet(
            "background: #1b5e20; color: #a5d6a7; font-weight: bold;"
        )
        save_btn.clicked.connect(self._save)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumHeight(48)
        cancel_btn.clicked.connect(self.reject)

        btn_row = QHBoxLayout()
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(form)
        layout.addLayout(btn_row)

    def _save(self) -> None:
        pw = self._pw_edit.text()
        if pw != self._pw2_edit.text():
            QMessageBox.warning(self, "Change Password", "Passwords do not match.")
            return
        err = self._um.set_password(self._username, pw)
        if err:
            QMessageBox.warning(self, "Change Password", err)
        else:
            QMessageBox.information(self, "Change Password", "Password updated.")
            self.accept()


class _RoleDialog(QDialog):
    def __init__(self, username: str, user_manager: UserManager, parent=None):
        super().__init__(parent)
        self._um = user_manager
        self._username = username
        self.setWindowTitle(f"Change Role — {username}")
        self.setModal(True)
        self.setMinimumWidth(280)

        user = user_manager.get_user(username)
        self._role_combo = QComboBox()
        self._role_combo.setMinimumHeight(48)
        for name in Role.all_names():
            self._role_combo.addItem(name)
        self._role_combo.setCurrentIndex(user.role if user else 0)

        save_btn = QPushButton("Save")
        save_btn.setMinimumHeight(48)
        save_btn.setStyleSheet(
            "background: #1b5e20; color: #a5d6a7; font-weight: bold;"
        )
        save_btn.clicked.connect(self._save)

        cancel_btn = QPushButton("Cancel")
        cancel_btn.setMinimumHeight(48)
        cancel_btn.clicked.connect(self.reject)

        btn_row = QHBoxLayout()
        btn_row.addWidget(cancel_btn)
        btn_row.addWidget(save_btn)

        form = QFormLayout()
        form.addRow("Role:", self._role_combo)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(form)
        layout.addLayout(btn_row)

    def _save(self) -> None:
        self._um.set_role(self._username, self._role_combo.currentIndex())
        self.accept()
