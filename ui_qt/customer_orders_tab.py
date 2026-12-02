from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, Qt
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

from mini_erp.customer_order_service import ACTIVE, CANCELLED, CONFIRMED, DONE, NEW

from .formatters import fmt_currency, fmt_qty
from .models import Column, ListTableModel
from .receivables_tab import DebtProxy, fmt_date
from .table_view import PieselTableView

POS_COLOR = "#16a34a"
NEG_COLOR = "#dc2626"
INFO_COLOR = "#2563eb"
MUTED_COLOR = "#9ca3af"

TAB_ZAMOWIENIA = "Zamowienia"   # klucz zakladki; etykieta w menu: "Zamówienia"

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

STATUS_COLORS = {NEW: None, CONFIRMED: INFO_COLOR, DONE: POS_COLOR, CANCELLED: MUTED_COLOR}
STATUS_LABELS = {NEW: "Nowe", CONFIRMED: "Potwierdzone", DONE: "Zrealizowane", CANCELLED: "Anulowane"}
FILTERS = ["Aktywne", "Nowe", "Potwierdzone", "Zrealizowane", "Anulowane", "Wszystkie"]

ORDER_COLUMNS = [
    Column("Numer",      lambda o: o.number),
    Column("Klient",     lambda o: o.client_name),
    Column("Data",       lambda o: fmt_date(o.created_at[:10])),
    Column("Realizacja", lambda o: fmt_date(o.due_date) if o.due_date else "—"),
    Column("Wartość",    lambda o: fmt_currency(o.total)),
    Column("Status",     lambda o: STATUS_LABELS.get(o.status, o.status) + (" · po terminie" if o.is_overdue else "")),
    Column("Faktura",    lambda o: o.invoice_number or "—"),
]
C_DATE, C_DUE, C_TOTAL, C_STATUS = 2, 3, 4, 5
NUMERIC = {C_TOTAL}
KEYS = {
    C_DATE: lambda o: o.created_at,
    C_DUE: lambda o: o.due_date or "9999-99-99",
    C_TOTAL: lambda o: o.total,
    C_STATUS: lambda o: (list(STATUS_LABELS).index(o.status) if o.status in STATUS_LABELS else 9),
}

_PREDICATES = {
    0: lambda o: o.status in ACTIVE,
    1: lambda o: o.status == NEW,
    2: lambda o: o.status == CONFIRMED,
    3: lambda o: o.status == DONE,
    4: lambda o: o.status == CANCELLED,
    5: lambda o: True,
}


class OrdersModel(ListTableModel):
    """Lista zamówień: wartość do prawej, status kolorowy, termin po czasie na czerwono."""

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        order = self._rows[index.row()]
        if role == Qt.TextAlignmentRole and col in NUMERIC:
            return RIGHT
        if role == Qt.ForegroundRole:
            if col == C_STATUS:
                color = NEG_COLOR if order.is_overdue else STATUS_COLORS.get(order.status)
                if color:
                    return QColor(color)
            if col == C_DUE and order.is_overdue:
                return QColor(NEG_COLOR)
            if order.status == CANCELLED:
                return QColor(MUTED_COLOR)
        if role == Qt.FontRole and col == C_STATUS:
            font = QFont()
            font.setBold(True)
            return font
        return super().data(index, role)


