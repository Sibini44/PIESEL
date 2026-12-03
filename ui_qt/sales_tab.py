from __future__ import annotations

from datetime import date
from html import escape
from pathlib import Path

from PySide6.QtCore import QMarginsF, QModelIndex, Qt, QTimer, QUrl
from PySide6.QtGui import QColor, QGuiApplication, QPageLayout, QPageSize, QTextDocument
from PySide6.QtPrintSupport import QPrintPreviewDialog, QPrinter
from PySide6.QtWidgets import (
    QFileDialog,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ui_qt.company_profile import contrast_text_color, is_hex_color
from ui_qt.date_filter import DateFilterBar, DateRangeProxyModel
from ui_qt.filter_chips import FilterChips
from mini_erp.receivables_service import OVERDUE
from ui_qt.formatters import fmt_currency, fmt_pct, fmt_qty
from ui_qt.models import Column, ListTableModel
from ui_qt.table_view import PieselTableView

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

POS_COLOR = "#16a34a"
NEG_COLOR = "#dc2626"
_STATUS_RANK = {"ok": 0, "est": 1, "unknown": 2}


def fmt_cost(cost: float, status: str) -> str:
    """Koszt FIFO: '~' gdy czesc oszacowana (towar bez zakupu i receptury ma koszt 0)."""
    if status == "unknown":
        return "—"
    return ("~" if status == "est" else "") + fmt_currency(cost)


def cost_tooltip(status: str) -> str:
    if status == "est":
        return "Koszt częściowo oszacowany średnią ceną zakupu (brak partii FIFO — np. stan początkowy)."
    if status == "unknown":
        return "Brak ceny zakupu tej pozycji — koszt i marża nieznane."
    return ""


def margin_color(margin: float) -> str | None:
    return POS_COLOR if margin > 0 else NEG_COLOR if margin < 0 else None


def fmt_datetime(value) -> str:
    """'2026-10-01 10:00:00' -> '01.10.2026 10:00' (gdy format nieznany, zwraca tekst bez zmian)."""
    text = str(value or "")
    try:
        date_part, _, time_part = text.partition(" ")
        year, month, day = date_part.split("-")
        out = f"{int(day):02d}.{int(month):02d}.{year}"
        return f"{out} {time_part[:5]}" if time_part else out
    except ValueError:
        return text


# Gorna tabela: jedna faktura = jeden wiersz (obiekty InvoiceRow).
# Data jest w kolumnie 0 i ma format zgodny z filtrem dat (YYYY-MM-DD HH:MM).
SALE_COLUMNS = [
    Column("Data",    lambda i: str(i.created_at)[:16]),
    Column("Faktura", lambda i: i.invoice_number),
    Column("Klient",  lambda i: i.client_name),
    Column("Pozycje", lambda i: i.summary),
    Column("Razem netto", lambda i: fmt_currency(i.total)),
    Column("Koszt FIFO", lambda i: ""),      # wypelnia SalesView (zna koszty z CostingService)
    Column("Marża",   lambda i: ""),
    Column("Uwagi",   lambda i: i.note),
]
TOTAL_COLUMN = 4
COST_COLUMN, MARGIN_COLUMN = 5, 6

# Dolna tabela: pozycje zaznaczonej faktury (obiekty Sale). Kolumny 0 (Lp.) i 5
# (Udział) liczy model, bo zależą od całej faktury, nie od pojedynczej pozycji.
LINE_HEADERS = ["Lp.", "Produkt", "Ilość", "Cena netto", "Wartość netto", "Udział", "Koszt FIFO", "Marża"]
LINE_RIGHT_COLUMNS = {0, 2, 3, 4, 5, 6, 7}


class SalesListModel(ListTableModel):
    """Lista faktur: kwoty wyrównane do prawej, koszt i marża FIFO (cost_of: faktura -> (koszt, status) | None)."""

    cost_of = None

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        col = index.column()
        if role == Qt.TextAlignmentRole and col in (TOTAL_COLUMN, COST_COLUMN, MARGIN_COLUMN):
            return RIGHT
        if col in (COST_COLUMN, MARGIN_COLUMN) and index.isValid():
            info = self.cost_of(self._rows[index.row()]) if self.cost_of else None
            if info is None:
                return "—" if role == Qt.DisplayRole else None
            cost, status = info
            invoice = self._rows[index.row()]
            margin = invoice.total - cost
            if role == Qt.DisplayRole:
                if col == COST_COLUMN:
                    return fmt_cost(cost, status)
                return "—" if status == "unknown" else ("~" if status == "est" else "") + fmt_currency(margin)
            if role == Qt.ToolTipRole:
                return cost_tooltip(status) or None
            if role == Qt.ForegroundRole and col == MARGIN_COLUMN and status != "unknown":
                color = margin_color(margin)
                return QColor(color) if color else None
            return None
        return super().data(index, role)


class InvoiceLinesModel(ListTableModel):
    """Pozycje jednej faktury: numeracja, wartości wyrównane do prawej
    i udział pozycji w wartości faktury."""

    cost_of = None      # pozycja (Sale) -> SaleCost | None

    def __init__(self) -> None:
        super().__init__([Column(h, lambda s: "") for h in LINE_HEADERS])
        self._total = 0.0

    def set_rows(self, rows: list) -> None:
        self._total = sum(r.total for r in rows)
        super().set_rows(rows)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.TextAlignmentRole:
            return RIGHT if index.column() in LINE_RIGHT_COLUMNS else None
        line = self._rows[index.row()]
        col = index.column()
        if col in (6, 7):
            sc = self.cost_of(line) if self.cost_of else None
            if sc is None:
                return "—" if role == Qt.DisplayRole else None
            if role == Qt.DisplayRole:
                if col == 6:
                    return fmt_cost(sc.cost, sc.status)
                return "—" if sc.status == "unknown" else ("~" if sc.status == "est" else "") + fmt_currency(sc.margin)
            if role == Qt.ToolTipRole:
                return cost_tooltip(sc.status) or None
            if role == Qt.ForegroundRole and col == 7 and sc.status != "unknown":
                color = margin_color(sc.margin)
                return QColor(color) if color else None
            return None
        if role != Qt.DisplayRole:
            return None
        if col == 0:
            return str(index.row() + 1)
        if col == 1:
            return line.product_name
        if col == 2:
            return fmt_qty(line.quantity)
        if col == 3:
            return fmt_currency(line.unit_price)
        if col == 4:
            return fmt_currency(line.total)
        share = (line.total / self._total * 100) if self._total else 0.0
        return fmt_pct(share)


class SalesProxyModel(DateRangeProxyModel):
    """Filtr dat + tekstu jak w pozostałych zakładkach, ale kolumny kwotowe
    sortują się po liczbie, a nie alfabetycznie po tekście „1 234,56 zł”."""

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        col = left.column()
        if col in (TOTAL_COLUMN, COST_COLUMN, MARGIN_COLUMN):
            model = self.sourceModel()
            a, b = model.row_object(left.row()), model.row_object(right.row())
            if col == TOTAL_COLUMN:
                return a.total < b.total
            ca = model.cost_of(a) if model.cost_of else None
            cb = model.cost_of(b) if model.cost_of else None
            ka = (ca[0] if col == COST_COLUMN else a.total - ca[0]) if ca else float("-inf")
            kb = (cb[0] if col == COST_COLUMN else b.total - cb[0]) if cb else float("-inf")
            return ka < kb
        return super().lessThan(left, right)


class SalesView(QWidget):
    """Zakładka Sprzedaż: filtr (szukaj + okres), podsumowanie widocznych
    faktur, lista faktur i pod nią karta zaznaczonej faktury (rozdzielone
    przesuwanym separatorem).

    Karta faktury pokazuje numer, datę, dane klienta, uwagi, pozycje z udziałem
    w wartości oraz sumę netto, a dwa przyciski kopiują zestawienie do schowka
    albo zapisują je jako PDF.

    clients_getter: opcjonalne callable() -> list[Client] (z polami id, name,
    tax_id, phone, email, address) - dzięki temu karta pokazuje dane klienta.
    company_getter: opcjonalne callable() -> CompanyProfile - dzięki temu
    skopiowane zestawienie i PDF mają nagłówek firmy (logo, NIP, adres...)
    oraz stopkę.

    Udostępnia te same atrybuty, których używał MainWindow: sales_model,
    sales_table, sales_proxy, sale_lines_model, sale_lines_table."""

    def __init__(self, on_delete=None, clients_getter=None, company_getter=None, parent=None) -> None:
        super().__init__(parent)
        self._clients_getter = clients_getter
        self._company_getter = company_getter
        self._restore_invoice: str | None = None
        self._first_population = True

        self._costs: dict[int, object] = {}     # {id_sprzedazy: SaleCost} - ustawiane przez set_costs()
        self.sales_model = SalesListModel(SALE_COLUMNS)
        self.sales_model.cost_of = self._invoice_cost
        self.sales_proxy = SalesProxyModel(date_column=0)
        self.sales_proxy.setSourceModel(self.sales_model)

        self.sales_table = PieselTableView(
            empty_text="Brak sprzedaży w wybranym okresie — dodaj pierwszą przyciskiem „+ Nowa sprzedaż”",
            on_delete_request=on_delete,
        )
        self.sales_table.setModel(self.sales_proxy)
        self.sales_table.sortByColumn(0, Qt.DescendingOrder)

        self.sale_lines_model = InvoiceLinesModel()
        self.sale_lines_model.cost_of = lambda line: self._costs.get(line.id)
        self.sale_lines_table = PieselTableView(empty_text="Faktura nie ma pozycji")
        self.sale_lines_table.setModel(self.sale_lines_model)
        self.sale_lines_table.setSortingEnabled(False)
        self.sale_lines_table.verticalHeader().setVisible(False)
        header = self.sale_lines_table.horizontalHeader()
        header.setStretchLastSection(False)
        header.setSectionsMovable(False)
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(1, QHeaderView.Stretch)
        # „Produkt” rozciąga się na resztę miejsca - poziomy pasek tylko by przeszkadzał
        self.sale_lines_table.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)

        filter_bar = DateFilterBar(self.sales_proxy, search_placeholder="Szukaj (faktura, klient, produkt…)")

        self._summary = QLabel("")
        self._summary.setStyleSheet("font-weight:600;")

        top = QWidget()
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(6)
        bar_row = QHBoxLayout()
        bar_row.addWidget(filter_bar, 1)
        bar_row.addWidget(self._summary)
        top_lay.addLayout(bar_row)
        self._debts: dict[str, object] = {}     # {nr_faktury: InvoiceDebt} - ustawiane przez set_debts()
        self._chips = FilterChips([("all", "Wszystkie"), ("unpaid", "Nieopłacone"),
                                   ("overdue", "Przeterminowane"), ("month", "Ten miesiąc")])
        self._chips.changed.connect(self._apply_chip)
        top_lay.addWidget(self._chips)
        top_lay.addWidget(self.sales_table, 1)

        # --- Karta faktury ---
        self._placeholder = QLabel("Zaznacz fakturę na liście, aby zobaczyć jej szczegóły.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)

        self._number_label = QLabel("")
        self._number_label.setStyleSheet("font-size:17px;font-weight:700;")
        self._number_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._date_label = QLabel("")
        self._date_label.setObjectName("subtitle")
        self._copy_btn = QPushButton("Kopiuj")
        self._copy_btn.setToolTip("Kopiuje zestawienie faktury do schowka (np. do e-maila)")
        self._copy_btn.clicked.connect(self._copy_summary)
        self._preview_btn = QPushButton("Podgląd…")
        self._preview_btn.setToolTip("Pokazuje wydruk zestawienia (z możliwością drukowania)")
        self._preview_btn.clicked.connect(self._show_preview)
        self._pdf_btn = QPushButton("Zapisz PDF…")
        self._pdf_btn.setToolTip("Zapisuje zestawienie zaznaczonej faktury jako plik PDF")
        self._pdf_btn.clicked.connect(self._export_pdf)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.addWidget(self._number_label)
        title_row.addWidget(self._date_label)
        title_row.addStretch(1)
        title_row.addWidget(self._copy_btn)
        title_row.addWidget(self._preview_btn)
        title_row.addWidget(self._pdf_btn)

        self._client_label = QLabel("")
        self._client_label.setStyleSheet("font-weight:600;")
        self._client_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._client_details = QLabel("")
        self._client_details.setObjectName("subtitle")
        self._client_details.setWordWrap(True)
        self._client_details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._note_label = QLabel("")
        self._note_label.setWordWrap(True)
        self._note_label.setTextInteractionFlags(Qt.TextSelectableByMouse)

        header_card = QFrame()
        header_card.setObjectName("invoiceHeader")
        header_card.setStyleSheet(
            "QFrame#invoiceHeader{border:1px solid palette(mid);border-radius:8px;}"
        )
        card_lay = QVBoxLayout(header_card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(2)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._client_label)
        card_lay.addWidget(self._client_details)
        card_lay.addWidget(self._note_label)

        self._footer_left = QLabel("")
        self._footer_left.setObjectName("subtitle")
        self._footer_total = QLabel("")
        self._footer_total.setStyleSheet("font-size:16px;font-weight:700;")
        footer = QHBoxLayout()
        footer.addWidget(self._footer_left)
        footer.addStretch(1)
        footer.addWidget(self._footer_total)

        detail = QWidget()
        detail_lay = QVBoxLayout(detail)
        detail_lay.setContentsMargins(0, 0, 0, 0)
        detail_lay.setSpacing(6)
        detail_lay.addWidget(header_card)
        detail_lay.addWidget(self.sale_lines_table, 1)
        detail_lay.addLayout(footer)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._placeholder)   # 0
        self._stack.addWidget(detail)              # 1

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self._stack)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)
        self._stack.setMinimumHeight(190)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(splitter)

        for sig in (self.sales_proxy.rowsInserted, self.sales_proxy.rowsRemoved):
            sig.connect(lambda *_: self._update_summary())
        self.sales_proxy.modelAboutToBeReset.connect(self._remember_selection)
        self.sales_proxy.modelReset.connect(self._on_model_reset)
        self.sales_model.modelReset.connect(lambda: self._apply_chip(self._chips.current()))
        self.sales_proxy.layoutChanged.connect(self._update_summary)
        self.sales_table.selectionModel().selectionChanged.connect(lambda *_: self.update_lines())

        self._update_summary()
        self.update_lines()

    # ------------------------------------------------------------------
    # Zaznaczenie
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Koszt i marza (FIFO)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Szybkie filtry (chipy)
    # ------------------------------------------------------------------

    def set_debts(self, debts) -> None:
        """debts: lista InvoiceDebt (ReceivablesService.list_invoices) - do chipów Nieopłacone/Przeterminowane."""
        self._debts = {d.invoice_number: d for d in debts}
        self._apply_chip(self._chips.current())

    def _chip_rule(self, key: str):
        if key == "unpaid":
            return lambda inv: (d := self._debts.get(inv.invoice_number)) is not None and d.balance > 0.004
        if key == "overdue":
            return lambda inv: (d := self._debts.get(inv.invoice_number)) is not None and d.status == OVERDUE
        if key == "month":
            month = date.today().strftime("%Y-%m")
            return lambda inv: str(inv.created_at)[:7] == month
        return None

    def _apply_chip(self, key: str) -> None:
        self.sales_proxy.set_predicate(self._chip_rule(key))
        counts = {}
        for k in ("unpaid", "overdue", "month"):
            rule = self._chip_rule(k)
            counts[k] = sum(1 for r in range(self.sales_model.rowCount()) if rule(self.sales_model.row_object(r)))
        self._chips.set_counts(counts)

    def set_costs(self, costs) -> None:
        """costs: lista SaleCost z CostingService.compute().sales."""
        self._costs = {c.sale_id: c for c in costs}
        for model in (self.sales_model, self.sale_lines_model):
            if model.rowCount():
                model.dataChanged.emit(model.index(0, 0), model.index(model.rowCount() - 1, model.columnCount() - 1))
        self._update_summary()
        self.update_lines()

    def _invoice_cost(self, invoice):
        """(koszt, status) faktury albo None, gdy brak danych o kosztach jej pozycji."""
        found = [self._costs.get(l.id) for l in invoice.lines]
        if not found or any(c is None for c in found):
            return None
        status = max((c.status for c in found), key=lambda st: _STATUS_RANK[st])
        return sum(c.cost for c in found), status

    def selected_invoice(self):
        rows = self.sales_table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.sales_model.row_object(self.sales_proxy.mapToSource(rows[0]).row())

    def _remember_selection(self) -> None:
        invoice = self.selected_invoice()
        self._restore_invoice = invoice.invoice_number if invoice else None

    def _on_model_reset(self) -> None:
        """Po odświeżeniu danych zaznacza z powrotem tę samą fakturę; przy
        pierwszym wypełnieniu listy zaznacza najnowszą, żeby karta nie była pusta.
        Reset modelu czyści zaznaczenie bez sygnału, więc gdy nic nie da się
        zaznaczyć (np. faktura została usunięta), karta jest odświeżana tutaj."""
        self._update_summary()
        target = self._restore_invoice
        self._restore_invoice = None
        row_to_select = None
        if target is not None:
            for row in range(self.sales_proxy.rowCount()):
                src_row = self.sales_proxy.mapToSource(self.sales_proxy.index(row, 0)).row()
                if self.sales_model.row_object(src_row).invoice_number == target:
                    row_to_select = row
                    break
        elif self._first_population and self.sales_proxy.rowCount():
            row_to_select = 0
        if self.sales_proxy.rowCount():
            self._first_population = False
        if row_to_select is not None:
            self.sales_table.selectRow(row_to_select)   # selectionChanged -> update_lines()
        else:
            self.update_lines()

    # ------------------------------------------------------------------
    # Karta faktury
    # ------------------------------------------------------------------

    def _find_client(self, invoice):
        if self._clients_getter is None or not invoice.lines:
            return None
        client_id = getattr(invoice.lines[0], "client_id", None)
        try:
            for client in self._clients_getter():
                if client.id == client_id:
                    return client
        except Exception:
            return None
        return None

    @staticmethod
    def _client_details_text(client) -> str:
        if client is None:
            return ""
        parts = []
        if getattr(client, "tax_id", ""):
            parts.append(f"NIP {client.tax_id}")
        if getattr(client, "phone", ""):
            parts.append(f"tel. {client.phone}")
        if getattr(client, "email", ""):
            parts.append(client.email)
        if getattr(client, "address", ""):
            parts.append(client.address)
        return "  ·  ".join(parts)

    def update_lines(self) -> None:
        invoice = self.selected_invoice()
        self.sale_lines_model.set_rows(list(invoice.lines) if invoice else [])
        if invoice is None:
            self._stack.setCurrentIndex(0)
            self._copy_btn.setEnabled(False)
            self._preview_btn.setEnabled(False)
            self._pdf_btn.setEnabled(False)
            return

        client = self._find_client(invoice)
        details = self._client_details_text(client)
        self._number_label.setText(invoice.invoice_number)
        self._date_label.setText(fmt_datetime(invoice.created_at))
        self._client_label.setText(invoice.client_name)
        self._client_details.setText(details)
        self._client_details.setVisible(bool(details))
        self._note_label.setText(f"Uwagi: {invoice.note}" if invoice.note else "")
        self._note_label.setVisible(bool(invoice.note))

        total_qty = sum(l.quantity for l in invoice.lines)
        self._footer_left.setText(
            f"Pozycji: {len(invoice.lines)}   ·   Ilość łącznie: {fmt_qty(total_qty)}"
        )
        info = self._invoice_cost(invoice)
        if info is not None and info[1] != "unknown":
            cost, status = info
            margin = invoice.total - cost
            pct = f" ({fmt_pct(margin / invoice.total * 100)})" if invoice.total else ""
            self._footer_left.setText(
                self._footer_left.text() + f"   ·   Koszt FIFO: {fmt_cost(cost, status)}   ·   Marża: "
                f"{'~' if status == 'est' else ''}{fmt_currency(margin)}{pct}")
        self._footer_total.setText(f"Razem netto: {fmt_currency(invoice.total)}")
        self._copy_btn.setEnabled(True)
        self._preview_btn.setEnabled(True)
        self._pdf_btn.setEnabled(True)
        self._stack.setCurrentIndex(1)

    def _update_summary(self) -> None:
        count = 0
        total = 0.0
        margin = 0.0
        margin_base = 0.0
        estimated = False
        unknown = 0
        for row in range(self.sales_proxy.rowCount()):
            invoice = self.sales_model.row_object(self.sales_proxy.mapToSource(self.sales_proxy.index(row, 0)).row())
            count += 1
            total += invoice.total
            info = self._invoice_cost(invoice)
            if info is not None and info[1] != "unknown":
                margin += invoice.total - info[0]
                margin_base += invoice.total
                estimated = estimated or info[1] == "est"
            elif info is not None:
                unknown += 1
        text = f"Faktur: {count}   ·   Razem netto: {fmt_currency(total)}"
        if margin_base:
            text += (f"   ·   Marża: {'~' if estimated else ''}{fmt_currency(margin)} "
                     f"({fmt_pct(margin / margin_base * 100)})")
        if unknown:
            text += f"   ·   bez kosztu: {unknown} fakt."
        self._summary.setToolTip("Marża = przychód − koszt sprzedanego towaru (FIFO, produkcja własna z receptury). "
                                 "~ = część kosztu szacowana. Towar bez zakupu i receptury ma koszt 0 (marża 100%).")
        self._summary.setText(text)

    # ------------------------------------------------------------------
    # Kopiowanie i PDF
    # ------------------------------------------------------------------

    def summary_text(self, invoice) -> str:
        """Zestawienie faktury jako zwykły tekst (do schowka / e-maila)."""
        client = self._find_client(invoice)
        company = self._company()
        lines = []
        if company is not None and company.data.has_text():
            lines += company.header_lines() + [""]
        lines += [f"{invoice.invoice_number}  ·  {fmt_datetime(invoice.created_at)}",
                  f"Klient: {invoice.client_name}"]
        details = self._client_details_text(client)
        if details:
            lines.append(details)
        if invoice.note:
            lines.append(f"Uwagi: {invoice.note}")
        lines.append("")
        for n, l in enumerate(invoice.lines, 1):
            lines.append(
                f"{n}. {l.product_name}: {fmt_qty(l.quantity)} × {fmt_currency(l.unit_price)}"
                f" = {fmt_currency(l.total)}"
            )
        lines.append("")
        lines.append(f"Razem netto: {fmt_currency(invoice.total)}")
        if company is not None and company.data.footer_note:
            lines += ["", company.data.footer_note]
        return "\n".join(lines)

    def _company(self):
        if self._company_getter is None:
            return None
        try:
            return self._company_getter()
        except Exception:
            return None

    def _copy_summary(self) -> None:
        invoice = self.selected_invoice()
        if invoice is None:
            return
        QGuiApplication.clipboard().setText(self.summary_text(invoice))
        old = self._copy_btn.text()
        self._copy_btn.setText("✓ Skopiowano")
        QTimer.singleShot(1500, lambda: self._copy_btn.setText(old))

    LOGO_RESOURCE = "company_logo"
    NEUTRAL_HEADER_BG = "#e5e7eb"
    NEUTRAL_RULE = "#9ca3af"

    def summary_html(self, invoice, with_logo: bool = False) -> str:
        client = self._find_client(invoice)
        company = self._company()
        details = escape(self._client_details_text(client))
        rows = "".join(
            f"<tr><td align='right'>{n}</td><td>{escape(l.product_name)}</td>"
            f"<td align='right'>{fmt_qty(l.quantity)}</td>"
            f"<td align='right'>{fmt_currency(l.unit_price)}</td>"
            f"<td align='right'>{fmt_currency(l.total)}</td></tr>"
            for n, l in enumerate(invoice.lines, 1)
        )
        note = f"<p>Uwagi: {escape(invoice.note)}</p>" if invoice.note else ""

        # Kolory z ustawień firmy: akcent barwi nagłówek tabeli, linię i sumę.
        accent = ""
        logo_right = False
        if company is not None:
            if is_hex_color(company.data.accent_color):
                accent = company.data.accent_color
            logo_right = company.data.logo_position == "right"
        head_bg = accent or self.NEUTRAL_HEADER_BG
        head_fg = contrast_text_color(head_bg)
        rule_color = accent or self.NEUTRAL_RULE
        # Bardzo jasny akcent na białym papierze byłby nieczytelny jako kolor tekstu sumy.
        total_color = accent if accent and contrast_text_color(accent) == "#ffffff" else "#111827"

        def rule() -> str:
            # <hr> w Qt nie ma koloru - cienka tabela z tłem działa w podglądzie i w PDF
            return (f"<table width='100%' cellspacing='0' cellpadding='0'><tr>"
                    f"<td bgcolor='{rule_color}' height='3' style='font-size:2pt;'>&nbsp;</td></tr></table>")

        header = ""
        footer = ""
        if company is not None:
            seller = company.header_html()
            if seller or with_logo:
                logo_cell = ""
                if with_logo:
                    # Rozmiar liczony z proporcji logo (max 60 px wysokości, 220 px szerokości),
                    # żeby szerokie logo nie nachodziło na dane firmy.
                    image = company.logo_image_for_documents()
                    ratio = (image.width() / image.height()) if image is not None and image.height() else 1.0
                    h = 60
                    w = round(h * ratio)
                    if w > 220:
                        w, h = 220, round(220 / ratio)
                    align = "right" if logo_right else "left"
                    logo_cell = (f"<td width='{w + 16}' align='{align}' valign='top'>"
                                 f"<img src='{self.LOGO_RESOURCE}' width='{w}' height='{h}'></td>")
                seller_cell = f"<td valign='top'>{seller}</td>"
                cells = (seller_cell + logo_cell) if logo_right else (logo_cell + seller_cell)
                header = (f"<table width='100%' cellspacing='0' cellpadding='0'><tr>{cells}</tr></table>"
                          f"<p style='font-size:4pt;'>&nbsp;</p>{rule()}")
            if company.data.footer_note:
                footer = (f"{rule()}<p align='center' style='color:#6b7280;'>"
                          f"{escape(company.data.footer_note)}</p>")
        th_style = f"background-color:{head_bg};color:{head_fg};"
        return (
            "<html><body style='font-family:sans-serif;font-size:10pt;'>"
            f"{header}"
            f"<h2>Zestawienie sprzedaży {escape(invoice.invoice_number)}</h2>"
            f"<p>Data: {escape(fmt_datetime(invoice.created_at))}</p>"
            f"<p><b>{escape(invoice.client_name)}</b>"
            f"{'<br>' + details if details else ''}</p>{note}"
            "<table width='100%' border='1' cellspacing='0' cellpadding='5'>"
            # <thead>: Qt powtarza ten wiersz na każdej stronie długiego dokumentu
            f"<thead><tr bgcolor='{head_bg}'>"
            f"<th style='{th_style}'>Lp.</th><th align='left' style='{th_style}'>Produkt</th>"
            f"<th style='{th_style}'>Ilość</th><th style='{th_style}'>Cena netto</th>"
            f"<th style='{th_style}'>Wartość netto</th></tr></thead>{rows}</table>"
            f"<p align='right' style='font-size:12pt;color:{total_color};'>"
            f"<b>Razem netto: {fmt_currency(invoice.total)}</b></p>"
            f"{footer}</body></html>"
        )

    def build_document(self, invoice) -> QTextDocument:
        """Dokument zestawienia (z logo) - ten sam do podglądu, drukowania i PDF."""
        document = QTextDocument()
        document.setDocumentMargin(0)     # marginesy robi drukarka (patrz _new_printer)
        company = self._company()
        logo = company.logo_image_for_documents() if company is not None else None
        if logo is not None:
            document.addResource(QTextDocument.ImageResource, QUrl(self.LOGO_RESOURCE), logo)
        document.setHtml(self.summary_html(invoice, with_logo=logo is not None))
        return document

    @staticmethod
    def _new_printer() -> QPrinter:
        """A4 pionowo z marginesami 15 mm - te same ustawienia dla podglądu i PDF."""
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageSize(QPageSize(QPageSize.A4))
        printer.setPageMargins(QMarginsF(15, 15, 15, 15), QPageLayout.Millimeter)
        return printer

    def _show_preview(self) -> None:
        invoice = self.selected_invoice()
        if invoice is None:
            return
        document = self.build_document(invoice)
        # QPrintPreviewDialog NIE przejmuje własności drukarki - obiekt musi żyć,
        # dopóki okno jest otwarte (tymczasowy QPrinter dawał awarię programu).
        printer = self._new_printer()
        dialog = QPrintPreviewDialog(printer, self)
        dialog.setWindowTitle(f"Podgląd wydruku — {invoice.invoice_number}")
        dialog.resize(900, 760)
        dialog.paintRequested.connect(lambda p: document.print_(p))
        dialog.exec()   # printer i document żyją do końca funkcji, czyli do zamknięcia okna

    def _export_pdf(self) -> None:
        invoice = self.selected_invoice()
        if invoice is None:
            return
        default_name = invoice.invoice_number.replace("/", "-").replace("\\", "-") + ".pdf"
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz zestawienie jako PDF", default_name, "PDF (*.pdf)")
        if not path:
            return
        if not path.lower().endswith(".pdf"):
            path += ".pdf"
        try:
            printer = self._new_printer()
            printer.setOutputFormat(QPrinter.PdfFormat)
            printer.setOutputFileName(path)
            self.build_document(invoice).print_(printer)
            if not Path(path).exists():
                raise OSError("Plik nie został utworzony.")
        except OSError as exc:
            QMessageBox.warning(self, "Błąd zapisu", str(exc))
            return
        old = self._pdf_btn.text()
        self._pdf_btn.setText("✓ Zapisano")
        QTimer.singleShot(1500, lambda: self._pdf_btn.setText(old))
