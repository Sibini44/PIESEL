"""Maly toast 'Usunieto ... [Cofnij]' u dolu okna - zastepuje okno potwierdzenia przy usuwaniu.
Uzycie: show_undo(self, "Usunięto ofertę OF/..", snapshot.restore, after=self.refresh)."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, QTimer, Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QWidget

DURATION_MS = 8000


class UndoToast(QFrame):
    def __init__(self, window: QWidget) -> None:
        super().__init__(window)
        self.setObjectName("undoToast")
        self.setStyleSheet("QFrame#undoToast{background:#1f2937;border-radius:10px;}"
                           "QFrame#undoToast QLabel{color:#fff;background:transparent;font-size:13px;}"
                           "QPushButton{background:#4f46e5;color:#fff;border:none;border-radius:6px;padding:5px 14px;font-weight:600;}"
                           "QPushButton:hover{background:#6366f1;}")
        lay = QHBoxLayout(self); lay.setContentsMargins(16, 10, 10, 10); lay.setSpacing(14)
        self._label = QLabel(); self._btn = QPushButton("Cofnij"); self._btn.setCursor(Qt.PointingHandCursor)
        lay.addWidget(self._label, 1); lay.addWidget(self._btn)
        self._undo: Callable[[], None] | None = None
        self._after: Callable[[], None] | None = None
        self._timer = QTimer(self); self._timer.setSingleShot(True); self._timer.setInterval(DURATION_MS); self._timer.timeout.connect(self.hide)
        self._btn.clicked.connect(self._run)
        window.installEventFilter(self)
        self.hide()

    def eventFilter(self, obj: QObject, ev) -> bool:                  # noqa: N802
        if ev.type() == QEvent.Resize and self.isVisible():
            self._place()
        return False

    def _place(self) -> None:
        w = self.parentWidget()
        self.setFixedWidth(min(520, max(280, w.width() - 80))); self.adjustSize()
        self.move((w.width() - self.width()) // 2, w.height() - self.height() - 28)

    def popup(self, text: str, undo: Callable[[], None], after: Callable[[], None] | None) -> None:
        self._undo, self._after = undo, after
        self._label.setText(text); self._place(); self.show(); self.raise_(); self._timer.start()

    def _run(self) -> None:
        self._timer.stop(); self.hide()
        undo, after = self._undo, self._after
        self._undo = self._after = None
        if undo:
            undo()
        if after:
            after()


def show_undo(widget: QWidget, text: str, undo: Callable[[], None], after: Callable[[], None] | None = None) -> None:
    win = widget.window()
    toast = getattr(win, "_undo_toast", None)
    if toast is None:
        toast = UndoToast(win); win._undo_toast = toast
    toast.popup(text, undo, after)
