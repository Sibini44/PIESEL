"""Zakladka Oferty: wyceny dla klientow z cennika -> PDF/wydruk -> zamiana na zamowienie klienta."""
from __future__ import annotations

import unicodedata
from typing import Callable

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QCompleter, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMenu, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QToolButton, QVBoxLayout, QWidget,
)

from mini_erp.offer_service import (
    ACCEPTED, DEFAULT_VALID_DAYS, DRAFT, REJECTED, SENT, OfferError, OfferLine, OfferService,
)
from ui_qt.formatters import fmt_currency

POS_COLOR, NEG_COLOR, WARN_COLOR, MUTED_COLOR = "#16a34a", "#dc2626", "#d97706", "#9ca3af"
FILTERS = ["Aktywne (szkic, wysłane)", "Szkice", "Wysłane", "Zaakceptowane", "Odrzucone", "Wszystkie"]


def _fold(text) -> str:
    text = str(text or "").lower().replace("ł", "l")
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def _dspin(maximum: float, decimals: int, suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox(); s.setRange(0, maximum); s.setDecimals(decimals); s.setSuffix(suffix)
    s.setGroupSeparatorShown(False)
    return s


# --------------------------------------------------------------------------- okno oferty

class OfferDialog(QDialog):
    def __init__(self, service: OfferService, offer=None, parent=None) -> None:
        super().__init__(parent)
        self._svc, self._offer = service, offer
        self.setWindowTitle("Nowa oferta" if offer is None else f"Oferta {offer.number}")
        self.setMinimumSize(780, 560)
        self._products = service.list_products()
        self._lines: list[OfferLine] = list(service.list_lines(offer.id)) if offer else []
        self._saving = False

        self._client = QComboBox(); self._client.setEditable(True); self._client.setInsertPolicy(QComboBox.NoInsert)
        for cid, name in service.list_clients():
            self._client.addItem(name, cid)
        self._client.completer().setCompletionMode(QCompleter.PopupCompletion)
        self._client.completer().setFilterMode(Qt.MatchContains)
        self._client.completer().setCaseSensitivity(Qt.CaseInsensitive)
        if offer:
            self._client.setCurrentIndex(max(0, self._client.findData(offer.client_id)))
        else:
            self._client.setCurrentIndex(-1)
        self._valid = QDateEdit(); self._valid.setCalendarPopup(True); self._valid.setDisplayFormat("dd.MM.yyyy")
        self._valid.setDate(QDate.fromString(offer.valid_until, "yyyy-MM-dd") if offer and offer.valid_until
                            else QDate.currentDate().addDays(DEFAULT_VALID_DAYS))
        self._note = QLineEdit(offer.note if offer else ""); self._note.setPlaceholderText("Uwagi widoczne na ofercie (opcjonalnie)")

        self._product = QComboBox(); self._product.setEditable(True); self._product.setInsertPolicy(QComboBox.NoInsert)
        for p in self._products:
            self._product.addItem(f"{p.name}  ({p.sku})", p.id)
        self._product.completer().setCompletionMode(QCompleter.PopupCompletion)
        self._product.completer().setFilterMode(Qt.MatchContains)
        self._product.completer().setCaseSensitivity(Qt.CaseInsensitive)
        self._product.setCurrentIndex(-1)
        self._qty = _dspin(1_000_000, 3); self._qty.setValue(1)
        self._price = _dspin(1_000_000, 2, " zł")
        self._disc = _dspin(99, 1, " %")
        self._src = QLabel(""); self._src.setObjectName("subtitle")
        add = QPushButton("Dodaj pozycję"); add.clicked.connect(self._add_line)
        self._product.currentIndexChanged.connect(self._autofill)
        self._client.currentIndexChanged.connect(self._autofill)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["Produkt", "Ilość", "Cena", "Rabat %", "Wartość", "Jedn."])
        self._table.verticalHeader().hide()
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        h = self._table.horizontalHeader(); h.setSectionResizeMode(0, QHeaderView.Stretch)
        for c in (1, 2, 3, 4):
            h.setSectionResizeMode(c, QHeaderView.ResizeToContents)
        self._table.itemChanged.connect(self._on_cell)
        rm = QPushButton("Usuń zaznaczoną pozycję"); rm.clicked.connect(self._remove_selected)
        self._total = QLabel(""); self._total.setStyleSheet("font-size:14px;font-weight:600;")

        form = QFormLayout()
        form.addRow("Klient", self._client); form.addRow("Ważna do", self._valid); form.addRow("Uwagi", self._note)
        addrow = QHBoxLayout()
        addrow.addWidget(self._product, 3)
        for lab, w in (("Ilość", self._qty), ("Cena", self._price), ("Rabat", self._disc)):
            addrow.addWidget(QLabel(lab)); addrow.addWidget(w, 1)
        addrow.addWidget(add)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Zapisz ofertę"); buttons.button(QDialogButtonBox.Cancel).setText("Anuluj")
        buttons.accepted.connect(self._save); buttons.rejected.connect(self.reject)
        foot = QHBoxLayout(); foot.addWidget(rm); foot.addStretch(1); foot.addWidget(self._total)
        root = QVBoxLayout(self)
        root.addLayout(form); root.addLayout(addrow); root.addWidget(self._src)
        root.addWidget(self._table, 1); root.addLayout(foot); root.addWidget(buttons)
        self._render()

    # --- cennik

    def _client_id(self) -> int | None:
        i = self._client.currentIndex()
        return self._client.itemData(i) if i >= 0 else None

    def _autofill(self, *_a) -> None:
        pid = self._product.currentData() if self._product.currentIndex() >= 0 else None
        if pid is None:
            self._src.setText("")
            return
        price, src = self._svc.price_for(pid, self._client_id())
        if price is not None:
            self._price.setValue(price)
        p = next((x for x in self._products if x.id == pid), None)
        stock = f"  ·  na stanie: {p.stock:g} {p.unit}" if p else ""
        self._src.setText(f"Cena: {src}{stock}")

    # --- pozycje

    def _add_line(self) -> None:
        i = self._product.currentIndex()
        if i < 0:
            QMessageBox.information(self, "Oferta", "Wybierz produkt z listy.")
            return
        p = self._products[i]
        if self._qty.value() <= 0:
            QMessageBox.information(self, "Oferta", "Ilość musi być większa od zera.")
            return
        self._lines.append(OfferLine(p.id, p.name, p.sku, p.unit, self._qty.value(), self._price.value(), self._disc.value()))
        self._product.setCurrentIndex(-1); self._qty.setValue(1); self._price.setValue(0); self._disc.setValue(0)
        self._src.setText("")
        self._render()

    def _remove_selected(self) -> None:
        r = self._table.currentRow()
        if 0 <= r < len(self._lines):
            del self._lines[r]
            self._render()

    def _render(self) -> None:
        self._saving = True
        self._table.setRowCount(len(self._lines))
        for r, l in enumerate(self._lines):
            vals = [f"{l.product_name}", f"{l.quantity:g}", f"{l.unit_price:.2f}".replace(".", ","),
                    f"{l.discount_pct:g}".replace(".", ","), fmt_currency(l.total), l.unit]
            for c, t in enumerate(vals):
                it = QTableWidgetItem(t)
                if c in (0, 4, 5):
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                if c in (1, 2, 3, 4):
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                self._table.setItem(r, c, it)
        self._saving = False
        total = sum(l.total for l in self._lines)
        self._total.setText(f"Razem: {fmt_currency(total)}")

    def _on_cell(self, item: QTableWidgetItem) -> None:
        if self._saving or not 0 <= item.row() < len(self._lines):
            return
        l, c = self._lines[item.row()], item.column()
        try:
            v = float(item.text().replace(",", ".").replace(" ", ""))
        except ValueError:
            self._render(); return
        if c == 1 and v > 0:
            l.quantity = v
        elif c == 2 and v >= 0:
            l.unit_price = v
        elif c == 3 and 0 <= v < 100:
            l.discount_pct = v
        self._render()

    def _save(self) -> None:
        cid = self._client_id()
        if cid is None:
            QMessageBox.information(self, "Oferta", "Wybierz klienta z listy.")
            return
        valid = self._valid.date().toString("yyyy-MM-dd")
        try:
            if self._offer is None:
                self.number = self._svc.create_offer(client_id=cid, lines=self._lines, valid_until=valid, note=self._note.text())
            else:
                self._svc.update_offer(self._offer.id, client_id=cid, lines=self._lines, valid_until=valid, note=self._note.text())
                self.number = self._offer.number
        except OfferError as exc:
            QMessageBox.warning(self, "Oferta", str(exc))
            return
        self.accept()


