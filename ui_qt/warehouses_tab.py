from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QLabel, QTabBar, QLineEdit, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from .formatters import fmt_qty

TAB_MAGAZYNY = "Magazyny"
MUTED = "#9ca3af"
RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)
FIXED_COLUMNS = ["Kod", "Pozycja", "J.m.", "Razem"]


class WarehousesView(QWidget):
    """Stany pozycji w poszczególnych magazynach (macierz pozycja × magazyn) z lokalizacją (regał/półka).
    Dwuklik w komórce magazynu edytuje lokalizację. on_edit_location(row, warehouse)."""

    def __init__(self, on_edit_location: Callable | None = None, parent=None) -> None:
        super().__init__(parent)
        self._on_edit = on_edit_location
        self._warehouses: list = []
        self._rows: list = []
        self._visible: list = []
        self._single = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        top = QHBoxLayout()
        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj pozycji…")
        self._search.setClearButtonEnabled(True)
        self._bar = QTabBar()
        self._bar.setExpanding(False)
        self._bar.setDrawBase(False)
        self._bar.setUsesScrollButtons(True)
        self._summary = QLabel("")
        self._summary.setObjectName("subtitle")
        top.addWidget(self._search, 1)
        top.addWidget(self._summary)
        layout.addWidget(self._bar)
        layout.addLayout(top)
        self._table = QTableWidget(0, len(FIXED_COLUMNS))
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        self._table.cellDoubleClicked.connect(self._double_clicked)
        layout.addWidget(self._table, 1)
        hint = QLabel("Zakładki u góry przełączają widok na jeden magazyn. Dwuklik w komórce magazynu (lub w kolumnie Lokalizacja) zmienia lokalizację pozycji (np. „Regał A-3”). "
                      "Towar przesuwasz dokumentem MM w zakładce Dokumenty magazynowe. "
                      "Sprzedaż i produkcja pobierają towar z magazynu głównego.")
        hint.setObjectName("subtitle")
        hint.setWordWrap(True)
        layout.addWidget(hint)
        self._search.textChanged.connect(self._render)
        self._bar.currentChanged.connect(self._render)

    def set_data(self, warehouses: Sequence, rows: Sequence) -> None:
        self._warehouses, self._rows = list(warehouses), list(rows)
        current = self._bar.tabData(self._bar.currentIndex()) if self._bar.count() else None
        self._bar.blockSignals(True)
        while self._bar.count():
            self._bar.removeTab(0)
        self._bar.addTab("Wszystkie magazyny")
        self._bar.setTabData(0, None)
        for w in self._warehouses:
            n = sum(1 for r in self._rows if r.qty.get(w.id, 0) > 1e-9)
            i = self._bar.addTab(f"{w.name}  ({n})")
            self._bar.setTabData(i, w.id)
        idx = 0
        for i in range(self._bar.count()):
            if self._bar.tabData(i) == current:
                idx = i
        self._bar.setCurrentIndex(idx)
        self._bar.blockSignals(False)
        self._render()

    def _render(self) -> None:
        words = self._search.text().lower().split()
        only = self._bar.tabData(self._bar.currentIndex()) if self._bar.count() else None
        self._single = next((w for w in self._warehouses if w.id == only), None)
        if self._single is None:
            headers = FIXED_COLUMNS + [w.name for w in self._warehouses]
        else:
            headers = ["Kod", "Pozycja", "J.m.", "Ilość tutaj", "Lokalizacja", "Razem we wszystkich"]
        self._table.setColumnCount(len(headers))
        self._table.setHorizontalHeaderLabels(headers)
        rows = []
        for r in self._rows:
            if not all(w in f"{r.sku} {r.name}".lower() for w in words):
                continue
            if self._single is not None and r.qty.get(only, 0) <= 1e-9 and not r.location.get(only):
                continue
            rows.append(r)
        self._visible = rows
        self._table.setRowCount(len(rows))

        def num(text, muted=False):
            c = QTableWidgetItem(text)
            c.setTextAlignment(RIGHT)
            if muted:
                c.setForeground(QColor(MUTED))
            return c

        for i, r in enumerate(rows):
            for c, text in enumerate([r.sku, r.name, r.unit]):
                self._table.setItem(i, c, QTableWidgetItem(text))
            if self._single is not None:
                qty = r.qty.get(only, 0.0)
                self._table.setItem(i, 3, num(fmt_qty(qty), qty <= 1e-9))
                self._table.setItem(i, 4, QTableWidgetItem(r.location.get(only, "") or "— dwuklik, aby ustawić"))
                self._table.setItem(i, 5, num(fmt_qty(r.total)))
                continue
            self._table.setItem(i, 3, num(fmt_qty(r.total)))
            for j, w in enumerate(self._warehouses):
                qty = r.qty.get(w.id, 0.0)
                loc = r.location.get(w.id, "")
                text = fmt_qty(qty) + (f"  ·  {loc}" if loc else "")
                self._table.setItem(i, 4 + j, num(text if qty > 1e-9 or loc else "—", qty <= 1e-9))
        head = self._table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        where = self._single.name if self._single else "wszystkich magazynach"
        self._summary.setText(f"{len(rows)} pozycji w: {where}")

    def _double_clicked(self, row: int, column: int) -> None:
        if self._on_edit is None or row >= len(self._visible):
            return
        if self._single is not None:
            if column == 4:
                self._on_edit(self._visible[row], self._single)
            return
        if column >= 4:
            self._on_edit(self._visible[row], self._warehouses[column - 4])
