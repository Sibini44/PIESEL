from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .date_filter import DateFilterBar, DateRangeProxyModel
from .formatters import fmt_currency, fmt_pct_signed, fmt_qty
from .models import Column, ListTableModel
from .table_view import PieselTableView

POS_COLOR = "#16a34a"   # czytelne na jasnych i ciemnych motywach
NEG_COLOR = "#dc2626"
RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

COL_QTY, COL_PRICE, COL_TOTAL = 3, 4, 5
RIGHT_COLUMNS = {COL_QTY, COL_PRICE, COL_TOTAL}

HISTORY_HEADERS = ["Data", "Dostawca", "Ilość", "Cena jedn.", "Razem"]
HISTORY_RIGHT = {2, 3, 4}


def _fmt_date(value) -> str:
    """'2026-10-01 10:00:00' -> '01.10.2026' (gdy format nieznany, tekst bez zmian)."""
    text = str(value or "")[:10]
    try:
        year, month, day = text.split("-")
        return f"{int(day):02d}.{int(month):02d}.{year}"
    except ValueError:
        return text or "—"


class PurchasesModel(ListTableModel):
    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if role == Qt.TextAlignmentRole and index.isValid() and index.column() in RIGHT_COLUMNS:
            return RIGHT
        return super().data(index, role)


class HistoryModel(ListTableModel):
    """Historia zakupow wybranej pozycji (najnowsze na gorze)."""

    def __init__(self) -> None:
        super().__init__([Column(h, lambda r: "") for h in HISTORY_HEADERS])
        self.unit = ""
        self.current_id: int | None = None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        row = self._rows[index.row()]
        col = index.column()
        if role == Qt.TextAlignmentRole:
            return RIGHT if col in HISTORY_RIGHT else None
        if role == Qt.FontRole and row.id == self.current_id:
            font = QFont()
            font.setBold(True)
            return font
        if role != Qt.DisplayRole:
            return None
        if col == 0:
            return _fmt_date(row.created_at)
        if col == 1:
            return row.supplier or "—"
        if col == 2:
            return f"{fmt_qty(row.quantity)} {self.unit}".strip()
        if col == 3:
            return fmt_currency(row.unit_cost)
        return fmt_currency(row.total)


class _PurchasesProxy(DateRangeProxyModel):
    """Filtr dat + tekstu; ilosc, cena i suma sortuja sie po liczbie, nie po tekscie."""

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        col = left.column()
        if col in RIGHT_COLUMNS:
            model = self.sourceModel()
            a, b = model.row_object(left.row()), model.row_object(right.row())
            key = {COL_QTY: lambda p: p.quantity, COL_PRICE: lambda p: p.unit_cost,
                   COL_TOTAL: lambda p: p.total}[col]
            return key(a) < key(b)
        return super().lessThan(left, right)


