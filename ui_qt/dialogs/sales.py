from __future__ import annotations

from PySide6.QtCore import QDate, QEvent, Qt, QTimer
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QDateEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ..formatters import fmt_currency, fmt_qty
from ..searchable_combo import SearchableItemCombo
from ._common import BaseDialog, CollapsibleSection, _save_cancel_buttons


class ClientDialog(BaseDialog):
    """Dodawanie klienta albo (gdy podano `client`) edycja istniejącego."""

    def __init__(self, parent: QWidget | None = None, client=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edytuj klienta" if client is not None else "Dodaj klienta")
        self.setMinimumWidth(380)
        self.result_data: dict[str, object] | None = None

        self.name_edit = QLineEdit()
        self.tax_id_edit = QLineEdit()
        self.email_edit = QLineEdit()
        self.phone_edit = QLineEdit()
        self.address_edit = QLineEdit()
        self.revenue_spin = QDoubleSpinBox()
        self.revenue_spin.setRange(0, 1_000_000_000)
        self.revenue_spin.setDecimals(2)
        self.costs_spin = QDoubleSpinBox()
        self.costs_spin.setRange(0, 1_000_000_000)
        self.costs_spin.setDecimals(2)

        form = QFormLayout()
        form.addRow("Nazwa", self.name_edit)
        form.addRow("NIP", self.tax_id_edit)
        form.addRow("Email", self.email_edit)
        form.addRow("Telefon", self.phone_edit)
        form.addRow("Adres", self.address_edit)

        # Dane startowe rzadko sa potrzebne - chowamy je do zwijanej sekcji.
        advanced = QWidget()
        adv_form = QFormLayout(advanced)
        adv_form.setContentsMargins(0, 0, 0, 0)
        adv_form.addRow("Przychód startowy", self.revenue_spin)
        adv_form.addRow("Koszty klienta", self.costs_spin)

        if client is not None:
            self.name_edit.setText(client.name or "")
            self.tax_id_edit.setText(client.tax_id or "")
            self.email_edit.setText(client.email or "")
            self.phone_edit.setText(client.phone or "")
            self.address_edit.setText(getattr(client, "address", "") or "")
            self.revenue_spin.setValue(float(client.revenue or 0))
            self.costs_spin.setValue(float(client.costs or 0))
        has_start_data = client is not None and (self.revenue_spin.value() or self.costs_spin.value())

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(CollapsibleSection("Zaawansowane (przychód startowy, koszty)", advanced,
                                            expanded=bool(has_start_data)))
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.name_edit.setFocus()

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self.show_error("Podaj nazwę klienta.", self.name_edit)
            return
        self.result_data = {
            "name": name,
            "tax_id": self.tax_id_edit.text().strip(),
            "email": self.email_edit.text().strip(),
            "phone": self.phone_edit.text().strip(),
            "address": self.address_edit.text().strip(),
            "revenue": self.revenue_spin.value(),
            "costs": self.costs_spin.value(),
        }
        self.accept()


class SaleDialog(BaseDialog):
    """Dialog nowej sprzedazy. Klient wybierany raz dla calej faktury.

    Pozycje dodaje sie jednym rzutem: wybierz produkt -> Enter -> wpisz ilosc
    -> Enter (albo przycisk "+ Dodaj"). Ilosc i cene w tabeli mozna poprawic
    dwuklikiem, pozycje usuwa sie przyciskiem ✕ lub klawiszem Delete.
    Caly zestaw zapisuje sie jako JEDNA faktura ze wspolnym numerem
    (patrz SalesService.record_sale). Ctrl+Enter = zapisz."""

    def __init__(self, clients, products, parent: QWidget | None = None,
                 price_service=None, order_mode: bool = False) -> None:
        super().__init__(parent)
        # order_mode: to samo okno sluzy do zamowien klienta - bez blokady stanow
        # (zamowienie moze dotyczyc towaru, ktorego jeszcze nie ma), z terminem
        # realizacji zamiast terminu platnosci.
        self._order_mode = order_mode
        self.setWindowTitle("Nowe zamówienie" if order_mode else "Nowa sprzedaż")
        self.setMinimumWidth(720)
        self.setMinimumHeight(560)
        self.result_data: dict[str, object] | None = None
        self._price_service = price_service
        self._lines: list[dict] = []  # {"product": Item, "quantity": float, "unit_price": float}
        self._price_note = ""
        self._busy = False

        self.client_combo = SearchableItemCombo()
        self.client_combo.set_items(clients, label_fn=lambda c: c.name)

        self.product_combo = SearchableItemCombo()
        self.product_combo.set_items(products, label_fn=lambda p: p.name, code_fn=lambda p: p.sku)

        self.quantity_spin = QDoubleSpinBox()
        self.quantity_spin.setRange(0.001, 1_000_000)
        self.quantity_spin.setDecimals(3)
        self.quantity_spin.setValue(1)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 1_000_000_000)
        self.price_spin.setDecimals(2)
        self.price_spin.setSuffix(" zł")

        self.add_btn = QPushButton("+  Dodaj")
        self.add_btn.setObjectName("primary")
        self.add_btn.setToolTip("Enter w polu ilości lub ceny też dodaje pozycję")
        self.add_btn.clicked.connect(self._add_line)

        client_form = QFormLayout()
        client_form.addRow("Klient", self.client_combo)

        def column(caption: str, widget: QWidget, bottom: bool = True) -> QVBoxLayout:
            box = QVBoxLayout()
            box.setSpacing(2)
            cap = QLabel(caption)
            cap.setObjectName("subtitle")
            if bottom:
                box.addStretch(1)
            box.addWidget(cap)
            box.addWidget(widget)
            return box

        entry_title = QLabel("Dodaj pozycję")
        entry_title.setStyleSheet("font-weight:700;")
        entry = QHBoxLayout()
        entry.setSpacing(8)
        entry.addLayout(column("Produkt", self.product_combo, bottom=False), 1)
        entry.addLayout(column("Ilość", self.quantity_spin))
        entry.addLayout(column("Cena netto", self.price_spin))
        add_col = QVBoxLayout()
        add_col.addStretch(1)
        add_col.addWidget(self.add_btn)
        entry.addLayout(add_col)

        self._hint = QLabel("")
        self._hint.setObjectName("subtitle")
        self._hint.setWordWrap(True)

        self.lines_table = QTableWidget(0, 5)
        self.lines_table.setHorizontalHeaderLabels(["Produkt", "Ilość", "Cena netto (zł)", "Wartość", ""])
        header = self.lines_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(4, QHeaderView.Fixed)
        self.lines_table.setColumnWidth(4, 36)
        self.lines_table.verticalHeader().setVisible(False)
        self.lines_table.setAlternatingRowColors(True)
        self.lines_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.lines_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.lines_table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
        )
        self.lines_table.setMinimumHeight(170)
        self.lines_table.itemChanged.connect(self._on_cell_edited)
        delete_sc = QShortcut(QKeySequence("Delete"), self.lines_table)
        delete_sc.setContext(Qt.WidgetShortcut)
        delete_sc.activated.connect(self._remove_selected_line)

        self._lines_hint = QLabel("Brak pozycji — wybierz produkt, wpisz ilość i naciśnij Enter.")
        self._lines_hint.setObjectName("subtitle")
        self._lines_hint.setAlignment(Qt.AlignCenter)

        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("Notatka do zamówienia (opcjonalnie)" if order_mode else "Notatka do faktury (opcjonalnie)")
        self.total_label = QLabel("")
        self.total_label.setStyleSheet("font-size:20px;font-weight:700;")
        footer = QHBoxLayout()
        footer.addWidget(self.note_edit, 1)
        footer.addSpacing(16)
        footer.addWidget(self.total_label)

        # Platnosc: termin w dniach albo od razu oplacona
        self.due_spin = QSpinBox()
        self.due_spin.setRange(0, 365)
        self.due_spin.setValue(14)
        self.due_spin.setSuffix(" dni")
        self.due_spin.setToolTip("Termin płatności liczony od dziś (0 = płatne od razu)")
        self.paid_check = QCheckBox("Zapłacono od razu")
        self.paid_check.toggled.connect(lambda on: self.due_spin.setEnabled(not on))
        payment_row = QHBoxLayout()
        payment_row.addWidget(QLabel("Termin płatności:"))
        payment_row.addWidget(self.due_spin)
        payment_row.addSpacing(12)
        payment_row.addWidget(self.paid_check)
        payment_row.addStretch(1)

        # Zamowienie: opcjonalny termin realizacji zamiast platnosci
        self.delivery_check = QCheckBox("Termin realizacji:")
        self.delivery_edit = QDateEdit(QDate.currentDate().addDays(7))
        self.delivery_edit.setCalendarPopup(True)
        self.delivery_edit.setDisplayFormat("dd.MM.yyyy")
        self.delivery_edit.setEnabled(False)
        self.delivery_check.toggled.connect(self.delivery_edit.setEnabled)
        delivery_row = QHBoxLayout()
        delivery_row.addWidget(self.delivery_check)
        delivery_row.addWidget(self.delivery_edit)
        delivery_row.addStretch(1)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(client_form)
        layout.addWidget(entry_title)
        layout.addLayout(entry)
        layout.addWidget(self._hint)
        layout.addWidget(self.lines_table, 1)
        layout.addWidget(self._lines_hint)
        layout.addLayout(footer)
        layout.addLayout(delivery_row if order_mode else payment_row)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

        self.client_combo.currentIndexChanged.connect(self._autofill_price)
        self.product_combo.currentIndexChanged.connect(self._autofill_price)
        self.quantity_spin.valueChanged.connect(self._update_hint)

        # Enter: w wyszukiwarce produktu -> przejdz do ilosci; w ilosci/cenie -> dodaj pozycje
        self._product_search = getattr(self.product_combo, "_search_edit", None)
        for widget in (self._product_search, self.quantity_spin.lineEdit(), self.price_spin.lineEdit()):
            if widget is not None:
                widget.installEventFilter(self)

        self._autofill_price()
        self._refresh_lines_table()
        self._focus_product()

    # ------------------------------------------------------------------
    # Obsluga klawiatury
    # ------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        if (event.type() == QEvent.KeyPress
                and event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and not (event.modifiers() & Qt.ControlModifier)):
            if obj is self._product_search:
                self.quantity_spin.setFocus()
                self.quantity_spin.selectAll()
                return True
            if obj is self.quantity_spin.lineEdit() or obj is self.price_spin.lineEdit():
                self._add_line()
                return True
        return super().eventFilter(obj, event)

    def _focus_product(self) -> None:
        if self._product_search is not None:
            self._product_search.setFocus()
            self._product_search.selectAll()

    # ------------------------------------------------------------------
    # Cena i podpowiedzi
    # ------------------------------------------------------------------

    def _autofill_price(self, *_args) -> None:
        self._price_note = ""
        product = self.product_combo.selected_object()
        if product is not None and self._price_service is not None:
            client = self.client_combo.selected_object()
            c_id = client.id if client else None
            general = self._price_service.get_price(product.id)
            price = self._price_service.get_price(product.id, c_id)
            if price is not None:
                self.price_spin.setValue(price)
                if c_id and price != general:
                    self._price_note = "Cena indywidualna z cennika"
                else:
                    self._price_note = "Cena ogólna z cennika"
            else:
                self._price_note = "Brak ceny w cenniku — wpisz ręcznie"
        self._update_hint()

    @staticmethod
    def _is_service(product) -> bool:
        """Usluga nie ma stanu magazynowego - nie sprawdzamy dostepnosci."""
        return getattr(product, "item_type", "") == "usluga"

    def _already_added(self, product, skip=None) -> float:
        return sum(
            l["quantity"] for l in self._lines
            if l is not skip and l["product"].id == product.id
        )

    def _update_hint(self, *_args) -> None:
        product = self.product_combo.selected_object()
        parts: list[str] = []
        too_much = False
        if product is not None and self._is_service(product):
            parts.append("Usługa — bez stanu magazynowego")
        elif product is not None:
            available = product.stock_quantity - self._already_added(product)
            text = f"Dostępne: {fmt_qty(available)} {product.unit}"
            if self.quantity_spin.value() > available + 1e-9:
                text += "  —  brak na stanie (zamówienie zarezerwuje)" if self._order_mode else "  —  za mało na stanie"
                too_much = not self._order_mode
            parts.append(text)
        if self._price_note:
            parts.append(self._price_note)
        self._hint.setText("   ·   ".join(parts))
        self._hint.setStyleSheet("color:#dc2626;" if too_much else "")

    # ------------------------------------------------------------------
    # Pozycje faktury
    # ------------------------------------------------------------------

    @staticmethod
    def _parse_number(text: str) -> float:
        cleaned = text.replace("\u202f", "").replace("\xa0", "").replace(" ", "").replace(",", ".")
        return float(cleaned)

    def _add_line(self) -> None:
        product = self.product_combo.selected_object()
        if product is None:
            self.show_error("Wybierz produkt.", self.product_combo)
            return

        quantity = self.quantity_spin.value()
        unit_price = self.price_spin.value()

        # Suma pozycji tego samego produktu na tej fakturze - zeby nie przekroczyc
        # stanu magazynowego lacznie, nie tylko pojedynczo.
        already = self._already_added(product)
        if not self._order_mode and not self._is_service(product) and product.stock_quantity < already + quantity:
            self.show_error(
                f"Na fakturze jest już {fmt_qty(already)} {product.unit} tego produktu, "
                f"a na stanie dostępne jest tylko {fmt_qty(product.stock_quantity)}.",
                self.quantity_spin,
            )
            return

        self.clear_error()
        self._lines.append({"product": product, "quantity": quantity, "unit_price": unit_price})
        self._refresh_lines_table()
        self.quantity_spin.setValue(1)
        self._focus_product()

    def _remove_line(self, line: dict) -> None:
        for i, existing in enumerate(self._lines):
            if existing is line:
                del self._lines[i]
                break
        self._refresh_lines_table()

    def _remove_selected_line(self) -> None:
        row = self.lines_table.currentRow()
        if row < 0 or row >= len(self._lines):
            return
        del self._lines[row]
        self._refresh_lines_table()

    def _on_cell_edited(self, item: QTableWidgetItem) -> None:
        if self._busy:
            return
        row, col = item.row(), item.column()
        if col not in (1, 2) or not (0 <= row < len(self._lines)):
            return
        line = self._lines[row]
        try:
            number = self._parse_number(item.text())
        except ValueError:
            self.show_error("Wpisz poprawną liczbę.", self.lines_table)
            QTimer.singleShot(0, self._refresh_lines_table)
            return

        if col == 1:
            if number <= 0:
                self.show_error("Ilość musi być większa od zera.", self.lines_table)
                QTimer.singleShot(0, self._refresh_lines_table)
                return
            product = line["product"]
            if (not self._order_mode and not self._is_service(product)
                    and product.stock_quantity < self._already_added(product, skip=line) + number):
                self.show_error(
                    f"Za mało towaru: dostępne jest tylko {fmt_qty(product.stock_quantity)} {product.unit}.",
                    self.lines_table,
                )
                QTimer.singleShot(0, self._refresh_lines_table)
                return
            line["quantity"] = number
        else:
            if number < 0:
                self.show_error("Cena nie może być ujemna.", self.lines_table)
                QTimer.singleShot(0, self._refresh_lines_table)
                return
            line["unit_price"] = number
        self.clear_error()
        QTimer.singleShot(0, self._refresh_lines_table)

    def _refresh_lines_table(self) -> None:
        self._busy = True
        table = self.lines_table
        table.setRowCount(len(self._lines))
        total = 0.0
        right = int(Qt.AlignRight | Qt.AlignVCenter)
        for row, line in enumerate(self._lines):
            product = line["product"]
            value = line["quantity"] * line["unit_price"]
            total += value

            name = QTableWidgetItem(f"{product.name} ({product.unit})" if product.unit else product.name)
            name.setFlags(name.flags() & ~Qt.ItemIsEditable)
            qty = QTableWidgetItem(fmt_qty(line["quantity"]))
            qty.setTextAlignment(right)
            price = QTableWidgetItem(f"{line['unit_price']:.2f}".replace(".", ","))
            price.setTextAlignment(right)
            val = QTableWidgetItem(fmt_currency(value))
            val.setTextAlignment(right)
            val.setFlags(val.flags() & ~Qt.ItemIsEditable)
            for col, cell in enumerate((name, qty, price, val)):
                table.setItem(row, col, cell)

            remove_btn = QPushButton("✕")
            remove_btn.setFlat(True)
            remove_btn.setCursor(Qt.PointingHandCursor)
            remove_btn.setToolTip("Usuń pozycję")
            remove_btn.clicked.connect(
                lambda _=False, l=line: QTimer.singleShot(0, lambda: self._remove_line(l))
            )
            table.setCellWidget(row, 4, remove_btn)
        self._busy = False
        self.total_label.setText(f"Razem: {fmt_currency(total)}")
        self._lines_hint.setVisible(not self._lines)
        self._update_hint()

    # ------------------------------------------------------------------

    def _save(self) -> None:
        client = self.client_combo.selected_object()
        if client is None:
            self.show_error("Wybierz klienta.", self.client_combo)
            return
        if not self._lines:
            self.show_error("Dodaj co najmniej jedną pozycję do faktury.", self.product_combo)
            return
        self.result_data = {
            "client_id": client.id,
            "lines": [
                {
                    "product_id": line["product"].id,
                    "quantity": line["quantity"],
                    "unit_price": line["unit_price"],
                }
                for line in self._lines
            ],
            "note": self.note_edit.text().strip(),
        }
        if self._order_mode:
            self.result_data["due_date"] = (
                self.delivery_edit.date().toString("yyyy-MM-dd") if self.delivery_check.isChecked() else "")
        else:
            self.result_data["due_days"] = self.due_spin.value()
            self.result_data["paid_now"] = self.paid_check.isChecked()
        self.accept()


