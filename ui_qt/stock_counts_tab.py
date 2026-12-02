from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QAbstractItemView,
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

from mini_erp.stock_count_service import APPROVED, CANCELLED, OPEN

from .formatters import fmt_currency, fmt_qty
from .models import Column, EditableColumn, EditableListTableModel, ListTableModel
from .receivables_tab import DebtProxy, fmt_date
from .tab_helpers import parse_float
from .table_view import PieselTableView

POS_COLOR = "#16a34a"
NEG_COLOR = "#dc2626"
INFO_COLOR = "#2563eb"
MUTED_COLOR = "#9ca3af"

TAB_INWENTARYZACJA = "Inwentaryzacja"

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)
STATUS_LABELS = {OPEN: "Otwarta", APPROVED: "Zatwierdzona", CANCELLED: "Anulowana"}
STATUS_COLORS = {OPEN: INFO_COLOR, APPROVED: POS_COLOR, CANCELLED: MUTED_COLOR}
LINE_FILTERS = ["Wszystkie pozycje", "Niepoliczone", "Z różnicą", "Zgodne"]
_LINE_PREDICATES = {
    0: lambda l: True,
    1: lambda l: l.counted_qty is None,
    2: lambda l: l.diff is not None and abs(l.diff) > 1e-9,
    3: lambda l: l.diff is not None and abs(l.diff) <= 1e-9,
}


def _signed(value: float | None, formatter) -> str:
    if value is None:
        return "—"
    if abs(value) <= 1e-9:
        return "0"
    return ("+" if value > 0 else "−") + formatter(abs(value))


def parse_counted(value) -> float | None:
    """Pusty tekst czyści wpis (niepoliczone); liczba nie może być ujemna."""
    text = str(value).strip()
    if not text:
        return None
    number = parse_float(text)
    if number < 0:
        raise ValueError("Ilość nie może być ujemna.")
    return number


COUNT_COLUMNS = [
    Column("Numer",      lambda c: c.number),
    Column("Data",       lambda c: fmt_date(c.created_at[:10])),
    Column("Status",     lambda c: STATUS_LABELS.get(c.status, c.status)),
    Column("Policzono",  lambda c: f"{c.counted_count} / {c.lines_count}"),
    Column("Różnice",    lambda c: c.diff_lines if c.counted_count else "—"),
    Column("Wartość różnic", lambda c: _signed(c.diff_value, fmt_currency) if c.counted_count else "—"),
]
C_DATE, C_STATUS, C_COUNTED, C_DIFFS, C_VALUE = 1, 2, 3, 4, 5
COUNT_KEYS = {
    C_DATE: lambda c: c.created_at,
    C_STATUS: lambda c: list(STATUS_LABELS).index(c.status) if c.status in STATUS_LABELS else 9,
    C_COUNTED: lambda c: c.counted_count / c.lines_count if c.lines_count else 0,
    C_DIFFS: lambda c: c.diff_lines,
    C_VALUE: lambda c: c.diff_value,
}


class CountsModel(ListTableModel):
    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col, row = index.column(), self._rows[index.row()]
        if role == Qt.TextAlignmentRole and col in (C_COUNTED, C_DIFFS, C_VALUE):
            return RIGHT
        if role == Qt.ForegroundRole:
            if col == C_STATUS and row.status in STATUS_COLORS:
                return QColor(STATUS_COLORS[row.status])
            if col == C_VALUE and row.counted_count and abs(row.diff_value) > 0.005:
                return QColor(POS_COLOR if row.diff_value > 0 else NEG_COLOR)
            if row.status == CANCELLED:
                return QColor(MUTED_COLOR)
        if role == Qt.FontRole and col == C_STATUS:
            font = QFont()
            font.setBold(True)
            return font
        return super().data(index, role)


