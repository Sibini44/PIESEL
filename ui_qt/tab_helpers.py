from __future__ import annotations

from typing import Any, Callable, Sequence

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QAction, QColor
from PySide6.QtWidgets import QMenu, QPushButton, QToolButton

from ui_qt.formatters import fmt_qty
from ui_qt.models import Column, ListTableModel

POS_COLOR = "#16a34a"   # czytelne na jasnych i ciemnych motywach
NEG_COLOR = "#dc2626"
WARN_COLOR = "#d97706"


def add_button(layout, text: str, slot, primary: bool = False, plus: bool = False) -> QPushButton:
    """Przycisk do paska akcji. primary=True -> wyrozniony; plus=True -> '+  ' przed tekstem."""
    btn = QPushButton(("+  " if plus else "") + text)
    if primary:
        btn.setObjectName("primary")
    btn.clicked.connect(slot)
    layout.addWidget(btn)
    return btn


def add_more_menu(layout, items: Sequence[tuple[str, Callable]]) -> tuple[QToolButton, list[QAction]]:
    """Przycisk '⋯' z menu (np. Usun) - zeby pasek nie byl pelny przyciskow.
    Zwraca (przycisk, lista_akcji), zeby mozna bylo wlaczac/wylaczac akcje."""
    more = QToolButton()
    more.setText("⋯")
    more.setToolTip("Więcej")
    more.setPopupMode(QToolButton.InstantPopup)
    menu = QMenu(more)
    actions: list[QAction] = []
    for text, slot in items:
        act = menu.addAction(text)
        act.triggered.connect(slot)
        actions.append(act)
    more.setMenu(menu)
    layout.addWidget(more)
    return more, actions


def selected_object(table) -> Any | None:
    """Obiekt zrodlowy zaznaczonego wiersza tabeli (z QSortFilterProxyModel)."""
    sel = table.selectionModel().selectedRows()
    if not sel:
        return None
    proxy = table.model()
    return proxy.sourceModel().row_object(proxy.mapToSource(sel[0]).row())


def has_selection(table) -> bool:
    return bool(table.selectionModel().selectedRows())


def enable_on_selection(table, targets: Sequence[Any]) -> None:
    """Wlacza/wylacza przyciski i akcje (cokolwiek z setEnabled) zaleznie od
    tego, czy w tabeli cos zaznaczono - zamiast okienka 'Zaznacz wpis'."""
    def update(*_args) -> None:
        enabled = has_selection(table)
        for target in targets:
            target.setEnabled(enabled)

    table.selectionModel().selectionChanged.connect(update)
    model = table.model()
    model.modelReset.connect(update)
    model.layoutChanged.connect(update)
    update()


class ColoredListTableModel(ListTableModel):
    """ListTableModel z kolorowaniem tekstu: color_fn(obiekt_wiersza, kolumna)
    zwraca kolor (np. '#dc2626') albo None."""

    def __init__(self, columns: Sequence[Column], color_fn: Callable[[Any, int], str | None],
                 rows: list[Any] | None = None) -> None:
        super().__init__(columns, rows)
        self._color_fn = color_fn

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if role == Qt.ForegroundRole and index.isValid():
            color = self._color_fn(self._rows[index.row()], index.column())
            if color:
                return QColor(color)
        return super().data(index, role)


_MONTHS_PL = ["styczeń", "luty", "marzec", "kwiecień", "maj", "czerwiec",
              "lipiec", "sierpień", "wrzesień", "październik", "listopad", "grudzień"]


def month_label(year_month: str) -> str:
    """'2026-10' -> 'Październik 2026'."""
    try:
        year, month = year_month.split("-")
        return f"{_MONTHS_PL[int(month) - 1].capitalize()} {year}"
    except (ValueError, IndexError):
        return year_month


def fmt_qty_signed(value: float, decimals: int = 2) -> str:
    """Ilosc ze znakiem: '+1,50' / '−0,30' / '0,00'."""
    text = fmt_qty(abs(value), decimals)
    if value > 0:
        return "+" + text
    if value < 0:
        return "\u2212" + text
    return text


def parse_float(value: Any) -> float:
    """Parser dla edycji w tabeli: akceptuje przecinek ('1,5') i spacje ('1 234,5')."""
    return float(str(value).replace("\u202f", "").replace("\xa0", "").replace(" ", "").replace(",", "."))