class PaymentDialog(BaseDialog):
    """Wplata do faktury (calosc albo czesc). Domyslnie podpowiada pozostale saldo."""

    def __init__(self, invoice_number: str, balance: float, parent: QWidget | None = None,
                 title: str = "Wpłata do faktury") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{title} {invoice_number}")
        self.setMinimumWidth(360)
        self.result_data: dict[str, object] | None = None
        self._balance = balance

        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0.01, 1_000_000_000)
        self.amount_spin.setDecimals(2)
        self.amount_spin.setSuffix(" zł")
        self.amount_spin.setValue(max(balance, 0.01))
        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        self.note_edit = QLineEdit()
        self.note_edit.setPlaceholderText("np. przelew, gotówka (opcjonalnie)")

        form = QFormLayout()
        form.addRow("Pozostało do zapłaty", QLabel(fmt_currency(balance)))
        form.addRow("Kwota wpłaty", self.amount_spin)
        form.addRow("Data wpłaty", self.date_edit)
        form.addRow("Notatka", self.note_edit)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.amount_spin.setFocus()
        self.amount_spin.selectAll()

    def _save(self) -> None:
        amount = self.amount_spin.value()
        if amount > self._balance + 0.005:
            self.show_error(f"Wpłata nie może przekraczać salda ({fmt_currency(self._balance)}).", self.amount_spin)
            return
        self.result_data = {
            "amount": amount,
            "paid_at": self.date_edit.date().toString("yyyy-MM-dd"),
            "note": self.note_edit.text().strip(),
        }
        self.accept()