LINE_COLUMNS = [
    Column("Kod",         lambda l: l.sku),
    Column("Pozycja",     lambda l: l.name),
    Column("Jedn.",       lambda l: l.unit),
    Column("Stan w systemie", lambda l: fmt_qty(l.system_qty, 3)),
    EditableColumn("Policzono", lambda l: "" if l.counted_qty is None else fmt_qty(l.counted_qty, 3),
                   field="counted_qty", parser=parse_counted),
    Column("Różnica",     lambda l: _signed(l.diff, lambda v: fmt_qty(v, 3))),
    Column("Wartość różnicy", lambda l: _signed(l.diff_value, fmt_currency) if l.unit_value else ("—" if l.diff is None else "brak ceny")),
]
L_SYSTEM, L_COUNTED, L_DIFF, L_VALUE = 3, 4, 5, 6
LINE_KEYS = {
    L_SYSTEM: lambda l: l.system_qty,
    L_COUNTED: lambda l: -1 if l.counted_qty is None else l.counted_qty,
    L_DIFF: lambda l: float("-inf") if l.diff is None else l.diff,
    L_VALUE: lambda l: float("-inf") if l.diff_value is None else l.diff_value,
}


class LinesModel(EditableListTableModel):
    """Linie spisu: kolumna „Policzono” jest edytowalna tylko w otwartym spisie."""

    def __init__(self, columns, on_edit) -> None:
        super().__init__(columns, on_edit=on_edit)
        self.editable = False

    def flags(self, index: QModelIndex):
        base = ListTableModel.flags(self, index)
        if self.editable and index.isValid() and index.column() == L_COUNTED:
            return base | Qt.ItemIsEditable
        return base

    def setData(self, index: QModelIndex, value, role: int = Qt.EditRole) -> bool:
        ok = super().setData(index, value, role)
        if ok:   # wiersz zmienil sie w miejscu - odswiez tylko jego komorki (bez resetu modelu w trakcie edycji)
            self.dataChanged.emit(self.index(index.row(), 0), self.index(index.row(), self.columnCount() - 1))
        return ok

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col, row = index.column(), self._rows[index.row()]
        if role == Qt.TextAlignmentRole and col >= L_SYSTEM:
            return RIGHT
        if role == Qt.ForegroundRole and col in (L_DIFF, L_VALUE) and row.diff is not None and abs(row.diff) > 1e-9:
            return QColor(POS_COLOR if row.diff > 0 else NEG_COLOR)
        if role == Qt.FontRole and col in (L_COUNTED, L_DIFF):
            font = QFont()
            font.setBold(True)
            return font
        if role == Qt.BackgroundRole and col == L_COUNTED and self.editable:
            return QColor(37, 99, 235, 28)      # delikatne podswietlenie pola do wpisywania
        return super().data(index, role)


