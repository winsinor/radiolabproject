"""
virtual_keyboard.py — Touch-friendly keyboard and numpad popups.

VirtualKeyboardDialog : full QWERTY keyboard for string input.
NumPadDialog          : integer numpad for numeric input.

Used by DiagramView (string/numeric inputs), RecipeViewDialog, and LoginDialog.
"""

from typing import Optional

from PyQt5.QtCore import Qt
from PyQt5.QtWidgets import (
    QDialog, QGridLayout, QHBoxLayout, QLabel, QLineEdit,
    QPushButton, QSizePolicy, QVBoxLayout, QWidget,
)


class NumPadDialog(QDialog):
    """Touch-friendly integer number pad popup."""

    def __init__(self, tag_name: str, current_value=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Enter Value")
        self.setModal(True)
        self.setMinimumWidth(380)
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)

        self._result: Optional[int] = None

        root = QVBoxLayout(self)
        root.setSpacing(10)

        tag_lbl = QLabel(tag_name)
        tag_lbl.setStyleSheet("font-size: 13px; color: #888;")
        root.addWidget(tag_lbl)

        self._display = QLineEdit(str(current_value) if current_value is not None else "")
        self._display.setReadOnly(True)
        self._display.setAlignment(Qt.AlignRight)
        self._display.setStyleSheet(
            "font-size: 28px; font-weight: bold; padding: 6px;"
            " background: #0a0a1a; color: #00bcd4; border: 1px solid #00bcd4;"
            " border-radius: 4px;"
        )
        self._display.setMinimumHeight(60)
        root.addWidget(self._display)

        grid = QGridLayout()
        grid.setSpacing(8)

        def mk_btn(text, cb):
            b = QPushButton(text)
            b.setMinimumSize(86, 74)
            b.setStyleSheet(
                "QPushButton { font-size: 22px; font-weight: bold;"
                " background: #1a2a3a; color: #e0e0e0; border: 1px solid #445;"
                " border-radius: 6px; }"
                "QPushButton:pressed { background: #00bcd4; color: #000; }"
            )
            b.clicked.connect(cb)
            return b

        for i, digit in enumerate("789456123"):
            r, c = divmod(i, 3)
            grid.addWidget(mk_btn(digit, lambda _, d=digit: self._push(d)), r, c)

        grid.addWidget(mk_btn("±",  self._toggle_sign), 3, 0)
        grid.addWidget(mk_btn("0",  lambda: self._push("0")), 3, 1)
        grid.addWidget(mk_btn("⌫", self._backspace), 3, 2)

        clear_btn = mk_btn("C", self._clear)
        clear_btn.setStyleSheet(
            "QPushButton { font-size: 20px; background: #37474f; color: #ffb300;"
            " border: 1px solid #556; border-radius: 6px; }"
            "QPushButton:pressed { background: #ffb300; color: #000; }"
        )
        ok_btn = mk_btn("OK", self._confirm)
        ok_btn.setStyleSheet(
            "QPushButton { font-size: 22px; font-weight: bold; background: #00695c;"
            " color: #fff; border: 1px solid #00897b; border-radius: 6px; }"
            "QPushButton:pressed { background: #00e676; color: #000; }"
        )
        ok_btn.setMinimumHeight(158)

        grid.addWidget(clear_btn, 0, 3)
        grid.addWidget(ok_btn,    1, 3, 2, 1)

        cancel_btn = mk_btn("Cancel", self.reject)
        cancel_btn.setStyleSheet(
            "QPushButton { font-size: 18px; background: #2a1a1a; color: #ef9a9a;"
            " border: 1px solid #556; border-radius: 6px; }"
            "QPushButton:pressed { background: #b71c1c; color: #fff; }"
        )
        grid.addWidget(cancel_btn, 3, 3)
        root.addLayout(grid)

    def _push(self, digit: str) -> None:
        current = self._display.text().lstrip("0") or ""
        if current.startswith("-"):
            sign, num = "-", current[1:]
        else:
            sign, num = "", current
        num = (num + digit).lstrip("0") or "0"
        self._display.setText(sign + num)

    def _backspace(self) -> None:
        t = self._display.text()
        self._display.setText(t[:-1] if len(t) > 1 else "0")

    def _clear(self) -> None:
        self._display.setText("0")

    def _toggle_sign(self) -> None:
        t = self._display.text()
        self._display.setText(t[1:] if t.startswith("-") else "-" + t)

    def _confirm(self) -> None:
        try:
            self._result = int(self._display.text())
            self.accept()
        except ValueError:
            pass

    def result_value(self) -> Optional[int]:
        return self._result