class RealizeOrderDialog(BaseDialog):
    """Realizacja zamowienia: wystawia fakture - wybierz termin platnosci albo oplacenie od razu."""

    def __init__(self, order_number: str, total: float, parent: QWidget | None = None, *,
                 title: str = "Realizacja zamówienia", hint: str | None = None,
                 button: str = "Wystaw fakturę", value_label: str = "Wartość faktury") -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{title} {order_number}")
        self.setMinimumWidth(380)
        self.result_data: dict[str, object] | None = None
        self.due_spin = QSpinBox()
        self.due_spin.setRange(0, 365)
        self.due_spin.setValue(14)
        self.due_spin.setSuffix(" dni")
        self.paid_check = QCheckBox("Zapłacono od razu")
        self.paid_check.toggled.connect(lambda on: self.due_spin.setEnabled(not on))
        hint = QLabel(hint or "Zostanie wystawiona faktura, zdjęty stan magazynowy i policzona należność.")
        hint.setObjectName("subtitle")
        hint.setWordWrap(True)
        form = QFormLayout()
        form.addRow(value_label, QLabel(fmt_currency(total)))
        form.addRow("Termin płatności", self.due_spin)
        form.addRow("", self.paid_check)
        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addLayout(form)
        buttons = _save_cancel_buttons(self._save, self.reject)
        buttons.button(QDialogButtonBox.Save).setText(button)
        layout.addWidget(buttons)

    def _save(self) -> None:
        self.result_data = {"due_days": self.due_spin.value(), "paid_now": self.paid_check.isChecked()}
        self.accept()