class StockCountsView(QWidget):
    """Zakładka Inwentaryzacja: lista spisów + karta wybranego spisu z tabelą pozycji.
    W otwartym spisie wpisujesz policzone ilości (dwuklik / F2, Enter przechodzi do następnej
    pozycji); zatwierdzenie koryguje stany magazynowe o różnice.

    Callbacki z MainWindow: on_approve(count), on_cancel(count), on_delete(count), on_fill(count),
    on_set_counted(line, value) -> bool; lines_getter(count_id) -> lista linii."""

    def __init__(self, on_approve: Callable | None = None, on_cancel: Callable | None = None,
                 on_delete: Callable | None = None, on_fill: Callable | None = None,
                 on_set_counted: Callable | None = None, lines_getter: Callable | None = None,
                 on_changed: Callable | None = None, parent=None) -> None:
        super().__init__(parent)
        self._callbacks = {"approve": on_approve, "cancel": on_cancel, "delete": on_delete, "fill": on_fill}
        self._on_set_counted = on_set_counted
        self._on_changed = on_changed
        self._lines_getter = lines_getter
        self._restore_id: int | None = None
        self._current_count = None

        self.model = CountsModel(COUNT_COLUMNS)
        self.proxy = DebtProxy(COUNT_KEYS, lambda c: f"{c.number} {c.note} {STATUS_LABELS.get(c.status, '')}", self)
        self.proxy.setSourceModel(self.model)
        self.table = PieselTableView(
            empty_text="Brak spisów — „Nowa inwentaryzacja” zapisuje bieżące stany do policzenia",
            on_delete_request=lambda: self._act("delete"))
        self.table.setModel(self.proxy)
        self.table.sortByColumn(C_DATE, Qt.DescendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.setMinimumHeight(110)

        # --- karta spisu ---
        self._placeholder = QLabel("Zaznacz spis, aby zobaczyć pozycje i wpisać policzone ilości.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)
        self._title = QLabel("")
        self._title.setStyleSheet("font-size:16px;font-weight:700;")
        self._info = QLabel("")
        self._info.setObjectName("subtitle")
        self._info.setWordWrap(True)
        self._info.setTextFormat(Qt.RichText)

        self._approve_btn = QPushButton("Zatwierdź i skoryguj stany…")
        self._approve_btn.setObjectName("primary")
        self._fill_btn = QPushButton("Niepoliczone = zgodne ze stanem")
        self._fill_btn.setToolTip("Wpisuje stan z systemu we wszystkich pozycjach, których jeszcze nie policzono")
        self._cancel_btn = QPushButton("Anuluj spis")
        for btn, key in ((self._approve_btn, "approve"), (self._fill_btn, "fill"), (self._cancel_btn, "cancel")):
            btn.clicked.connect(lambda _=False, k=key: self._act(k))
        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(self._title)
        title_row.addStretch(1)
        for btn in (self._cancel_btn, self._fill_btn, self._approve_btn):
            title_row.addWidget(btn)

        card = QFrame()
        card.setObjectName("stockCountCard")
        card.setStyleSheet("QFrame#stockCountCard{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(4)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._info)

        self._line_search = QLineEdit()
        self._line_search.setPlaceholderText("Szukaj pozycji (kod, nazwa)…")
        self._line_search.setClearButtonEnabled(True)
        self._line_search.setMaximumWidth(300)
        self._line_filter = QComboBox()
        self._line_filter.addItems(LINE_FILTERS)
        self._line_search.textChanged.connect(self._on_line_filter)
        self._line_filter.currentIndexChanged.connect(self._on_line_filter)
        line_bar = QHBoxLayout()
        line_bar.addWidget(self._line_search)
        line_bar.addWidget(self._line_filter)
        line_bar.addStretch(1)
        self._hint = QLabel("Wpisz policzoną ilość (dwuklik lub F2), Enter = następna pozycja. Puste pole = niepoliczone.")
        self._hint.setObjectName("subtitle")
        line_bar.addWidget(self._hint)

        self._lines_model = LinesModel(LINE_COLUMNS, on_edit=self._edit_line)
        self._lines_proxy = DebtProxy(LINE_KEYS, lambda l: f"{l.sku} {l.name}", self)
        self._lines_proxy.setSourceModel(self._lines_model)
        self._lines_table = PieselTableView(empty_text="Spis nie ma pozycji")
        self._lines_table.setModel(self._lines_proxy)
        self._lines_table.verticalHeader().setVisible(False)
        lh = self._lines_table.horizontalHeader()
        lh.setSectionResizeMode(QHeaderView.ResizeToContents)
        lh.setSectionResizeMode(1, QHeaderView.Stretch)
        self._lines_table.sortByColumn(1, Qt.AscendingOrder)
        self._lines_table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        self._lines_table.itemDelegate().closeEditor.connect(self._after_edit)

        detail = QWidget()
        dl = QVBoxLayout(detail)
        dl.setContentsMargins(0, 0, 0, 0)
        dl.setSpacing(6)
        dl.addWidget(card)
        dl.addLayout(line_bar)
        dl.addWidget(self._lines_table, 1)
        self._detail = QStackedWidget()
        self._detail.addWidget(self._placeholder)
        self._detail.addWidget(detail)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(self.table)
        splitter.addWidget(self._detail)
        splitter.setStretchFactor(0, 1)
        splitter.setStretchFactor(1, 4)
        splitter.setChildrenCollapsible(False)
        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(splitter)

        self.proxy.modelAboutToBeReset.connect(self._remember_selection)
        self.proxy.modelReset.connect(self._on_model_reset)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.update_card())
        self.update_card()

    # ------------------------------------------------------------------
    def set_data(self, counts: Sequence) -> None:
        self.model.set_rows(list(counts))

    def selected_count(self):
        rows = self.table.selectionModel().selectedRows()
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row()) if rows else None

    def _act(self, key: str) -> None:
        count, callback = self.selected_count(), self._callbacks.get(key)
        if callback and count is not None:
            callback(count)

    def _remember_selection(self) -> None:
        count = self.selected_count()
        self._restore_id = count.id if count else None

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

    # --- karta ---------------------------------------------------------
    def update_card(self) -> None:
        count = self.selected_count()
        self._current_count = count
        if count is None:
            self._detail.setCurrentIndex(0)
            self._lines_model.set_rows([])
            return
        self._detail.setCurrentIndex(1)
        self._lines_model.editable = count.status == OPEN
        self._lines_model.set_rows(list(self._lines_getter(count.id)) if self._lines_getter else [])
        self._on_line_filter()
        self._refresh_header()

    def _refresh_header(self) -> None:
        count = self._current_count
        if count is None:
            return
        lines = self._lines_model._rows
        counted = sum(1 for l in lines if l.counted_qty is not None)
        diffs = [l for l in lines if l.diff is not None and abs(l.diff) > 1e-9]
        value = sum(l.diff_value for l in diffs)
        color = STATUS_COLORS.get(count.status, "")
        parts = [f"<b style='color:{color}'>{STATUS_LABELS.get(count.status, count.status)}</b>",
                 f"utworzony {fmt_date(count.created_at[:10])}",
                 f"policzono <b>{counted} / {len(lines)}</b>"]
        if counted:
            parts.append(f"różnice: <b>{len(diffs)}</b> poz.")
            if diffs:
                tint = POS_COLOR if value > 0 else NEG_COLOR if value < 0 else "inherit"
                parts.append(f"wartość <b style='color:{tint}'>{_signed(value, fmt_currency)}</b> (wg średniej ceny zakupu)")
        if count.status == APPROVED and count.approved_at:
            parts.append(f"zatwierdzony {fmt_date(count.approved_at[:10])}")
        if count.note:
            parts.append(f"notatka: {count.note}")
        self._title.setText(count.number)
        self._info.setText("   ·   ".join(parts))
        is_open = count.status == OPEN
        for btn in (self._approve_btn, self._fill_btn, self._cancel_btn):
            btn.setVisible(is_open)
        self._approve_btn.setEnabled(counted > 0)
        self._hint.setVisible(is_open)

    # --- linie ---------------------------------------------------------
    def _on_line_filter(self, *_args) -> None:
        self._lines_proxy.configure(self._line_search.text(), _LINE_PREDICATES[self._line_filter.currentIndex()])

    def _edit_line(self, line, field: str, value) -> bool:
        if self._on_set_counted is None or not self._on_set_counted(line, value):
            return False
        line.counted_qty = value
        self._refresh_header()
        if self._on_changed:
            self._on_changed()     # odswiez liste spisow (liczniki), bez resetu tabeli linii
        return True

    def _after_edit(self, _editor, _hint) -> None:
        """Enter po wpisaniu ilosci przechodzi do nastepnej pozycji w tej samej kolumnie."""
        current = self._lines_table.currentIndex()
        if not current.isValid() or not self._lines_model.editable:
            return
        below = self._lines_proxy.index(current.row() + 1, L_COUNTED)
        if below.isValid():
            self._lines_table.setCurrentIndex(below)