class CustomerOrdersView(QWidget):
    """Zakładka Zamówienia klientów: lista z filtrem statusu i karta zamówienia
    (pozycje z dostępnością na magazynie + akcje).

    Callbacki z MainWindow (otwiera dialogi i odświeża dane):
      on_confirm(order), on_realize(order), on_cancel(order), on_reopen(order), on_delete(order)
    lines_getter(order_id) -> pozycje; stock_getter(product_id) -> aktualny stan (lub None).
    """

    def __init__(self, on_confirm: Callable | None = None, on_realize: Callable | None = None,
                 on_cancel: Callable | None = None, on_reopen: Callable | None = None,
                 on_delete: Callable | None = None, lines_getter: Callable | None = None,
                 stock_getter: Callable | None = None, parent=None) -> None:
        super().__init__(parent)
        self._callbacks = {"confirm": on_confirm, "realize": on_realize, "cancel": on_cancel,
                           "reopen": on_reopen, "delete": on_delete}
        self._lines_getter = lines_getter
        self._stock_getter = stock_getter
        self._restore_id: int | None = None

        self.model = OrdersModel(ORDER_COLUMNS)
        self.proxy = DebtProxy(KEYS, lambda o: f"{o.number} {o.client_name} {o.invoice_number} {o.note}", self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.DisplayRole)
        self.table = PieselTableView(
            empty_text="Brak zamówień — dodaj pierwsze przyciskiem „+ Nowe zamówienie”",
            on_delete_request=lambda: self._act("delete"),
        )
        self.table.setModel(self.proxy)
        self.table.sortByColumn(C_DATE, Qt.DescendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)

        # --- pasek filtra ---
        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj (numer, klient, faktura…)")
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(260)
        self._search.setMaximumWidth(320)
        self._search.textChanged.connect(self._on_filter_changed)
        self._status = QComboBox()
        self._status.addItems(FILTERS)
        self._status.currentIndexChanged.connect(self._on_filter_changed)
        self._count = QLabel("")
        self._count.setObjectName("subtitle")
        self._summary = QLabel("")
        self._summary.setStyleSheet("font-weight:600;")
        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self._search)
        bar.addWidget(self._status)
        bar.addWidget(self._count)
        bar.addStretch(1)
        bar.addWidget(self._summary)

        top = QWidget()
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(6)
        top_lay.addLayout(bar)
        top_lay.addWidget(self.table, 1)

        # --- karta zamówienia ---
        self._placeholder = QLabel("Zaznacz zamówienie, aby zobaczyć pozycje i je zrealizować.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)

        self._title = QLabel("")
        self._title.setStyleSheet("font-size:16px;font-weight:700;")
        self._title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._info = QLabel("")
        self._info.setObjectName("subtitle")
        self._info.setWordWrap(True)
        self._info.setTextFormat(Qt.RichText)

        self._confirm_btn = QPushButton("Potwierdź")
        self._realize_btn = QPushButton("Realizuj → faktura…")
        self._realize_btn.setObjectName("primary")
        self._cancel_btn = QPushButton("Anuluj zamówienie")
        self._reopen_btn = QPushButton("Przywróć")
        for btn, key in ((self._confirm_btn, "confirm"), (self._realize_btn, "realize"),
                         (self._cancel_btn, "cancel"), (self._reopen_btn, "reopen")):
            btn.clicked.connect(lambda _=False, k=key: self._act(k))

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(self._title)
        title_row.addStretch(1)
        for btn in (self._cancel_btn, self._reopen_btn, self._confirm_btn, self._realize_btn):
            title_row.addWidget(btn)

        card = QFrame()
        card.setObjectName("orderCard")
        card.setStyleSheet("QFrame#orderCard{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(4)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._info)

        self._lines_model = _LinesModel([
            Column("Pozycja",   lambda t: t[0].product_name),
            Column("Ilość",     lambda t: f"{fmt_qty(t[0].quantity)} {t[0].unit}".strip()),
            Column("Cena netto", lambda t: fmt_currency(t[0].unit_price)),
            Column("Wartość",   lambda t: fmt_currency(t[0].total)),
            Column("Na stanie", lambda t: "—" if t[1] is None else f"{fmt_qty(t[1])} {t[0].unit}".strip()),
        ])
        self._lines_table = PieselTableView(empty_text="Zamówienie nie ma pozycji")
        self._lines_table.setModel(self._lines_model)
        self._lines_table.setSortingEnabled(False)
        self._lines_table.verticalHeader().setVisible(False)
        lh = self._lines_table.horizontalHeader()
        lh.setSectionsMovable(False)
        lh.setSectionResizeMode(QHeaderView.ResizeToContents)
        lh.setSectionResizeMode(0, QHeaderView.Stretch)
        self._lines_table.setMinimumHeight(70)

        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(6)
        dl.addWidget(card)
        dl.addWidget(self._lines_table, 1)

        self._detail = QStackedWidget()
        self._detail.addWidget(self._placeholder)   # 0
        self._detail.addWidget(detail)              # 1
        self._detail.setMinimumHeight(200)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self._detail)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(splitter)

        self.proxy.modelAboutToBeReset.connect(self._remember_selection)
        self.proxy.modelReset.connect(self._on_model_reset)
        for sig in (self.proxy.rowsInserted, self.proxy.rowsRemoved, self.proxy.layoutChanged):
            sig.connect(lambda *_: self._update_summary())
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.update_card())
        self._on_filter_changed()
        self.update_card()

    # ------------------------------------------------------------------
    def set_data(self, orders: Sequence) -> None:
        self.model.set_rows(list(orders))

    def selected_order(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row())

    def _act(self, key: str) -> None:
        order, callback = self.selected_order(), self._callbacks.get(key)
        if callback and order is not None:
            callback(order)

    def _on_filter_changed(self, *_args) -> None:
        self.proxy.configure(self._search.text(), _PREDICATES[self._status.currentIndex()])
        self._update_summary()

    def _update_summary(self) -> None:
        visible, total = self.proxy.rowCount(), self.model.rowCount()
        filtered = self.proxy.filter_active or self._status.currentIndex() != 5
        self._count.setText(f"Wyników: {visible} z {total}" if filtered else "")
        value = sum(self.model.row_object(self.proxy.mapToSource(self.proxy.index(r, 0)).row()).total
                    for r in range(visible))
        self._summary.setText(f"Wartość widocznych: {fmt_currency(value)}" if visible else "")

    def _remember_selection(self) -> None:
        order = self.selected_order()
        self._restore_id = order.id if order else None

    def _on_model_reset(self) -> None:
        target, self._restore_id = self._restore_id, None
        select = None
        for r in range(self.proxy.rowCount()):
            src = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            if target is not None and self.model.row_object(src).id == target:
                select = r
                break
        if select is None and target is None and self.proxy.rowCount():
            select = 0
        if select is not None:
            self.table.selectRow(select)
        self.update_card()
        self._update_summary()

    def update_card(self) -> None:
        order = self.selected_order()
        if order is None:
            self._detail.setCurrentIndex(0)
            self._lines_model.set_rows([])
            return
        self._detail.setCurrentIndex(1)
        self._title.setText(f"{order.number}  ·  {order.client_name}")
        color = NEG_COLOR if order.is_overdue else STATUS_COLORS.get(order.status)
        label = STATUS_LABELS.get(order.status, order.status) + (" · po terminie" if order.is_overdue else "")
        status = f"<b style='color:{color}'>{label}</b>" if color else f"<b>{label}</b>"
        parts = [status, f"utworzone {fmt_date(order.created_at[:10])}"]
        if order.due_date:
            parts.append(f"realizacja do {fmt_date(order.due_date)}")
        parts.append(f"<b>razem {fmt_currency(order.total)}</b>")
        if order.invoice_number:
            parts.append(f"faktura {order.invoice_number}")
        if order.note:
            parts.append(f"notatka: {order.note}")
        self._info.setText("   ·   ".join(parts))

        lines = list(self._lines_getter(order.id)) if self._lines_getter else []
        self._lines_model.set_rows([
            (line, self._stock_getter(line.product_id) if self._stock_getter else None) for line in lines])

        active = order.status in ACTIVE
        self._confirm_btn.setVisible(order.status == NEW)
        self._realize_btn.setVisible(active)
        self._cancel_btn.setVisible(active)
        self._reopen_btn.setVisible(order.status == CANCELLED)


class _LinesModel(ListTableModel):
    """Pozycje zamówienia: kwoty do prawej, brak towaru na stanie na czerwono."""

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        line, stock = self._rows[index.row()]
        if role == Qt.TextAlignmentRole and col in (1, 2, 3, 4):
            return RIGHT
        if role == Qt.ForegroundRole and col == 4 and stock is not None and stock < line.quantity:
            return QColor(NEG_COLOR)
        if role == Qt.ToolTipRole and col == 4 and stock is not None and stock < line.quantity:
            return f"Brakuje {fmt_qty(line.quantity - stock)} {line.unit}"
        return super().data(index, role)
