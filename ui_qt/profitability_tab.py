from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta
from typing import Sequence

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QVBoxLayout,
    QWidget,
)

from mini_erp.costing_service import CostingService

from .formatters import fmt_currency, fmt_pct, fmt_qty
from .models import Column, ListTableModel
from .receivables_tab import DebtProxy
from .table_view import PieselTableView

POS_COLOR = "#16a34a"
NEG_COLOR = "#dc2626"
WARN_COLOR = "#d97706"

TAB_RENTOWNOSC = "Rentownosc"      # klucz zakladki; etykieta w menu: "Rentowność"

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

PERIODS = ["Ten miesiąc", "Poprzedni miesiąc", "Ostatnie 30 dni", "Ten rok", "Cały okres"]
GROUPINGS = ["Produkty", "Klienci", "Miesiące", "Faktury"]


def period_range(index: int, today: date | None = None) -> tuple[date | None, date | None]:
    today = today or date.today()
    first = today.replace(day=1)
    if index == 0:
        return first, None
    if index == 1:
        last_prev = first - timedelta(days=1)
        return last_prev.replace(day=1), last_prev
    if index == 2:
        return today - timedelta(days=29), today
    if index == 3:
        return today.replace(month=1, day=1), None
    return None, None


@dataclass
class GroupRow:
    label: str
    quantity: float = 0.0
    revenue: float = 0.0
    cost: float = 0.0
    lines: int = 0
    estimated: int = 0      # pozycje z kosztem czesciowo szacowanym
    unknown: int = 0        # pozycje bez ceny zakupu - pomijamy je w marzy (nie znamy kosztu)
    unknown_revenue: float = 0.0

    @property
    def known_revenue(self) -> float:
        return self.revenue - self.unknown_revenue

    @property
    def margin(self) -> float:
        """Marza tylko z pozycji ze znanym kosztem."""
        return self.known_revenue - self.cost

    @property
    def margin_known(self) -> bool:
        return self.known_revenue > 0 or not self.unknown

    @property
    def margin_pct(self) -> float | None:
        return self.margin / self.known_revenue * 100 if self.known_revenue else None


def group_sales(sales: Sequence, mode: int) -> list[GroupRow]:
    """Grupuje pozycje sprzedazy (SaleCost) wg produktu / klienta / miesiaca / faktury."""
    keyers = {
        0: lambda s: s.product_name,
        1: lambda s: s.client_name,
        2: lambda s: s.date[:7],
        3: lambda s: s.invoice_number,
    }
    groups: dict[str, GroupRow] = {}
    for s in sales:
        row = groups.setdefault(keyers[mode](s), GroupRow(keyers[mode](s)))
        row.quantity += s.quantity
        row.revenue += s.revenue
        row.cost += s.cost
        row.lines += 1
        if s.status == "est":
            row.estimated += 1
        elif s.status == "unknown":
            row.unknown += 1
            row.unknown_revenue += s.revenue
    return list(groups.values())


COLUMNS = [
    Column("Grupa",     lambda g: g.label),
    Column("Pozycje",   lambda g: g.lines),
    Column("Ilość",     lambda g: fmt_qty(g.quantity)),
    Column("Przychód",  lambda g: fmt_currency(g.revenue)),
    Column("Koszt FIFO", lambda g: fmt_currency(g.cost)),
    Column("Marża",     lambda g: fmt_currency(g.margin) if g.margin_known else "—"),
    Column("Marża %",   lambda g: fmt_pct(g.margin_pct) if g.margin_pct is not None else "—"),
    Column("Uwagi",     lambda g: _note(g)),
]
C_LINES, C_QTY, C_REV, C_COST, C_MARGIN, C_PCT = 1, 2, 3, 4, 5, 6
NUMERIC = {C_LINES, C_QTY, C_REV, C_COST, C_MARGIN, C_PCT}
KEYS = {
    C_LINES: lambda g: g.lines, C_QTY: lambda g: g.quantity, C_REV: lambda g: g.revenue,
    C_COST: lambda g: g.cost, C_MARGIN: lambda g: g.margin,
    C_PCT: lambda g: g.margin_pct if g.margin_pct is not None else float("-inf"),
}


def _note(g: GroupRow) -> str:
    parts = []
    if g.unknown:
        parts.append(f"{g.unknown} poz. bez ceny zakupu (poza marżą)")
    if g.estimated:
        parts.append(f"{g.estimated} poz. szacowane")
    return ", ".join(parts)


class ProfitModel(ListTableModel):
    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col, row = index.column(), self._rows[index.row()]
        if role == Qt.TextAlignmentRole and col in NUMERIC:
            return RIGHT
        if role == Qt.ForegroundRole:
            if col in (C_MARGIN, C_PCT) and row.margin_known:
                if row.margin > 0:
                    return QColor(POS_COLOR)
                if row.margin < 0:
                    return QColor(NEG_COLOR)
            if col == 7 and (row.unknown or row.estimated):
                return QColor(WARN_COLOR)
        if role == Qt.FontRole and col in (C_MARGIN, C_PCT):
            font = QFont()
            font.setBold(True)
            return font
        return super().data(index, role)