class DueDateDialog(BaseDialog):
    """Zmiana terminu platnosci faktury."""

    def __init__(self, invoice_number: str, due_date: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Termin płatności {invoice_number}")
        self.setMinimumWidth(320)
        self.result_data: dict[str, object] | None = None
        self.date_edit = QDateEdit(QDate.fromString(due_date, "yyyy-MM-dd"))
        if not self.date_edit.date().isValid():
            self.date_edit.setDate(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        form = QFormLayout()
        form.addRow("Termin płatności", self.date_edit)
        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

    def _save(self) -> None:
        self.result_data = {"due_date": self.date_edit.date().toString("yyyy-MM-dd")}
        self.accept()

# ---------------------------------------------------------------------------
# Dialog cennika
# ---------------------------------------------------------------------------

class PriceDialog(BaseDialog):
    """Dodawanie / edycja ceny w cenniku.
    Jesli client=None -> cena ogolna dla wszystkich klientow.
    Jesli client wybrano -> cena indywidualna."""

    def __init__(self, products, clients, parent=None,
                 preselect_product=None, preselect_client=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ustaw cenę")
        self.setMinimumWidth(400)
        self.result_data: dict | None = None

        self.product_combo = SearchableItemCombo()
        self.product_combo.set_items(products, label_fn=lambda p: p.name, code_fn=lambda p: p.sku)

        self.client_combo = SearchableItemCombo()
        self.client_combo.set_items(clients, label_fn=lambda c: c.name)
        self.client_combo.insertItem(0, "— ogolny (dla wszystkich) —", None)
        self.client_combo.setCurrentIndex(0)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 1_000_000_000)
        self.price_spin.setDecimals(2)
        self.price_spin.setSuffix(" zł")

        # Preselect
        if preselect_product:
            match = next((p for p in products if p.id == preselect_product.id), None)
            if match is not None:
                self.product_combo.select_object(match)
        if preselect_client:
            match = next((c for c in clients if c.id == preselect_client.id), None)
            if match is not None:
                self.client_combo.select_object(match)

        form = QFormLayout()
        form.addRow("Produkt",  self.product_combo)
        form.addRow("Klient",   self.client_combo)
        form.addRow("Cena netto", self.price_spin)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.price_spin.setFocus()

    def _save(self) -> None:
        product = self.product_combo.selected_object()
        client  = self.client_combo.selected_object()  # None = ogolna
        if product is None:
            self.show_error("Wybierz produkt.", self.product_combo)
            return
        self.result_data = {
            "product_id": product.id,
            "client_id":  client.id if client else None,
            "unit_price": self.price_spin.value(),
        }
        self.accept()


# ---------------------------------------------------------------------------
# Dialog ksiazki adresowej
# ---------------------------------------------------------------------------

class ContactDialog(BaseDialog):
    """Dialog dodawania i edycji kontaktu. Tryb edycji: podaj obiekt Contact
    jako `contact` - pola zostana wypelnione jego danymi."""

    def __init__(self, contact=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edytuj kontakt" if contact else "Nowy kontakt")
        self.setMinimumWidth(400)
        self.result_data: dict[str, object] | None = None

        self.first_name_edit = QLineEdit(contact.first_name if contact else "")
        self.last_name_edit  = QLineEdit(contact.last_name  if contact else "")
        self.company_edit    = QLineEdit(contact.company    if contact else "")
        self.phone_edit      = QLineEdit(contact.phone      if contact else "")
        self.email_edit      = QLineEdit(contact.email      if contact else "")
        self.address_edit    = QLineEdit(contact.address    if contact else "")
        self.note_edit       = QLineEdit(contact.note       if contact else "")

        form = QFormLayout()
        form.addRow("Imię",         self.first_name_edit)
        form.addRow("Nazwisko",     self.last_name_edit)
        form.addRow("Firma",        self.company_edit)
        form.addRow("Telefon",      self.phone_edit)
        form.addRow("Email",        self.email_edit)
        form.addRow("Adres",        self.address_edit)
        form.addRow("Notatka",      self.note_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.first_name_edit.setFocus()

    def _save(self) -> None:
        first = self.first_name_edit.text().strip()
        last  = self.last_name_edit.text().strip()
        company = self.company_edit.text().strip()
        if not first and not last and not company:
            self.show_error("Podaj imię i nazwisko lub nazwę firmy.", self.first_name_edit)
            return
        self.result_data = {
            "first_name": first,
            "last_name":  last,
            "company":    company,
            "phone":      self.phone_edit.text().strip(),
            "email":      self.email_edit.text().strip(),
            "address":    self.address_edit.text().strip(),
            "note":       self.note_edit.text().strip(),
        }
        self.accept()
