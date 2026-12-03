"""Zakladka Prognoza zapasu: na ile dni starczy kazdej pozycji i ile dokupic."""
from __future__ import annotations

import unicodedata
from typing import Callable

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit, QMessageBox, QPushButton,
    QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from mini_erp.forecast_service import NONE, OK, SOON, URGENT, ForecastRow, ForecastService
from mini_erp.supplier_order_service import SupplierOrderError
from ui_qt.formatters import fmt_currency

COLORS = {URGENT: "#dc2626", SOON: "#d97706", OK: "#16a34a", NONE: "#9ca3af"}
FILTERS = ["Z zużyciem", "Pilne i wkrótce", "Do zamówienia", "Wszystkie"]


def _fold(text) -> str:
    text = str(text or "").lower().replace("ł", "l")
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def _q(v: float) -> str:
    return (str(int(round(v))) if abs(v - round(v)) < 1e-9 else f"{v:.2f}".rstrip("0").rstrip(".")).replace(".", ",")



def _days_text(d) -> str:
    """'12 dni', '1 dzień', '~5 mies.', 'ponad rok' - zamiast '562980 dni'."""
    if d is None:
        return "—"
    d = int(d)
    if d > 365:
        return "ponad rok"
    if d > 60:
        return f"~{round(d / 30)} mies."
    return "1 dzień" if d == 1 else f"{d} dni"

