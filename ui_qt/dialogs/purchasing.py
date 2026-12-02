from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHeaderView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QSpinBox,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ..formatters import fmt_currency, fmt_qty
from ..searchable_combo import SearchableItemCombo
from ._common import BaseDialog, _save_cancel_buttons


class PurchaseDialog(BaseDialog):
    """Dialog nowego zakupu. Przyjmuje liste pozycji magazynowych oraz
    opcjonalna liste klientow/dostawcow juz zapisanych w systemie.
    Wybor klienta z listy: auto-uzupelnia pole 'Dostawca' i zapamietuje
    client_id do pozniejszego doliczenia kosztu do karty klienta.
    Jesli klient nie jest na liscie, pole 'Dostawca' mozna wypelnic recznie."""

    _NO_CLIENT_LABEL = "— nowy dostawca (wpisz nazwę) —"

    def __init__(self, items, clients=None, parent: QWidget | None = None,
                 prefill_item=None, prefill_quantity: float | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nowy zakup")
        self.setMinimumWidth(440)
        self.result_data: dict[str, object] | None = None

        # Combo klientow/dostawcow z listy
        self.client_combo = SearchableItemCombo()
        self.client_combo.set_items(clients or [], label_fn=lambda c: c.name)
        self.client_combo.insertItem(0, self._NO_CLIENT_LABEL, None)
        self.client_combo.setCurrentIndex(0)
        self.client_combo.currentIndexChanged.connect(self._on_client_changed)

        self.supplier_edit = QLineEdit()
        self.supplier_edit.setPlaceholderText("Nazwa dostawcy")

        self.item_combo = SearchableItemCombo()
        self.item_combo.set_items(
            items,
            label_fn=lambda i: f"{i.name} - {i.item_type}",
            code_fn=lambda i: i.sku,
        )

        self.quantity_spin = QDoubleSpinBox()
        self.quantity_spin.setRange(0.001, 1_000_000)
        self.quantity_spin.setDecimals(3)
        self.quantity_spin.setValue(1)

        self.cost_spin = QDoubleSpinBox()
        self.cost_spin.setRange(0, 1_000_000_000)
        self.cost_spin.setDecimals(2)

        self.note_edit = QLineEdit()

        # Platnosc dla dostawcy: termin w dniach albo od razu oplacone
        self.due_spin = QSpinBox()
        self.due_spin.setRange(0, 365)
        self.due_spin.setValue(14)
        self.due_spin.setSuffix(" dni")
        self.paid_check = QCheckBox("Zapłacono od razu")
        self.paid_check.toggled.connect(lambda on: self.due_spin.setEnabled(not on))
        pay_row = QHBoxLayout()
        pay_row.addWidget(self.due_spin)
        pay_row.addWidget(self.paid_check)
        pay_row.addStretch(1)

        form = QFormLayout()
        form.addRow("Dostawca",            self.client_combo)
        form.addRow("Nazwa dostawcy",      self.supplier_edit)
        form.addRow("Pozycja",             self.item_combo)
        form.addRow("Ilość",               self.quantity_spin)
        form.addRow("Koszt jednostkowy",   self.cost_spin)
        form.addRow("Notatka",             self.note_edit)
        form.addRow("Termin płatności",    pay_row)
        self._form = form

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self._on_client_changed(0)
        if prefill_item is not None:
            self.item_combo.select_object(prefill_item)
            if prefill_quantity:
                self.quantity_spin.setValue(prefill_quantity)
            self.cost_spin.setFocus()      # ilosc juz podpowiedziana - zostaje podac koszt
        else:
            self.quantity_spin.setFocus()

    def _on_client_changed(self, _index: int) -> None:
        """Dostawca z listy -> pole nazwy znika (nazwa bierze sie z klienta).
        Opcja 'nowy dostawca' -> pole nazwy pojawia sie do wpisania."""
        client = self.client_combo.selected_object()
        if client is not None:
            self.supplier_edit.setText(client.name)
        else:
            self.supplier_edit.clear()
        show = client is None
        self.supplier_edit.setVisible(show)
        label = self._form.labelForField(self.supplier_edit)
        if label is not None:
            label.setVisible(show)

    def _save(self) -> None:
        item = self.item_combo.selected_object()
        if item is None:
            self.show_error("Wybierz pozycję.", self.item_combo)
            return
        client = self.client_combo.selected_object()
        supplier = self.supplier_edit.text().strip()
        if not supplier:
            self.show_error("Podaj nazwę dostawcy lub wybierz go z listy.", self.supplier_edit)
            return
        self.result_data = {
            "supplier":  supplier,
            "item_id":   item.id,
            "quantity":  self.quantity_spin.value(),
            "unit_cost": self.cost_spin.value(),
            "note":      self.note_edit.text().strip(),
            "client_id": client.id if client is not None else None,
            "due_days":  self.due_spin.value(),
            "paid_now":  self.paid_check.isChecked(),
        }
        self.accept()


class RestockDialog(BaseDialog):
    """Zamawianie brakow: lista pozycji ponizej minimum (z rezerwacjami, bez tego co juz w drodze).
    Odznacz, czego nie zamawiac; ilosc, cene i dostawce mozna poprawic w tabeli.
    Zapis tworzy po jednym zamowieniu na dostawce."""

    COL_USE, COL_ITEM, COL_STOCK, COL_QTY, COL_SUPPLIER, COL_COST = range(6)

    def __init__(self, suggestions, parent: QWidget | None = None, clients=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Zamów braki u dostawców")
        self._clients = list(clients or [])
        self._client_by_name = {c.name.strip().lower(): c for c in self._clients}
        self.setMinimumSize(860, 460)
        self.result_data: dict[str, object] | None = None
        self._suggestions = list(suggestions)
        self._busy = False

        hint = QLabel("Ilość = minimum + rezerwacje − stan − to, co już zamówiono. "
                      "Dostawcę wybierz z listy klientów (po przyjęciu dostawy zwiększy to jego koszty) "
                      "albo wpisz nazwę ręcznie. Domyślnie: ostatni dostawca pozycji.")
        hint.setObjectName("subtitle")
        hint.setWordWrap(True)

        self.table = QTableWidget(len(self._suggestions), 6)
        self.table.setHorizontalHeaderLabels(["", "Pozycja", "Stan / min.", "Zamów", "Dostawca", "Cena netto"])
        self.table.verticalHeader().setVisible(False)
        self.table.setAlternatingRowColors(True)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(self.COL_ITEM, QHeaderView.Stretch)
        for col in (self.COL_USE, self.COL_STOCK, self.COL_QTY, self.COL_COST):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(self.COL_SUPPLIER, QHeaderView.Interactive)
        self.table.setColumnWidth(self.COL_SUPPLIER, 240)
        right = int(Qt.AlignRight | Qt.AlignVCenter)
        for row, s in enumerate(self._suggestions):
            use = QTableWidgetItem()
            use.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled)
            use.setCheckState(Qt.Checked)
            name = QTableWidgetItem(f"{s.name} ({s.sku})")
            extra = f"Zarezerwowano {fmt_qty(s.reserved)}" if s.reserved else ""
            if s.on_order:
                extra += (", " if extra else "") + f"w drodze {fmt_qty(s.on_order)}"
            if extra:
                name.setToolTip(extra)
            stock = QTableWidgetItem(f"{fmt_qty(s.stock)} / {fmt_qty(s.minimum)} {s.unit}".strip())
            qty = QTableWidgetItem(fmt_qty(s.missing))
            qty.setTextAlignment(right)
            supplier = QTableWidgetItem("")
            supplier.setFlags(supplier.flags() & ~Qt.ItemIsEditable)
            cost = QTableWidgetItem(f"{s.last_cost:.2f}".replace(".", ","))
            cost.setTextAlignment(right)
            for item in (name, stock):
                item.setFlags(item.flags() & ~Qt.ItemIsEditable)
            for col, item in enumerate((use, name, stock, qty, supplier, cost)):
                self.table.setItem(row, col, item)
            self.table.setCellWidget(row, self.COL_SUPPLIER, self._make_supplier_combo(s))
        self.table.itemChanged.connect(self._update_summary)

        self._summary = QLabel("")
        self._summary.setStyleSheet("font-weight:600;")
        self._empty = QLabel("Brak pozycji do zamówienia — nic nie jest poniżej minimum.")
        self._empty.setObjectName("subtitle")
        self._empty.setAlignment(Qt.AlignCenter)
        self._empty.setVisible(not self._suggestions)

        layout = QVBoxLayout(self)
        layout.addWidget(hint)
        layout.addWidget(self.table, 1)
        layout.addWidget(self._empty)
        layout.addWidget(self._summary)
        buttons = _save_cancel_buttons(self._save, self.reject)
        buttons.button(QDialogButtonBox.Save).setText("Utwórz zamówienia")
        layout.addWidget(buttons)
        self._update_summary()

    OTHER = "__inny__"

    def _make_supplier_combo(self, suggestion) -> QComboBox:
        """Zwykla (nieedytowalna) lista: klienci jako dostawcy + pozycja „Inny dostawca…” do wpisania nazwy."""
        combo = QComboBox()
        combo.setMaxVisibleItems(15)
        combo.addItem("— wybierz dostawcę —", None)
        for client in self._clients:
            combo.addItem(client.name, client.id)
        combo.addItem("Inny dostawca (wpisz nazwę)…", self.OTHER)
        start = 0
        if suggestion.client_id is not None:
            start = next((n for n in range(combo.count()) if combo.itemData(n) == suggestion.client_id), 0)
        if start == 0 and suggestion.supplier:
            known = self._client_by_name.get(suggestion.supplier.strip().lower())
            if known:
                start = next((n for n in range(combo.count()) if combo.itemData(n) == known.id), 0)
            else:
                combo.insertItem(1, suggestion.supplier, "manual")
                start = 1
        combo.setCurrentIndex(start)
        combo.setProperty("last_index", start)
        combo.activated.connect(lambda _i, c=combo: self._on_supplier_chosen(c))
        combo.currentIndexChanged.connect(self._update_summary)
        return combo

    def _on_supplier_chosen(self, combo: QComboBox) -> None:
        if combo.currentData() != self.OTHER:
            combo.setProperty("last_index", combo.currentIndex())
            return
        text, ok = QInputDialog.getText(self, "Dostawca", "Nazwa dostawcy:")
        text = text.strip()
        if not ok or not text:
            combo.setCurrentIndex(int(combo.property("last_index") or 0))
            return
        known = self._client_by_name.get(text.lower())
        if known:
            target = next((n for n in range(combo.count()) if combo.itemData(n) == known.id), 0)
        else:
            manual = next((n for n in range(combo.count()) if combo.itemData(n) == "manual"), -1)
            if manual >= 0:
                combo.setItemText(manual, text)
                target = manual
            else:
                combo.insertItem(1, text, "manual")
                target = 1
        combo.setCurrentIndex(target)
        combo.setProperty("last_index", target)

    def _supplier_at(self, row: int) -> tuple[str, int | None]:
        """(nazwa, client_id) - client_id tylko dla klienta wybranego z listy."""
        combo = self.table.cellWidget(row, self.COL_SUPPLIER)
        data = combo.currentData()
        if isinstance(data, int):
            return combo.currentText(), data
        if data == "manual":
            return combo.currentText().strip(), None
        return "", None

    @staticmethod
    def _number(text: str) -> float:
        return float(text.replace("\u202f", "").replace("\xa0", "").replace(" ", "").replace(",", "."))

    def _rows(self):
        """Zaznaczone wiersze jako slowniki; ValueError przy blednej liczbie."""
        lines = []
        for row, s in enumerate(self._suggestions):
            if self.table.item(row, self.COL_USE).checkState() != Qt.Checked:
                continue
            supplier, client_id = self._supplier_at(row)
            lines.append({
                "item_id": s.item_id,
                "quantity": self._number(self.table.item(row, self.COL_QTY).text()),
                "unit_cost": self._number(self.table.item(row, self.COL_COST).text()),
                "supplier": supplier,
                "client_id": client_id,
            })
        return lines

    def _update_summary(self, *_args) -> None:
        try:
            lines = self._rows()
        except ValueError:
            self._summary.setText("Popraw liczby w tabeli.")
            return
        suppliers = {l["supplier"].lower() for l in lines if l["supplier"]}
        total = sum(l["quantity"] * l["unit_cost"] for l in lines)
        self._summary.setText(f"Wybrano {len(lines)} pozycji · dostawców: {len(suppliers)} · wartość: {fmt_currency(total)}")

    def _save(self) -> None:
        try:
            lines = self._rows()
        except ValueError:
            self.show_error("Wpisz poprawne liczby w kolumnach Zamów i Cena.", self.table)
            return
        if not lines:
            self.show_error("Zaznacz co najmniej jedną pozycję.", self.table)
            return
        for l in lines:
            if l["quantity"] <= 0:
                self.show_error("Ilość musi być większa od zera.", self.table)
                return
            if not l["supplier"]:
                self.show_error("Uzupełnij dostawcę dla każdej zaznaczonej pozycji.", self.table)
                return
        self.result_data = {"lines": lines}
        self.accept()
