"""Chipy szybkich filtrów nad listą: jedno kliknięcie zamiast ustawiania dat i wyszukiwania."""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QButtonGroup, QHBoxLayout, QPushButton, QWidget

_QSS = """
QPushButton#chip { border:1px solid palette(mid); border-radius:11px; padding:2px 12px; background:transparent; }
QPushButton#chip:hover { background: palette(midlight); }
QPushButton#chip:checked { background:#4f46e5; border-color:#4f46e5; color:white; font-weight:600; }
"""


class FilterChips(QWidget):
    """Wzajemnie wykluczające się chipy; pierwszy ("Wszystkie") czyści filtr.
    Sygnał `changed(key)` niesie klucz wybranego chipa."""

    changed = Signal(str)

    def __init__(self, chips: list[tuple[str, str]], parent=None) -> None:
        super().__init__(parent)
        self.setStyleSheet(_QSS)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        self._group = QButtonGroup(self)
        self._group.setExclusive(True)
        self._buttons: dict[str, QPushButton] = {}
        self._labels: dict[str, str] = {}
        for key, label in chips:
            btn = QPushButton(label)
            btn.setObjectName("chip")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)
            self._group.addButton(btn)
            self._buttons[key] = btn
            self._labels[key] = label
            btn.clicked.connect(lambda _=False, k=key: self.changed.emit(k))
            lay.addWidget(btn)
        lay.addStretch(1)
        first = next(iter(self._buttons.values()), None)
        if first:
            first.setChecked(True)

    @property
    def default_key(self) -> str:
        return next(iter(self._buttons), "")

    def current(self) -> str:
        for key, btn in self._buttons.items():
            if btn.isChecked():
                return key
        return self.default_key

    def select(self, key: str) -> None:
        if key in self._buttons:
            self._buttons[key].setChecked(True)
            self.changed.emit(key)

    def set_counts(self, counts: dict[str, int]) -> None:
        """Licznik w etykiecie, np. „Przeterminowane (3)”; brak klucza = bez licznika."""
        for key, btn in self._buttons.items():
            n = counts.get(key)
            btn.setText(f"{self._labels[key]} ({n})" if n is not None else self._labels[key])
