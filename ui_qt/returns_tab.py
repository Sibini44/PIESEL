from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QHeaderView, QLabel, QSplitter, QVBoxLayout, QWidget

from mini_erp.returns_service import CORRECTION, KIND_LABELS

from .formatters import fmt_currency, fmt_qty
from .models import Column, ListTableModel
from .receivables_tab import DebtProxy, fmt_date
from .table_view import PieselTableView

TAB_KOREKTY = "Korekty"
NEG_COLOR = "#dc2626"
RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

NOTE_COLUMNS = [
    Column("Numer",     lambda n: n.number),
    Column("Data",      lambda n: fmt_date(n.created_at[:10])),
    Column("Faktura",   lambda n: n.invoice_number),
    Column("Klient",    lambda n: n.client_name),
    Column("Rodzaj",    lambda n: KIND_LABELS.get(n.kind, n.kind)),
    Column("Magazyn",   lambda n: "przyjęty" if n.restock else "—"),
    Column("Wartość",   lambda n: "−" + fmt_currency(n.total)),
    Column("Powód",     lambda n: n.reason),
]
N_DATE, N_VALUE = 1, 6
NOTE_KEYS = {N_DATE: lambda n: n.created_at, N_VALUE: lambda n: n.total}

LINE_COLUMNS = [
    Column("Kod",       lambda l: l.sku),
    Column("Pozycja",   lambda l: l.name),
    Column("Ilość",     lambda l: fmt_qty(l.quantity, 3) + " " + l.unit if l.quantity else "—"),
    Column("Wartość",   lambda l: "−" + fmt_currency(l.total)),
]


class _Model(ListTableModel):
    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if index.isValid():
            if role == Qt.TextAlignmentRole and index.column() in self._right:
                return RIGHT
            if role == Qt.ForegroundRole and index.column() in self._red:
                return QColor(NEG_COLOR)
        return super().data(index, role)

    _right: tuple = ()
    _red: tuple = ()


class _NotesModel(_Model):
    _right, _red = (N_VALUE,), (N_VALUE,)


class _LinesModel(_Model):
    _right, _red = (2, 3), (3,)


class ReturnsView(QWidget):
    """Zakładka Korekty: lista zwrotów i korekt do faktur (KOR/…) z pozycjami zaznaczonej korekty.
    Callback: on_delete(note); lines_getter(note_id)."""

    def __init__(self, on_delete: Callable | None = None, lines_getter: Callable | None = None, parent=None):
        super().__init__(parent)
        self._on_delete, self._lines_getter = on_delete, lines_getter
        self._restore_id: int | None = None
        self.model = _NotesModel(NOTE_COLUMNS)
        self.proxy = DebtProxy(NOTE_KEYS, lambda n: f"{n.number} {n.invoice_number} {n.client_name} {n.reason}", self)
        self.proxy.setSourceModel(self.model)
        self.table = PieselTableView(
            empty_text="Brak korekt — „Nowy zwrot / korekta” wystawia KOR do wybranej faktury",
            on_delete_request=self._delete)
        self.table.setModel(self.proxy)
        self.table.sortByColumn(N_DATE, Qt.DescendingOrder)
        h = self.table.horizontalHeader()
        h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.Stretch)

        self._title = QLabel("Pozycje korekty")
        self._title.setStyleSheet("font-weight:700;")
        self.lines_model = _LinesModel(LINE_COLUMNS)
        self.lines_table = PieselTableView(empty_text="Zaznacz korektę, aby zobaczyć jej pozycje")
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
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(split)

        self.proxy.modelAboutToBeReset.connect(self._remember)
        self.proxy.modelReset.connect(self._restore)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self._update_lines())

    def set_data(self, notes: Sequence) -> None:
        self.model.set_rows(list(notes))

    def selected_note(self):
        rows = self.table.selectionModel().selectedRows()
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row()) if rows else None

    def _delete(self) -> None:
        note = self.selected_note()
        if note is not None and self._on_delete:
            self._on_delete(note)

    def _remember(self) -> None:
        note = self.selected_note()
        self._restore_id = note.id if note else None

    def _restore(self) -> None:
        target, self._restore_id = self._restore_id, None
        for r in range(self.proxy.rowCount()):
            if target is not None and self.model.row_object(self.proxy.mapToSource(self.proxy.index(r, 0)).row()).id == target:
                self.table.selectRow(r)
                break
        self._update_lines()

    def _update_lines(self) -> None:
        note = self.selected_note()
        if note is None or self._lines_getter is None:
            self.lines_model.set_rows([])
            self._title.setText("Pozycje korekty")
            return
        self._title.setText(f"{note.number} do faktury {note.invoice_number}")
        self.lines_model.set_rows(list(self._lines_getter(note.id)))
