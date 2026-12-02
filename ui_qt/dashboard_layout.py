"""Uklad Pulpitu: ktore sekcje widac i w jakiej kolejnosci (zapamietane w QSettings przez ux_state)."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QListWidget, QListWidgetItem, QPushButton, QVBoxLayout,
)

from . import ux_state

_ORDER_KEY, _HIDDEN_KEY = "dash/order", "dash/hidden"


def load(default_keys: list[str]) -> tuple[list[str], set[str]]:
    """Zwraca (kolejnosc kluczy, ukryte). Nowe sekcje, ktorych nie ma w zapisie, trafiaja na koniec."""
    order = ux_state.recall(_ORDER_KEY, []) or []
    order = [k for k in order if k in default_keys] + [k for k in default_keys if k not in order]
    hidden = {k for k in (ux_state.recall(_HIDDEN_KEY, []) or []) if k in default_keys}
    return order, hidden


def save(order: list[str], hidden: set[str]) -> None:
    ux_state.remember(_ORDER_KEY, order)
    ux_state.remember(_HIDDEN_KEY, sorted(hidden))


class DashboardLayoutDialog(QDialog):
    """Odhacz, co ma byc widoczne; strzalkami zmien kolejnosc. 'Domyslny' przywraca oryginalny uklad."""

    def __init__(self, titles: dict[str, str], order: list[str], hidden: set[str], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dostosuj Pulpit"); self.resize(420, 420)
        self._titles, self._defaults = titles, list(titles)
        self._list = QListWidget(); self._list.setDragDropMode(QListWidget.InternalMove)
        self._fill(order, hidden)
        up, down = QPushButton("▲ Wyżej"), QPushButton("▼ Niżej")
        up.clicked.connect(lambda: self._move(-1)); down.clicked.connect(lambda: self._move(1))
        side = QVBoxLayout(); side.addWidget(up); side.addWidget(down); side.addStretch(1)
        body = QHBoxLayout(); body.addWidget(self._list, 1); body.addLayout(side)
        note = QLabel("Odhacz sekcje, które chcesz ukryć. Kolejność zmienisz strzałkami lub przeciągając. "
                      "Panel „Do zrobienia” zawsze zostaje na górze."); note.setObjectName("subtitle"); note.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        bb.button(QDialogButtonBox.Ok).setText("Zapisz"); bb.button(QDialogButtonBox.Cancel).setText("Anuluj")
        bb.button(QDialogButtonBox.RestoreDefaults).setText("Domyślny")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.RestoreDefaults).clicked.connect(lambda: self._fill(self._defaults, set()))
        lay = QVBoxLayout(self); lay.addWidget(note); lay.addLayout(body, 1); lay.addWidget(bb)

    def _fill(self, order: list[str], hidden: set[str]) -> None:
        self._list.clear()
        for k in order:
            it = QListWidgetItem(self._titles[k]); it.setData(Qt.UserRole, k)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable)
            it.setCheckState(Qt.Unchecked if k in hidden else Qt.Checked)
            self._list.addItem(it)
        self._list.setCurrentRow(0)

    def _move(self, step: int) -> None:
        r = self._list.currentRow(); n = r + step
        if 0 <= n < self._list.count():
            it = self._list.takeItem(r); self._list.insertItem(n, it); self._list.setCurrentRow(n)

    def result_layout(self) -> tuple[list[str], set[str]]:
        items = [self._list.item(i) for i in range(self._list.count())]
        return [i.data(Qt.UserRole) for i in items], {i.data(Qt.UserRole) for i in items if i.checkState() != Qt.Checked}
