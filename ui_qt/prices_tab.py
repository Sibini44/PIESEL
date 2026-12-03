from __future__ import annotations

import unicodedata
from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QVBoxLayout, QWidget

from .formatters import fmt_currency, fmt_pct, fmt_pct_signed
from .models import Column, ListTableModel
from .table_view import PieselTableView

POS_COLOR = "#16a34a"   # czytelne na jasnych i ciemnych motywach
NEG_COLOR = "#dc2626"
WARN_COLOR = "#d97706"
RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

FILTERS = ["Wszystkie ceny", "Ogólne", "Indywidualne", "Poniżej kosztu"]
COL_PRICE, COL_BASE, COL_DIFF, COL_COST, COL_MARGIN = 2, 3, 4, 5, 6
RIGHT_COLUMNS = {COL_PRICE, COL_BASE, COL_DIFF, COL_COST, COL_MARGIN}


def _fold(text) -> str:
    text = str(text or "").lower().replace("ł", "l")
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def _fmt_date(value) -> str:
    text = str(value or "")[:10]
    try:
        year, month, day = text.split("-")
        return f"{int(day):02d}.{int(month):02d}.{year}"
    except ValueError:
        return text or "—"


class PricesModel(ListTableModel):
    """Cennik. Kolory: marza ujemna (sprzedaz ponizej kosztu) na czerwono, dodatnia na zielono,
    cena nizsza od ogolnej (rabat) na pomaranczowo."""

    def __init__(self, columns, view: "PricesView") -> None:
        super().__init__(columns)
        self._view = view

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        if role == Qt.TextAlignmentRole and col in RIGHT_COLUMNS:
            return RIGHT
        if role == Qt.ForegroundRole:
            row = self._rows[index.row()]
            if col == COL_MARGIN:
                margin = self._view.margin(row)
                if margin is not None:
                    return QColor(NEG_COLOR if margin < 0 else POS_COLOR)
            if col == COL_DIFF:
                diff = self._view.diff_pct(row)
                if diff is not None and diff < 0:
                    return QColor(WARN_COLOR)
        return super().data(index, role)


class PricesProxy(QSortFilterProxyModel):
    def __init__(self, view: "PricesView", parent=None) -> None:
        super().__init__(parent)
        self._view = view
        self._tokens: list[str] = []
        self._mode = 0

    def set_search(self, text: str) -> None:
        self._tokens = _fold(text).split()
        self.invalidateFilter()

    def set_mode(self, mode: int) -> None:
        self._mode = mode
        self.invalidateFilter()

    @property
    def filter_active(self) -> bool:
        return bool(self._tokens) or self._mode != 0

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        row = self.sourceModel().row_object(source_row)
        if self._mode == 1 and row.client_id is not None:
            return False
        if self._mode == 2 and row.client_id is None:
            return False
        if self._mode == 3:
            margin = self._view.margin(row)
            if margin is None or margin >= 0:
                return False
        if self._tokens:
            hay = _fold(f"{row.product_name} {self._view.client_label(row)}")
            if not all(tok in hay for tok in self._tokens):
                return False
        return True

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        col = left.column()
        model, v = self.sourceModel(), self._view
        a, b = model.row_object(left.row()), model.row_object(right.row())
        if col in RIGHT_COLUMNS:
            key = {
                COL_PRICE: lambda r: r.unit_price,
                COL_BASE: lambda r: v.base_price(r) if v.base_price(r) is not None else -1.0,
                COL_DIFF: lambda r: v.diff_pct(r) if v.diff_pct(r) is not None else -1e9,
                COL_COST: lambda r: v.unit_cost(r) if v.unit_cost(r) is not None else -1.0,
                COL_MARGIN: lambda r: v.margin(r) if v.margin(r) is not None else -1e9,
            }[col]
            return key(a) < key(b)
        if col == 7:
            return str(a.valid_from) < str(b.valid_from)
        return _fold(left.data()) < _fold(right.data())


