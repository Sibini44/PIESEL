from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QComboBox, QHBoxLayout, QHeaderView, QLabel, QSplitter, QVBoxLayout, QWidget

from mini_erp.warehouse_service import MM, RW

WZ = "WZ"

from .formatters import fmt_currency, fmt_qty
from .models import Column, ListTableModel
from .receivables_tab import DebtProxy, fmt_date
from .table_view import PieselTableView

TAB_DOKUMENTY_MAG = "Dokumenty magazynowe"
TYPE_LABELS = {WZ: "WZ — wydanie do faktury", MM: "MM — przesunięcie", RW: "RW — rozchód wewnętrzny"}
RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

DOC_COLUMNS = [
    Column("Numer",      lambda d: d.number),
    Column("Data",       lambda d: fmt_date(d.created_at[:10])),
    Column("Rodzaj",     lambda d: TYPE_LABELS.get(d.doc_type, d.doc_type)),
    Column("Z magazynu", lambda d: d.warehouse),
    Column("Do magazynu", lambda d: d.to_warehouse or "—"),
    Column("Pozycji",    lambda d: str(d.lines_count)),
    Column("Koszt FIFO", lambda d: fmt_currency(d.cost) if d.cost is not None else "—"),
    Column("Powód / uwagi", lambda d: " — ".join(x for x in (d.reason, d.note) if x)),
]
D_DATE, D_COST = 1, 6
DOC_KEYS = {D_DATE: lambda d: d.created_at, D_COST: lambda d: d.cost or 0.0}

LINE_COLUMNS = [
    Column("Kod",     lambda l: l.sku),
    Column("Pozycja", lambda l: l.name),
    Column("Ilość",   lambda l: f"{fmt_qty(l.quantity)} {l.unit}"),
    Column("Koszt FIFO", lambda l: fmt_currency(l.cost) if l.cost is not None else "—"),
]


class _Model(ListTableModel):
    _right: tuple = ()

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if index.isValid() and role == Qt.TextAlignmentRole and index.column() in self._right:
            return RIGHT
        return super().data(index, role)


class _DocsModel(_Model):
    _right = (5, 6)


class _LinesModel(_Model):
    _right = (2, 3)


class StockDocsView(QWidget):
    """Lista dokumentów MM/RW z filtrem rodzaju i pozycjami zaznaczonego dokumentu.
    Callbacki: on_delete(doc), lines_getter(doc_id), on_print(doc)."""

    def __init__(self, on_delete: Callable | None = None, lines_getter: Callable | None = None,
                 parent=None) -> None:
        super().__init__(parent)
        self._on_delete, self._lines_getter = on_delete, lines_getter
        self._restore_id: int | None = None
        self._search_text = ""
        self.model = _DocsModel(DOC_COLUMNS)
        self.proxy = DebtProxy(DOC_KEYS, lambda d: f"{d.number} {d.warehouse} {d.to_warehouse} {d.reason} {d.note}", self)
        self.proxy.setSourceModel(self.model)
        self._type = QComboBox()
        self._type.addItem("Wszystkie dokumenty", None)
        for key, label in TYPE_LABELS.items():
            self._type.addItem(label, key)
        self._type.currentIndexChanged.connect(self._apply_type)
        self.table = PieselTableView(
            empty_text="Brak dokumentów — „Nowe MM” przesuwa towar między magazynami, „Nowy RW” rozchoduje towar",
            on_delete_request=self._delete)
        self.table.setModel(self.proxy)
        self.table.sortByColumn(D_DATE, Qt.DescendingOrder)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(7, QHeaderView.Stretch)

        self._title = QLabel("Pozycje dokumentu")
        self._title.setStyleSheet("font-weight:700;")
        self.lines_model = _LinesModel(LINE_COLUMNS)
        self.lines_table = PieselTableView(empty_text="Zaznacz dokument, aby zobaczyć jego pozycje")
        self.lines_table.setModel(self.lines_model)
        self.lines_table.verticalHeader().setVisible(False)
        lh = self.lines_table.horizontalHeader()
        lh.setSectionResizeMode(QHeaderView.ResizeToContents)
        lh.setSectionResizeMode(1, QHeaderView.Stretch)
        bottom = QWidget()
        bl = QVBoxLayout(bottom)
        bl.setContentsMargins(0, 0, 0, 0)
        bl.addWidget(self._title)
        bl.addWidget(self.lines_table, 1)

        split = QSplitter(Qt.Vertical)
        split.addWidget(self.table)
        split.addWidget(bottom)
        split.setStretchFactor(0, 3)
        split.setStretchFactor(1, 2)
        split.setChildrenCollapsible(False)
        top = QHBoxLayout()
        top.addWidget(QLabel("Rodzaj:"))
        top.addWidget(self._type)
        top.addStretch(1)
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addLayout(top)
        root.addWidget(split, 1)
        self.proxy.modelAboutToBeReset.connect(self._remember)
        self.proxy.modelReset.connect(self._restore)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_lines())

    def _apply_type(self) -> None:
        kind = self._type.currentData()
        self.proxy.configure(self._search_text, (lambda d: d.doc_type == kind) if kind else (lambda _d: True))

    def set_data(self, docs: Sequence) -> None:
        self.model.set_rows(list(docs))

    def select_number(self, number: str) -> bool:
        """Zaznacza dokument o podanym numerze (czyści filtr rodzaju), np. świeżo wystawiony RW/MM."""
        self._type.setCurrentIndex(0)
        for r in range(self.proxy.rowCount()):
            src = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            if self.model.row_object(src).number == number:
                self.table.selectRow(r)
                self.table.scrollTo(self.proxy.index(r, 0))
                return True
        return False

    def selected_doc(self):
        rows = self.table.selectionModel().selectedRows()
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row()) if rows else None

    def _delete(self) -> None:
        doc = self.selected_doc()
        if doc is not None and self._on_delete:
            self._on_delete(doc)

    def _remember(self) -> None:
        doc = self.selected_doc()
        self._restore_id = doc.id if doc else None

    def _restore(self) -> None:
        target, self._restore_id = self._restore_id, None
        for r in range(self.proxy.rowCount()):
            if target is not None and self.model.row_object(self.proxy.mapToSource(self.proxy.index(r, 0)).row()).id == target:
                self.table.selectRow(r)
                break
        self._update_lines()

    def _update_lines(self) -> None:
        doc = self.selected_doc()
        if doc is None or self._lines_getter is None:
            self.lines_model.set_rows([])
            self._title.setText("Pozycje dokumentu")
            return
        route = f"{doc.warehouse} → {doc.to_warehouse}" if doc.to_warehouse else doc.warehouse
        self._title.setText(f"{doc.number}  ·  {route}")
        self.lines_model.set_rows(list(self._lines_getter(doc.id)))
