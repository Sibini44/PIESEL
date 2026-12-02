from __future__ import annotations

from PySide6.QtCore import QDate, QSortFilterProxyModel, QTimer, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSplitter,
    QVBoxLayout,
    QWidget,
)

from mini_erp.receipt_service import ReceiptError, ReceiptService
from ui_qt.dialogs import BaseDialog, ask_yes_no, _save_cancel_buttons as save_cancel_buttons
from ui_qt.formatters import fmt_qty
from ui_qt.models import Column, ListTableModel
from ui_qt.searchable_combo import SearchableItemCombo
from ui_qt.tab_helpers import (
    POS_COLOR,
    WARN_COLOR,
    ColoredListTableModel,
    add_button,
    add_more_menu,
    has_selection,
    selected_object,
)
from ui_qt.table_view import PieselTableView


# ---------------------------------------------------------------------------
# Dialogi
# ---------------------------------------------------------------------------

class ReceiptHeaderDialog(BaseDialog):
    """Tworzenie / edycja nagłówka dokumentu PZ.

    Dostawca w PZ to w bazie zawsze wolny tekst (external_receipts.supplier).
    Lista klientów jest tylko skrótem: po wybraniu klienta pole z nazwą znika,
    a po wybraniu „nowy / inny dostawca” można wpisać dowolną nazwę."""

    _NO_CLIENT_LABEL = "— nowy / inny dostawca (wpisz nazwę) —"

    def __init__(self, receipt=None, clients=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edytuj PZ" if receipt else "Nowy dokument PZ")
        self.setMinimumWidth(400)
        self.result_data = None
        self._had_client = False

        self.doc_edit = QLineEdit(receipt.doc_number if receipt else "")
        self.doc_edit.setPlaceholderText("Puste = numer nadany automatycznie (PZ/RRRR/N)")

        self.client_combo = SearchableItemCombo()
        self.client_combo.set_items(clients or [], label_fn=lambda c: c.name)
        self.client_combo.insertItem(0, self._NO_CLIENT_LABEL, None)
        self.client_combo.setCurrentIndex(0)

        self.supplier_edit = QLineEdit(receipt.supplier if receipt else "")
        self.supplier_edit.setPlaceholderText("Nazwa dostawcy")

        # Edycja istniejącego PZ: dopasuj dostawcę do klienta o tej samej nazwie
        # (czysto dla wygody - zapisuje się i tak sam tekst).
        if receipt and receipt.supplier:
            match = next((c for c in (clients or []) if c.name == receipt.supplier), None)
            if match is not None:
                self.client_combo.select_object(match)

        self.date_edit = QDateEdit()
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")
        if receipt and receipt.date:
            try:
                from datetime import date as dt
                d = dt.fromisoformat(receipt.date)
                self.date_edit.setDate(QDate(d.year, d.month, d.day))
            except Exception:
                self.date_edit.setDate(QDate.currentDate())
        else:
            self.date_edit.setDate(QDate.currentDate())
        self.note_edit = QLineEdit(receipt.note if receipt else "")

        form = QFormLayout()
        form.addRow("Nr dokumentu", self.doc_edit)
        form.addRow("Dostawca",     self.client_combo)
        form.addRow("Nazwa dostawcy", self.supplier_edit)
        form.addRow("Data",         self.date_edit)
        form.addRow("Notatka",      self.note_edit)
        self._form = form

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(save_cancel_buttons(self._save, self.reject))

        self.client_combo.currentIndexChanged.connect(self._on_client_changed)
        self._on_client_changed()
        self.supplier_edit.setFocus()

    def _on_client_changed(self, *_args) -> None:
        client = self.client_combo.selected_object()
        if client is not None:
            self.supplier_edit.setText(client.name)
        elif self._had_client:
            self.supplier_edit.clear()   # wrócono do „nowy dostawca” - zacznij od czystego pola
        self._had_client = client is not None
        show = client is None
        self.supplier_edit.setVisible(show)
        label = self._form.labelForField(self.supplier_edit)
        if label is not None:
            label.setVisible(show)

    def _save(self):
        self.result_data = dict(
            doc_number=self.doc_edit.text().strip(),
            supplier=self.supplier_edit.text().strip(),
            date=self.date_edit.date().toString("yyyy-MM-dd"),
            note=self.note_edit.text().strip(),
        )
        self.accept()


class ReceiptLineDialog(BaseDialog):
    """Dodawanie / edycja pozycji do dokumentu PZ."""

    def __init__(self, items, line=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edytuj pozycję" if line else "Dodaj pozycję")
        self.setMinimumWidth(420)
        self.result_data = None

        self.item_combo = SearchableItemCombo()
        self.item_combo.set_items(
            items,
            label_fn=lambda it: f"{it.name} — stan: {fmt_qty(it.stock_quantity)} {it.unit}",
            code_fn=lambda it: it.sku,
        )
        if line:
            match = next((it for it in items if it.id == line.item_id), None)
            if match is not None:
                self.item_combo.select_object(match)

        self.qty_spin = QDoubleSpinBox()
        self.qty_spin.setRange(0.001, 1_000_000)
        self.qty_spin.setDecimals(3)
        self.qty_spin.setValue(line.quantity if line else 1.0)
        self.item_combo.currentIndexChanged.connect(self._on_item_changed)

        self.note_edit = QLineEdit(line.note if line else "")

        form = QFormLayout()
        form.addRow("Pozycja magazynowa", self.item_combo)
        form.addRow("Ilość",              self.qty_spin)
        form.addRow("Notatka",            self.note_edit)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(save_cancel_buttons(self._save, self.reject))
        self._on_item_changed()
        self.qty_spin.setFocus()
        self.qty_spin.selectAll()

    def _on_item_changed(self, *_args) -> None:
        it = self.item_combo.selected_object()
        self.qty_spin.setSuffix(f" {it.unit}" if it is not None and getattr(it, "unit", "") else "")

    def _save(self):
        it = self.item_combo.selected_object()
        if not it:
            self.show_error("Wybierz pozycję magazynową.", self.item_combo)
            return
        self.result_data = dict(
            item_id=it.id,
            quantity=self.qty_spin.value(),
            note=self.note_edit.text().strip(),
        )
        self.accept()


# ---------------------------------------------------------------------------
# Kolumny
# ---------------------------------------------------------------------------

RECEIPT_COLS = [
    Column("Nr dok.",    lambda r: r.doc_number),
    Column("Dostawca",   lambda r: r.supplier),
    Column("Data",       lambda r: r.date),
    Column("Status",     lambda r: r.status_label),
    Column("Notatka",    lambda r: r.note),
]

LINE_COLS = [
    Column("Pozycja",  lambda l: l.item_name),
    Column("Jedn.",    lambda l: l.item_unit),
    Column("Ilość",    lambda l: fmt_qty(l.quantity)),
    Column("Notatka",  lambda l: l.note),
]


def _receipt_color(receipt, col: int):
    """Status: zatwierdzone = zielony, robocze = bursztynowy."""
    if col != 3:
        return None
    if receipt.status == "zatwierdzone":
        return POS_COLOR
    if receipt.status == "robocze":
        return WARN_COLOR
    return None


# ---------------------------------------------------------------------------
# Główny widget zakładki
# ---------------------------------------------------------------------------

class ReceiptsTab(QWidget):
    """Zakładka Przyjęcia zewnętrzne — dokumenty PZ.

    Lewy panel: lista dokumentów PZ (robocze i zatwierdzone) z wyszukiwarką.
    Prawy panel: pozycje wybranego dokumentu.

    Zatwierdzenie PZ: podnosi stany magazynowe pozycji głównego magazynu.
    Cofnięcie: odejmuje stany (tylko jeśli nie były już zużyte do produkcji).
    """

    def __init__(self, items_getter, clients_getter=None, on_stock_changed=None, parent=None):
        """items_getter: callable() -> list[Item] z głównego magazynu.
        clients_getter: callable() -> list[Client] (do podpowiedzi dostawcy
        w nagłówku PZ) - opcjonalne, jeśli nie podano, lista klientów będzie pusta.
        on_stock_changed: callable() wołane po każdym zatwierdzeniu/cofnięciu
        PZ (czyli po każdej zmianie stock_quantity w bazie) - podepnij tu
        odświeżenie modelu Magazynu w głównym oknie, inaczej zmiana będzie
        widoczna dopiero po restarcie appki (ReceiptsTab.refresh() odświeża
        tylko własne modele PZ, nie wie nic o istnieniu zakładki Magazyn)."""
        super().__init__(parent)
        self._svc = ReceiptService()
        self._items_getter = items_getter
        self._clients_getter = clients_getter or (lambda: [])
        self._on_stock_changed = on_stock_changed or (lambda: None)
        self._selected_receipt_id: int | None = None
        self._lines: list = []
        self._build()
        self.refresh()

    # ------------------------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        splitter = QSplitter(Qt.Horizontal)
        root.addWidget(splitter)

        # --- Lewa strona: lista PZ ---
        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 4, 0)

        left_bar = QHBoxLayout()
        add_button(left_bar, "Nowy PZ", self._new_receipt, primary=True, plus=True)
        self._edit_receipt_btn = add_button(left_bar, "Edytuj", self._edit_receipt)
        _, receipt_actions = add_more_menu(left_bar, [("🗑  Usuń zaznaczony PZ", self._del_receipt)])
        self._del_receipt_action = receipt_actions[0]
        left_bar.addStretch(1)
        left_lay.addLayout(left_bar)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj PZ (numer, dostawca…)")
        self._search.setClearButtonEnabled(True)
        left_lay.addWidget(self._search)

        self._receipts_model = ColoredListTableModel(RECEIPT_COLS, _receipt_color)
        self._receipts_table = self._make_table(
            self._receipts_model,
            empty_text="Brak dokumentów PZ — utwórz nowy",
            on_edit=self._edit_receipt, on_delete=self._del_receipt,
        )
        proxy = self._receipts_table.model()
        proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        proxy.setFilterKeyColumn(-1)
        self._search.textChanged.connect(proxy.setFilterFixedString)
        self._receipts_table.selectionModel().currentRowChanged.connect(
            self._on_receipt_selected
        )
        left_lay.addWidget(self._receipts_table)

        splitter.addWidget(left)

        # --- Prawa strona: pozycje wybranego PZ ---
        right = QWidget()
        right_lay = QVBoxLayout(right)
        right_lay.setContentsMargins(4, 0, 0, 0)

        self._receipt_header_label = QLabel("— wybierz dokument PZ z listy —")
        self._receipt_header_label.setObjectName("subtitle")
        right_lay.addWidget(self._receipt_header_label)

        right_bar = QHBoxLayout()
        self._add_line_btn  = add_button(right_bar, "Dodaj pozycję", self._add_line, plus=True)
        self._edit_line_btn = add_button(right_bar, "Edytuj pozycję", self._edit_line)
        _, line_actions = add_more_menu(right_bar, [("🗑  Usuń zaznaczoną pozycję", self._del_line)])
        self._del_line_action = line_actions[0]
        right_bar.addStretch(1)
        self._confirm_btn   = add_button(right_bar, "Zatwierdź PZ", self._confirm_receipt, primary=True)
        self._unconfirm_btn = add_button(right_bar, "Cofnij zatwierdzenie", self._unconfirm_receipt)
        right_lay.addLayout(right_bar)

        self._lines_model = ListTableModel(LINE_COLS)
        self._lines_table = self._make_table(
            self._lines_model,
            empty_text="Brak pozycji — dodaj materiały lub produkty do przyjęcia",
            on_edit=self._edit_line, on_delete=self._del_line,
        )
        self._lines_table.selectionModel().selectionChanged.connect(
            lambda *_: self._sync_line_buttons()
        )
        right_lay.addWidget(self._lines_table)

        self._lines_summary = QLabel("")
        self._lines_summary.setObjectName("subtitle")
        right_lay.addWidget(self._lines_summary)

        splitter.addWidget(right)
        splitter.setSizes([400, 600])

        self._set_buttons_state(receipt=None)

    # ------------------------------------------------------------------
    def _make_table(self, model, empty_text="Brak danych", on_edit=None, on_delete=None):
        proxy = QSortFilterProxyModel(self)
        proxy.setSourceModel(model)
        t = PieselTableView(empty_text=empty_text, on_edit_request=on_edit,
                            on_delete_request=on_delete)
        t.setModel(proxy)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        return t

    def _selected_receipt(self):
        return selected_object(self._receipts_table)

    def _selected_line(self):
        return selected_object(self._lines_table)

    def _set_buttons_state(self, receipt):
        has = receipt is not None
        self._current_receipt = receipt
        self._is_draft = has and receipt.status == "robocze"
        is_confirmed = has and receipt.status == "zatwierdzone"

        self._edit_receipt_btn.setEnabled(self._is_draft)
        self._del_receipt_action.setEnabled(has)
        self._add_line_btn.setEnabled(self._is_draft)
        self._confirm_btn.setEnabled(self._is_draft)
        self._unconfirm_btn.setEnabled(is_confirmed)
        self._sync_line_buttons()

    def _sync_line_buttons(self) -> None:
        """Edycja/usuwanie pozycji tylko dla PZ roboczego i zaznaczonej pozycji."""
        enabled = bool(getattr(self, "_is_draft", False)) and has_selection(self._lines_table)
        self._edit_line_btn.setEnabled(enabled)
        self._del_line_action.setEnabled(enabled)

    # ------------------------------------------------------------------
    def refresh(self, *_):
        receipts = self._svc.list_receipts()
        self._receipts_model.set_rows(receipts)
        # Odśwież pozycje i przyciski, jeśli jakiś PZ jest zaznaczony
        if self._selected_receipt_id is not None:
            current = next((r for r in receipts if r.id == self._selected_receipt_id), None)
            if current is None:
                self._selected_receipt_id = None
                self._lines_model.set_rows([])
                self._receipt_header_label.setText("— wybierz dokument PZ z listy —")
                self._set_buttons_state(None)
            else:
                self._load_lines(self._selected_receipt_id)
                self._show_header(current)
                self._set_buttons_state(current)

    def _show_header(self, receipt) -> None:
        self._receipt_header_label.setText(
            f"{receipt.doc_number}  |  {receipt.supplier or '(brak dostawcy)'}  "
            f"|  {receipt.date}  |  {receipt.status_label}"
        )

    def _on_receipt_selected(self, current, _prev):
        if not current.isValid():
            self._selected_receipt_id = None
            self._lines_model.set_rows([])
            self._receipt_header_label.setText("— wybierz dokument PZ z listy —")
            self._set_buttons_state(None)
            return
        proxy = self._receipts_table.model()
        receipt = proxy.sourceModel().row_object(proxy.mapToSource(current).row())
        self._selected_receipt_id = receipt.id
        self._load_lines(receipt.id)
        self._show_header(receipt)
        self._set_buttons_state(receipt)

    def _load_lines(self, receipt_id: int):
        self._lines = self._svc.list_lines(receipt_id)
        self._lines_model.set_rows(self._lines)
        self._update_summary()
        self._sync_line_buttons()

    def _update_summary(self) -> None:
        total = sum(l.quantity for l in self._lines)
        self._lines_summary.setText(
            f"Pozycji: {len(self._lines)}  |  Łączna ilość: {fmt_qty(total)}"
        )

    def _flash(self, text: str, ms: int = 6000) -> None:
        """Krótki komunikat pod tabelą pozycji (zamiast okienka z OK)."""
        self._lines_summary.setText(text)
        QTimer.singleShot(ms, self._update_summary)

    # ------------------------------------------------------------------
    # Akcje — dokumenty
    # ------------------------------------------------------------------

    def _new_receipt(self):
        dlg = ReceiptHeaderDialog(clients=self._clients_getter(), parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            new_id = self._svc.create_receipt(**dlg.result_data)
            self._search.clear()   # nowy PZ musi byc widoczny na liscie
            self.refresh()
            self._select_receipt_by_id(new_id)
        except ReceiptError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _edit_receipt(self):
        r = self._selected_receipt()
        if not r or r.status == "zatwierdzone":
            return   # przycisk jest wtedy nieaktywny; chroni też dwuklik/Enter w tabeli
        dlg = ReceiptHeaderDialog(receipt=r, clients=self._clients_getter(), parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.update_receipt(r.id, **dlg.result_data)
            self.refresh()
        except ReceiptError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_receipt(self):
        r = self._selected_receipt()
        if not r:
            return
        if ask_yes_no(
            self, "Potwierdź usunięcie",
            f"Usunąć dokument {r.doc_number} ({r.supplier})?\n"
            f"Wszystkie pozycje zostaną usunięte."
        ) != QMessageBox.Yes:
            return
        try:
            self._svc.delete_receipt(r.id)
            self._selected_receipt_id = None
            self._lines_model.set_rows([])
            self.refresh()
        except ReceiptError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _confirm_receipt(self):
        r = self._selected_receipt()
        if not r:
            return
        if ask_yes_no(
            self, "Zatwierdzenie PZ",
            f"Zatwierdzić {r.doc_number}?\n"
            f"Ilości z dokumentu zostaną dodane do stanów magazynowych.",
            yes_text="Zatwierdź", no_text="Anuluj",
        ) != QMessageBox.Yes:
            return
        try:
            self._svc.confirm_receipt(r.id)
            self.refresh()
            self._on_stock_changed()
            self._flash(f"✓ {r.doc_number} zatwierdzony — stany magazynowe zaktualizowane.")
        except ReceiptError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _unconfirm_receipt(self):
        r = self._selected_receipt()
        if not r:
            return
        if ask_yes_no(
            self, "Cofnij zatwierdzenie",
            f"Cofnąć zatwierdzenie {r.doc_number}?\n"
            f"Ilości zostaną odjęte z magazynu.",
            yes_text="Cofnij zatwierdzenie", no_text="Anuluj",
        ) != QMessageBox.Yes:
            return
        try:
            self._svc.unconfirm_receipt(r.id)
            self.refresh()
            self._on_stock_changed()
            self._flash(f"↩ Zatwierdzenie {r.doc_number} cofnięte — stany magazynowe zaktualizowane.")
        except ReceiptError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    # ------------------------------------------------------------------
    # Akcje — pozycje
    # ------------------------------------------------------------------

    def _add_line(self):
        if self._selected_receipt_id is None or not self._is_draft:
            return
        items = self._items_getter()
        if not items:
            QMessageBox.information(self, "Brak pozycji",
                                    "Dodaj najpierw pozycje do głównego magazynu.")
            return
        dlg = ReceiptLineDialog(items, parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.add_line(
                receipt_id=self._selected_receipt_id,
                **dlg.result_data
            )
            self._load_lines(self._selected_receipt_id)
        except ReceiptError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _edit_line(self):
        line = self._selected_line()
        if not line or not self._is_draft:
            return   # zatwierdzonego PZ nie edytujemy (dotyczy tez dwuklika w tabeli)
        items = self._items_getter()
        dlg = ReceiptLineDialog(items, line=line, parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.update_line(
                line.id,
                quantity=dlg.result_data["quantity"],
                note=dlg.result_data["note"],
            )
            self._load_lines(self._selected_receipt_id)
        except ReceiptError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_line(self):
        line = self._selected_line()
        if not line or not self._is_draft:
            return
        if ask_yes_no(
            self, "Potwierdź", f"Usunąć pozycję „{line.item_name}”?"
        ) != QMessageBox.Yes:
            return
        try:
            self._svc.delete_line(line.id)
            self._load_lines(self._selected_receipt_id)
        except ReceiptError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    # ------------------------------------------------------------------
    def _select_receipt_by_id(self, receipt_id: int):
        proxy = self._receipts_table.model()
        src   = proxy.sourceModel()
        for row in range(src.rowCount()):
            if src.row_object(row).id == receipt_id:
                proxy_idx = proxy.mapFromSource(src.index(row, 0))
                self._receipts_table.setCurrentIndex(proxy_idx)
                break