class PricesView(QWidget):
    """Zakładka Cennik: szukanie, szybki filtr (ogólne / indywidualne / poniżej kosztu)
    i lista cen z porównaniem do ceny ogólnej produktu oraz marżą względem kosztu.

    cost_getter(product_id) -> koszt jednostkowy produktu (średnia cena zakupu albo koszt
    materiałów z receptury) albo None. Dwuklik/Enter = edycja (on_edit), Delete = on_delete.
    Udostępnia: model, table, proxy."""

    def __init__(self, on_edit: Callable | None = None, on_delete: Callable | None = None,
                 cost_getter: Callable[[int], float | None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._cost_getter = cost_getter or (lambda _pid: None)
        self._base: dict[int, float] = {}

        columns = [
            Column("Produkt",     lambda p: p.product_name),
            Column("Klient",      lambda p: self.client_label(p)),
            Column("Cena netto",  lambda p: fmt_currency(p.unit_price)),
            Column("Cena ogólna", lambda p: self._base_text(p)),
            Column("Różnica",     lambda p: self._diff_text(p)),
            Column("Koszt jedn.", lambda p: self._cost_text(p)),
            Column("Marża",       lambda p: self._margin_text(p)),
            Column("Ważny od",    lambda p: _fmt_date(p.valid_from)),
        ]
        self.model = PricesModel(columns, self)
        self.proxy = PricesProxy(self)
        self.proxy.setSourceModel(self.model)

        self.table = PieselTableView(
            empty_text="Brak cen w cenniku — dodaj pierwszą przyciskiem „Dodaj / edytuj cenę”",
            on_edit_request=on_edit,
            on_delete_request=on_delete,
        )
        self.table.setModel(self.proxy)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.Stretch)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj (produkt, klient…)")
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(240)
        self._search.setMaximumWidth(320)
        self._search.textChanged.connect(self._on_filter_changed)
        self._mode = QComboBox()
        self._mode.addItems(FILTERS)
        self._mode.currentIndexChanged.connect(self._on_filter_changed)
        self._count = QLabel("")
        self._count.setObjectName("subtitle")
        self._summary = QLabel("")
        self._summary.setStyleSheet("font-weight:600;")

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self._search)
        bar.addWidget(self._mode)
        bar.addWidget(self._count)
        bar.addStretch(1)
        bar.addWidget(self._summary)

        info = QLabel("Cena z cennika wstawia się sama w oknie „Nowa sprzedaż”. Cena klienta ma pierwszeństwo "
                      "przed ogólną. Marża liczona jest od kosztu produktu: średniej ceny zakupu albo kosztu "
                      "materiałów z receptury (towar bez zakupu i receptury ma koszt 0).")
        info.setObjectName("subtitle")
        info.setWordWrap(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(6)
        root.addLayout(bar)
        root.addWidget(self.table, 1)
        root.addWidget(info)

        for sig in (self.proxy.rowsInserted, self.proxy.rowsRemoved, self.proxy.layoutChanged,
                    self.proxy.modelReset):
            sig.connect(lambda *_: self._update_summary())
        self._update_summary()

    # ------------------------------------------------------------------
    # Dane i obliczenia
    # ------------------------------------------------------------------

    def set_data(self, prices: Sequence) -> None:
        self._base = {p.product_id: p.unit_price for p in prices if p.client_id is None}
        self.model.set_rows(list(prices))

    @staticmethod
    def client_label(price) -> str:
        return "Wszyscy (cena ogólna)" if price.client_id is None else (price.client_name or "—")

    def base_price(self, price) -> float | None:
        """Cena ogolna produktu - tylko dla cen indywidualnych (dla ogolnej nie ma z czym porownac)."""
        if price.client_id is None:
            return None
        return self._base.get(price.product_id)

    def diff_pct(self, price) -> float | None:
        base = self.base_price(price)
        if not base:
            return None
        return (price.unit_price - base) / base * 100

    def unit_cost(self, price) -> float | None:
        return self._cost_getter(price.product_id)

    def margin(self, price) -> float | None:
        """Marza w % ceny netto: (cena - koszt) / cena."""
        cost = self.unit_cost(price)
        if cost is None or price.unit_price <= 0:
            return None
        return (price.unit_price - cost) / price.unit_price * 100

    def _base_text(self, price) -> str:
        base = self.base_price(price)
        return "—" if base is None else fmt_currency(base)

    def _diff_text(self, price) -> str:
        diff = self.diff_pct(price)
        return "—" if diff is None else ("bez zmian" if abs(diff) < 0.05 else fmt_pct_signed(diff))

    def _cost_text(self, price) -> str:
        cost = self.unit_cost(price)
        return "—" if cost is None else fmt_currency(cost)

    def _margin_text(self, price) -> str:
        margin = self.margin(price)
        if margin is None:
            return "—"
        return fmt_pct_signed(margin) if margin < 0 else fmt_pct(margin)

    # ------------------------------------------------------------------

    def _on_filter_changed(self, *_args) -> None:
        self.proxy.set_search(self._search.text())
        self.proxy.set_mode(self._mode.currentIndex())
        self._update_summary()

    def _update_summary(self) -> None:
        visible = self.proxy.rowCount()
        total = self.model.rowCount()
        self._count.setText(f"Wyników: {visible} z {total}" if self.proxy.filter_active else "")
        below = 0
        for r in range(visible):
            row = self.model.row_object(self.proxy.mapToSource(self.proxy.index(r, 0)).row())
            margin = self.margin(row)
            if margin is not None and margin < 0:
                below += 1
        text = f"Cen: {visible}"
        if below:
            text += f"   ·   poniżej kosztu: {below}"
        self._summary.setText(text if visible else "")
        self._summary.setStyleSheet(f"font-weight:600;{'color:' + NEG_COLOR + ';' if below else ''}")