class ProfitabilityView(QWidget):
    """Zakładka Rentowność: przychód, koszt wg FIFO i marża — wg produktów, klientów,
    miesięcy albo faktur, dla wybranego okresu. Dane: lista SaleCost z CostingService."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._sales: list = []

        self.model = ProfitModel(COLUMNS)
        self.proxy = DebtProxy(KEYS, lambda g: g.label, self)
        self.proxy.setSourceModel(self.model)
        self.table = PieselTableView(empty_text="Brak sprzedaży w wybranym okresie")
        self.table.setModel(self.proxy)
        self.table.sortByColumn(C_MARGIN, Qt.DescendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.Stretch)

        self._period = QComboBox()
        self._period.addItems(PERIODS)
        # Domyslnie „Ten rok” (na poczatku miesiaca „Ten miesiąc” jest zwykle pusty); potem ostatni wybor
        from PySide6.QtCore import QSettings
        saved = QSettings("PIESEL", "profitability").value("period", PERIODS.index("Ten rok"), type=int)
        self._period.setCurrentIndex(saved if 0 <= saved < len(PERIODS) else PERIODS.index("Ten rok"))
        self._period.currentIndexChanged.connect(lambda i: QSettings("PIESEL", "profitability").setValue("period", i))
        self._group = QComboBox()
        self._group.addItems(GROUPINGS)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj…")
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(260)
        for widget in (self._period, self._group):
            widget.currentIndexChanged.connect(self._rebuild)
        self._search.textChanged.connect(lambda *_: self.proxy.configure(self._search.text(), lambda _g: True))

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(QLabel("Okres:"))
        bar.addWidget(self._period)
        bar.addWidget(QLabel("Grupuj wg:"))
        bar.addWidget(self._group)
        bar.addWidget(self._search)
        bar.addStretch(1)

        self._cards: dict[str, QLabel] = {}
        cards = QHBoxLayout()
        cards.setSpacing(28)
        for key, title in (("revenue", "Przychód netto"), ("cost", "Koszt wg FIFO"),
                           ("margin", "Marża"), ("pct", "Marża %")):
            box = QVBoxLayout()
            box.setSpacing(0)
            cap = QLabel(title)
            cap.setObjectName("subtitle")
            val = QLabel("—")
            val.setStyleSheet("font-size:18px;font-weight:700;")
            box.addWidget(cap)
            box.addWidget(val)
            cards.addLayout(box)
            self._cards[key] = val
        cards.addStretch(1)

        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setObjectName("subtitle")

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.setSpacing(8)
        root.addLayout(bar)
        root.addLayout(cards)
        root.addWidget(self._note)
        root.addWidget(self.table, 1)
        self._rebuild()

    def set_data(self, sales: Sequence) -> None:
        self._sales = list(sales)
        self._rebuild()

    def _rebuild(self, *_args) -> None:
        start, end = period_range(self._period.currentIndex())
        shown = CostingService.filter_period(self._sales, start, end)
        self.model.set_rows(group_sales(shown, self._group.currentIndex()))

        revenue = sum(s.revenue for s in shown)
        known = [s for s in shown if s.status != "unknown"]
        known_revenue = sum(s.revenue for s in known)
        cost = sum(s.cost for s in known)
        margin = known_revenue - cost
        self._set_card("revenue", fmt_currency(revenue), None)
        self._set_card("cost", fmt_currency(cost), None)
        color = POS_COLOR if margin > 0 else NEG_COLOR if margin < 0 else None
        self._set_card("margin", fmt_currency(margin), color)
        self._set_card("pct", fmt_pct(margin / known_revenue * 100) if known_revenue else "—",
                       color if known_revenue else None)

        unknown = sum(1 for s in shown if s.status == "unknown")
        est = sum(1 for s in shown if s.status == "est")
        notes = []
        if unknown:
            notes.append(f"{unknown} poz. sprzedaży bez ceny zakupu pominięto w koszcie i marży "
                         f"(przychód {fmt_currency(revenue - known_revenue)})")
        if est:
            notes.append(f"{est} poz. z kosztem częściowo szacowanym średnią ceną zakupu")
        self._note.setText("⚠ " + "; ".join(notes) + "." if notes else
                           "Koszt liczony metodą FIFO: sprzedaż zdejmuje najstarsze partie z zakupów i produkcji.")
        self._note.setStyleSheet(f"color:{WARN_COLOR};" if notes else "")

    def _set_card(self, key: str, text: str, color: str | None) -> None:
        self._cards[key].setStyleSheet("font-size:18px;font-weight:700;" + (f"color:{color};" if color else ""))
        self._cards[key].setText(text)
