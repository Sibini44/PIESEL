from __future__ import annotations

import unicodedata
from dataclasses import replace
from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from mini_erp.receivables_service import OVERDUE, PARTIAL, PAID, UNPAID, EPS

from .formatters import fmt_currency
from .models import Column, ListTableModel
from .table_view import PieselTableView

POS_COLOR = "#16a34a"
NEG_COLOR = "#dc2626"
WARN_COLOR = "#d97706"

TAB_NALEZNOSCI = "Naleznosci"   # klucz zakladki (jak stale w constants.py); etykieta: "Należności"

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

STATUS_COLORS = {PAID: POS_COLOR, OVERDUE: NEG_COLOR, PARTIAL: WARN_COLOR}

# Teksty widoku: ten sam widok obsluguje naleznosci (faktury, klienci) i zobowiazania
# (zakupy, dostawcy) - patrz payables_service.py.
RECEIVABLE_LABELS = {
    "docs": "Faktury", "doc": "Faktura", "party": "Klient", "open_docs": "Otwarte faktury",
    "parties_view": "Klienci — kto ile winien", "debtors": "Dłużnicy", "paid_total": "Wpłacono łącznie",
    "paid_col": "Zapłacono", "search": "Szukaj (numer faktury, klient…)", "no_rows": "Brak faktur pasujących do filtra",
    "no_debts": "Nikt nie jest nic winien 🎉", "placeholder": "Zaznacz fakturę, aby zobaczyć wpłaty i rozliczyć należność.",
    "pay": "Dodaj wpłatę…", "del_pay": "Usuń wpłatę", "pay_date": "Data wpłaty", "no_payments": "Brak wpłat do tej faktury",
    "done_total": "Wpłacono", "open_total": "Do zapłaty razem",
    "all_paid": "Wszystkie faktury są zapłacone 🎉\nNic nie czeka na wpłatę. Wybierz filtr „Wszystkie”, żeby zobaczyć historię.",
    "none_late": "Nic nie jest po terminie 👏",
}
PAYABLE_LABELS = {
    "docs": "Zakupy", "doc": "Zakup", "party": "Dostawca", "open_docs": "Otwarte zakupy",
    "parties_view": "Dostawcy — komu ile jesteśmy winni", "debtors": "Wierzyciele", "paid_total": "Zapłacono łącznie",
    "paid_col": "Zapłacono", "search": "Szukaj (numer zakupu, dostawca…)", "no_rows": "Brak zakupów pasujących do filtra",
    "no_debts": "Nikomu nic nie jesteśmy winni 🎉", "placeholder": "Zaznacz zakup, aby zobaczyć płatności i go rozliczyć.",
    "pay": "Dodaj płatność…", "del_pay": "Usuń płatność", "pay_date": "Data płatności", "no_payments": "Brak płatności do tego zakupu",
    "done_total": "Zapłacono", "open_total": "Do zapłaty razem",
    "all_paid": "Wszystkie zakupy są zapłacone 🎉\nNic nie czeka na płatność. Wybierz filtr „Wszystkie”, żeby zobaczyć historię.",
    "none_late": "Żadna płatność nie jest po terminie 👏",
}
VIEWS = ["Faktury", "Klienci — kto ile winien"]
STATUS_FILTERS = ["Do zapłaty", "Po terminie", "Częściowo opłacone", "Nieopłacone", "Opłacone", "Wszystkie"]


def _fold(text: str) -> str:
    text = str(text or "").lower().replace("ł", "l")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


def fmt_date(value: str) -> str:
    try:
        year, month, day = value[:10].split("-")
        return f"{int(day):02d}.{int(month):02d}.{year}"
    except ValueError:
        return value or "—"


# --- kolumny: faktury ---------------------------------------------------

def _status_text(inv) -> str:
    return f"{inv.status} ({inv.days_overdue} dni)" if inv.status == OVERDUE else inv.status


