"""Ctrl+Enter zatwierdza każde okno dialogowe (zapis / OK), tak jak kliknięcie przycisku.

Instalowane raz na całą aplikację: przy pierwszym pokazaniu dowolnego QDialog dodaje
skrót i dopisuje podpowiedź „Ctrl+Enter” do przycisku zatwierdzającego."""
from __future__ import annotations

from PySide6.QtCore import QEvent, QObject
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QApplication, QDialog, QDialogButtonBox, QMessageBox, QPushButton

_ACCEPT_ROLES = (QDialogButtonBox.AcceptRole, QDialogButtonBox.YesRole, QDialogButtonBox.ApplyRole)


def _accept_button(dialog: QDialog):
    for box in dialog.findChildren(QDialogButtonBox):
        for btn in box.buttons():
            if box.buttonRole(btn) in _ACCEPT_ROLES:
                return btn
    for btn in dialog.findChildren(QPushButton):
        if btn.isDefault() or btn.autoDefault() and btn.isDefault():
            return btn
    return None


class _Installer(QObject):
    def eventFilter(self, obj, event):
        if event.type() == QEvent.Show and isinstance(obj, QDialog) and not isinstance(obj, QMessageBox) \
                and not obj.property("_ctrl_enter"):
            obj.setProperty("_ctrl_enter", True)
            btn = _accept_button(obj)
            if btn is not None:
                tip = btn.toolTip()
                btn.setToolTip((tip + "\n" if tip else "") + "Ctrl+Enter")
                for seq in ("Ctrl+Return", "Ctrl+Enter"):
                    sc = QShortcut(QKeySequence(seq), obj)
                    sc.activated.connect(lambda b=btn: b.isEnabled() and b.click())
        return False


_installer: _Installer | None = None


def install(app: QApplication | None = None) -> None:
    global _installer
    app = app or QApplication.instance()
    if app is not None and _installer is None:
        _installer = _Installer(app)
        app.installEventFilter(_installer)
