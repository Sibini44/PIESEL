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

from mini_erp.supplier_order_service import CANCELLED, PLACED, RECEIVED

from .formatters import fmt_currency, fmt_qty
from .models import Column, ListTableModel
from .receivables_tab import DebtProxy, fmt_date
from .table_view import PieselTableView

POS_COLOR = "#16a34a"
INFO_COLOR = "#2563eb"
MUTED_COLOR = "#9ca3af"

TAB_ZAMOWIENIA_DOSTAWCOM = "Zamowienia dostawcom"    # klucz zakladki; etykieta: "Zamówienia u dostawców"

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)
STATUS_LABELS = {PLACED: "Złożone", RECEIVED: "Przyjęte", CANCELLED: "Anulowane"}
STATUS_COLORS = {PLACED: INFO_COLOR, RECEIVED: POS_COLOR, CANCELLED: MUTED_COLOR}
FILTERS = ["Złożone (w drodze)", "Przyjęte", "Anulowane", "Wszystkie"]
_PREDICATES = {
    0: lambda o: o.status == PLACED,
    1: lambda o: o.status == RECEIVED,
    2: lambda o: o.status == CANCELLED,
    3: lambda o: True,
}

ORDER_COLUMNS = [
    Column("Numer",    lambda o: o.number),
    Column("Dostawca", lambda o: o.supplier),
    Column("Data",     lambda o: fmt_date(o.created_at[:10])),
    Column("Pozycje",  lambda o: o.lines_count),
    Column("Wartość",  lambda o: fmt_currency(o.total)),
    Column("Status",   lambda o: STATUS_LABELS.get(o.status, o.status)),
]
C_DATE, C_LINES, C_TOTAL, C_STATUS = 2, 3, 4, 5
KEYS = {
    C_DATE: lambda o: o.created_at,
    C_LINES: lambda o: o.lines_count,
    C_TOTAL: lambda o: o.total,
    C_STATUS: lambda o: list(STATUS_LABELS).index(o.status) if o.status in STATUS_LABELS else 9,
}


class OrdersModel(ListTableModel):
    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col, order = index.column(), self._rows[index.row()]
        if role == Qt.TextAlignmentRole and col in (C_LINES, C_TOTAL):
            return RIGHT
        if role == Qt.ForegroundRole:
            if col == C_STATUS and order.status in STATUS_COLORS:
                return QColor(STATUS_COLORS[order.status])
            if order.status == CANCELLED:
                return QColor(MUTED_COLOR)
        if role == Qt.FontRole and col == C_STATUS:
            font = QFont()
            font.setBold(True)
            return font
        return super().data(index, role)


class SupplierOrdersView(QWidget):
    """Zakładka Zamówienia u dostawców: lista z filtrem statusu, karta zamówienia z pozycjami
    i akcje Przyjmij dostawę / Anuluj / Przywróć (callbacki z MainWindow)."""

    def __init__(self, on_receive: Callable | None = None, on_cancel: Callable | None = None,
                 on_reopen: Callable | None = None, on_delete: Callable | None = None,
                 lines_getter: Callable | None = None, parent=None) -> None:
        super().__init__(parent)
        self._callbacks = {"receive": on_receive, "cancel": on_cancel, "reopen": on_reopen, "delete": on_delete}
        self._lines_getter = lines_getter
        self._restore_id: int | None = None

        self.model = OrdersModel(ORDER_COLUMNS)
        self.proxy = DebtProxy(KEYS, lambda o: f"{o.number} {o.supplier} {o.note}", self)
        self.proxy.setSourceModel(self.model)
        self.table = PieselTableView(
            empty_text="Brak zamówień — użyj „Zamów braki…”, aby utworzyć je z listy niskich stanów",
            on_delete_request=lambda: self._act("delete"))
        self.table.setModel(self.proxy)
        self.table.sortByColumn(C_DATE, Qt.DescendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj (numer, dostawca…)")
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

        self._placeholder = QLabel("Zaznacz zamówienie, aby zobaczyć pozycje i przyjąć dostawę.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)
        self._title = QLabel("")
        self._title.setStyleSheet("font-size:16px;font-weight:700;")
        self._title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._info = QLabel("")
        self._info.setObjectName("subtitle")
        self._info.setWordWrap(True)
        self._info.setTextFormat(Qt.RichText)

        self._receive_btn = QPushButton("Przyjmij dostawę…")
        self._receive_btn.setObjectName("primary")
        self._cancel_btn = QPushButton("Anuluj zamówienie")
        self._reopen_btn = QPushButton("Przywróć")
        for btn, key in ((self._receive_btn, "receive"), (self._cancel_btn, "cancel"), (self._reopen_btn, "reopen")):
            btn.clicked.connect(lambda _=False, k=key: self._act(k))
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(self._title)
        title_row.addStretch(1)
        for btn in (self._cancel_btn, self._reopen_btn, self._receive_btn):
            title_row.addWidget(btn)

        card = QFrame()
        card.setObjectName("supplierOrderCard")
        card.setStyleSheet("QFrame#supplierOrderCard{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(4)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._info)

        class _Lines(ListTableModel):
            def data(self_inner, index, role=Qt.DisplayRole):          # noqa: N805
                if index.isValid() and role == Qt.TextAlignmentRole and index.column() > 0:
                    return RIGHT
                return super().data(index, role)

        self._lines_model = _Lines([
            Column("Pozycja",    lambda l: l.item_name),
            Column("Ilość",      lambda l: f"{fmt_qty(l.quantity)} {l.unit}".strip()),
            Column("Cena netto", lambda l: fmt_currency(l.unit_cost)),
            Column("Wartość",    lambda l: fmt_currency(l.total)),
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
        self._detail.addWidget(self._placeholder)
        self._detail.addWidget(detail)
        self._detail.setMinimumHeight(190)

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
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.update_card())
        self._on_filter_changed()
        self.update_card()

    def set_data(self, orders: Sequence) -> None:
        self.model.set_rows(list(orders))

    def selected_order(self):
        rows = self.table.selectionModel().selectedRows()
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row()) if rows else None

    def _act(self, key: str) -> None:
        order, callback = self.selected_order(), self._callbacks.get(key)
        if callback and order is not None:
            callback(order)

    def _on_filter_changed(self, *_args) -> None:
        self.proxy.configure(self._search.text(), _PREDICATES[self._status.currentIndex()])
        self._update_summary()

    def _update_summary(self) -> None:
        visible, total = self.proxy.rowCount(), self.model.rowCount()
        filtered = self.proxy.filter_active or self._status.currentIndex() != 3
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
        self._title.setText(f"{order.number}  ·  {order.supplier}")
        color = STATUS_COLORS.get(order.status, "")
        label = STATUS_LABELS.get(order.status, order.status)
        parts = [f"<b style='color:{color}'>{label}</b>", f"złożone {fmt_date(order.created_at[:10])}",
                 f"<b>razem {fmt_currency(order.total)}</b>"]
        if order.note:
            parts.append(f"notatka: {order.note}")
        self._info.setText("   ·   ".join(parts))
        self._lines_model.set_rows(list(self._lines_getter(order.id)) if self._lines_getter else [])
        self._receive_btn.setVisible(order.status == PLACED)
        self._cancel_btn.setVisible(order.status == PLACED)
        self._reopen_btn.setVisible(order.status == CANCELLED)