INVOICE_COLUMNS = [
    Column("Faktura",    lambda i: i.invoice_number),
    Column("Klient",     lambda i: i.client_name),
    Column("Wystawiona", lambda i: fmt_date(i.issued)),
    Column("Termin",     lambda i: fmt_date(i.due_date)),
    Column("Razem",      lambda i: fmt_currency(i.total)),
    Column("Zapłacono",  lambda i: fmt_currency(i.paid)),
    Column("Do zapłaty", lambda i: fmt_currency(i.balance)),
    Column("Status",     _status_text),
]
I_ISSUED, I_DUE, I_TOTAL, I_PAID, I_BALANCE, I_STATUS = 2, 3, 4, 5, 6, 7
INVOICE_NUMERIC = {I_TOTAL, I_PAID, I_BALANCE}
INVOICE_KEYS = {
    I_ISSUED: lambda i: i.issued,
    I_DUE: lambda i: i.due_date,
    I_TOTAL: lambda i: i.total,
    I_PAID: lambda i: i.paid,
    I_BALANCE: lambda i: i.balance,
    I_STATUS: lambda i: (-i.days_overdue, i.status),
}

# --- kolumny: klienci ---------------------------------------------------

DEBT_COLUMNS = [
    Column("Klient",           lambda d: d.client_name),
    Column("Otwarte faktury",  lambda d: d.invoices),
    Column("Najstarszy termin", lambda d: fmt_date(d.oldest_due)),
    Column("Do zapłaty",       lambda d: fmt_currency(d.balance)),
    Column("W tym po terminie", lambda d: fmt_currency(d.overdue) if d.overdue > EPS else "—"),
]
D_COUNT, D_OLDEST, D_BALANCE, D_OVERDUE = 1, 2, 3, 4
DEBT_NUMERIC = {D_COUNT, D_BALANCE, D_OVERDUE}
DEBT_KEYS = {
    D_COUNT: lambda d: d.invoices,
    D_OLDEST: lambda d: d.oldest_due,
    D_BALANCE: lambda d: d.balance,
    D_OVERDUE: lambda d: d.overdue,
}


class DebtModel(ListTableModel):
    """Tabela faktur lub klientow: kwoty do prawej, status/zaległość kolorowe."""

    def __init__(self, columns, numeric: set[int], overdue_value: Callable, color_columns: set[int]) -> None:
        super().__init__(columns)
        self._numeric = numeric
        self._overdue_value = overdue_value      # obiekt -> kolor lub None
        self._color_columns = color_columns

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        if role == Qt.TextAlignmentRole and col in self._numeric:
            return RIGHT
        if role in (Qt.ForegroundRole, Qt.FontRole) and col in self._color_columns:
            color = self._overdue_value(self._rows[index.row()])
            if color:
                if role == Qt.FontRole:
                    font = QFont()
                    font.setBold(True)
                    return font
                return QColor(color)
        return super().data(index, role)


def _invoice_color(inv) -> str | None:
    return STATUS_COLORS.get(inv.status)


def _debt_color(debt) -> str | None:
    return NEG_COLOR if debt.overdue > EPS else None


class DebtProxy(QSortFilterProxyModel):
    """Wyszukiwanie bez polskich znaków + dowolny predykat filtra + sortowanie po wartościach."""

    def __init__(self, keys: dict, haystack: Callable, parent=None) -> None:
        super().__init__(parent)
        self._keys = keys
        self._haystack = haystack
        self._tokens: list[str] = []
        self._predicate: Callable = lambda _row: True

    def configure(self, text: str, predicate: Callable) -> None:
        self._tokens = _fold(text).split()
        self._predicate = predicate
        self.invalidateFilter()

    @property
    def filter_active(self) -> bool:
        return bool(self._tokens)

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        row = self.sourceModel().row_object(source_row)
        if not self._predicate(row):
            return False
        if self._tokens:
            hay = _fold(self._haystack(row))
            return all(tok in hay for tok in self._tokens)
        return True

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        key = self._keys.get(left.column())
        model = self.sourceModel()
        if key is not None:
            return key(model.row_object(left.row())) < key(model.row_object(right.row()))
        return _fold(left.data()) < _fold(right.data())


def _status_predicate(mode: int) -> Callable:
    return {
        0: lambda i: i.balance > EPS,
        1: lambda i: i.status == OVERDUE,
        2: lambda i: i.status == PARTIAL,
        3: lambda i: i.status == UNPAID,
        4: lambda i: i.status == PAID,
        5: lambda i: True,
    }[mode]


