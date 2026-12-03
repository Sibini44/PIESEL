from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from html import escape
from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QFont
from PySide6.QtWidgets import (
    QComboBox,
    QFrame,
    QGridLayout,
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

from .formatters import fmt_currency, fmt_currency_signed, fmt_pct
from .models import Column, ListTableModel
from .table_view import PieselTableView

POS_COLOR = "#16a34a"   # czytelne na jasnych i ciemnych motywach
NEG_COLOR = "#dc2626"
WARN_COLOR = "#d97706"

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)


def _fold(text: str) -> str:
    """Male litery bez polskich znakow - 'zolw' znajduje 'Żółw'."""
    text = str(text or "").lower().replace("ł", "l")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


@dataclass
class ClientRow:
    """Klient razem z liczbami wyliczonymi z faktur (sprzedaz netto)."""

    client: object
    sales_total: float = 0.0
    invoices: int = 0
    last_sale: str = ""
    owed: float = 0.0       # saldo nieoplaconych faktur (modul Naleznosci)
    overdue: float = 0.0    # w tym po terminie

    @property
    def revenue(self) -> float:
        """Przychod = sprzedaz z faktur + przychod startowy wpisany w karcie klienta."""
        return self.sales_total + float(self.client.revenue or 0)

    @property
    def costs(self) -> float:
        return float(self.client.costs or 0)

    @property
    def result(self) -> float:
        return self.revenue - self.costs

    @property
    def margin_pct(self) -> float | None:
        return (self.result / self.revenue * 100) if self.revenue else None


def build_rows(clients: Sequence, sales: Sequence, debts: dict | None = None) -> list[ClientRow]:
    """Laczy klientow z lista sprzedazy (SalesService.list_sales()) i - opcjonalnie -
    z naleznosciami {client_id: ClientDebt} (ReceivablesService.client_debts())."""
    rows = {c.id: ClientRow(c) for c in clients}
    seen: dict[int, set[str]] = {}
    for sale in sales:
        row = rows.get(sale.client_id)
        if row is None:
            continue
        row.sales_total += float(sale.total or 0)
        seen.setdefault(sale.client_id, set()).add(sale.invoice_number)
        created = str(sale.created_at or "")[:10]
        if created > row.last_sale:
            row.last_sale = created
    for client_id, numbers in seen.items():
        rows[client_id].invoices = len(numbers)
    for client_id, debt in (debts or {}).items():
        if client_id in rows:
            rows[client_id].owed = debt.balance
            rows[client_id].overdue = debt.overdue
    return [rows[c.id] for c in clients]


def _fmt_date(value: str) -> str:
    try:
        year, month, day = value.split("-")
        return f"{int(day):02d}.{int(month):02d}.{year}"
    except ValueError:
        return value or "—"


CLIENT_COLUMNS = [
    Column("Nazwa",    lambda r: r.client.name),
    Column("NIP",      lambda r: r.client.tax_id),
    Column("Email",    lambda r: r.client.email),
    Column("Telefon",  lambda r: r.client.phone),
    Column("Faktury",  lambda r: r.invoices),
    Column("Przychód", lambda r: fmt_currency(r.revenue)),
    Column("Koszty",   lambda r: fmt_currency(r.costs)),
    Column("Wynik",    lambda r: fmt_currency_signed(r.result)),
    Column("Do zapłaty", lambda r: fmt_currency(r.owed) if r.owed > 0.005 else "—"),
]
COL_INVOICES, COL_REVENUE, COL_COSTS, COL_RESULT, COL_OWED = 4, 5, 6, 7, 8
NUMERIC_COLUMNS = {COL_INVOICES, COL_REVENUE, COL_COSTS, COL_RESULT, COL_OWED}


def result_color(value: float) -> str | None:
    if value > 0:
        return POS_COLOR
    if value < 0:
        return NEG_COLOR
    return None