class ForecastTab(QWidget):
    COLS = ["Status", "SKU", "Nazwa", "Dostępne", "Zużycie/dzień", "Starczy na", "Skończy się", "W drodze", "Zamów", "Dostawca"]

    def __init__(self, service: ForecastService | None = None, on_notify: Callable[[str], None] | None = None,
                 on_orders_created: Callable[[], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._svc = service or ForecastService()
        self._notify = on_notify or (lambda _t: None)
        self._on_orders = on_orders_created or (lambda: None)
        self._rows: list[ForecastRow] = []
        self._shown: list[ForecastRow] = []
        st = QSettings("PIESEL", "forecast")

        def spin(key, default, lo, hi, suffix):
            s = QSpinBox(); s.setRange(lo, hi); s.setSuffix(suffix)
            try:
                s.setValue(int(st.value(key, default)))
            except (TypeError, ValueError):
                s.setValue(default)
            s.valueChanged.connect(lambda v, k=key: (st.setValue(k, v), self.refresh()))
            return s
        self._window = spin("window", 60, 7, 365, " dni")
        self._lead = spin("lead", 7, 1, 120, " dni")
        self._cover = spin("cover", 30, 1, 365, " dni")
        self._window.setToolTip("Z ilu ostatnich dni liczone jest średnie zużycie (produkcja + sprzedaż).")
        self._lead.setToolTip("Typowy czas od zamówienia do dostawy. Pozycje, którym starczy na krócej, są „pilne”.")
        self._cover.setToolTip("Na ile dni po dostawie chcesz mieć zapas — od tego zależy sugerowana ilość.")

        self._search = QLineEdit(); self._search.setPlaceholderText("Szukaj (nazwa, SKU…)"); self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(260); self._search.textChanged.connect(self._apply)
        self._filter = QComboBox(); self._filter.addItems(FILTERS); self._filter.currentIndexChanged.connect(self._apply)
        self._count = QLabel(""); self._count.setObjectName("subtitle")

        self._table = QTableWidget(0, len(self.COLS)); self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.verticalHeader().hide(); self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows); self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        h = self._table.horizontalHeader(); h.setSectionResizeMode(QHeaderView.ResizeToContents); h.setSectionResizeMode(2, QHeaderView.Stretch)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        from ui_qt.empty_state import attach
        self._empty = attach(self._table, self._empty_text)
        from ui_qt import table_toolkit
        table_toolkit.attach(self, self._table, search=self._search, filter_combo=self._filter, key="prognoza")

        self._b_order = QPushButton("Zamów zaznaczone u dostawców…"); self._b_order.setObjectName("primary"); self._b_order.clicked.connect(self.order_selected)
        self._b_urgent = QPushButton("Zaznacz pilne"); self._b_urgent.clicked.connect(self._select_urgent)
        self._b_refresh = QPushButton("Odśwież"); self._b_refresh.clicked.connect(self.refresh)

        top = QHBoxLayout(); top.setSpacing(8)
        for w in (self._search, self._filter):
            top.addWidget(w)
        for lab, w in (("Historia", self._window), ("Dostawa", self._lead), ("Pokrycie", self._cover)):
            top.addWidget(QLabel(lab)); top.addWidget(w)
        top.addStretch(1); top.addWidget(self._count)
        bar = QHBoxLayout(); bar.setSpacing(8)
        for w in (self._b_order, self._b_urgent, self._b_refresh):
            bar.addWidget(w)
        bar.addStretch(1)
        info = QLabel("„Starczy na” = dostępne (stan minus rezerwacje) ÷ średnie dzienne zużycie z wybranego okna historii (produkcja + sprzedaż). "
                      "„Zamów” pokrywa czas dostawy + pokrycie, rezerwacje i minimum, bez tego, co już jest w drodze. To prognoza z przeszłości — "
                      "nie uwzględnia sezonowości ani zamówień, których jeszcze nie ma.")
        info.setObjectName("subtitle"); info.setWordWrap(True)
        root = QVBoxLayout(self); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(6)
        root.addLayout(top); root.addLayout(bar); root.addWidget(self._table, 1); root.addWidget(info)
        self._update_buttons()

    def refresh(self, *_a) -> None:
        self._rows = self._svc.rows(self._window.value(), self._lead.value(), self._cover.value())
        self._rows.sort(key=lambda r: (r.days_left is None, r.days_left if r.days_left is not None else 0, r.name.lower()))
        self._apply()

    def _apply(self, *_a) -> None:
        tokens = _fold(self._search.text()).split(); mode = self._filter.currentIndex()
        keep = {r.item_id for r in self._selected()}
        out = []
        for r in self._rows:
            if tokens and not all(t in _fold(f"{r.name} {r.sku}") for t in tokens):
                continue
            if mode == 0 and r.days_left is None:
                continue
            if mode == 1 and r.status not in (URGENT, SOON):
                continue
            if mode == 2 and r.suggested <= 0:
                continue
            out.append(r)
        self._shown = out
        self._table.setRowCount(len(out))
        for i, r in enumerate(out):
            d = r.days_left
            cells = [r.status, r.sku, r.name, f"{_q(r.available)} {r.unit}",
                     f"{r.daily_use:.2f}".replace(".", ",") if r.daily_use else "—",
                     _days_text(d), (r.runs_out_on.strftime("%d.%m.%Y") if d is not None and d <= 365 else "ponad rok")
                     if r.runs_out_on else "—",
                     f"{_q(r.on_order)}" if r.on_order else "—", f"{_q(r.suggested)} {r.unit}" if r.suggested else "—",
                     r.supplier or "—"]
            for c, t in enumerate(cells):
                it = QTableWidgetItem(t)
                if c == 0:
                    it.setForeground(QColor(COLORS[r.status])); f = it.font(); f.setBold(True); it.setFont(f)
                if c in (3, 4, 5, 7, 8):
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                if c == 8 and r.suggested:
                    f = it.font(); f.setBold(True); it.setFont(f)
                self._table.setItem(i, c, it)
            if r.item_id in keep:
                self._table.selectRow(i)
        urgent = sum(1 for r in out if r.status == URGENT)
        self._count.setText(f"Pozycji: {len(out)}  ·  pilnych: {urgent}  ·  do zamówienia: {sum(1 for r in out if r.suggested > 0)}")
        self._update_buttons()

    def _selected(self) -> list[ForecastRow]:
        idx = sorted({i.row() for i in self._table.selectedIndexes()})
        return [self._shown[i] for i in idx if 0 <= i < len(self._shown)]

    def _empty_text(self):
        if not getattr(self, "_rows", None):
            return ("Brak danych do prognozy", "Prognoza powstaje ze sprzedaży i produkcji z ostatnich dni — pojawi się po pierwszych dokumentach.", None, None)
        return ("Brak pozycji dla tego filtra", "Wybierz „Wszystkie” albo wyczyść wyszukiwanie.", "Pokaż wszystkie", self._show_all)

    def _show_all(self) -> None:
        self._search.clear(); self._filter.setCurrentIndex(len(FILTERS) - 1)

    def _update_buttons(self) -> None:
        e = getattr(self, "_empty", None)
        if e:
            e.update_state()
        n = len([r for r in self._selected() if r.suggested > 0])
        self._b_order.setEnabled(n > 0)
        self._b_order.setText(f"Zamów zaznaczone u dostawców… ({n})" if n else "Zamów zaznaczone u dostawców…")

    def _select_urgent(self) -> None:
        self._table.clearSelection()
        for i, r in enumerate(self._shown):
            if r.status == URGENT and r.suggested > 0:
                self._table.selectRow(i)

    def show_filter(self, mode: int) -> None:
        self._search.clear(); self._filter.setCurrentIndex(mode); self.refresh()

    def order_selected(self) -> None:
        rows = [r for r in self._selected() if r.suggested > 0]
        if not rows:
            return
        override = ""
        if any(not r.supplier for r in rows):
            names = ", ".join(r.name for r in rows if not r.supplier)[:200]
            override, ok = QInputDialog.getText(self, "Dostawca", f"Brak dostawcy (nigdy nie kupowane): {names}\nPodaj dostawcę dla tych pozycji:")
            if not ok or not override.strip():
                return
        total = sum(r.suggested * r.last_cost for r in rows)
        sup = {(r.supplier or override.strip()) for r in rows}
        if QMessageBox.question(self, "Zamów", f"Utworzyć zamówienia u dostawców ({len(sup)}) na {len(rows)} pozycji"
                                + (f", szacunkowo {fmt_currency(total)}" if total else "") + "?\nZamówienia pojawią się w Zamówieniach u dostawców "
                                "(nie zmieniają stanów, dopóki ich nie przyjmiesz).") != QMessageBox.Yes:
            return
        try:
            numbers = self._svc.create_orders(rows, override.strip())
        except SupplierOrderError as exc:
            QMessageBox.warning(self, "Prognoza", str(exc)); return
        self.refresh(); self._on_orders()
        self._notify("Utworzono zamówienia: " + ", ".join(numbers))