class ReceivablesView(QWidget):
    """Zakładka Należności.

    Widok „Faktury”: lista faktur z terminem, wpłatami i statusem (opłacona / częściowo /
    nieopłacona / po terminie) oraz karta zaznaczonej faktury z historią wpłat.
    Widok „Klienci”: kto ile jest winien (dwuklik przechodzi do faktur tego klienta).

    Akcje (callbacki z MainWindow, bo to ono otwiera okna i odświeża dane):
      on_pay(invoice), on_mark_paid(invoice), on_due_date(invoice), on_delete_payment(payment).
    payments_getter(invoice_number) -> lista wpłat.
    """

    def __init__(self, on_pay: Callable | None = None, on_mark_paid: Callable | None = None,
                 on_due_date: Callable | None = None, on_delete_payment: Callable | None = None,
                 payments_getter: Callable | None = None, labels: dict | None = None, parent=None) -> None:
        super().__init__(parent)
        L = self._labels = labels or RECEIVABLE_LABELS
        invoice_columns = [replace(c, header={"Faktura": L["doc"], "Klient": L["party"]}.get(c.header, c.header))
                           for c in INVOICE_COLUMNS]
        debt_columns = [replace(c, header={"Klient": L["party"], "Otwarte faktury": L["open_docs"]}.get(c.header, c.header))
                        for c in DEBT_COLUMNS]
        self._on_pay = on_pay
        self._on_mark_paid = on_mark_paid
        self._on_due_date = on_due_date
        self._on_delete_payment = on_delete_payment
        self._payments_getter = payments_getter
        self._restore_number: str | None = None

        # --- modele ---
        self.model = DebtModel(invoice_columns, INVOICE_NUMERIC, _invoice_color, {I_STATUS, I_BALANCE})
        self.proxy = DebtProxy(INVOICE_KEYS, lambda i: f"{i.invoice_number} {i.client_name}", self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.DisplayRole)
        self.table = PieselTableView(empty_text=L["no_rows"])
        self.table.setModel(self.proxy)
        self.table.sortByColumn(I_DUE, Qt.AscendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)

        self.debt_model = DebtModel(debt_columns, DEBT_NUMERIC, _debt_color, {D_BALANCE, D_OVERDUE})
        self.debt_proxy = DebtProxy(DEBT_KEYS, lambda d: d.client_name, self)
        self.debt_proxy.setSourceModel(self.debt_model)
        self.debt_table = PieselTableView(empty_text=L["no_debts"])
        self.debt_table.setModel(self.debt_proxy)
        self.debt_table.sortByColumn(D_OVERDUE, Qt.DescendingOrder)
        dh = self.debt_table.horizontalHeader()
        dh.setSectionResizeMode(QHeaderView.ResizeToContents)
        dh.setSectionResizeMode(0, QHeaderView.Stretch)
        self.debt_table.doubleClicked.connect(self._open_client_invoices)

        # --- kafelki podsumowania ---
        self._cards: dict[str, QLabel] = {}
        cards = QHBoxLayout()
        cards.setSpacing(24)
        for key, title in (("open", L["open_total"]), ("overdue", "Po terminie"),
                           ("clients", L["debtors"]), ("paid", L["paid_total"])):
            box = QVBoxLayout()
            box.setSpacing(0)
            cap = QLabel(title)
            cap.setObjectName("subtitle")
            val = QLabel("—")
            val.setStyleSheet("font-size:17px;font-weight:700;")
            box.addWidget(cap)
            box.addWidget(val)
            cards.addLayout(box)
            self._cards[key] = val
        cards.addStretch(1)

        # --- pasek filtra ---
        self._view_mode = QComboBox()
        self._view_mode.addItems([L["docs"], L["parties_view"]])
        self._view_mode.currentIndexChanged.connect(self._on_filter_changed)
        self._search = QLineEdit()
        self._search.setPlaceholderText(L["search"])
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(260)
        self._search.setMaximumWidth(320)
        self._search.textChanged.connect(self._on_filter_changed)
        self._status = QComboBox()
        self._status.addItems(STATUS_FILTERS)
        self._status.currentIndexChanged.connect(self._on_filter_changed)

        def _filtered_empty() -> str | None:
            if self._search.text().strip():
                return None
            return {"Do zapłaty": L["all_paid"], "Nieopłacone": L["all_paid"], "Po terminie": L["none_late"]}.get(self._status.currentText())
        self.table.set_filtered_empty_text(_filtered_empty)
        self._count = QLabel("")
        self._count.setObjectName("subtitle")

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self._view_mode)
        bar.addWidget(self._search)
        bar.addWidget(self._status)
        bar.addWidget(self._count)
        bar.addStretch(1)

        self._tables = QStackedWidget()
        self._tables.addWidget(self.table)        # 0
        self._tables.addWidget(self.debt_table)   # 1

        top = QWidget()
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(6)
        top_lay.addLayout(cards)
        top_lay.addLayout(bar)
        top_lay.addWidget(self._tables, 1)

        # --- karta faktury ---
        self._placeholder = QLabel(L["placeholder"])
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)

        self._title = QLabel("")
        self._title.setStyleSheet("font-size:16px;font-weight:700;")
        self._title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._info = QLabel("")
        self._info.setObjectName("subtitle")
        self._info.setWordWrap(True)

        self._pay_btn = QPushButton(L["pay"])
        self._pay_btn.setObjectName("primary")
        self._pay_btn.clicked.connect(lambda: self._call(self._on_pay))
        self._paid_btn = QPushButton("Oznacz jako opłaconą")
        self._paid_btn.clicked.connect(lambda: self._call(self._on_mark_paid))
        self._due_btn = QPushButton("Zmień termin…")
        self._due_btn.clicked.connect(lambda: self._call(self._on_due_date))
        self._del_pay_btn = QPushButton(L["del_pay"])
        self._del_pay_btn.clicked.connect(self._delete_payment)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(self._title)
        title_row.addStretch(1)
        title_row.addWidget(self._due_btn)
        title_row.addWidget(self._paid_btn)
        title_row.addWidget(self._pay_btn)

        card = QFrame()
        card.setObjectName("debtCard")
        card.setStyleSheet("QFrame#debtCard{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(4)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._info)

        self._payments_model = ListTableModel([
            Column(L["pay_date"], lambda p: fmt_date(p.paid_at)),
            Column("Kwota",       lambda p: fmt_currency(p.amount)),
            Column("Notatka",     lambda p: p.note),
        ])
        self._payments_table = PieselTableView(empty_text=L["no_payments"])
        self._payments_table.setModel(self._payments_model)
        self._payments_table.setSortingEnabled(False)
        self._payments_table.verticalHeader().setVisible(False)
        ph = self._payments_table.horizontalHeader()
        ph.setSectionsMovable(False)
        ph.setSectionResizeMode(QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(2, QHeaderView.Stretch)
        self._payments_table.setMinimumHeight(70)

        pay_row = QHBoxLayout()
        pay_row.addStretch(1)
        pay_row.addWidget(self._del_pay_btn)

        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(6)
        dl.addWidget(card)
        dl.addWidget(self._payments_table, 1)
        dl.addLayout(pay_row)

        self._detail_stack = QStackedWidget()
        self._detail_stack.addWidget(self._placeholder)   # 0
        self._detail_stack.addWidget(detail)              # 1
        self._detail_stack.setMinimumHeight(200)

        self._splitter = QSplitter(Qt.Vertical)
        self._splitter.addWidget(top)
        self._splitter.addWidget(self._detail_stack)
        self._splitter.setStretchFactor(0, 3)
        self._splitter.setStretchFactor(1, 2)
        self._splitter.setChildrenCollapsible(False)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(self._splitter)

        self.proxy.modelAboutToBeReset.connect(self._remember_selection)
        self.proxy.modelReset.connect(self._on_model_reset)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.update_card())
        self._payments_table.selectionModel().selectionChanged.connect(lambda *_: self._update_buttons())
        self._on_filter_changed()
        self.update_card()

    # ------------------------------------------------------------------
    # Dane
    # ------------------------------------------------------------------

    def set_data(self, invoices: Sequence, client_debts: Sequence) -> None:
        self.model.set_rows(list(invoices))
        self.debt_model.set_rows(list(client_debts))
        self._update_cards(invoices, client_debts)
        self._update_count()

    def selected_invoice(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row())

    def selected_payment(self):
        rows = self._payments_table.selectionModel().selectedRows()
        if not rows:
            return None
        return self._payments_model.row_object(rows[0].row())

    def show_client(self, client_name: str) -> None:
        """Przechodzi do faktur wskazanego klienta (filtr: wszystkie statusy z saldem)."""
        self._view_mode.setCurrentIndex(0)
        self._search.setText(client_name)

    # ------------------------------------------------------------------
    # Filtr / podsumowania
    # ------------------------------------------------------------------

    def _on_filter_changed(self, *_args) -> None:
        by_client = self._view_mode.currentIndex() == 1
        self._tables.setCurrentIndex(1 if by_client else 0)
        self._status.setVisible(not by_client)
        self._detail_stack.setVisible(not by_client)
        text = self._search.text()
        self.proxy.configure(text, _status_predicate(self._status.currentIndex()))
        self.debt_proxy.configure(text, lambda _d: True)
        self._update_count()

    def _update_count(self) -> None:
        by_client = self._view_mode.currentIndex() == 1
        proxy, model = (self.debt_proxy, self.debt_model) if by_client else (self.proxy, self.model)
        visible, total = proxy.rowCount(), model.rowCount()
        filtered = proxy.filter_active or (not by_client and self._status.currentIndex() != 5)
        self._count.setText(f"Wyników: {visible} z {total}" if filtered else "")

    def _update_cards(self, invoices: Sequence, client_debts: Sequence) -> None:
        open_total = sum(i.balance for i in invoices if i.balance > EPS)
        overdue = [i for i in invoices if i.status == OVERDUE]
        overdue_total = sum(i.balance for i in overdue)
        paid_total = sum(i.paid for i in invoices)
        self._set_card("open", fmt_currency(open_total), None)
        self._set_card("overdue",
                       f"{fmt_currency(overdue_total)}  ({len(overdue)})" if overdue else "0,00 zł",
                       NEG_COLOR if overdue else POS_COLOR)
        self._set_card("clients", str(len(client_debts)), None)
        self._set_card("paid", fmt_currency(paid_total), None)

    def _set_card(self, key: str, text: str, color: str | None) -> None:
        style = "font-size:17px;font-weight:700;" + (f"color:{color};" if color else "")
        self._cards[key].setStyleSheet(style)
        self._cards[key].setText(text)

    def _open_client_invoices(self, index: QModelIndex) -> None:
        debt = self.debt_model.row_object(self.debt_proxy.mapToSource(index).row())
        self._status.setCurrentIndex(0)
        self.show_client(debt.client_name)

    # ------------------------------------------------------------------
    # Zaznaczenie i karta faktury
    # ------------------------------------------------------------------

    def _remember_selection(self) -> None:
        inv = self.selected_invoice()
        self._restore_number = inv.invoice_number if inv else None

    def _on_model_reset(self) -> None:
        target, self._restore_number = self._restore_number, None
        select = None
        for r in range(self.proxy.rowCount()):
            src = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            if target is not None and self.model.row_object(src).invoice_number == target:
                select = r
                break
        if select is None and target is None and self.proxy.rowCount():
            select = 0
        if select is not None:
            self.table.selectRow(select)
        self.update_card()
        self._update_count()

    def _call(self, callback: Callable | None) -> None:
        inv = self.selected_invoice()
        if callback and inv is not None:
            callback(inv)

    def _delete_payment(self) -> None:
        payment = self.selected_payment()
        if self._on_delete_payment and payment is not None:
            self._on_delete_payment(payment)

    def _update_buttons(self) -> None:
        inv = self.selected_invoice()
        open_ = inv is not None and inv.balance > EPS
        self._pay_btn.setEnabled(open_)
        self._paid_btn.setEnabled(open_)
        self._due_btn.setEnabled(inv is not None)
        self._del_pay_btn.setEnabled(self.selected_payment() is not None)

    def update_card(self) -> None:
        inv = self.selected_invoice()
        if inv is None:
            self._detail_stack.setCurrentIndex(0)
            self._payments_model.set_rows([])
            return
        self._detail_stack.setCurrentIndex(1)
        self._title.setText(f"{inv.invoice_number}  ·  {inv.client_name}")
        color = STATUS_COLORS.get(inv.status)
        status = f"<b style='color:{color}'>{_status_text(inv)}</b>" if color else f"<b>{inv.status}</b>"
        self._info.setText(
            f"{status}   ·   wystawiona {fmt_date(inv.issued)}   ·   termin {fmt_date(inv.due_date)}   ·   "
            f"razem {fmt_currency(inv.total)}   ·   zapłacono {fmt_currency(inv.paid)}   ·   "
            f"<b>do zapłaty {fmt_currency(inv.balance)}</b>")
        self._info.setTextFormat(Qt.RichText)
        payments = self._payments_getter(inv.invoice_number) if self._payments_getter else []
        self._payments_model.set_rows(list(payments))
        self._update_buttons()
