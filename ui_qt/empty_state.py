"""Puste stany: zamiast pustej tabeli - krotki komunikat z podpowiedzia i (opcjonalnie) przyciskiem akcji.
Uzycie: self._empty = attach(self._table, self._empty_text); po kazdej zmianie filtra wywolaj self._empty.update_state().
text_fn zwraca (tytul, podpowiedz, etykieta_przycisku | None, akcja | None)."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import QEvent, QObject, Qt
from PySide6.QtWidgets import QAbstractItemView, QFrame, QLabel, QPushButton, QVBoxLayout

TextFn = Callable[[], "tuple[str, str, str | None, Callable[[], None] | None]"]


class EmptyState(QObject):
    def __init__(self, view: QAbstractItemView, text_fn: TextFn) -> None:
        super().__init__(view)
        self._view, self._fn = view, text_fn
        vp = view.viewport()
        self._box = QFrame(vp); self._box.setObjectName("emptyState"); self._box.setStyleSheet("QFrame#emptyState{background:transparent;border:none;}")
        lay = QVBoxLayout(self._box); lay.setAlignment(Qt.AlignCenter); lay.setSpacing(8)
        self._title = QLabel(); self._title.setAlignment(Qt.AlignCenter); self._title.setStyleSheet("font-size:16px;font-weight:600;background:transparent;")
        self._hint = QLabel(); self._hint.setObjectName("subtitle"); self._hint.setAlignment(Qt.AlignCenter); self._hint.setWordWrap(True)
        self._btn = QPushButton(); self._btn.setObjectName("primary"); self._btn.setCursor(Qt.PointingHandCursor)
        self._action: Callable[[], None] | None = None
        self._btn.clicked.connect(lambda: self._action and self._action())
        for w in (self._title, self._hint):
            lay.addWidget(w)
        lay.addWidget(self._btn, 0, Qt.AlignCenter)
        vp.installEventFilter(self)
        m = view.model()
        for sig in (m.rowsInserted, m.rowsRemoved, m.modelReset, m.layoutChanged):
            sig.connect(lambda *_: self.update_state())
        self.update_state()

    def eventFilter(self, obj, ev):                                  # noqa: N802
        if ev.type() == QEvent.Resize and self._box.isVisible():
            self._place()
        return False

    def _place(self) -> None:
        vp = self._view.viewport()
        w = max(180, min(420, vp.width() - 40))
        self._box.setFixedWidth(w); self._box.adjustSize()
        self._box.move((vp.width() - w) // 2, max(10, (vp.height() - self._box.height()) // 3))

    def update_state(self) -> None:
        try:
            rows = self._view.model().rowCount()
        except RuntimeError:                      # tabela zostala juz zniszczona (zamykanie okna)
            return
        if rows > 0:
            self._box.hide(); return
        title, hint, label, action = self._fn()
        self._title.setText(title); self._hint.setText(hint); self._hint.setVisible(bool(hint))
        self._action = action; self._btn.setText(label or ""); self._btn.setVisible(bool(label and action))
        self._place(); self._box.show(); self._box.raise_()


def attach(view: QAbstractItemView, text_fn: TextFn) -> EmptyState:
    return EmptyState(view, text_fn)