# --------------------------------------------------------------------------- zakladka

class OffersTab(QWidget):
    COLS = ["Numer", "Klient", "Data", "Ważna do", "Wartość", "Status", "Zamówienie"]

    def __init__(self, service: OfferService | None = None, printer=None, on_notify: Callable[[str], None] | None = None,
                 on_order_created: Callable[[], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._svc = service or OfferService()
        self._printer = printer
        self._notify = on_notify or (lambda _t: None)
        self._on_order = on_order_created or (lambda: None)
        self._offers = []
        self._shown = []

        self._search = QLineEdit(); self._search.setPlaceholderText("Szukaj (numer, klient…)")
        self._search.setClearButtonEnabled(True); self._search.setMaximumWidth(300)
        self._filter = QComboBox(); self._filter.addItems(FILTERS)
        self._count = QLabel(""); self._count.setObjectName("subtitle")
        self._search.textChanged.connect(self._apply_filter); self._filter.currentIndexChanged.connect(self._apply_filter)

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.verticalHeader().hide()
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.setAlternatingRowColors(True)
        hdr = self._table.horizontalHeader(); hdr.setSectionResizeMode(QHeaderView.ResizeToContents); hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.doubleClicked.connect(lambda *_: self.edit_selected())
        self._table.itemSelectionChanged.connect(self._update_buttons)
        self._table.setContextMenuPolicy(Qt.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._context_menu)

        from ui_qt.empty_state import attach
        self._empty = attach(self._table, self._empty_text)
        from ui_qt import table_toolkit
        table_toolkit.attach(self, self._table, search=self._search, filter_combo=self._filter, key="oferty")
        self._b_new = QPushButton("+  Nowa oferta"); self._b_new.setObjectName("primary"); self._b_new.clicked.connect(self.new_offer)
        self._b_edit = QPushButton("Edytuj…"); self._b_edit.clicked.connect(self.edit_selected)
        self._b_print = QPushButton("Drukuj / PDF…"); self._b_print.clicked.connect(self.print_selected)
        self._b_order = QPushButton("Zamień na zamówienie"); self._b_order.clicked.connect(self.convert_selected)
        self._more = QToolButton(); self._more.setText("⋯"); self._more.setPopupMode(QToolButton.InstantPopup)
        m = QMenu(self._more)
        m.addAction("Oznacz jako wysłaną").triggered.connect(lambda: self._set_status(SENT))
        m.addAction("Oznacz jako odrzuconą").triggered.connect(lambda: self._set_status(REJECTED))
        m.addAction("Przywróć do szkicu").triggered.connect(lambda: self._set_status(DRAFT))
        m.addSeparator()
        m.addAction("Duplikuj").triggered.connect(self.duplicate_selected)
        m.addAction("Usuń").triggered.connect(self.delete_selected)
        self._more.setMenu(m)

        top = QHBoxLayout(); top.setSpacing(8)
        for w in (self._search, self._filter, self._count):
            top.addWidget(w)
        top.addStretch(1)
        bar = QHBoxLayout(); bar.setSpacing(8)
        for w in (self._b_new, self._b_edit, self._b_print, self._b_order, self._more):
            bar.addWidget(w)
        bar.addStretch(1)
        info = QLabel("Oferta bierze ceny z cennika (indywidualne klienta, a gdy ich brak — ogólne) i nie rezerwuje towaru. "
                      "„Zamień na zamówienie” tworzy zwykłe zamówienie klienta z tymi samymi pozycjami i cenami po rabacie.")
        info.setObjectName("subtitle"); info.setWordWrap(True)
        root = QVBoxLayout(self); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(6)
        root.addLayout(top); root.addLayout(bar); root.addWidget(self._table, 1); root.addWidget(info)
        self._update_buttons()

    # ----- dane

    def refresh(self, *_) -> None:
        self._offers = self._svc.list_offers()
        self._apply_filter()

    def _apply_filter(self, *_) -> None:
        tokens = _fold(self._search.text()).split()
        mode = self._filter.currentIndex()
        want = {0: (DRAFT, SENT), 1: (DRAFT,), 2: (SENT,), 3: (ACCEPTED,), 4: (REJECTED,)}.get(mode)
        keep = self._current().id if self._current() else None
        out = [o for o in self._offers if (want is None or o.status in want)
               and all(t in _fold(f"{o.number} {o.client_name} {o.order_number}") for t in tokens)]
        self._shown = out
        self._table.setRowCount(len(out))
        for r, o in enumerate(out):
            cells = [o.number, o.client_name, o.created_at, o.valid_until or "—", fmt_currency(o.total),
                     o.status_label, o.order_number or "—"]
            for c, t in enumerate(cells):
                it = QTableWidgetItem(t)
                if c == 4:
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                if c == 5:
                    color = (POS_COLOR if o.status == ACCEPTED else MUTED_COLOR if o.status == REJECTED
                             else NEG_COLOR if o.is_expired else WARN_COLOR if o.status == SENT else None)
                    if color:
                        it.setForeground(QColor(color))
                self._table.setItem(r, c, it)
            if o.id == keep:
                self._table.selectRow(r)
        self._count.setText(f"Ofert: {len(out)}  ·  wartość: {fmt_currency(sum(o.total for o in out))}")
        self._update_buttons()

    def _current(self):
        r = self._table.currentRow()
        return self._shown[r] if 0 <= r < len(self._shown) else None

    def _empty_text(self):
        if not self._offers:
            return ("Nie masz jeszcze ofert", "Wycena z cennika, wydruk PDF i jedno kliknięcie do zamówienia klienta.", "+  Nowa oferta", self.new_offer)
        return ("Brak ofert dla tego filtra", "Zmień filtr lub wyczyść wyszukiwanie.", "Pokaż wszystkie", self._show_all)

    def _show_all(self) -> None:
        self._search.clear(); self._filter.setCurrentIndex(len(FILTERS) - 1)

    def _update_buttons(self) -> None:
        e = getattr(self, "_empty", None)
        if e:
            e.update_state()
        o = self._current()
        self._b_edit.setEnabled(bool(o) and o.status != ACCEPTED)
        self._b_print.setEnabled(bool(o))
        self._b_order.setEnabled(bool(o) and o.status in (DRAFT, SENT))
        self._more.setEnabled(bool(o))

    def _context_menu(self, pos) -> None:
        if not self._current():
            return
        m = QMenu(self)
        for text, fn in (("Edytuj…", self.edit_selected), ("Drukuj / PDF…", self.print_selected),
                         ("Zamień na zamówienie", self.convert_selected), ("Duplikuj", self.duplicate_selected)):
            m.addAction(text).triggered.connect(fn)
        m.exec(self._table.viewport().mapToGlobal(pos))

    # ----- akcje

    def new_offer(self) -> None:
        dlg = OfferDialog(self._svc, None, self)
        if dlg.exec() == QDialog.Accepted:
            self.refresh()
            self._notify(f"Zapisano ofertę {dlg.number}")

    def edit_selected(self, *_a) -> None:
        o = self._current()
        if not o:
            return
        if o.status == ACCEPTED:
            QMessageBox.information(self, "Oferta", f"Oferta jest zamieniona na zamówienie {o.order_number} — nie można jej edytować. Użyj „Duplikuj”.")
            return
        if OfferDialog(self._svc, o, self).exec() == QDialog.Accepted:
            self.refresh()

    def print_selected(self) -> None:
        o = self._current()
        if not o or self._printer is None:
            return
        lines = self._svc.list_lines(o.id)
        client = self._svc.client_info(o.client_id)
        from ui_qt.offer_print import OfferPrinter
        p = OfferPrinter(self._printer._company_getter)
        doc = p.build_document(p.offer_html, o, lines, client)
        p.deliver(self, doc, f"Oferta {o.number}", o.number.replace("/", "-") + ".pdf")
        if o.status == DRAFT and QMessageBox.question(self, "Oferta", "Oznaczyć ofertę jako wysłaną?") == QMessageBox.Yes:
            self._svc.set_status(o.id, SENT)
            self.refresh()

    def convert_selected(self) -> None:
        o = self._current()
        if not o:
            return
        if QMessageBox.question(self, "Zamień na zamówienie",
                                f"Utworzyć zamówienie klienta z oferty {o.number} ({fmt_currency(o.total)})?\n"
                                "Zamówienie dopiero po potwierdzeniu zarezerwuje towar.") != QMessageBox.Yes:
            return
        try:
            number = self._svc.convert_to_order(o.id)
        except OfferError as exc:
            QMessageBox.warning(self, "Oferta", str(exc))
            return
        self.refresh(); self._on_order()
        self._notify(f"Utworzono zamówienie {number}")

    def _set_status(self, status: str) -> None:
        o = self._current()
        if not o:
            return
        try:
            self._svc.set_status(o.id, status)
        except OfferError as exc:
            QMessageBox.warning(self, "Oferta", str(exc)); return
        self.refresh()

    def duplicate_selected(self) -> None:
        o = self._current()
        if not o:
            return
        try:
            n = self._svc.duplicate(o.id)
        except OfferError as exc:
            QMessageBox.warning(self, "Oferta", str(exc)); return
        self.refresh(); self._notify(f"Utworzono kopię: {n}")

    def delete_selected(self) -> None:
        o = self._current()
        if not o:
            return
        from ui_qt.undo_toast import show_undo
        snap = self._svc.delete_undoable(o.id)
        self.refresh()
        show_undo(self, f"Usunięto ofertę {o.number}" + (f" (zamówienie {o.order_number} bez zmian)" if o.order_number else ""),
                  snap.restore, self.refresh)