class VirtualKeyboardDialog(QDialog):
    """Touch-friendly virtual keyboard popup for string input."""

    _ROWS = [
        "1234567890",
        "QWERTYUIOP",
        "ASDFGHJKL",
        "ZXCVBNM",
    ]

    def __init__(self, tag_name: str, current_value: str = "", parent=None,
                 mask_display: bool = False):
        """
        mask_display: if True the display line shows ● instead of characters
                      (for password entry — the keyboard buttons still show letters).
        """
        super().__init__(parent)
        self.setWindowTitle("Enter Text")
        self.setModal(True)
        self.setMinimumWidth(780)
        self.setWindowFlags(Qt.Dialog | Qt.WindowStaysOnTopHint)

        self._caps = True
        self._result: Optional[str] = None
        self._mask = mask_display
        self._text = current_value  # always stored in plaintext

        root = QVBoxLayout(self)
        root.setSpacing(8)

        tag_lbl = QLabel(tag_name)
        tag_lbl.setStyleSheet("font-size: 13px; color: #888;")
        root.addWidget(tag_lbl)

        self._display = QLineEdit(self._masked() if mask_display else current_value)
        self._display.setReadOnly(True)
        self._display.setStyleSheet(
            "font-size: 22px; padding: 6px;"
            " background: #0a0a1a; color: #00e5ff; border: 1px solid #00e5ff;"
            " border-radius: 4px;"
        )
        self._display.setMinimumHeight(60)
        root.addWidget(self._display)

        self._key_buttons: list = []
        for row_chars in self._ROWS:
            row_w = QWidget()
            row_l = QHBoxLayout(row_w)
            row_l.setSpacing(6)
            row_l.setContentsMargins(0, 0, 0, 0)
            for ch in row_chars:
                b = QPushButton(ch)
                b.setFixedSize(66, 62)
                b.setStyleSheet(
                    "QPushButton { font-size: 18px; font-weight: bold;"
                    " background: #1a2a3a; color: #e0e0e0; border: 1px solid #445;"
                    " border-radius: 6px; }"
                    "QPushButton:pressed { background: #00bcd4; color: #000; }"
                )
                b.clicked.connect(lambda _, c=ch: self._type_char(c))
                row_l.addWidget(b)
                self._key_buttons.append((b, ch))
            row_l.addStretch()
            root.addWidget(row_w)

        ctrl = QHBoxLayout()
        ctrl.setSpacing(8)

        def ctrl_btn(text, cb, w=None, style=None):
            b = QPushButton(text)
            if w:
                b.setFixedWidth(w)
            b.setFixedHeight(62)
            b.setStyleSheet(style or (
                "QPushButton { font-size: 16px; background: #263238; color: #ccc;"
                " border: 1px solid #445; border-radius: 6px; }"
                "QPushButton:pressed { background: #00bcd4; color: #000; }"
            ))
            b.clicked.connect(cb)
            return b

        self._caps_btn = ctrl_btn("CAPS ▲", self._toggle_caps, w=100)
        ctrl.addWidget(self._caps_btn)
        ctrl.addWidget(ctrl_btn(".",  lambda: self._type_char("."), w=56))
        ctrl.addWidget(ctrl_btn(",",  lambda: self._type_char(","), w=56))
        ctrl.addWidget(ctrl_btn("-",  lambda: self._type_char("-"), w=56))
        ctrl.addWidget(ctrl_btn("_",  lambda: self._type_char("_"), w=56))
        space_btn = ctrl_btn("SPACE", lambda: self._type_char(" "))
        space_btn.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        ctrl.addWidget(space_btn)
        ctrl.addWidget(ctrl_btn("⌫", self._backspace, w=70))
        ctrl.addWidget(ctrl_btn("CLEAR", self._clear, w=90,
            style="QPushButton { font-size: 16px; background: #37474f; color: #ffb300;"
                  " border: 1px solid #556; border-radius: 6px; }"
                  "QPushButton:pressed { background: #ffb300; color: #000; }"))
        root.addLayout(ctrl)

        bottom = QHBoxLayout()
        bottom.setSpacing(10)
        cancel_b = ctrl_btn("Cancel", self.reject, style=
            "QPushButton { font-size: 16px; background: #2a1a1a; color: #ef9a9a;"
            " border: 1px solid #556; border-radius: 6px; }"
            "QPushButton:pressed { background: #b71c1c; color: #fff; }")
        cancel_b.setFixedHeight(64)
        ok_b = ctrl_btn("OK", self._confirm, style=
            "QPushButton { font-size: 18px; font-weight: bold; background: #00695c;"
            " color: #fff; border: 1px solid #00897b; border-radius: 6px; }"
            "QPushButton:pressed { background: #00e676; color: #000; }")
        ok_b.setFixedHeight(64)
        bottom.addWidget(cancel_b)
        bottom.addWidget(ok_b)
        root.addLayout(bottom)

    def _masked(self) -> str:
        return "●" * len(self._text)

    def _refresh_display(self) -> None:
        self._display.setText(self._masked() if self._mask else self._text)

    def _type_char(self, ch: str) -> None:
        ch = ch.upper() if (ch.isalpha() and self._caps) else ch.lower() if ch.isalpha() else ch
        self._text += ch
        self._refresh_display()

    def _backspace(self) -> None:
        self._text = self._text[:-1]
        self._refresh_display()

    def _clear(self) -> None:
        self._text = ""
        self._refresh_display()

    def _toggle_caps(self) -> None:
        self._caps = not self._caps
        self._caps_btn.setText(f"CAPS {'▲' if self._caps else '▼'}")
        for btn, ch in self._key_buttons:
            btn.setText(ch.upper() if self._caps else ch.lower())

    def _confirm(self) -> None:
        self._result = self._text
        self.accept()

    def result_value(self) -> Optional[str]:
        return self._result