class PurchasesView(QWidget):
    """Zakładka Zakupy: filtr (szukaj + okres), podsumowanie widocznych zakupów,
    lista i pod nią karta zaznaczonego zakupu: dostawca, ilość, cena, suma,
    porównanie ceny z wcześniejszymi zakupami tej pozycji i ich historia.

    Udostępnia: model, table, proxy (jak inne zakładki w MainWindow)."""

    def __init__(self, on_delete: Callable | None = None, parent=None) -> None:
        super().__init__(parent)
        self._units: dict[int, str] = {}
        self._by_item: dict[int, list] = {}
        self._restore_id: int | None = None

        columns = [
            Column("Data",       lambda p: str(p.created_at)[:16]),
            Column("Dostawca",   lambda p: p.supplier),
            Column("Pozycja",    lambda p: p.item_name),
            Column("Ilość",      lambda p: f"{fmt_qty(p.quantity)} {self._units.get(p.item_id, '')}".strip()),
            Column("Cena jedn.", lambda p: fmt_currency(p.unit_cost)),
            Column("Razem",      lambda p: fmt_currency(p.total)),
            Column("Notatka",    lambda p: p.note),
        ]
        self.model = PurchasesModel(columns)
        self.proxy = _PurchasesProxy(date_column=0)
        self.proxy.setSourceModel(self.model)

        self.table = PieselTableView(
            empty_text="Brak zakupów w wybranym okresie — dodaj pierwszy przyciskiem „+ Nowy zakup”",
            on_delete_request=on_delete,
        )
        self.table.setModel(self.proxy)
        self.table.sortByColumn(0, Qt.DescendingOrder)

        filter_bar = DateFilterBar(self.proxy, search_placeholder="Szukaj (dostawca, pozycja…)")
        self._summary = QLabel("")
        self._summary.setStyleSheet("font-weight:600;")

        top = QWidget()
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(6)
        bar = QHBoxLayout()
        bar.addWidget(filter_bar, 1)
        bar.addWidget(self._summary)
        top_lay.addLayout(bar)
        top_lay.addWidget(self.table, 1)

        # --- karta zakupu ---
        self._placeholder = QLabel("Zaznacz zakup na liście, aby zobaczyć jego szczegóły.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)

        self._title = QLabel("")
        self._title.setStyleSheet("font-size:17px;font-weight:700;")
        self._title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._date = QLabel("")
        self._date.setObjectName("subtitle")
        self._supplier = QLabel("")
        self._supplier.setObjectName("subtitle")
        self._supplier.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setTextInteractionFlags(Qt.TextSelectableByMouse)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.addWidget(self._title)
        title_row.addWidget(self._date)
        title_row.addStretch(1)

        self._stat_values: dict[str, QLabel] = {}
        stats = QGridLayout()
        stats.setHorizontalSpacing(24)
        stats.setVerticalSpacing(0)
        for col, (key, caption) in enumerate([
            ("qty", "Ilość"), ("price", "Cena jedn."), ("total", "Razem"),
            ("avg", "Śr. cena pozycji"), ("diff", "Cena vs wcześniejsze"),
        ]):
            cap = QLabel(caption)
            cap.setObjectName("subtitle")
            val = QLabel("—")
            val.setStyleSheet("font-size:15px;font-weight:700;")
            stats.addWidget(cap, 0, col)
            stats.addWidget(val, 1, col)
            self._stat_values[key] = val
        stats.setColumnStretch(5, 1)

        header_card = QFrame()
        header_card.setObjectName("purchaseHeader")
        header_card.setStyleSheet("QFrame#purchaseHeader{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(header_card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(2)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._supplier)
        card_lay.addWidget(self._note)
        card_lay.addSpacing(4)
        card_lay.addLayout(stats)

        self._history_caption = QLabel("")
        self._history_caption.setObjectName("subtitle")
        self.history_model = HistoryModel()
        self.history_table = PieselTableView(empty_text="Brak zakupów tej pozycji")
        self.history_table.setModel(self.history_model)
        self.history_table.setSortingEnabled(False)
        self.history_table.verticalHeader().setVisible(False)
        header = self.history_table.horizontalHeader()
        header.setSectionsMovable(False)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)

        detail = QWidget()
        detail_lay = QVBoxLayout(detail)
        detail_lay.setContentsMargins(0, 0, 0, 0)
        detail_lay.setSpacing(6)
        detail_lay.addWidget(header_card)
        detail_lay.addWidget(self._history_caption)
        detail_lay.addWidget(self.history_table, 1)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._placeholder)   # 0
        self._stack.addWidget(detail)              # 1
        self._stack.setMinimumHeight(200)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self._stack)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(splitter)

        for sig in (self.proxy.rowsInserted, self.proxy.rowsRemoved, self.proxy.layoutChanged):
            sig.connect(lambda *_: self._update_summary())
        self.proxy.modelAboutToBeReset.connect(self._remember_selection)
        self.proxy.modelReset.connect(self._on_model_reset)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.update_card())

        self._update_summary()
        self.update_card()

    # ------------------------------------------------------------------
    # Dane
    # ------------------------------------------------------------------

    def set_data(self, purchases: Sequence, items: Sequence = ()) -> None:
        """purchases: PurchaseService.list_purchases(); items: pozycje magazynu
        (potrzebne tylko do jednostek)."""
        self._units = {i.id: (i.unit or "") for i in items}
        by_item: dict[int, list] = {}
        for p in purchases:
            by_item.setdefault(p.item_id, []).append(p)
        for rows in by_item.values():
            rows.sort(key=lambda p: (str(p.created_at), p.id), reverse=True)
        self._by_item = by_item
        self.model.set_rows(list(purchases))

    def selected_purchase(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row())

    # ------------------------------------------------------------------
    # Zaznaczenie i odświeżanie
    # ------------------------------------------------------------------

    def _remember_selection(self) -> None:
        purchase = self.selected_purchase()
        self._restore_id = purchase.id if purchase else None

    def _on_model_reset(self) -> None:
        """Po odświeżeniu zaznacza ten sam zakup; przy pierwszym wypełnieniu - najnowszy."""
        self._update_summary()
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

    def _update_summary(self) -> None:
        count = self.proxy.rowCount()
        if not count:
            self._summary.setText("")
            return
        total = sum(
            self.model.row_object(self.proxy.mapToSource(self.proxy.index(r, 0)).row()).total
            for r in range(count)
        )
        self._summary.setText(f"Zakupów: {count}   ·   Koszt: {fmt_currency(total)}")

    # ------------------------------------------------------------------
    # Karta zakupu
    # ------------------------------------------------------------------

    @staticmethod
    def _set_value(label: QLabel, text: str, color: str | None = None) -> None:
        style = "font-size:15px;font-weight:700;"
        if color:
            style += f"color:{color};"
        label.setStyleSheet(style)
        label.setText(text)

    def update_card(self) -> None:
        purchase = self.selected_purchase()
        if purchase is None:
            self._stack.setCurrentIndex(0)
            return
        self._stack.setCurrentIndex(1)
        unit = self._units.get(purchase.item_id, "")

        self._title.setText(purchase.item_name)
        self._date.setText(_fmt_date(purchase.created_at))
        self._supplier.setText(f"Dostawca: {purchase.supplier}" if purchase.supplier else "Dostawca: nie podano")
        self._note.setText(purchase.note or "")
        self._note.setVisible(bool(purchase.note))

        history = self._by_item.get(purchase.item_id, [])
        total_qty = sum(p.quantity for p in history)
        avg = (sum(p.total for p in history) / total_qty) if total_qty else None

        # Porownanie z wczesniejszymi zakupami (bez biezacego): drozej = czerwone
        others = [p for p in history if p.id != purchase.id]
        other_qty = sum(p.quantity for p in others)
        other_avg = (sum(p.total for p in others) / other_qty) if other_qty else None

        self._set_value(self._stat_values["qty"], f"{fmt_qty(purchase.quantity)} {unit}".strip())
        self._set_value(self._stat_values["price"], fmt_currency(purchase.unit_cost))
        self._set_value(self._stat_values["total"], fmt_currency(purchase.total))
        self._set_value(self._stat_values["avg"], fmt_currency(avg) if avg is not None else "—")
        if other_avg:
            diff = (purchase.unit_cost - other_avg) / other_avg * 100
            if abs(diff) < 0.05:
                self._set_value(self._stat_values["diff"], "bez zmian")
            else:
                self._set_value(self._stat_values["diff"], fmt_pct_signed(diff),
                                NEG_COLOR if diff > 0 else POS_COLOR)
        else:
            self._set_value(self._stat_values["diff"], "pierwszy zakup")

        self.history_model.unit = unit
        self.history_model.current_id = purchase.id
        self.history_model.set_rows(history)
        self._history_caption.setText(
            f"Historia zakupów: {purchase.item_name} ({len(history)})" if history else "")