class ClientsModel(ListTableModel):
    """Tabela klientow: kwoty do prawej, kolumna Wynik na zielono/czerwono."""

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        col = index.column()
        if role == Qt.TextAlignmentRole and col in NUMERIC_COLUMNS:
            return RIGHT
        if role == Qt.ForegroundRole and col == COL_RESULT:
            color = result_color(self._rows[index.row()].result)
            if color:
                return QColor(color)
        if role == Qt.ForegroundRole and col == COL_OWED and self._rows[index.row()].overdue > 0.005:
            return QColor(NEG_COLOR)
        if role == Qt.FontRole and col == COL_RESULT:
            font = QFont()
            font.setBold(True)
            return font
        return super().data(index, role)


# Tryby szybkiego filtra
FILTERS = ["Wszyscy", "Z zyskiem", "Ze stratą", "Bez sprzedaży", "Z zaległościami", "Winni nam"]


class ClientsProxyModel(QSortFilterProxyModel):
    """Wyszukiwanie po nazwie, NIP, e-mailu, telefonie i adresie (bez rozróżniania
    polskich znaków) + filtr wyniku. Kwoty sortują się liczbowo."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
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
        if self._mode == 1 and not row.result > 0:
            return False
        if self._mode == 2 and not row.result < 0:
            return False
        if self._mode == 3 and row.invoices:
            return False
        if self._mode == 4 and not row.overdue > 0.005:
            return False
        if self._mode == 5 and not row.owed > 0.005:
            return False
        if self._tokens:
            c = row.client
            hay = _fold(f"{c.name} {c.tax_id} {c.email} {c.phone} {getattr(c, 'address', '')}")
            if not all(tok in hay for tok in self._tokens):
                return False
        return True

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        col = left.column()
        if col in NUMERIC_COLUMNS:
            model = self.sourceModel()
            a, b = model.row_object(left.row()), model.row_object(right.row())
            key = {COL_INVOICES: lambda r: r.invoices, COL_REVENUE: lambda r: r.revenue,
                   COL_COSTS: lambda r: r.costs, COL_RESULT: lambda r: r.result,
                   COL_OWED: lambda r: r.owed}[col]
            return key(a) < key(b)
        return _fold(left.data()) < _fold(right.data())


class ClientsView(QWidget):
    """Zakładka Klienci: wyszukiwarka, szybki filtr (zysk / strata / bez sprzedaży),
    podsumowanie widocznych klientów, lista i pod nią karta zaznaczonego klienta
    (dane kontaktowe, przychód, koszty, wynik i ostatnie faktury).

    Dwuklik / Enter / przycisk „Edytuj…” otwierają okno edycji (on_edit).
    Udostępnia: model, table, proxy (jak inne zakładki w MainWindow).
    """

    def __init__(self, on_edit: Callable | None = None, on_delete: Callable | None = None,
                 on_sale: Callable | None = None, parent=None) -> None:
        super().__init__(parent)
        self._on_edit = on_edit
        self._on_sale = on_sale
        self._restore_id: int | None = None
        self._invoices: dict[int, list[tuple[str, str, float]]] = {}

        self.model = ClientsModel(CLIENT_COLUMNS)
        self.proxy = ClientsProxyModel(self)
        self.proxy.setSourceModel(self.model)
        self.proxy.setSortRole(Qt.DisplayRole)

        self.table = PieselTableView(
            empty_text="Brak klientów — dodaj pierwszego przyciskiem „+ Dodaj klienta”",
            on_edit_request=on_edit,
            on_delete_request=on_delete,
        )
        self.table.setModel(self.proxy)
        self.table.sortByColumn(0, Qt.AscendingOrder)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(2, QHeaderView.Stretch)

        # --- pasek filtra ---
        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj (nazwa, NIP, e-mail, telefon…)")
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(280)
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

        top = QWidget()
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(6)
        top_lay.addLayout(bar)
        top_lay.addWidget(self.table, 1)

        # --- karta klienta ---
        self._placeholder = QLabel("Zaznacz klienta na liście, aby zobaczyć jego kartę.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)

        self._name_label = QLabel("")
        self._name_label.setStyleSheet("font-size:17px;font-weight:700;")
        self._name_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._contact_label = QLabel("")
        self._contact_label.setObjectName("subtitle")
        self._contact_label.setWordWrap(True)
        self._contact_label.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self._edit_btn = QPushButton("Edytuj…")
        self._edit_btn.clicked.connect(lambda: self._on_edit() if self._on_edit else None)
        self._sale_btn = QPushButton("Nowa sprzedaż")
        self._sale_btn.setToolTip("Rejestruje sprzedaż dla tego klienta")
        self._sale_btn.clicked.connect(self._new_sale)
        self._sale_btn.setVisible(on_sale is not None)

        title_row = QHBoxLayout()
        title_row.setSpacing(8)
        title_row.addWidget(self._name_label)
        title_row.addStretch(1)
        title_row.addWidget(self._sale_btn)
        title_row.addWidget(self._edit_btn)

        # kafelki liczb
        self._stat_values: dict[str, QLabel] = {}
        stats = QGridLayout()
        stats.setHorizontalSpacing(24)
        stats.setVerticalSpacing(0)
        for col, (key, title) in enumerate([
            ("revenue", "Przychód"), ("costs", "Koszty"), ("result", "Wynik"),
            ("margin", "Marża"), ("invoices", "Faktury"), ("last", "Ostatnia sprzedaż"),
            ("owed", "Do zapłaty"),
        ]):
            cap = QLabel(title)
            cap.setObjectName("subtitle")
            val = QLabel("—")
            val.setStyleSheet("font-size:15px;font-weight:700;")
            stats.addWidget(cap, 0, col)
            stats.addWidget(val, 1, col)
            self._stat_values[key] = val
        stats.setColumnStretch(7, 1)

        self._source_label = QLabel("")
        self._source_label.setObjectName("subtitle")

        header_card = QFrame()
        header_card.setObjectName("clientCard")
        header_card.setStyleSheet("QFrame#clientCard{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(header_card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(4)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._contact_label)
        card_lay.addSpacing(4)
        card_lay.addLayout(stats)
        card_lay.addWidget(self._source_label)

        self._invoices_model = ListTableModel([
            Column("Faktura",     lambda t: t[0]),
            Column("Data",        lambda t: _fmt_date(t[1][:10])),
            Column("Razem netto", lambda t: fmt_currency(t[2])),
        ])
        self._invoices_table = PieselTableView(empty_text="Ten klient nie ma jeszcze faktur")
        self._invoices_table.setModel(self._invoices_model)
        self._invoices_table.setSortingEnabled(False)
        self._invoices_table.verticalHeader().setVisible(False)
        inv_header = self._invoices_table.horizontalHeader()
        inv_header.setSectionsMovable(False)
        inv_header.setSectionResizeMode(QHeaderView.ResizeToContents)
        inv_header.setSectionResizeMode(0, QHeaderView.Stretch)
        self._invoices_table.setMinimumHeight(70)

        detail = QWidget()
        detail_lay = QVBoxLayout(detail)
        detail_lay.setContentsMargins(0, 0, 0, 0)
        detail_lay.setSpacing(6)
        detail_lay.addWidget(header_card)
        detail_lay.addWidget(self._invoices_table, 1)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._placeholder)   # 0
        self._stack.addWidget(detail)              # 1
        self._stack.setMinimumHeight(190)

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

    def set_data(self, clients: Sequence, sales: Sequence, debts: dict | None = None) -> None:
        by_client: dict[int, dict[str, tuple[str, float]]] = {}
        for sale in sales:
            inv = by_client.setdefault(sale.client_id, {})
            date, total = inv.get(sale.invoice_number, (str(sale.created_at or ""), 0.0))
            inv[sale.invoice_number] = (date, total + float(sale.total or 0))
        self._invoices = {
            cid: sorted(((num, d, t) for num, (d, t) in inv.items()), key=lambda x: x[1], reverse=True)
            for cid, inv in by_client.items()
        }
        self.model.set_rows(build_rows(clients, sales, debts))

    def selected_client(self):
        row = self.selected_row()
        return row.client if row else None

    def selected_row(self) -> ClientRow | None:
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row())

    # ------------------------------------------------------------------
    # Zaznaczenie i odświeżanie
    # ------------------------------------------------------------------

    def _remember_selection(self) -> None:
        client = self.selected_client()
        self._restore_id = client.id if client else None

    def _on_model_reset(self) -> None:
        """Po odświeżeniu danych zaznacza z powrotem tego samego klienta; przy
        pierwszym wypełnieniu - pierwszego z listy, żeby karta nie była pusta."""
        self._update_summary()
        # Kolumny kontaktowe, w ktorych nikt nic nie ma (NIP/Email/Telefon), tylko zabieraly miejsce
        rows = [self.model.row_object(i) for i in range(self.model.rowCount())]
        for col, getter in ((1, lambda c: c.tax_id), (2, lambda c: c.email), (3, lambda c: c.phone)):
            self.table.setColumnHidden(col, bool(rows) and not any((getter(r.client) or "").strip() for r in rows))
        target, self._restore_id = self._restore_id, None
        select = None
        for r in range(self.proxy.rowCount()):
            src = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            if target is not None and self.model.row_object(src).client.id == target:
                select = r
                break
        if select is None and target is None and self.proxy.rowCount():
            select = 0
        if select is not None:
            self.table.selectRow(select)
        self.update_card()

    def _on_filter_changed(self, *_args) -> None:
        self.proxy.set_search(self._search.text())
        self.proxy.set_mode(self._mode.currentIndex())
        self._update_summary()

    def _update_summary(self) -> None:
        visible = self.proxy.rowCount()
        total = self.model.rowCount()
        self._count.setText(f"Wyników: {visible} z {total}" if self.proxy.filter_active else "")
        revenue = result = 0.0
        for r in range(visible):
            row = self.model.row_object(self.proxy.mapToSource(self.proxy.index(r, 0)).row())
            revenue += row.revenue
            result += row.result
        if visible:
            self._summary.setText(f"Przychód: {fmt_currency(revenue)}   ·   Wynik: {fmt_currency_signed(result)}")
        else:
            self._summary.setText("")

    def _new_sale(self) -> None:
        if self._on_sale:
            self._on_sale(self.selected_client())

    # ------------------------------------------------------------------
    # Karta klienta
    # ------------------------------------------------------------------

    @staticmethod
    def _set_colored(label: QLabel, text: str, color: str | None) -> None:
        style = "font-size:15px;font-weight:700;"
        if color:
            style += f"color:{color};"
        label.setStyleSheet(style)
        label.setText(text)

    def update_card(self) -> None:
        row = self.selected_row()
        if row is None:
            self._stack.setCurrentIndex(0)
            return
        client = row.client
        self._stack.setCurrentIndex(1)
        self._name_label.setText(client.name)

        parts = []
        if client.tax_id:
            parts.append(f"NIP {escape(client.tax_id)}")
        if client.email:
            parts.append(escape(client.email))
        if client.phone:
            parts.append(escape(client.phone))
        if getattr(client, "address", ""):
            parts.append(escape(client.address))
        self._contact_label.setText("  ·  ".join(parts) if parts else "Brak danych kontaktowych — uzupełnij je przyciskiem „Edytuj…”")

        self._set_colored(self._stat_values["revenue"], fmt_currency(row.revenue), None)
        self._set_colored(self._stat_values["costs"], fmt_currency(row.costs), None)
        self._set_colored(self._stat_values["result"], fmt_currency_signed(row.result), result_color(row.result))
        margin = row.margin_pct
        self._set_colored(self._stat_values["margin"], fmt_pct(margin) if margin is not None else "—",
                          result_color(row.result) if margin is not None else None)
        self._set_colored(self._stat_values["invoices"], str(row.invoices), None)
        self._set_colored(self._stat_values["last"], _fmt_date(row.last_sale) if row.last_sale else "—", None)
        owed_text = fmt_currency(row.owed) if row.owed > 0.005 else "—"
        if row.overdue > 0.005:
            owed_text += f"  (po terminie {fmt_currency(row.overdue)})"
        self._set_colored(self._stat_values["owed"], owed_text,
                          NEG_COLOR if row.overdue > 0.005 else (WARN_COLOR if row.owed > 0.005 else None))

        start = float(client.revenue or 0)
        self._source_label.setText(
            f"Przychód = faktury {fmt_currency(row.sales_total)}"
            + (f" + przychód startowy {fmt_currency(start)}" if start else "")
            + ". Wynik = przychód − koszty klienta."
        )
        self._invoices_model.set_rows(self._invoices.get(client.id, []))
