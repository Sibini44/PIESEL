from __future__ import annotations

from pathlib import Path
from typing import Callable

from PySide6.QtCore import QDate, QEvent, Qt, QSize, QTimer, QUrl, QSettings
from PySide6.QtGui import QColor, QIcon, QKeySequence, QPixmap, QDesktopServices, QPainter, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QColorDialog,
    QComboBox,
    QCompleter,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QInputDialog,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QDateEdit,
    QSpinBox,
    QRadioButton,
    QButtonGroup,
    QScrollArea,
    QStackedWidget,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,

)

from .constants import ALL_TABS, EXPORT_TAB_TO_SHEET
from .formatters import fmt_currency, fmt_currency_signed, fmt_pct_signed, fmt_qty
from .searchable_combo import SearchableItemCombo
from .theme import DEFAULT_VIVID_PALETTE, Theme, ThemeManager


def _save_cancel_buttons(on_save, on_cancel) -> QDialogButtonBox:
    buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Save).setText("Zapisz")
    buttons.button(QDialogButtonBox.Save).setObjectName("primary")
    buttons.button(QDialogButtonBox.Cancel).setText("Anuluj")
    buttons.accepted.connect(on_save)
    buttons.rejected.connect(on_cancel)
    return buttons


def ask_yes_no(parent, title: str, text: str, yes_text: str | None = None,
               no_text: str | None = None):
    """Pytanie Tak/Nie z POLSKIMI przyciskami (standardowe QMessageBox.question
    pokazuje angielskie Yes/No). Zwraca QMessageBox.Yes albo QMessageBox.No,
    wiec mozna je podmienic 1:1 w miejsce QMessageBox.question(...).
    Gdy pytanie dotyczy usuwania (tekst zaczyna sie od 'Usun...'), przyciski
    to czerwone 'Usuń' i 'Anuluj', a domyslnie zaznaczone jest 'Anuluj'."""
    destructive = text.lstrip().lower().startswith(("usun", "usuń"))
    yes_text = yes_text or ("Usuń" if destructive else "Tak")
    no_text = no_text or ("Anuluj" if destructive else "Nie")
    box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.NoButton, parent)
    yes_btn = box.addButton(yes_text, QMessageBox.YesRole)
    no_btn = box.addButton(no_text, QMessageBox.NoRole)
    if destructive:
        yes_btn.setObjectName("danger")
    box.setDefaultButton(no_btn)
    box.exec()
    return QMessageBox.Yes if box.clickedButton() is yes_btn else QMessageBox.No


_ERROR_FIELD_STYLE = (
    "QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox, QTableWidget "
    "{ border: 1px solid #dc2626; }"
)


class BaseDialog(QDialog):
    """Wspolna baza dialogow z formularzem.

    * show_error(tekst, pole) - zamiast wyskakujacego okienka pokazuje czerwony
      komunikat nad przyciskami i podswietla pole; znika, gdy uzytkownik
      zacznie je poprawiac.
    * Ctrl+Enter zapisuje dialog z dowolnego pola (wola self._save).

    Zakladamy uklad QVBoxLayout z przyciskami Zapisz/Anuluj jako ostatnim
    elementem (tak jak w _save_cancel_buttons).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._error_label: QLabel | None = None
        self._error_widget: QWidget | None = None
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._submit)

    def _submit(self) -> None:
        save = getattr(self, "_save", None)
        if callable(save):
            save()

    def show_error(self, message: str, widget: QWidget | None = None) -> None:
        if self._error_label is None:
            label = QLabel()
            label.setObjectName("formError")
            label.setWordWrap(True)
            label.setStyleSheet(
                "QLabel#formError{color:#b91c1c;background:#fee2e2;"
                "border-radius:5px;padding:6px 10px;}"
            )
            layout = self.layout()
            if layout is not None:
                layout.insertWidget(max(layout.count() - 1, 0), label)
            self._error_label = label
        self._clear_flag()
        self._error_label.setText("⚠  " + message)
        self._error_label.show()
        if widget is not None:
            widget.setStyleSheet(_ERROR_FIELD_STYLE)
            self._error_widget = widget
            for sig_name in ("textChanged", "valueChanged", "currentIndexChanged"):
                sig = getattr(widget, sig_name, None)
                if sig is not None:
                    try:
                        sig.connect(self.clear_error)
                    except Exception:
                        pass
            getattr(widget, "_search_edit", widget).setFocus()

    def _clear_flag(self) -> None:
        if self._error_widget is not None:
            self._error_widget.setStyleSheet("")
            self._error_widget = None

    def clear_error(self, *_args) -> None:
        self._clear_flag()
        if self._error_label is not None:
            self._error_label.hide()


class CollapsibleSection(QWidget):
    """Zwijana sekcja ('Zaawansowane...') - zawartosc ukryta, dopoki ktos jej
    nie potrzebuje. Rozmiar okna dopasowuje sie przy rozwijaniu/zwijaniu."""

    def __init__(self, title: str, content: QWidget, expanded: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self._content = content
        self._toggle = QToolButton()
        self._toggle.setCheckable(True)
        self._toggle.setChecked(expanded)
        self._toggle.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self._toggle.setCursor(Qt.PointingHandCursor)
        self._toggle.setStyleSheet(
            "QToolButton{border:none;background:transparent;font-weight:600;padding:4px 0;}"
        )
        self._toggle.toggled.connect(self._on_toggled)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self._toggle, 0, Qt.AlignLeft)
        lay.addWidget(content)
        content.setVisible(expanded)
        self._refresh_title()

    def _refresh_title(self) -> None:
        arrow = "▾" if self._toggle.isChecked() else "▸"
        self._toggle.setText(f"{arrow}  {self._title}")

    def _on_toggled(self, checked: bool) -> None:
        self._content.setVisible(checked)
        self._refresh_title()
        QTimer.singleShot(0, self._resize_window)

    def _resize_window(self) -> None:
        win = self.window()
        if win is not None and win is not self:
            hint = win.sizeHint()
            win.resize(max(win.width(), hint.width()), hint.height())


# ---------------------------------------------------------------------------
# Dialogi dodawania rekordow - odpowiedniki dialogow z wersji tkinter.
# Roznica: comboboxy przechowuja sam obiekt jako userData (combo.addItem(text,
# obj)), wiec wybor odczytujemy przez currentData() zamiast dopasowywac po
# wyswietlanym tekscie. To naprawia ryzyko z wersji tkinter, gdzie dwoch
# klientow o tej samej nazwie moglo zostac pomylonych przy zapisie.
# ---------------------------------------------------------------------------


class ItemDialog(BaseDialog):
    """Nowa pozycja magazynowa. Gdy podano `service`, można dodać też usługę -
    pozycję bez stanu (ukrywamy stan początkowy i próg niskiego stanu)."""

    def __init__(self, material: str, product: str, parent: QWidget | None = None,
                 service: str | None = None) -> None:
        super().__init__(parent)
        self._service = service
        self.setWindowTitle("Dodaj pozycję magazynową" if service else "Dodaj materiał lub produkt")
        self.setMinimumWidth(360)
        self.result_data: dict[str, object] | None = None

        self.name_edit = QLineEdit()
        self.sku_edit = QLineEdit()
        self.type_combo = QComboBox()
        self.type_combo.addItems([material, product] + ([service] if service else []))
        self.unit_edit = QLineEdit("szt.")
        self.quantity_spin = QDoubleSpinBox()
        self.quantity_spin.setRange(0, 1_000_000)
        self.quantity_spin.setDecimals(3)

        self.min_quantity_spin = QDoubleSpinBox()
        self.min_quantity_spin.setRange(0, 1_000_000)
        self.min_quantity_spin.setDecimals(3)
        self.min_quantity_spin.setValue(0)
        self.min_quantity_spin.setToolTip("0 = brak alertu o niskim stanie dla tej pozycji")

        form = QFormLayout()
        form.addRow("Nazwa", self.name_edit)
        form.addRow("Kod", self.sku_edit)
        form.addRow("Typ", self.type_combo)
        form.addRow("Jednostka", self.unit_edit)
        form.addRow("Stan początkowy", self.quantity_spin)
        form.addRow("Próg niskiego stanu", self.min_quantity_spin)
        min_hint = QLabel("0 = bez alertu o niskim stanie dla tej pozycji")
        min_hint.setObjectName("subtitle")
        form.addRow("", min_hint)
        self._form = form
        self._stock_widgets = [self.quantity_spin, self.min_quantity_spin, min_hint]

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.name_edit.setFocus()

        if service:
            self.type_combo.currentTextChanged.connect(self._on_type_changed)

    def _is_service(self) -> bool:
        return bool(self._service) and self.type_combo.currentText() == self._service

    def _on_type_changed(self, _text: str) -> None:
        """Usługa nie ma stanu - chowamy pola stanu razem z ich etykietami."""
        service = self._is_service()
        for widget in self._stock_widgets:
            self._form.setRowVisible(widget, not service)
        if service and self.unit_edit.text().strip() in ("", "szt."):
            self.unit_edit.setText("usł.")
        elif not service and self.unit_edit.text().strip() == "usł.":
            self.unit_edit.setText("szt.")
        QTimer.singleShot(0, self._fit_height)

    def _fit_height(self) -> None:
        self.resize(self.width(), self.sizeHint().height())

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        sku = self.sku_edit.text().strip()
        if not name or not sku:
            self.show_error("Podaj nazwę i kod pozycji.", self.name_edit if not name else self.sku_edit)
            return
        self.result_data = {
            "name": name,
            "sku": sku,
            "item_type": self.type_combo.currentText(),
            "unit": self.unit_edit.text().strip(),
            "stock_quantity": 0.0 if self._is_service() else self.quantity_spin.value(),
            "min_quantity": 0.0 if self._is_service() else self.min_quantity_spin.value(),
        }
        self.accept()


class RecipeDialog(BaseDialog):
    """Dodanie skladnika receptury. `product` (opcjonalnie) ustawia z gory produkt,
    ktorego recepture wlasnie ogladamy."""

    def __init__(self, products, materials, parent: QWidget | None = None, product=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Dodaj składnik receptury")
        self.setMinimumWidth(380)
        self.result_data: dict[str, object] | None = None

        self.product_combo = SearchableItemCombo()
        self.product_combo.set_items(products, label_fn=lambda p: p.name, code_fn=lambda p: p.sku)

        self.material_combo = SearchableItemCombo()
        self.material_combo.set_items(materials, label_fn=lambda m: m.name, code_fn=lambda m: m.sku)
        if product is not None:
            match = next((p for p in products if p.id == product.id), None)
            if match is not None:
                self.product_combo.select_object(match)

        self.quantity_spin = QDoubleSpinBox()
        self.quantity_spin.setRange(0.001, 1_000_000)
        self.quantity_spin.setDecimals(3)
        self.quantity_spin.setValue(1)

        form = QFormLayout()
        form.addRow("Produkt", self.product_combo)
        form.addRow("Materiał", self.material_combo)
        form.addRow("Ilość na 1 produkt", self.quantity_spin)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

    def _save(self) -> None:
        product = self.product_combo.selected_object()
        material = self.material_combo.selected_object()
        if product is None or material is None:
            self.show_error("Wybierz produkt i materiał.", self.product_combo if product is None else self.material_combo)
            return
        self.result_data = {
            "product_id": product.id,
            "material_id": material.id,
            "quantity_per_unit": self.quantity_spin.value(),
        }
        self.accept()


class ProductionOrderDialog(BaseDialog):
    """Nowe zlecenie produkcyjne.

    Lista „Zużywane materiały” jest zawsze widoczna: po wyborze produktu sama
    wypełnia się z receptury (ilość na 1 szt. × liczba sztuk) i przelicza się
    przy zmianie ilości. Można dodać dowolną liczbę dodatkowych materiałów,
    poprawić ilości (dwuklik) albo usunąć pozycję.

    Kontrakt z ProductionService.complete_order():
      * lista zgodna z recepturą -> result_data BEZ klucza "materials"
        (serwis liczy zużycie z receptury, tak jak dotąd),
      * lista zmieniona albo produkt bez receptury -> result_data["materials"]
        = [{"material_id", "quantity"}, ...] (wymaga parametru materials=)."""

    def __init__(self, products, materials, parent: QWidget | None = None,
                 recipes=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nowe zlecenie produkcyjne")
        self.setMinimumWidth(700)
        self.setMinimumHeight(560)
        self.result_data: dict[str, object] | None = None

        self._materials = list(materials)
        self._recipes = list(recipes or [])
        # {"material": Item, "per_unit": float | None, "quantity": float, "auto": bool}
        # auto=True: pozycja z receptury, nietknięta (przelicza się z ilością produktu)
        self._lines: list[dict] = []
        self._recipe_modified = False   # usunięto pozycję receptury
        self._has_recipe = False
        self._busy = False

        self.product_combo = SearchableItemCombo()
        self.product_combo.set_items(products, label_fn=lambda p: p.name, code_fn=lambda p: p.sku)
        self.quantity_spin = QDoubleSpinBox()
        self.quantity_spin.setRange(0.001, 1_000_000)
        self.quantity_spin.setDecimals(3)
        self.quantity_spin.setValue(1)
        self.note_edit = QLineEdit()

        form = QFormLayout()
        form.addRow("Produkt", self.product_combo)
        form.addRow("Ilość do wyprodukowania", self.quantity_spin)
        form.addRow("Notatka", self.note_edit)

        # --- Zużywane materiały ---
        title = QLabel("Zużywane materiały")
        title.setStyleSheet("font-weight:700;")
        self._reload_btn = QPushButton("↻  Wczytaj z receptury")
        self._reload_btn.setToolTip("Przywraca listę zgodną z recepturą produktu")
        self._reload_btn.clicked.connect(self._reload_from_recipe)
        title_row = QHBoxLayout()
        title_row.addWidget(title)
        title_row.addStretch(1)
        title_row.addWidget(self._reload_btn)

        self._recipe_hint = QLabel("")
        self._recipe_hint.setObjectName("subtitle")
        self._recipe_hint.setWordWrap(True)

        self.materials_table = QTableWidget(0, 6)
        self.materials_table.setHorizontalHeaderLabels(
            ["Materiał", "Jedn.", "Na 1 szt.", "Do zużycia", "Dostępne", ""]
        )
        header = self.materials_table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        for col in (1, 2, 3, 4):
            header.setSectionResizeMode(col, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(5, QHeaderView.Fixed)
        self.materials_table.setColumnWidth(5, 36)
        self.materials_table.verticalHeader().setVisible(False)
        self.materials_table.setAlternatingRowColors(True)
        self.materials_table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.materials_table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.materials_table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
        )
        self.materials_table.setMinimumHeight(150)
        self.materials_table.itemChanged.connect(self._on_cell_edited)
        delete_sc = QShortcut(QKeySequence("Delete"), self.materials_table)
        delete_sc.setContext(Qt.WidgetShortcut)
        delete_sc.activated.connect(self._remove_selected_line)

        # --- Dodawanie kolejnego materiału ---
        self.material_combo = SearchableItemCombo()
        self.material_combo.set_items(
            self._materials,
            label_fn=lambda m: f"{m.name} — stan {fmt_qty(m.stock_quantity)} {m.unit}",
            code_fn=lambda m: m.sku,
        )
        self.material_qty_spin = QDoubleSpinBox()
        self.material_qty_spin.setRange(0.001, 1_000_000)
        self.material_qty_spin.setDecimals(3)
        self.material_qty_spin.setValue(1)
        self.add_material_btn = QPushButton("+  Dodaj materiał")
        self.add_material_btn.setToolTip("Enter w polu ilości też dodaje materiał")
        self.add_material_btn.clicked.connect(self._add_material)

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

        add_row = QHBoxLayout()
        add_row.setSpacing(8)
        add_row.addLayout(column("Dodatkowy materiał", self.material_combo, bottom=False), 1)
        add_row.addLayout(column("Ilość", self.material_qty_spin))
        btn_col = QVBoxLayout()
        btn_col.addStretch(1)
        btn_col.addWidget(self.add_material_btn)
        add_row.addLayout(btn_col)

        self._status = QLabel("")
        self._status.setWordWrap(True)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.addLayout(form)
        layout.addLayout(title_row)
        layout.addWidget(self._recipe_hint)
        layout.addWidget(self.materials_table, 1)
        layout.addLayout(add_row)
        layout.addWidget(self._status)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

        self.product_combo.currentIndexChanged.connect(self._on_product_changed)
        self.quantity_spin.valueChanged.connect(self._on_quantity_changed)
        search = getattr(self.material_combo, "_search_edit", None)
        for widget in (search, self.material_qty_spin.lineEdit()):
            if widget is not None:
                widget.installEventFilter(self)
        self._material_search = search

        self._on_product_changed()
        self.quantity_spin.setFocus()
        self.quantity_spin.selectAll()

    # ------------------------------------------------------------------
    # Klawiatura: Enter w ilości dodaje materiał, Enter w wyszukiwarce -> ilość
    # ------------------------------------------------------------------

    def eventFilter(self, obj, event) -> bool:
        if (event.type() == QEvent.KeyPress
                and event.key() in (Qt.Key_Return, Qt.Key_Enter)
                and not (event.modifiers() & Qt.ControlModifier)):
            if obj is self._material_search:
                self.material_qty_spin.setFocus()
                self.material_qty_spin.selectAll()
                return True
            if obj is self.material_qty_spin.lineEdit():
                self._add_material()
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------
    # Receptura
    # ------------------------------------------------------------------

    def _recipe_for(self, product) -> list[tuple]:
        """[(Item materialu, ilosc na 1 szt.), ...] dla produktu."""
        by_id = {m.id: m for m in self._materials}
        by_name = {m.name: m for m in self._materials}
        result = []
        for r in self._recipes:
            pid = getattr(r, "product_id", None)
            same_product = (pid == product.id) if pid is not None \
                else getattr(r, "product_name", None) == product.name
            if not same_product:
                continue
            mid = getattr(r, "material_id", None)
            material = by_id.get(mid) if mid is not None else by_name.get(getattr(r, "material_name", None))
            if material is not None:
                result.append((material, float(r.quantity_per_unit)))
        return result

    def _reload_from_recipe(self) -> None:
        product = self.product_combo.selected_object()
        self._lines = []
        self._recipe_modified = False
        recipe = self._recipe_for(product) if product is not None else []
        self._has_recipe = bool(recipe)
        qty = self.quantity_spin.value()
        for material, per_unit in recipe:
            self._lines.append({
                "material": material, "per_unit": per_unit,
                "quantity": per_unit * qty, "auto": True,
            })
        self.clear_error()
        self._refresh_table()

    def _on_product_changed(self, *_args) -> None:
        self._reload_from_recipe()

    def _on_quantity_changed(self, *_args) -> None:
        qty = self.quantity_spin.value()
        for line in self._lines:
            if line["auto"]:
                line["quantity"] = line["per_unit"] * qty
        self._refresh_table()

    def _is_custom(self) -> bool:
        return self._recipe_modified or any(not l["auto"] for l in self._lines)

    # ------------------------------------------------------------------
    # Tabela materiałów
    # ------------------------------------------------------------------

    def _needed_by_material(self) -> dict:
        needed: dict = {}
        for line in self._lines:
            mid = line["material"].id
            needed[mid] = needed.get(mid, 0.0) + line["quantity"]
        return needed

    def _shortages(self) -> list[tuple]:
        """[(Item, brakujaca ilosc), ...] dla materialow, ktorych nie starcza."""
        needed = self._needed_by_material()
        seen: set = set()
        result = []
        for line in self._lines:
            m = line["material"]
            if m.id in seen:
                continue
            seen.add(m.id)
            missing = needed[m.id] - m.stock_quantity
            if missing > 1e-9:
                result.append((m, missing))
        return result

    def _refresh_table(self) -> None:
        self._busy = True
        table = self.materials_table
        table.setRowCount(len(self._lines))
        right = int(Qt.AlignRight | Qt.AlignVCenter)
        needed = self._needed_by_material()
        red = QColor("#dc2626")
        for row, line in enumerate(self._lines):
            m = line["material"]
            short = needed[m.id] > m.stock_quantity + 1e-9

            def cell(text: str, editable: bool = False, align_right: bool = False):
                item = QTableWidgetItem(text)
                if not editable:
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)
                if align_right:
                    item.setTextAlignment(right)
                return item

            qty_item = cell(fmt_qty(line["quantity"]), editable=True, align_right=True)
            stock_item = cell(fmt_qty(m.stock_quantity), align_right=True)
            if short:
                qty_item.setForeground(red)
                stock_item.setForeground(red)
            per_text = fmt_qty(line["per_unit"]) if line["per_unit"] is not None else "—"
            table.setItem(row, 0, cell(m.name))
            table.setItem(row, 1, cell(m.unit or ""))
            table.setItem(row, 2, cell(per_text, align_right=True))
            table.setItem(row, 3, qty_item)
            table.setItem(row, 4, stock_item)

            remove_btn = QPushButton("✕")
            remove_btn.setFlat(True)
            remove_btn.setCursor(Qt.PointingHandCursor)
            remove_btn.setToolTip("Usuń materiał z tego zlecenia")
            remove_btn.clicked.connect(
                lambda _=False, l=line: QTimer.singleShot(0, lambda: self._remove_line(l))
            )
            table.setCellWidget(row, 5, remove_btn)
        self._busy = False
        self._update_status()

    def _update_status(self) -> None:
        self._reload_btn.setEnabled(self._has_recipe and self._is_custom())
        if self._has_recipe:
            self._recipe_hint.setText(
                "Lista różni się od receptury (zmiana dotyczy tylko tego zlecenia)."
                if self._is_custom() else
                "Materiały z receptury — możesz poprawić ilości, usunąć pozycje albo dodać kolejne."
            )
        elif self.product_combo.selected_object() is not None:
            self._recipe_hint.setText(
                "Ten produkt nie ma receptury — dodaj zużywane materiały poniżej "
                "(recepturę możesz zdefiniować w zakładce Receptury)."
            )
        else:
            self._recipe_hint.setText("")

        shortages = self._shortages()
        if shortages:
            parts = [f"{m.name} (brakuje {fmt_qty(missing)} {m.unit})" for m, missing in shortages]
            self._status.setText("⚠  Za mało materiału: " + ", ".join(parts))
            self._status.setStyleSheet("color:#dc2626;")
        elif self._lines:
            self._status.setText(f"✓  Materiałów do zużycia: {len(self._lines)} — stany wystarczają.")
            self._status.setStyleSheet("color:#16a34a;")
        else:
            self._status.setText("")
            self._status.setStyleSheet("")

    def _on_cell_edited(self, item: QTableWidgetItem) -> None:
        if self._busy or item.column() != 3 or not (0 <= item.row() < len(self._lines)):
            return
        line = self._lines[item.row()]
        try:
            number = SaleDialog._parse_number(item.text())
        except ValueError:
            self.show_error("Wpisz poprawną liczbę.", self.materials_table)
            QTimer.singleShot(0, self._refresh_table)
            return
        if number <= 0:
            self.show_error("Ilość do zużycia musi być większa od zera.", self.materials_table)
            QTimer.singleShot(0, self._refresh_table)
            return
        line["quantity"] = number
        line["auto"] = False
        self.clear_error()
        QTimer.singleShot(0, self._refresh_table)

    def _add_material(self) -> None:
        material = self.material_combo.selected_object()
        if material is None:
            self.show_error("Wybierz materiał.", self.material_combo)
            return
        qty = self.material_qty_spin.value()
        existing = next((l for l in self._lines if l["material"].id == material.id), None)
        if existing is not None:
            existing["quantity"] += qty     # ten sam materiał -> dopisz do istniejącej pozycji
            existing["auto"] = False
        else:
            self._lines.append({"material": material, "per_unit": None, "quantity": qty, "auto": False})
        self.clear_error()
        self._refresh_table()
        self.material_qty_spin.setValue(1)
        if self._material_search is not None:
            self._material_search.setFocus()
            self._material_search.selectAll()

    def _remove_line(self, line: dict) -> None:
        for i, existing in enumerate(self._lines):
            if existing is line:
                if existing["auto"]:
                    self._recipe_modified = True
                del self._lines[i]
                break
        self._refresh_table()

    def _remove_selected_line(self) -> None:
        row = self.materials_table.currentRow()
        if 0 <= row < len(self._lines):
            self._remove_line(self._lines[row])

    # ------------------------------------------------------------------

    def _save(self) -> None:
        product = self.product_combo.selected_object()
        if product is None:
            self.show_error("Wybierz produkt.", self.product_combo)
            return
        if not self._lines:
            self.show_error(
                "Dodaj przynajmniej jeden materiał do zużycia.", self.materials_table
            )
            return
        shortages = self._shortages()
        if shortages:
            self.show_error(
                "Za mało materiału: "
                + ", ".join(f"{m.name} (brakuje {fmt_qty(missing)} {m.unit})" for m, missing in shortages),
                self.materials_table,
            )
            return

        self.result_data = {
            "product_id": product.id,
            "quantity": self.quantity_spin.value(),
            "note": self.note_edit.text().strip(),
        }
        if self._is_custom() or not self._has_recipe:
            merged: dict = {}
            for line in self._lines:
                merged[line["material"].id] = merged.get(line["material"].id, 0.0) + line["quantity"]
            self.result_data["materials"] = [
                {"material_id": mid, "quantity": qty} for mid, qty in merged.items()
            ]
        self.accept()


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
                 price_service=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nowa sprzedaż")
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
        self.note_edit.setPlaceholderText("Notatka do faktury (opcjonalnie)")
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

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(client_form)
        layout.addWidget(entry_title)
        layout.addLayout(entry)
        layout.addWidget(self._hint)
        layout.addWidget(self.lines_table, 1)
        layout.addWidget(self._lines_hint)
        layout.addLayout(footer)
        layout.addLayout(payment_row)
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
                text += "  —  za mało na stanie"
                too_much = True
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
        if not self._is_service(product) and product.stock_quantity < already + quantity:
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
            if not self._is_service(product) and product.stock_quantity < self._already_added(product, skip=line) + number:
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
            "due_days": self.due_spin.value(),
            "paid_now": self.paid_check.isChecked(),
        }
        self.accept()


class PaymentDialog(BaseDialog):
    """Wplata do faktury (calosc albo czesc). Domyslnie podpowiada pozostale saldo."""

    def __init__(self, invoice_number: str, balance: float, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Wpłata do faktury {invoice_number}")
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

        form = QFormLayout()
        form.addRow("Dostawca",            self.client_combo)
        form.addRow("Nazwa dostawcy",      self.supplier_edit)
        form.addRow("Pozycja",             self.item_combo)
        form.addRow("Ilość",               self.quantity_spin)
        form.addRow("Koszt jednostkowy",   self.cost_spin)
        form.addRow("Notatka",             self.note_edit)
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
        }
        self.accept()


class ExportDialog(BaseDialog):
    def __init__(self, active_tab: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Eksport do Excela")
        self.setMinimumWidth(320)
        self.result_sheets: list[str] | None = None
        self._checks: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Wybierz zakladki do eksportu:"))

        for tab_name in ALL_TABS:
            checkbox = QCheckBox(tab_name)
            checkbox.setChecked(tab_name == active_tab)
            self._checks[tab_name] = checkbox
            layout.addWidget(checkbox)

        toggle_row = QHBoxLayout()
        select_all_btn = QPushButton("Zaznacz wszystko")
        select_all_btn.clicked.connect(self._select_all)
        select_none_btn = QPushButton("Odznacz wszystko")
        select_none_btn.clicked.connect(self._select_none)
        toggle_row.addWidget(select_all_btn)
        toggle_row.addWidget(select_none_btn)
        toggle_row.addStretch(1)
        layout.addLayout(toggle_row)

        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

    def _select_all(self) -> None:
        for checkbox in self._checks.values():
            checkbox.setChecked(True)

    def _select_none(self) -> None:
        for checkbox in self._checks.values():
            checkbox.setChecked(False)

    def _save(self) -> None:
        selected = [tab for tab, checkbox in self._checks.items() if checkbox.isChecked()]
        if not selected:
            self.show_error("Zaznacz co najmniej jedną zakładkę.")
            return
        self.result_sheets = [EXPORT_TAB_TO_SHEET[tab] for tab in selected]
        self.accept()


# ---------------------------------------------------------------------------
# Panel administracyjny motywow
# ---------------------------------------------------------------------------
# Panel motywów — pogrupowane kolory, live preview, miniaturka
# ---------------------------------------------------------------------------

# Pola kolorów pogrupowane tematycznie
COLOR_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Tło", [
        ("background",       "Tło okna"),
        ("panel_background", "Tło paneli i tabel"),
        ("header_background","Tło nagłówków kolumn"),
    ]),
    ("Tekst", [
        ("text",        "Tekst główny"),
        ("muted_text",  "Tekst pomocniczy / wyszarzony"),
    ]),
    ("Akcent (przyciski główne)", [
        ("accent",       "Kolor akcentu"),
        ("accent_hover", "Akcent po najechaniu"),
        ("accent_text",  "Tekst na przycisku akcentu"),
    ]),
    ("Inne elementy", [
        ("border",        "Obramowania"),
        ("danger",        "Przycisk usuń / alert"),
        ("danger_hover",  "Przycisk usuń po najechaniu"),
    ]),
]
# Płaska lista do łatwego dostępu
COLOR_FIELDS: list[tuple[str, str]] = [
    (f, l) for _, fields in COLOR_GROUPS for f, l in fields
]


class ColorSwatchButton(QPushButton):
    """Kwadratowy przycisk pokazujący kolor — po kliknięciu otwiera QColorDialog."""
    color_changed = None  # sygnał ustawiany przez ThemeAdminDialog

    def __init__(self, color: str, parent=None) -> None:
        super().__init__(parent)
        self.color = color
        self.setFixedSize(52, 28)
        self.setCursor(Qt.PointingHandCursor)
        self._refresh()

    def _refresh(self) -> None:
        lum = QColor(self.color).lightness()
        border = "#555" if lum > 128 else "#aaa"
        self.setStyleSheet(
            f"background:{self.color};border:2px solid {border};border-radius:4px;"
        )

    def set_color(self, color: str) -> None:
        self.color = color
        self._refresh()
        if callable(self.color_changed):
            self.color_changed()


class _MiniPreview(QFrame):
    """Miniaturka podglądu motywu — pokazuje przykładowe kolory bez odpalania całego QSS."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(200, 80)
        self._colors: dict = {}

    def set_colors(self, colors: dict) -> None:
        self._colors = colors
        self.update()

    def paintEvent(self, event):
        from PySide6.QtGui import QPainter, QColor, QBrush, QPen, QFont
        p = QPainter(self)
        c = self._colors
        if not c:
            return
        p.fillRect(self.rect(), QColor(c.get("background","#fff")))
        # Panel
        p.fillRect(4, 4, 192, 52, QColor(c.get("panel_background","#fff")))
        # Nagłówek
        p.fillRect(4, 4, 192, 16, QColor(c.get("header_background","#eee")))
        # Tekst
        p.setPen(QColor(c.get("text","#000")))
        f = QFont(); f.setPixelSize(9); p.setFont(f)
        p.drawText(8, 15, "Nagłówek")
        p.setPen(QColor(c.get("muted_text","#888")))
        p.drawText(8, 30, "Tekst pomocniczy")
        # Przycisk akcentu
        p.fillRect(8, 38, 56, 14, QColor(c.get("accent","#4f46e5")))
        p.setPen(QColor(c.get("accent_text","#fff")))
        p.drawText(12, 49, "Zapisz")
        # Przycisk danger
        p.fillRect(70, 38, 44, 14, QColor(c.get("danger","#dc2626")))
        p.setPen(QColor(c.get("accent_text","#fff")))
        p.drawText(74, 49, "Usuń")
        # Border
        p.setPen(QPen(QColor(c.get("border","#ccc")), 1))
        p.drawRect(3, 3, 193, 53)
        p.end()


class ThemeAdminDialog(QDialog):
    """Panel ustawień wyglądu — lista motywów po lewej, edytor po prawej.

    Funkcje:
    • Kliknięcie na liście → natychmiastowy podgląd na żywo w aplikacji
    • Zmiana koloru → live miniaturka + opcjonalny auto-podgląd
    • Zastosuj — aktywuje zaznaczony motyw z listy (bez edycji)
    • Zapisz jako nowy — zapisuje bieżące kolory jako własny motyw
    • Usuń — tylko własne motywy (wbudowane chronione)
    """

    def __init__(self, theme_manager: ThemeManager,
                 apply_callback: Callable[[Theme], None],
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ustawienia wyglądu")
        self.setMinimumSize(640, 420)
        self.resize(720, 460)
        self.theme_manager   = theme_manager
        self._apply_callback = apply_callback
        self._original_name  = theme_manager.active_theme_name
        self._swatches: dict[str, ColorSwatchButton] = {}
        self._unsaved_applied = False
        self._live_preview = True
        self._current_stat_palette: list[str] = list(DEFAULT_VIVID_PALETTE)
        self._build_ui()
        self._reload_list()

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setSpacing(12)

        # --- LEWA: lista motywów ---
        left = QVBoxLayout()
        left.setSpacing(4)
        lbl = QLabel("Motywy")
        lbl.setStyleSheet("font-weight:700;")
        left.addWidget(lbl)

        self.theme_list = QListWidget()
        self.theme_list.setMinimumWidth(190)
        self.theme_list.currentItemChanged.connect(self._on_theme_selected)
        left.addWidget(self.theme_list)

        apply_btn = QPushButton("✓  Użyj tego motywu")
        apply_btn.setObjectName("primary")
        apply_btn.clicked.connect(self._activate)
        left.addWidget(apply_btn)

        del_btn = QPushButton("✕  Usuń własny motyw")
        del_btn.setObjectName("danger")
        del_btn.clicked.connect(self._delete)
        left.addWidget(del_btn)

        root.addLayout(left, 0)

        # --- PRAWA: edytor ---
        right = QVBoxLayout()
        right.setSpacing(8)

        # Nazwa + miniaturka
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Nazwa:"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Nazwa własnego motywu…")
        name_row.addWidget(self.name_edit, 1)
        right.addLayout(name_row)

        # Miniaturka podglądu
        preview_row = QHBoxLayout()
        self._mini = _MiniPreview()
        preview_row.addWidget(self._mini)

        preview_col = QVBoxLayout()
        self._live_chk = QCheckBox("Live podgląd przy zmianie koloru")
        self._live_chk.setChecked(True)
        self._live_chk.toggled.connect(lambda v: setattr(self, '_live_preview', v))
        preview_col.addWidget(self._live_chk)
        preview_col.addStretch(1)
        preview_row.addLayout(preview_col)
        preview_row.addStretch(1)
        right.addLayout(preview_row)

        # Scroll z pogrupowanymi kolorami
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        colors_container = QWidget()
        colors_layout = QVBoxLayout(colors_container)
        colors_layout.setSpacing(8)

        for group_name, fields in COLOR_GROUPS:
            grp = QGroupBox(group_name)
            grp_form = QFormLayout(grp)
            grp_form.setHorizontalSpacing(12)
            for field_name, label in fields:
                swatch = ColorSwatchButton("#ffffff")
                swatch.color_changed = self._on_color_changed
                swatch.clicked.connect(lambda _=False, f=field_name: self._pick_color(f))
                self._swatches[field_name] = swatch
                grp_form.addRow(label, swatch)
            colors_layout.addWidget(grp)

        # Kafelki statystyk
        grp_stats = QGroupBox("Kafelki statystyk")
        stats_lay = QVBoxLayout(grp_stats)
        self.uniform_stats_chk = QCheckBox("Jednolity kolor (jeden kolor dla wszystkich)")
        self.uniform_stats_chk.toggled.connect(self._on_color_changed)
        stats_lay.addWidget(self.uniform_stats_chk)
        colors_layout.addWidget(grp_stats)

        scroll.setWidget(colors_container)
        scroll.setMinimumHeight(300)
        # Edycja kolorow jest zwinieta - wiekszosc osob wybiera gotowy motyw z listy.
        right.addWidget(CollapsibleSection("Edytuj kolory…", scroll, expanded=False))
        right.addStretch(1)

        # Przyciski zapisu
        save_row = QHBoxLayout()
        save_btn = QPushButton("💾  Zapisz jako nowy motyw")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self._save)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.reject)
        self._status_label = QLabel("")
        self._status_label.setObjectName("subtitle")
        save_row.addWidget(save_btn)
        save_row.addWidget(self._status_label, 1)
        save_row.addWidget(close_btn)
        right.addLayout(save_row)

        root.addLayout(right, 1)

    # ------------------------------------------------------------------
    @staticmethod
    def _accent_icon(color: str) -> QIcon:
        pm = QPixmap(14, 14)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(0, 0, 14, 14)
        painter.end()
        return QIcon(pm)

    def _reload_list(self, select_name: str | None = None) -> None:
        self.theme_list.blockSignals(True)
        self.theme_list.clear()
        target = select_name or self.theme_manager.active_theme_name
        for theme in self.theme_manager.all_themes():
            item = QListWidgetItem(theme.name if theme.built_in else f"{theme.name}  (własny)")
            item.setIcon(self._accent_icon(theme.accent))
            item.setData(Qt.UserRole, theme.name)
            self.theme_list.addItem(item)
            if theme.name == target:
                self.theme_list.setCurrentItem(item)
        self.theme_list.blockSignals(False)
        cur = self.theme_list.currentItem()
        if cur:
            self._load_into_form(self.theme_manager.get(cur.data(Qt.UserRole)))

    def _on_theme_selected(self, current, _prev) -> None:
        if not current:
            return
        theme = self.theme_manager.get(current.data(Qt.UserRole))
        self._load_into_form(theme)
        # Kliknięcie na liście = natychmiastowy podgląd
        self._apply_callback(theme)
        self._unsaved_applied = True
        self._original_name = theme.name  # nie cofaj po zamknięciu jeśli celowo wybrałeś

    def _load_into_form(self, theme: Theme) -> None:
        self.name_edit.setText(theme.name)
        for f, _ in COLOR_FIELDS:
            self._swatches[f].set_color(getattr(theme, f))
        self._current_stat_palette = list(theme.stat_palette or DEFAULT_VIVID_PALETTE)
        self.uniform_stats_chk.setChecked(len(set(self._current_stat_palette)) <= 1)
        self._update_mini()

    def _pick_color(self, field: str) -> None:
        swatch = self._swatches[field]
        color = QColorDialog.getColor(QColor(swatch.color), self, "Wybierz kolor")
        if color.isValid():
            swatch.set_color(color.name())

    def _on_color_changed(self) -> None:
        self._update_mini()
        if self._live_preview:
            self._apply_callback(self._form_theme())
            self._unsaved_applied = True

    def _update_mini(self) -> None:
        self._mini.set_colors({f: self._swatches[f].color for f, _ in COLOR_FIELDS})

    def _form_theme(self) -> Theme:
        if self.uniform_stats_chk.isChecked():
            palette = [self._swatches["accent"].color] * 6
        elif len(set(self._current_stat_palette)) > 1:
            palette = self._current_stat_palette
        else:
            palette = list(DEFAULT_VIVID_PALETTE)
        return Theme(
            name=self.name_edit.text().strip() or "Bez nazwy",
            built_in=False,
            stat_palette=palette,
            **{f: self._swatches[f].color for f, _ in COLOR_FIELDS},
        )

    def _activate(self) -> None:
        cur = self.theme_list.currentItem()
        if not cur:
            QMessageBox.information(self, "Brak wyboru", "Wybierz motyw z listy.")
            return
        name  = cur.data(Qt.UserRole)
        theme = self.theme_manager.get(name)
        self.theme_manager.set_active(name)
        self._apply_callback(theme)
        self._unsaved_applied = False
        self._original_name = name
        self._status_label.setText(f"Aktywny motyw: {name}")

    def _save(self) -> None:
        theme = self._form_theme()
        if theme.name in self.theme_manager.built_in_names():
            QMessageBox.warning(self, "Zarezerwowana nazwa",
                "Ta nazwa należy do motywu wbudowanego. Zmień nazwę, żeby zapisać jako własny motyw.")
            return
        try:
            self.theme_manager.save_custom_theme(theme)
        except ValueError as e:
            QMessageBox.warning(self, "Nie można zapisać", str(e))
            return
        self.theme_manager.set_active(theme.name)
        self._apply_callback(theme)
        self._unsaved_applied = False
        self._original_name = theme.name
        self._reload_list(select_name=theme.name)
        self._status_label.setText(f"Motyw „{theme.name}” zapisany i aktywny.")

    def _delete(self) -> None:
        cur = self.theme_list.currentItem()
        if not cur:
            return
        name = cur.data(Qt.UserRole)
        if name in self.theme_manager.built_in_names():
            QMessageBox.warning(self, "Nie można usunąć", "Motywów wbudowanych nie można usuwać.")
            return
        if ask_yes_no(self, "Potwierdź", f"Usunac motyw '{name}'?") != QMessageBox.Yes:
            return
        self.theme_manager.delete_custom_theme(name)
        self._unsaved_applied = False
        self._original_name = self.theme_manager.active_theme_name
        self._apply_callback(self.theme_manager.active_theme)
        self._reload_list()

    def reject(self) -> None:
        # Zamknięcie bez zapisu = cofnij tylko jeśli był niezapisany podgląd
        if self._unsaved_applied:
            self._apply_callback(self.theme_manager.get(self._original_name))
        super().reject()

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


# ---------------------------------------------------------------------------
# Dialog aktualizacji
# ---------------------------------------------------------------------------

class UpdateDialog(QDialog):
    """Pokazuje informacje o dostepnej aktualizacji i pozwala ja pobrac.
    Postep pobierania widoczny w pasku. Pobieranie dzieje sie w watku tle
    - UI pozostaje responsywne."""

    def __init__(self, version_info: dict, parent=None) -> None:
        super().__init__(parent)
        self.version_info = version_info
        self.setWindowTitle("Dostępna aktualizacja")
        self.setMinimumWidth(460)
        self._download_thread = None

        layout = QVBoxLayout(self)

        from mini_erp._version import __version__
        layout.addWidget(QLabel(
            f"Aktualna wersja: <b>{__version__}</b>  →  "
            f"Nowa wersja: <b>{version_info.get('version', '?')}</b>"
        ))

        changelog = version_info.get("changelog", "")
        if changelog:
            layout.addWidget(QLabel("Co nowego:"))
            notes = QLabel(changelog)
            notes.setWordWrap(True)
            notes.setObjectName("subtitle")
            layout.addWidget(notes)

        from PySide6.QtWidgets import QProgressBar
        self._progress = QProgressBar()
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        self._status = QLabel("")
        self._status.setObjectName("subtitle")
        layout.addWidget(self._status)

        btn_row = QHBoxLayout()
        self._download_btn = QPushButton("Pobierz i zainstaluj")
        self._download_btn.setObjectName("primary")
        self._download_btn.clicked.connect(self._start_download)
        later_btn = QPushButton("Pozniej")
        later_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._download_btn)
        btn_row.addWidget(later_btn)
        layout.addLayout(btn_row)

    def _start_download(self) -> None:
        from mini_erp.auto_update import download_update, extract_update
        import threading
        import sys
        from pathlib import Path
        from PySide6.QtCore import QObject, Signal

        url = self.version_info.get("download_url", "")
        if not url:
            QMessageBox.warning(self, "Błąd", "Brak adresu pobierania w pliku wersji.")
            return

        self._download_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._status.setText("Pobieranie...")

        # Watki nie moga dotykac widgetow bezposrednio - caly postep i wynik
        # wraca przez sygnaly (Qt sam kolejkuje polaczenia miedzy watkami).
        class _Bridge(QObject):
            progress = Signal(int)          # procent 0-100
            failed = Signal(str, str)       # tytul, tresc
            extracting = Signal()
            ready_to_restart = Signal()      # gotowe do restartu, nic wiecej nie trzeba przekazywac

        bridge = _Bridge(self)
        self._download_bridge = bridge  # trzymaj referencje, zeby nie zniknela

        bridge.progress.connect(self._progress.setValue)
        bridge.failed.connect(self._on_download_failed)
        bridge.extracting.connect(lambda: self._status.setText("Rozpakowywanie..."))
        bridge.ready_to_restart.connect(self._on_ready_to_restart)

        def _on_progress(downloaded, total):
            if total:
                bridge.progress.emit(int(downloaded / total * 100))

        def _worker():
            zip_path = download_update(url, _on_progress)
            if zip_path is None:
                bridge.failed.emit("Błąd pobierania", "Nie udało się pobrać aktualizacji. Sprawdź połączenie.")
                return

            target = Path(sys.executable).parent
            bridge.extracting.emit()
            ok = extract_update(zip_path, target)
            if not ok:
                bridge.failed.emit("Błąd", "Nie udało się rozpakować archiwum.")
                return

            bridge.ready_to_restart.emit()

        self._download_thread = threading.Thread(target=_worker, daemon=True)
        self._download_thread.start()

    def _on_download_failed(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)
        self._download_btn.setEnabled(True)
        self._progress.setVisible(False)
        self._status.setText("")

    def _on_ready_to_restart(self) -> None:
        from mini_erp.auto_update import restart_into_update
        self._status.setText("Gotowe.")
        if ask_yes_no(
            self, "Restart",
            "Aktualizacja gotowa. Uruchomić nową wersję teraz?"
        ) == QMessageBox.Yes:
            restart_into_update()


# ---------------------------------------------------------------------------
# Dialog kopii zapasowej
# ---------------------------------------------------------------------------

class BackupDialog(QDialog):
    """Okno kopii zapasowej: status ostatniej kopii, tworzenie, lista istniejacych
    kopii (najnowsze na gorze), folder kopii i opcja auto-backup przy starcie."""

    STALE_DAYS = 7   # starsza kopia jest oznaczana jako nieaktualna

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from mini_erp.backup_service import BackupService
        self._svc = BackupService()
        self.setWindowTitle("Kopia zapasowa")
        self.setMinimumSize(620, 480)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # --- status ostatniej kopii ---
        self._status_card = QLabel("")
        self._status_card.setObjectName("backupStatus")
        self._status_card.setWordWrap(True)
        layout.addWidget(self._status_card)

        # --- akcje ---
        actions = QHBoxLayout()
        self._backup_btn = QPushButton("Utwórz kopię teraz")
        self._backup_btn.setObjectName("primary")
        self._backup_btn.clicked.connect(self._do_backup)
        actions.addWidget(self._backup_btn)
        open_btn = QPushButton("Otwórz folder")
        open_btn.clicked.connect(self._open_folder)
        actions.addWidget(open_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self._message = QLabel("")
        self._message.setWordWrap(True)
        self._message.hide()
        layout.addWidget(self._message)

        # --- lista kopii ---
        self._list_caption = QLabel("")
        self._list_caption.setStyleSheet("font-weight:600;")
        layout.addWidget(self._list_caption)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Plik", "Data", "Rozmiar"])
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        QShortcut(QKeySequence(Qt.Key_Delete), self._table, activated=self._delete_backup)
        layout.addWidget(self._table, 1)

        self._empty = QLabel("Brak kopii zapasowych — utwórz pierwszą przyciskiem powyżej.")
        self._empty.setObjectName("subtitle")
        self._empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._empty)

        bottom = QHBoxLayout()
        self._del_btn = QPushButton("Usuń zaznaczoną kopię")
        self._del_btn.setObjectName("danger")
        self._del_btn.clicked.connect(self._delete_backup)
        bottom.addWidget(self._del_btn)
        bottom.addStretch(1)
        layout.addLayout(bottom)

        # --- ustawienia ---
        settings = QFrame()
        settings.setObjectName("backupSettings")
        settings.setStyleSheet("QFrame#backupSettings{border-top:1px solid palette(mid);}")
        set_lay = QVBoxLayout(settings)
        set_lay.setContentsMargins(0, 8, 0, 0)
        self._auto_chk = QCheckBox("Twórz kopię automatycznie przy każdym starcie aplikacji")
        self._auto_chk.setChecked(self._svc.get_auto_backup())
        self._auto_chk.toggled.connect(self._svc.set_auto_backup)
        set_lay.addWidget(self._auto_chk)
        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("Folder kopii:"))
        self._path_edit = QLineEdit(str(self._svc.get_backup_dir()))
        self._path_edit.setReadOnly(True)
        path_row.addWidget(self._path_edit, 1)
        browse_btn = QPushButton("Zmień…")
        browse_btn.clicked.connect(self._browse)
        path_row.addWidget(browse_btn)
        set_lay.addLayout(path_row)
        layout.addWidget(settings)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Close).setText("Zamknij")
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

        self._reload_list()

    # ------------------------------------------------------------------

    @staticmethod
    def _fmt_size(size: int) -> str:
        if size >= 1024 * 1024:
            return f"{size / (1024 * 1024):.1f} MB".replace(".", ",")
        return f"{max(size // 1024, 1)} KB"

    def _show_message(self, text: str, ok: bool = True) -> None:
        color = "#16a34a" if ok else "#dc2626"
        self._message.setStyleSheet(f"color:{color};font-weight:600;")
        self._message.setText(text)
        self._message.show()

    def _update_buttons(self) -> None:
        self._del_btn.setEnabled(bool(self._table.selectionModel().selectedRows()))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Wybierz folder kopii zapasowych",
                                                str(self._svc.get_backup_dir()))
        if path:
            self._svc.set_backup_dir(Path(path))
            self._path_edit.setText(path)
            self._reload_list()

    def _open_folder(self) -> None:
        folder = Path(self._svc.get_backup_dir())
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _do_backup(self) -> None:
        try:
            backup_path = self._svc.create_backup()
        except Exception as exc:
            self._show_message(f"Nie udało się utworzyć kopii: {exc}", ok=False)
            return
        self._reload_list()
        self._show_message(f"Kopia zapisana: {Path(backup_path).name}")

    def _reload_list(self) -> None:
        from datetime import datetime
        backups = []
        for path in self._svc.list_backups():
            try:
                stat = path.stat()
            except OSError:
                continue
            backups.append((path, datetime.fromtimestamp(stat.st_mtime), stat.st_size))
        backups.sort(key=lambda b: b[1], reverse=True)

        self._table.setRowCount(len(backups))
        for row, (path, when, size) in enumerate(backups):
            name_item = QTableWidgetItem(path.name)
            name_item.setData(Qt.UserRole, path)
            size_item = QTableWidgetItem(self._fmt_size(size))
            size_item.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
            self._table.setItem(row, 0, name_item)
            self._table.setItem(row, 1, QTableWidgetItem(when.strftime("%d.%m.%Y %H:%M")))
            self._table.setItem(row, 2, size_item)

        has_any = bool(backups)
        self._table.setVisible(has_any)
        self._empty.setVisible(not has_any)
        total = sum(b[2] for b in backups)
        self._list_caption.setText(
            f"Istniejące kopie: {len(backups)}  ·  razem {self._fmt_size(total)}" if has_any else "Istniejące kopie")

        # Status ostatniej kopii: czerwony/pomaranczowy, gdy jej nie ma albo jest stara
        if not has_any:
            text, color = "Nie masz jeszcze żadnej kopii zapasowej. Zrób ją teraz — dane są tylko na tym komputerze.", "#dc2626"
        else:
            days = (datetime.now() - backups[0][1]).days
            when_text = backups[0][1].strftime("%d.%m.%Y %H:%M")
            ago = "dziś" if days == 0 else ("wczoraj" if days == 1 else f"{days} dni temu")
            if days > self.STALE_DAYS:
                text, color = f"Ostatnia kopia: {when_text} ({ago}) — warto zrobić nową.", "#d97706"
            else:
                text, color = f"Ostatnia kopia: {when_text} ({ago}).", "#16a34a"
        self._status_card.setStyleSheet(
            f"QLabel#backupStatus{{color:{color};font-weight:600;border:1px solid {color};"
            f"border-radius:8px;padding:8px 12px;}}")
        self._status_card.setText(text)
        self._update_buttons()

    def _delete_backup(self) -> None:
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            return
        path = self._table.item(rows[0].row(), 0).data(Qt.UserRole)
        if ask_yes_no(self, "Potwierdź", f"Usunąć kopię:\n{path.name}?") != QMessageBox.Yes:
            return
        try:
            self._svc.delete_backup(path)
        except Exception as exc:
            self._show_message(f"Nie udało się usunąć kopii: {exc}", ok=False)
            return
        self._reload_list()
        self._show_message(f"Usunięto: {path.name}")


# ---------------------------------------------------------------------------
# Dialog raportów
# ---------------------------------------------------------------------------

class ReportDialog(QDialog):
    """Raporty: wybor rodzaju i okresu, podglad HTML na zywo (bez przycisku
    „Generuj”), zapis do HTML / PDF i drukowanie z podgladem."""

    # (etykieta, klucz, czy zalezy od okresu)
    _REPORT_TYPES = [
        ("Sprzedaż",      "sprzedaz", True),
        ("Zakupy",        "zakupy",   True),
        ("Stan magazynu", "magazyn",  False),
        ("Wynik (P&L)",   "wynik",    True),
    ]
    _PRESETS = ["Ten miesiąc", "Poprzedni miesiąc", "Ten kwartał", "Ten rok", "Poprzedni rok", "Własny zakres…"]

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Raporty")
        self.setMinimumSize(900, 640)
        self.resize(1020, 700)

        from PySide6.QtWidgets import QSplitter, QTextBrowser, QDateEdit
        from PySide6.QtCore import QDate

        root = QHBoxLayout(self)
        splitter = QSplitter()
        root.addWidget(splitter)

        # --- panel lewy ---
        left = QWidget()
        left.setMaximumWidth(250)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(8)

        left_layout.addWidget(QLabel("Rodzaj raportu:"))
        self._type_group = QButtonGroup(self)
        for label, key, _uses_period in self._REPORT_TYPES:
            rb = QRadioButton(label)
            rb.setProperty("report_key", key)
            self._type_group.addButton(rb)
            left_layout.addWidget(rb)
        self._type_group.buttons()[0].setChecked(True)

        self._period_box = QGroupBox("Okres")
        period_layout = QVBoxLayout(self._period_box)
        self._preset = QComboBox()
        self._preset.addItems(self._PRESETS)
        period_layout.addWidget(self._preset)
        self._custom = QWidget()
        custom_form = QFormLayout(self._custom)
        custom_form.setContentsMargins(0, 0, 0, 0)
        self._date_from = QDateEdit()
        self._date_from.setCalendarPopup(True)
        self._date_from.setDisplayFormat("dd.MM.yyyy")
        self._date_to = QDateEdit()
        self._date_to.setCalendarPopup(True)
        self._date_to.setDisplayFormat("dd.MM.yyyy")
        custom_form.addRow("Od:", self._date_from)
        custom_form.addRow("Do:", self._date_to)
        period_layout.addWidget(self._custom)
        self._period_label = QLabel("")
        self._period_label.setObjectName("subtitle")
        self._period_label.setWordWrap(True)
        period_layout.addWidget(self._period_label)
        left_layout.addWidget(self._period_box)

        self._error = QLabel("")
        self._error.setStyleSheet("color:#dc2626;")
        self._error.setWordWrap(True)
        self._error.hide()
        left_layout.addWidget(self._error)

        left_layout.addSpacing(6)
        print_btn = QPushButton("Podgląd wydruku…")
        print_btn.setObjectName("primary")
        print_btn.clicked.connect(self._print_preview)
        left_layout.addWidget(print_btn)
        pdf_btn = QPushButton("Zapisz jako PDF…")
        pdf_btn.clicked.connect(self._save_pdf)
        left_layout.addWidget(pdf_btn)
        html_btn = QPushButton("Zapisz jako HTML…")
        html_btn.clicked.connect(self._save_html)
        left_layout.addWidget(html_btn)
        left_layout.addStretch(1)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        left_layout.addWidget(close_btn)
        splitter.addWidget(left)

        # --- panel prawy: podglad HTML ---
        self._browser = QTextBrowser()
        self._browser.setOpenLinks(False)
        splitter.addWidget(self._browser)
        splitter.setStretchFactor(1, 1)

        self._current_html: str = ""
        self._today = QDate.currentDate()
        self._apply_preset(0)

        # Raport odswieza sie sam po kazdej zmianie rodzaju albo okresu
        self._type_group.buttonClicked.connect(lambda *_: self._generate())
        self._preset.currentIndexChanged.connect(lambda i: self._apply_preset(i))
        self._date_from.dateChanged.connect(lambda *_: self._generate())
        self._date_to.dateChanged.connect(lambda *_: self._generate())
        self._generate()

    # ------------------------------------------------------------------
    # Okres
    # ------------------------------------------------------------------

    def _current_key(self) -> str:
        return next(b.property("report_key") for b in self._type_group.buttons() if b.isChecked())

    def _uses_period(self) -> bool:
        key = self._current_key()
        return next(p for _l, k, p in self._REPORT_TYPES if k == key)

    def _apply_preset(self, index: int) -> None:
        from PySide6.QtCore import QDate
        today = self._today
        y, m = today.year(), today.month()
        if index == 0:        # ten miesiac
            start, end = QDate(y, m, 1), today
        elif index == 1:      # poprzedni miesiac
            first_this = QDate(y, m, 1)
            end = first_this.addDays(-1)
            start = QDate(end.year(), end.month(), 1)
        elif index == 2:      # ten kwartal
            q_start_month = 3 * ((m - 1) // 3) + 1
            start, end = QDate(y, q_start_month, 1), today
        elif index == 3:      # ten rok
            start, end = QDate(y, 1, 1), today
        elif index == 4:      # poprzedni rok
            start, end = QDate(y - 1, 1, 1), QDate(y - 1, 12, 31)
        else:                 # wlasny zakres - zostawiamy daty bez zmian
            start, end = self._date_from.date(), self._date_to.date()
        self._custom.setVisible(index == 5)
        for edit, value in ((self._date_from, start), (self._date_to, end)):
            edit.blockSignals(True)
            edit.setDate(value)
            edit.blockSignals(False)
        self._generate()

    # ------------------------------------------------------------------
    # Generowanie
    # ------------------------------------------------------------------

    def _generate(self) -> None:
        from mini_erp import report_service as rs

        key = self._current_key()
        period = self._uses_period()
        self._period_box.setVisible(period)
        d_from = self._date_from.date().toPython()
        d_to = self._date_to.date().toPython()

        self._error.hide()
        if period:
            self._period_label.setText(f"{d_from.strftime('%d.%m.%Y')} – {d_to.strftime('%d.%m.%Y')}")
            if d_from > d_to:
                self._error.setText("Data „Od” jest późniejsza niż „Do”.")
                self._error.show()
                return

        try:
            if key == "sprzedaz":
                html = rs.report_sprzedaz(d_from, d_to)
            elif key == "zakupy":
                html = rs.report_zakupy(d_from, d_to)
            elif key == "magazyn":
                html = rs.report_magazyn()
            else:
                html = rs.report_wynik(d_from, d_to)
        except Exception as exc:
            html = f"<h2 style='color:red'>Błąd generowania raportu</h2><pre>{exc}</pre>"

        self._current_html = html
        self._browser.setHtml(html)

    # ------------------------------------------------------------------
    # Eksport i druk
    # ------------------------------------------------------------------

    def _default_name(self) -> str:
        from datetime import date as dt_date
        key = self._current_key()
        return f"raport_{key}_{dt_date.today().strftime('%Y-%m-%d')}"

    def _require_report(self) -> bool:
        if not self._current_html:
            QMessageBox.information(self, "Brak raportu", "Najpierw wybierz poprawny okres.")
            return False
        return True

    @staticmethod
    def _new_printer():
        from PySide6.QtCore import QMarginsF
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtPrintSupport import QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(15, 15, 15, 15),
                                          QPageLayout.Millimeter))
        return printer

    def _document(self):
        from PySide6.QtGui import QTextDocument
        doc = QTextDocument()
        doc.setHtml(self._current_html)
        return doc

    def _print_preview(self) -> None:
        if not self._require_report():
            return
        from PySide6.QtPrintSupport import QPrintPreviewDialog
        printer = self._new_printer()          # musi zyc, dopoki okno podgladu jest otwarte
        document = self._document()
        dialog = QPrintPreviewDialog(printer, self)
        dialog.setWindowTitle("Podgląd wydruku raportu")
        dialog.paintRequested.connect(lambda p: document.print_(p))
        dialog.exec()

    def _save_pdf(self) -> None:
        if not self._require_report():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz raport jako PDF", self._default_name() + ".pdf",
                                              "PDF (*.pdf)")
        if not path:
            return
        from PySide6.QtPrintSupport import QPrinter
        printer = self._new_printer()
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(path)
        self._document().print_(printer)
        QMessageBox.information(self, "Zapisano", f"Raport zapisany:\n{path}")

    def _save_html(self) -> None:
        if not self._require_report():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz raport", self._default_name() + ".html",
                                              "HTML (*.html)")
        if path:
            Path(path).write_text(self._current_html, encoding="utf-8")
            QMessageBox.information(self, "Zapisano", f"Raport zapisany:\n{path}")


# ---------------------------------------------------------------------------
# Dziennik questow - prosty widget bez grafiki (portrety mentora/dialogi
# doda sie w kolejnym etapie). Pokazuje aktywne i zakonczone questy oraz
# pozwala dodac nowy quest recznie (do testow, zanim dojda auto-generowane).
# ---------------------------------------------------------------------------

class QuestDialog(BaseDialog):
    """Nowy quest (tytul, typ, produkt, ilosc docelowa, nagroda XP, obrazek)."""

    ICON_SIZE = 40

    def __init__(self, products, theme=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from mini_erp.quest_service import QuestType
        self.setWindowTitle("Nowy quest")
        self.setMinimumWidth(420)
        self.result_data: dict[str, object] | None = None
        self._icon_path: str | None = None
        self._theme = theme

        self._title_edit = QLineEdit()
        self._type_combo = QComboBox()
        self._type_combo.addItem("Sprzedaj", QuestType.SELL)
        self._type_combo.addItem("Wyprodukuj", QuestType.PRODUCE)
        self._product_combo = SearchableItemCombo()
        self._product_combo.set_items(products, label_fn=lambda p: p.name, code_fn=lambda p: p.sku)
        self._qty_spin = QDoubleSpinBox()
        self._qty_spin.setRange(0.001, 1_000_000)
        self._qty_spin.setDecimals(3)
        self._qty_spin.setValue(10)
        self._xp_spin = QDoubleSpinBox()
        self._xp_spin.setRange(0, 100_000)
        self._xp_spin.setDecimals(0)
        self._xp_spin.setValue(50)

        icon_row = QHBoxLayout()
        self._icon_preview = QLabel("brak")
        self._icon_preview.setFixedSize(self.ICON_SIZE, self.ICON_SIZE)
        self._icon_preview.setAlignment(Qt.AlignCenter)
        self._icon_preview.setStyleSheet(QuestTab.icon_preview_style(theme))
        icon_row.addWidget(self._icon_preview)
        pick = QPushButton("Wybierz obrazek…")
        pick.clicked.connect(self._pick_icon)
        icon_row.addWidget(pick)
        clear = QPushButton("Usuń")
        clear.clicked.connect(self._clear_icon)
        icon_row.addWidget(clear)
        icon_row.addStretch(1)

        form = QFormLayout()
        form.addRow("Tytuł", self._title_edit)
        form.addRow("Typ", self._type_combo)
        form.addRow("Produkt", self._product_combo)
        form.addRow("Ilość docelowa", self._qty_spin)
        form.addRow("Nagroda XP", self._xp_spin)
        form.addRow("Obrazek", icon_row)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self._title_edit.setFocus()

    def _pick_icon(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Wybierz obrazek questa", "", "Obrazy (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            self._icon_path = path
            self._icon_preview.setPixmap(QPixmap(path).scaled(
                self.ICON_SIZE, self.ICON_SIZE, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
            self._icon_preview.setText("")

    def _clear_icon(self) -> None:
        self._icon_path = None
        self._icon_preview.clear()
        self._icon_preview.setText("brak")

    def _save(self) -> None:
        title = self._title_edit.text().strip()
        product = self._product_combo.selected_object()
        if not title:
            self.show_error("Podaj tytuł questa.", self._title_edit)
            return
        if product is None:
            self.show_error("Wybierz produkt.", self._product_combo)
            return
        self.result_data = {
            "title": title,
            "quest_type": self._type_combo.currentData(),
            "target_product_id": product.id,
            "target_qty": self._qty_spin.value(),
            "reward_xp": int(self._xp_spin.value()),
            "icon_path": self._icon_path,
        }
        self.accept()


class QuestTab(QWidget):
    """Zakladka questow: pasek z przyciskiem „+ Nowy quest”, aktywne questy z paskami
    postepu i zakonczone. Formularz nowego questa jest w osobnym oknie (QuestDialog).

    products_getter: opcjonalne callable() -> lista produktow, odswiezana przy kazdym
    refresh() - dzieki temu nowo dodane produkty od razu da sie wybrac w nowym queście."""

    ICON_SIZE = 40

    def __init__(self, quest_service, products, parent: QWidget | None = None, theme=None,
                 products_getter=None) -> None:
        super().__init__(parent)
        self._svc = quest_service
        self._products_getter = products_getter
        self._theme = theme
        self._set_products(products)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        top = QHBoxLayout()
        add_btn = QPushButton("+  Nowy quest")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add_quest)
        top.addWidget(add_btn)
        refresh_btn = QPushButton("Odśwież")
        refresh_btn.clicked.connect(self.refresh)
        top.addWidget(refresh_btn)
        top.addStretch(1)
        self._summary = QLabel("")
        self._summary.setStyleSheet("font-weight:600;")
        top.addWidget(self._summary)
        layout.addLayout(top)

        self._active_caption = QLabel("Aktywne")
        self._active_caption.setStyleSheet("font-weight:600;")
        layout.addWidget(self._active_caption)
        self._active_table = self._make_table(["", "Tytuł", "Typ", "Produkt", "Postęp", "Nagroda XP"])
        self._active_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._active_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Interactive)
        self._active_table.setColumnWidth(4, 220)
        layout.addWidget(self._active_table, 3)
        self._active_empty = QLabel("Brak aktywnych questów — dodaj pierwszy przyciskiem „+ Nowy quest”.")
        self._active_empty.setObjectName("subtitle")
        self._active_empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._active_empty)

        self._done_caption = QLabel("Zakończone")
        self._done_caption.setStyleSheet("font-weight:600;")
        layout.addWidget(self._done_caption)
        self._done_table = self._make_table(["", "Tytuł", "Typ", "Produkt", "Nagroda XP"])
        self._done_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self._done_table, 2)
        self._done_empty = QLabel("Ukończone questy pojawią się tutaj.")
        self._done_empty.setObjectName("subtitle")
        self._done_empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._done_empty)

        self.refresh()

    # ------------------------------------------------------------------

    def _make_table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.setIconSize(QSize(self.ICON_SIZE, self.ICON_SIZE))
        table.setColumnWidth(0, self.ICON_SIZE + 12)
        table.verticalHeader().setDefaultSectionSize(self.ICON_SIZE + 8)
        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        return table

    def _set_products(self, products) -> None:
        self._products = list(products)
        self._products_by_id = {p.id: p for p in self._products}

    @staticmethod
    def icon_preview_style(theme=None) -> str:
        if theme:
            bg = QColor(theme.panel_background)
            return f"background-color: rgba({bg.red()},{bg.green()},{bg.blue()},0.15); border-radius: 6px;"
        return "background-color: rgba(255,255,255,0.06); border-radius: 6px;"

    def apply_theme(self, theme) -> None:
        """Wolane z main_window._apply_theme_now() przy zmianie motywu na zywo."""
        self._theme = theme

    def _quest_type_label(self, quest_type) -> str:
        from mini_erp.quest_service import QuestType
        return "Sprzedaj" if quest_type == QuestType.SELL else "Wyprodukuj"

    def _product_name(self, product_id: int) -> str:
        item = self._products_by_id.get(product_id)
        return item.name if item else f"#{product_id}"

    def _add_quest(self) -> None:
        if not self._products:
            QMessageBox.information(self, "Brak produktów", "Dodaj najpierw produkt gotowy w Magazynie.")
            return
        dlg = QuestDialog(self._products, self._theme, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        self._svc.create_quest(**dlg.result_data)
        self.refresh()

    def _icon_item(self, icon_path: str | None) -> QTableWidgetItem:
        item = QTableWidgetItem()
        if icon_path and Path(icon_path).exists():
            item.setIcon(QIcon(QPixmap(icon_path)))
        return item

    def _progress_bar(self, quest) -> QProgressBar:
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(max(0, min(100, int(quest.progress_pct))))
        bar.setFormat(f"{fmt_qty(quest.progress_qty)} / {fmt_qty(quest.target_qty)}  ({quest.progress_pct}%)")
        bar.setAlignment(Qt.AlignCenter)
        return bar

    def refresh(self) -> None:
        if self._products_getter is not None:
            try:
                self._set_products(self._products_getter())
            except Exception:
                pass   # zostaja produkty z poprzedniego odswiezenia

        active = self._svc.list_active()
        self._active_table.setRowCount(len(active))
        for row, quest in enumerate(active):
            self._active_table.setItem(row, 0, self._icon_item(quest.icon_path))
            self._active_table.setItem(row, 1, QTableWidgetItem(quest.title))
            self._active_table.setItem(row, 2, QTableWidgetItem(self._quest_type_label(quest.quest_type)))
            self._active_table.setItem(row, 3, QTableWidgetItem(self._product_name(quest.target_product_id)))
            self._active_table.setCellWidget(row, 4, self._progress_bar(quest))
            self._active_table.setItem(row, 5, QTableWidgetItem(str(quest.reward_xp)))

        done = self._svc.list_completed()
        self._done_table.setRowCount(len(done))
        for row, quest in enumerate(done):
            self._done_table.setItem(row, 0, self._icon_item(quest.icon_path))
            self._done_table.setItem(row, 1, QTableWidgetItem(quest.title))
            self._done_table.setItem(row, 2, QTableWidgetItem(self._quest_type_label(quest.quest_type)))
            self._done_table.setItem(row, 3, QTableWidgetItem(self._product_name(quest.target_product_id)))
            self._done_table.setItem(row, 4, QTableWidgetItem(str(quest.reward_xp)))

        self._active_table.setVisible(bool(active))
        self._active_empty.setVisible(not active)
        self._done_table.setVisible(bool(done))
        self._done_empty.setVisible(not done)
        self._active_caption.setText(f"Aktywne ({len(active)})")
        self._done_caption.setText(f"Zakończone ({len(done)})")
        xp = sum(q.reward_xp for q in done)
        self._summary.setText(f"Zdobyte XP z questów: {xp}" if done else "")


class NotificationHistoryDialog(QDialog):
    """Log ostatnich powiadomien (toastow) z tej sesji - dzwoneczek w naglowku."""

    KIND_ICONS = {"achievement": "🏆", "warning": "⚠️", "info": "ℹ️", "success": "✅", "error": "❌"}

    def __init__(self, history: list[dict], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Historia powiadomień")
        self.setMinimumSize(420, 480)

        layout = QVBoxLayout(self)

        if not history:
            layout.addWidget(QLabel("Brak powiadomień w tej sesji."))
        else:
            lst = QListWidget()
            for entry in history:
                icon = self.KIND_ICONS.get(entry["kind"], "•")
                text = f"{entry['time']}  {icon}  {entry['title']}"
                if entry.get("subtitle"):
                    text += f"\n        {entry['subtitle']}"
                lst.addItem(QListWidgetItem(text))
            layout.addWidget(lst)

        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)


class AboutDialog(QDialog):
    """Zastepuje QMessageBox.about() - ten byl statyczny i nie pozwalal
    dodac wlasnego przycisku (status bazy danych) ani dluzszej tresci.

    Tresc instrukcji NIE jest zaszyta w kodzie - mieszka w zwyklym pliku
    tekstowym instrukcje.txt obok bazy danych (get_app_dir()). Format jest
    celowo najprostszy jak sie da - zeby otworzyc plik w Notatniku i po
    prostu pisac:

        ## Nazwa sekcji
        Zwykly tekst akapitu. Moze byc dlugi, zawijany automatycznie.

        ## Kolejna sekcja
        Kolejny akapit.

    Linia zaczynajaca sie od "## " to naglowek, pusta linia rozdziela
    akapity - i to WSZYSTKO, zadnych innych znacznikow. Przy pierwszym
    uruchomieniu appka tworzy ten plik z domyslna trescia; pozniej appka go
    tylko CZYTA. Przycisk "Edytuj plik instrukcji" otwiera go w domyslnym
    edytorze tekstu Windows (zwykle Notatnik) - zmiany widac od razu przy
    nastepnym otwarciu okna "O programie", bez zadnej zmiany w kodzie."""

    DEFAULT_INSTRUCTIONS_TXT = """## Magazyn
Materialy i produkty gotowe. Stan i prog niskiego stanu edytujesz dwuklikiem wprost w tabeli. Przelacznik "Widok: Kafelki/Lista" jest zapamietywany miedzy uruchomieniami. W widoku kafelkowym dwuklik na kafelku zmienia zdjecie pozycji.

## Klienci
Dane kontaktowe + narastajacy przychod/koszty. Przy dodawaniu appka ostrzega, jesli podobny klient (ten sam NIP albo bardzo podobna nazwa) juz istnieje.

## Sprzedaz
Jedna faktura moze miec wiele pozycji (rozne produkty/ilosci pod jednym numerem faktury). Cena podpowiada sie z Cennika, jesli jest ustawiona dla danego klienta/produktu.

## Zakupy
Rejestr zakupow materialow lub produktow od dostawcy - zwieksza stan magazynowy pozycji.

## Receptury
Sklad produktu: ile konkretnego materialu potrzeba na 1 sztuke produktu. Wymagane, zeby "Utworz produkcje" mogla policzyc zuzycie.

## Historia produkcji
Zlecenia produkcyjne. "Utworz produkcje" sprawdza dostepnosc materialow wg receptury, automatycznie zdejmuje je ze stanu i dodaje wyprodukowana ilosc gotowego produktu.

## Ksiazka adresowa
Dodatkowe kontakty niezwiazane bezposrednio ze sprzedaza/zakupami (np. urzedy, serwisanci). Celowo poza eksportem do Excela.

## Flota
Pojazdy, tankowania i przeglady. Appka sama alarmuje (powiadomienie w rogu ekranu), gdy przebieg pojazdu osiagnie prog kolejnego przegladu z ostatniego wpisu serwisowego.

## Cennik
Indywidualne ceny per klient i produkt - jesli dla danej pary nie ma wpisu, sprzedaz uzywa ceny wpisanej recznie w fakturze.

## Logistyka
Materialy pomocnicze (opakowania, BHP, biuro) i normy zuzycia - osobny obieg od glownego magazynu produkcyjnego.

## Przyjecia zewnetrzne
Dokumenty PZ ze statusem "robocze"/"zatwierdzone" - przyjecie materialow do produkcji spoza zwyklego zakupu.

## Dashboard
Podsumowanie KPI (magazyn, klienci, przychod, zysk) w jednym miejscu.

## Questy
Zadania typu "sprzedaj X szt." / "wyprodukuj X szt." z nagroda XP. Ukonczenie questa pokazuje powiadomienie-osiagniecie w rogu ekranu (klikniecie przenosi do zakladki Questy).

## Powiadomienia
Kolorowe "toasty" w prawym dolnym rogu ekranu (sukces/blad/ostrzezenie/info/osiagniecie) - niektore sa klikalne i przenosza od razu do wlasciwej zakladki. Dzwoneczek w naglowku pokazuje historie powiadomien z biezacej sesji.

## Kopia zapasowa
Recznie: menu Plik, Kopia zapasowa (Ctrl+B). Automatycznie: appka sama kopiuje baze do folderu backups/ tuz przed kazda migracja schematu, zachowujac 10 ostatnich kopii.

## Wyglad i motywy
Ustawienia, Wyglad i motywy - gotowe motywy jasne/ciemne albo wlasny, zapisywany na dysku.

## Skroty klawiszowe
Ctrl+N nowa sprzedaz, Ctrl+K nowy klient, Ctrl+M nowa pozycja magazynowa, Ctrl+Z nowy zakup, Ctrl+P nowa produkcja, Ctrl+B kopia zapasowa, Ctrl+R raporty, F5 odswiez.

## Eksport i raporty
Plik, Eksport do Excela (glowne dane ERP) oraz Raporty, Otworz raporty (podglad HTML, mozliwosc zapisu do pliku).
"""

    def __init__(self, version: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("O programie")
        self.setMinimumSize(520, 600)

        layout = QVBoxLayout(self)

        info = QLabel(
            f"<b>PIESEL ERP</b> v{version}<br>"
            "Prosty i efektywny system ewidencji logistyki."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        instructions = QLabel(self._txt_to_html(self._load_instructions_text()))
        instructions.setWordWrap(True)
        instructions.setTextFormat(Qt.RichText)
        instructions.setAlignment(Qt.AlignTop)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(instructions)
        layout.addWidget(scroll, 1)

        edit_btn = QPushButton("Edytuj plik instrukcji…")
        edit_btn.setToolTip(str(self._instructions_path()))
        edit_btn.clicked.connect(self._open_instructions_file)
        layout.addWidget(edit_btn)

        status_btn = QPushButton("Status bazy danych…")
        status_btn.clicked.connect(self._show_schema_status)
        layout.addWidget(status_btn)

        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)

    @staticmethod
    def _instructions_path() -> Path:
        from mini_erp.paths import get_app_dir
        return get_app_dir() / "instrukcje.txt"

    def _load_instructions_text(self) -> str:
        """Czyta instrukcje z pliku .txt - tworzy go z domyslna trescia,
        jesli jeszcze nie istnieje (pierwsze uruchomienie)."""
        path = self._instructions_path()
        if not path.exists():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(self.DEFAULT_INSTRUCTIONS_TXT, encoding="utf-8")
            except OSError:
                return self.DEFAULT_INSTRUCTIONS_TXT  # brak uprawnien do zapisu - pokaz chociaz domyslna tresc
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return self.DEFAULT_INSTRUCTIONS_TXT

    @staticmethod
    def _txt_to_html(text: str) -> str:
        """Jedyna regula: linia zaczynajaca sie od '## ' to naglowek, pusta
        linia rozdziela akapity. Reszta to zwykly tekst - eskejpujemy go,
        zeby przypadkowy '<' czy '&' wpisany przez uzytkownika nie psul
        renderowania w QLabel (ktory i tak czyta to jako HTML)."""
        import html as html_lib

        parts: list[str] = []
        paragraph: list[str] = []

        def flush() -> None:
            if paragraph:
                parts.append("<p>" + " ".join(paragraph) + "</p>")
                paragraph.clear()

        for raw_line in text.splitlines():
            line = raw_line.strip()
            if line.startswith("## "):
                flush()
                parts.append(f"<h3>{html_lib.escape(line[3:].strip())}</h3>")
            elif not line:
                flush()
            else:
                paragraph.append(html_lib.escape(line))
        flush()
        return "\n".join(parts)

    def _open_instructions_file(self) -> None:
        path = self._instructions_path()
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.DEFAULT_INSTRUCTIONS_TXT, encoding="utf-8")
        opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        if not opened:
            QMessageBox.information(
                self, "Plik instrukcji",
                f"Nie udalo sie otworzyc domyslnej aplikacji.\n\nEdytuj recznie:\n{path}",
            )

    def _show_schema_status(self) -> None:
        from mini_erp.database import get_schema_status
        status = get_schema_status()
        pending = status["pending"]

        text = (
            f"Aktualna wersja schematu: {status['current_version']}\n"
            f"Znane migracje: {', '.join(str(v) for v in status['known_migrations'])}\n"
            f"Zastosowane: {', '.join(str(v) for v in status['applied_versions'])}\n"
            f"Oczekujące: {', '.join(str(v) for v in pending) if pending else 'brak'}"
        )
        if pending:
            QMessageBox.warning(self, "Status bazy danych", text)
        else:
            QMessageBox.information(self, "Status bazy danych", text)


# ---------------------------------------------------------------------------
# Treasury - konta i transakcje firmowe (ten sam wzorzec widgetu-zakladki co
# QuestTab: formularz "Nowy X" na gorze + tabele ponizej, bez osobnych
# dialogow, edycja przez zaznacz+przycisk zamiast inline).
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Treasury i Portfel - wspolne helpery
# ---------------------------------------------------------------------------

_POS_COLOR = QColor("#16a34a")   # czytelne i na jasnych, i na ciemnych motywach
_NEG_COLOR = QColor("#dc2626")


def _pnl_color(value: float):
    if value > 0:
        return _POS_COLOR
    if value < 0:
        return _NEG_COLOR
    return None


def _style_table(table: QTableWidget, stretch_col: int | None = None) -> None:
    """Jednolity wyglad tabel w Treasury/Portfelu: bez numerow wierszy,
    paski naprzemienne, kolumny dopasowane do tresci, ostatnia rozciagnieta."""
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    if stretch_col is None:
        header.setStretchLastSection(True)
    else:
        header.setStretchLastSection(False)
        header.setSectionResizeMode(stretch_col, QHeaderView.Stretch)


def _item(text: str, color=None, right: bool = False) -> QTableWidgetItem:
    cell = QTableWidgetItem(text)
    if color is not None:
        cell.setForeground(color)
    if right:
        cell.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
    return cell


def _add_delete_shortcut(table: QTableWidget, callback) -> None:
    shortcut = QShortcut(QKeySequence("Delete"), table)
    shortcut.setContext(Qt.WidgetShortcut)
    shortcut.activated.connect(callback)


def ask_number(parent, title: str, label: str, value: float = 0.0, minimum: float = 0.0,
               maximum: float = 10_000_000.0, decimals: int = 2, ok_text: str = "Zapisz"):
    """Pytanie o liczbe z polskimi przyciskami (QInputDialog.getDouble pokazuje
    angielskie OK/Cancel). Zwraca (wartosc, czy_zatwierdzono)."""
    dlg = QInputDialog(parent)
    dlg.setInputMode(QInputDialog.DoubleInput)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setDoubleRange(minimum, maximum)
    dlg.setDoubleDecimals(decimals)
    dlg.setDoubleValue(value)
    dlg.setOkButtonText(ok_text)
    dlg.setCancelButtonText("Anuluj")
    ok = dlg.exec() == QDialog.Accepted
    return dlg.doubleValue(), ok


def ask_text(parent, title: str, label: str, ok_text: str = "Dodaj"):
    """Jak ask_number, tylko dla tekstu. Zwraca (tekst, czy_zatwierdzono)."""
    dlg = QInputDialog(parent)
    dlg.setInputMode(QInputDialog.TextInput)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setOkButtonText(ok_text)
    dlg.setCancelButtonText("Anuluj")
    ok = dlg.exec() == QDialog.Accepted
    return dlg.textValue(), ok


# ---------------------------------------------------------------------------
# Treasury
# ---------------------------------------------------------------------------


class AccountDialog(BaseDialog):
    """Nowe konto (bank / gotowka). Zapisuje przez on_submit(data); jesli serwis
    rzuci ValueError, blad pokazuje sie w oknie i okno zostaje otwarte."""

    def __init__(self, on_submit=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_submit = on_submit
        self.setWindowTitle("Nowe konto")
        self.setMinimumWidth(380)
        self.result_data: dict | None = None

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("np. Konto firmowe, Kasa")
        self.type_combo = QComboBox()
        self.type_combo.addItem("Bank", "bank")
        self.type_combo.addItem("Gotówka", "gotowka")
        self.opening_spin = QDoubleSpinBox()
        self.opening_spin.setRange(-1_000_000, 1_000_000)
        self.opening_spin.setDecimals(2)
        self.opening_spin.setSuffix(" zł")

        form = QFormLayout()
        form.addRow("Nazwa", self.name_edit)
        form.addRow("Typ", self.type_combo)
        form.addRow("Saldo początkowe", self.opening_spin)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.name_edit.setFocus()

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self.show_error("Podaj nazwę konta.", self.name_edit)
            return
        data = {
            "name": name,
            "account_type": self.type_combo.currentData(),
            "opening_balance": self.opening_spin.value(),
        }
        if self._on_submit is not None:
            try:
                self._on_submit(data)
            except ValueError as exc:
                self.show_error(str(exc))
                return
        self.result_data = data
        self.accept()


class TransactionDialog(BaseDialog):
    """Nowa operacja na koncie. Rodzaj (przychod/koszt) wybiera sie dwoma
    przyciskami; pole KUP pojawia sie tylko przy koszcie. Kategorie podpowiadaja
    sie z poprzednich operacji."""

    def __init__(self, accounts, categories=(), on_submit=None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_submit = on_submit
        self.setWindowTitle("Nowa operacja")
        self.setMinimumWidth(440)
        self.result_data: dict | None = None

        self.income_btn = QPushButton("＋  Przychód")
        self.expense_btn = QPushButton("－  Koszt")
        direction_group = QButtonGroup(self)
        direction_group.setExclusive(True)
        direction_row = QHBoxLayout()
        for btn, color in ((self.income_btn, "#16a34a"), (self.expense_btn, "#dc2626")):
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                f"QPushButton:checked{{background:{color};color:white;border:none;font-weight:600;}}"
            )
            direction_group.addButton(btn)
            direction_row.addWidget(btn, 1)
        self.income_btn.setChecked(True)
        self.income_btn.toggled.connect(self._on_direction_changed)

        self.account_combo = QComboBox()
        for acc in accounts:
            self.account_combo.addItem(f"{acc.name} ({fmt_currency(acc.balance)})", acc.id)

        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0.01, 1_000_000)
        self.amount_spin.setDecimals(2)
        self.amount_spin.setSuffix(" zł")

        self.category_edit = QLineEdit()
        self.category_edit.setPlaceholderText("np. paliwo, usługi, materiały")
        if categories:
            completer = QCompleter(list(categories), self.category_edit)
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            self.category_edit.setCompleter(completer)

        self.kup_check = QCheckBox("Koszt uzyskania przychodu (KUP)")
        self.kup_check.setVisible(False)
        self.note_edit = QLineEdit()

        form = QFormLayout()
        form.addRow("Rodzaj", direction_row)
        form.addRow("Konto", self.account_combo)
        form.addRow("Kwota", self.amount_spin)
        form.addRow("Kategoria", self.category_edit)
        form.addRow("", self.kup_check)
        form.addRow("Notatka", self.note_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.amount_spin.setFocus()
        self.amount_spin.selectAll()

    def _on_direction_changed(self, income: bool) -> None:
        self.kup_check.setVisible(not income)
        if income:
            self.kup_check.setChecked(False)

    def _save(self) -> None:
        account_id = self.account_combo.currentData()
        if account_id is None:
            self.show_error("Dodaj najpierw konto.", self.account_combo)
            return
        is_cost = self.expense_btn.isChecked()
        data = {
            "account_id": account_id,
            "direction": "koszt" if is_cost else "przychod",
            "amount": self.amount_spin.value(),
            "category": self.category_edit.text().strip(),
            "is_tax_deductible": is_cost and self.kup_check.isChecked(),
            "note": self.note_edit.text().strip(),
        }
        if self._on_submit is not None:
            try:
                self._on_submit(data)
            except ValueError as exc:
                self.show_error(str(exc))
                return
        self.result_data = data
        self.accept()


def new_account(svc, parent) -> bool:
    """Otwiera okno nowego konta i zapisuje je. True, gdy konto powstalo."""
    def submit(data: dict) -> None:
        svc.create_account(
            name=data["name"],
            account_type=data["account_type"],
            opening_balance=data["opening_balance"],
        )
    return AccountDialog(submit, parent).exec() == QDialog.Accepted


def new_transaction(svc, parent) -> bool:
    """Otwiera okno nowej operacji i zapisuje ja. Gdy nie ma jeszcze zadnego
    konta, proponuje najpierw dodanie konta. True, gdy operacja powstala."""
    accounts = svc.list_accounts()
    if not accounts:
        if ask_yes_no(parent, "Brak kont",
                      "Najpierw trzeba dodać konto. Dodać je teraz?") != QMessageBox.Yes:
            return False
        if not new_account(svc, parent):
            return False
        accounts = svc.list_accounts()
        if not accounts:
            return False
    categories = sorted({t.category for t in svc.list_transactions() if t.category})

    def submit(data: dict) -> None:
        svc.record_transaction(
            account_id=data["account_id"],
            direction=data["direction"],
            amount=data["amount"],
            category=data["category"],
            is_tax_deductible=data["is_tax_deductible"],
            note=data["note"],
        )
    return TransactionDialog(accounts, categories, submit, parent).exec() == QDialog.Accepted


class TreasuryAccountsDialog(QDialog):
    """Lista kont z saldami. Dodawanie w osobnym, prostym oknie (AccountDialog)."""

    def __init__(self, treasury_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = treasury_service
        self.setWindowTitle("Konta")
        self.setMinimumSize(520, 380)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("Twoje konta")
        title.setStyleSheet("font-weight:700;")
        top.addWidget(title)
        top.addStretch(1)
        new_btn = QPushButton("+  Nowe konto")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._new_account)
        top.addWidget(new_btn)
        layout.addLayout(top)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Nazwa", "Typ", "Saldo"])
        _style_table(self._table, stretch_col=0)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        _add_delete_shortcut(self._table, self._delete_selected)
        layout.addWidget(self._table, 1)

        self._empty_label = QLabel("Brak kont — dodaj pierwsze przyciskiem powyżej.")
        self._empty_label.setObjectName("subtitle")
        self._empty_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._empty_label)

        btn_row = QHBoxLayout()
        self._del_btn = QPushButton("Usuń zaznaczone")
        self._del_btn.clicked.connect(self._delete_selected)
        btn_row.addWidget(self._del_btn)
        btn_row.addStretch(1)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.refresh()

    def _new_account(self) -> None:
        if new_account(self._svc, self):
            self.refresh()

    def _update_buttons(self) -> None:
        self._del_btn.setEnabled(bool(self._table.selectedItems()))

    def _delete_selected(self) -> None:
        items = self._table.selectedItems()
        if not items:
            return
        account_id = self._table.item(items[0].row(), 0).data(Qt.UserRole)
        if ask_yes_no(self, "Potwierdź", "Usunąć zaznaczone konto?") != QMessageBox.Yes:
            return
        try:
            self._svc.delete_account(account_id)
        except Exception as e:
            QMessageBox.warning(self, "Nie można usunąć", str(e))
            return
        self.refresh()

    def refresh(self) -> None:
        accounts = self._svc.list_accounts()
        self._table.setRowCount(len(accounts))
        for row, acc in enumerate(accounts):
            name_item = _item(acc.name)
            name_item.setData(Qt.UserRole, acc.id)
            self._table.setItem(row, 0, name_item)
            self._table.setItem(row, 1, _item("Bank" if acc.account_type == "bank" else "Gotówka"))
            self._table.setItem(row, 2, _item(fmt_currency(acc.balance),
                                              _NEG_COLOR if acc.balance < 0 else None, right=True))
        self._empty_label.setVisible(not accounts)
        self._update_buttons()


class TreasuryTransactionsDialog(QDialog):
    """Pelny widok operacji: filtr konta, wyszukiwanie, podsumowanie widocznych
    operacji i eksport do XLSX. Eksportuje dokladnie to, co widac (z filtrem
    konta i wyszukiwaniem). Nowa operacja - osobne, proste okno."""

    def __init__(self, treasury_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = treasury_service
        self._transactions: list = []
        self.setWindowTitle("Operacje na kontach")
        self.setMinimumSize(860, 560)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("Konto:"))
        self._account_filter = QComboBox()
        self._account_filter.currentIndexChanged.connect(self.refresh)
        top.addWidget(self._account_filter)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj (kategoria, notatka…)")
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(260)
        self._search.textChanged.connect(self._apply_search)
        top.addWidget(self._search)
        top.addStretch(1)
        new_btn = QPushButton("+  Nowa operacja")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._new_transaction)
        top.addWidget(new_btn)
        layout.addLayout(top)

        self._table = QTableWidget(0, 7)
        self._table.setHorizontalHeaderLabels(
            ["Data", "Konto", "Rodzaj", "Kwota", "Kategoria", "KUP", "Notatka"]
        )
        _style_table(self._table)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        _add_delete_shortcut(self._table, self._delete_selected)
        layout.addWidget(self._table, 1)

        self._summary = QLabel("")
        self._summary.setObjectName("subtitle")
        layout.addWidget(self._summary)

        btn_row = QHBoxLayout()
        self._del_btn = QPushButton("Usuń zaznaczoną")
        self._del_btn.clicked.connect(self._delete_selected)
        btn_row.addWidget(self._del_btn)
        btn_row.addStretch(1)
        export_btn = QPushButton("Eksportuj do XLSX…")
        export_btn.clicked.connect(self._export_xlsx)
        btn_row.addWidget(export_btn)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._load_accounts()
        self.refresh()

    def _load_accounts(self) -> None:
        current = self._account_filter.currentData()
        self._account_filter.blockSignals(True)
        self._account_filter.clear()
        self._account_filter.addItem("Wszystkie konta", None)
        for acc in self._svc.list_accounts():
            self._account_filter.addItem(acc.name, acc.id)
        idx = self._account_filter.findData(current)
        if idx >= 0:
            self._account_filter.setCurrentIndex(idx)
        self._account_filter.blockSignals(False)

    def _new_transaction(self) -> None:
        if new_transaction(self._svc, self):
            self._load_accounts()
            self.refresh()

    def refresh(self, *_args) -> None:
        self._transactions = self._svc.list_transactions(account_id=self._account_filter.currentData())
        table = self._table
        table.setRowCount(len(self._transactions))
        for row, tx in enumerate(self._transactions):
            income = tx.direction == "przychod"
            color = _POS_COLOR if income else _NEG_COLOR
            date_item = _item(tx.date)
            date_item.setData(Qt.UserRole, tx.id)
            table.setItem(row, 0, date_item)
            table.setItem(row, 1, _item(tx.account_name))
            table.setItem(row, 2, _item("Przychód" if income else "Koszt", color))
            table.setItem(row, 3, _item(("+" if income else "\u2212") + fmt_currency(tx.amount), color, right=True))
            table.setItem(row, 4, _item(tx.category or ""))
            table.setItem(row, 5, _item("✓" if tx.is_tax_deductible else ""))
            table.setItem(row, 6, _item(tx.note or ""))
        self._apply_search()

    def _apply_search(self, *_args) -> None:
        text = self._search.text().strip().lower()
        income = cost = 0.0
        shown = 0
        for row, tx in enumerate(self._transactions):
            hay = f"{tx.date} {tx.account_name} {tx.category or ''} {tx.note or ''}".lower()
            visible = not text or text in hay
            self._table.setRowHidden(row, not visible)
            if visible:
                shown += 1
                if tx.direction == "przychod":
                    income += tx.amount
                else:
                    cost += tx.amount
        self._summary.setText(
            f"Operacji: {shown}   ·   Przychody: {fmt_currency(income)}   ·   "
            f"Koszty: {fmt_currency(cost)}   ·   Wynik: {fmt_currency_signed(income - cost)}"
        )
        self._update_buttons()

    def _visible_transactions(self) -> list:
        return [tx for row, tx in enumerate(self._transactions) if not self._table.isRowHidden(row)]

    def _update_buttons(self) -> None:
        self._del_btn.setEnabled(bool(self._table.selectedItems()))

    def _delete_selected(self) -> None:
        items = self._table.selectedItems()
        if not items:
            return
        tx_id = self._table.item(items[0].row(), 0).data(Qt.UserRole)
        if ask_yes_no(self, "Potwierdź", "Usunąć zaznaczoną operację?") != QMessageBox.Yes:
            return
        self._svc.delete_transaction(tx_id)
        self._load_accounts()
        self.refresh()

    def _export_xlsx(self) -> None:
        transactions = self._visible_transactions()
        if not transactions:
            QMessageBox.information(self, "Brak danych", "Brak operacji do wyeksportowania.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Zapisz jako", "operacje_treasury.xlsx", "Excel (*.xlsx)"
        )
        if not path:
            return
        try:
            from mini_erp.excel_export import export_treasury_transactions
            export_treasury_transactions(Path(path), transactions)
            QMessageBox.information(self, "Gotowe", f"Wyeksportowano {len(transactions)} operacji.")
        except OSError as e:
            QMessageBox.warning(self, "Błąd zapisu", str(e))


class TreasuryTab(QWidget):
    """Podglad (salda kont, ostatnie operacje) + szybkie akcje. Dodawanie
    operacji i kont zyje w prostych oknach (TransactionDialog/AccountDialog),
    pelne zarzadzanie w TreasuryAccountsDialog/TreasuryTransactionsDialog."""

    RECENT_TX_LIMIT = 8

    def __init__(self, treasury_service, parent: QWidget | None = None, theme=None) -> None:
        super().__init__(parent)
        self._svc = treasury_service
        self._theme = theme

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # --- Karty KPI ---
        kpi_row = QHBoxLayout()
        kpi_colors = self._kpi_colors()
        self._balance_card, self._balance_value = self._make_kpi_card("Łączne saldo", kpi_colors[0])
        kpi_row.addWidget(self._balance_card)
        self._accounts_card, self._accounts_value = self._make_kpi_card("Liczba kont", kpi_colors[1])
        kpi_row.addWidget(self._accounts_card)
        self._last_tx_card, self._last_tx_value = self._make_kpi_card("Ostatnia operacja", kpi_colors[2])
        kpi_row.addWidget(self._last_tx_card)
        layout.addLayout(kpi_row)

        # --- Pusty stan: zachecenie do dodania pierwszego konta ---
        self._empty_box = QFrame()
        self._empty_box.setObjectName("emptyBox")
        self._empty_box.setStyleSheet(
            "QFrame#emptyBox{border:1px dashed palette(mid);border-radius:10px;}"
        )
        empty_lay = QHBoxLayout(self._empty_box)
        empty_lay.setContentsMargins(16, 12, 16, 12)
        empty_text = QLabel("Nie masz jeszcze żadnego konta. Dodaj pierwsze, aby zacząć zapisywać operacje.")
        empty_text.setWordWrap(True)
        empty_lay.addWidget(empty_text, 1)
        empty_btn = QPushButton("+  Dodaj konto")
        empty_btn.setObjectName("primary")
        empty_btn.clicked.connect(self._new_account)
        empty_lay.addWidget(empty_btn)
        layout.addWidget(self._empty_box)

        # --- Konta (podglad) ---
        accounts_header = QHBoxLayout()
        accounts_title = QLabel("Konta")
        accounts_title.setStyleSheet("font-weight:700;")
        accounts_header.addWidget(accounts_title)
        accounts_header.addStretch(1)
        accounts_btn = QPushButton("Zarządzaj kontami…")
        accounts_btn.clicked.connect(self._open_accounts_window)
        accounts_header.addWidget(accounts_btn)
        layout.addLayout(accounts_header)

        self._accounts_preview = QTableWidget(0, 3)
        self._accounts_preview.setHorizontalHeaderLabels(["Nazwa", "Typ", "Saldo"])
        _style_table(self._accounts_preview, stretch_col=0)
        self._accounts_preview.setSelectionMode(QAbstractItemView.NoSelection)
        self._accounts_preview.setMaximumHeight(160)
        self._accounts_preview.doubleClicked.connect(self._open_accounts_window)
        layout.addWidget(self._accounts_preview)

        # --- Ostatnie operacje (podglad) ---
        tx_header = QHBoxLayout()
        tx_title = QLabel("Ostatnie operacje")
        tx_title.setStyleSheet("font-weight:700;")
        tx_header.addWidget(tx_title)
        tx_header.addStretch(1)
        all_btn = QPushButton("Wszystkie operacje…")
        all_btn.clicked.connect(self._open_transactions_window)
        tx_header.addWidget(all_btn)
        new_btn = QPushButton("+  Nowa operacja")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._new_transaction)
        tx_header.addWidget(new_btn)
        layout.addLayout(tx_header)

        self._tx_preview = QTableWidget(0, 5)
        self._tx_preview.setHorizontalHeaderLabels(["Data", "Konto", "Rodzaj", "Kwota", "Kategoria"])
        _style_table(self._tx_preview)
        self._tx_preview.setSelectionMode(QAbstractItemView.NoSelection)
        self._tx_preview.doubleClicked.connect(self._open_transactions_window)
        layout.addWidget(self._tx_preview, 1)

        self.refresh()

    def _make_kpi_card(self, title: str, color: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("kpiCard")
        card.setMinimumHeight(84)
        card.setStyleSheet(
            f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}"
        )
        card_layout = QVBoxLayout(card)
        title_label = QLabel(title.upper())
        title_label.setStyleSheet("color: rgba(255,255,255,0.85); font-size: 11px; font-weight: 600; letter-spacing: 0.5px;")
        card_layout.addWidget(title_label)
        value_label = QLabel("—")
        value_font = value_label.font()
        value_font.setPointSize(value_font.pointSize() + 9)
        value_font.setBold(True)
        value_label.setFont(value_font)
        value_label.setStyleSheet("color: white; font-size: 24px; font-weight: 700;")
        card_layout.addWidget(value_label)
        return card, value_label

    def _kpi_colors(self) -> list[str]:
        """Kolory kafelkow - z aktywnego motywu (stat_palette) jesli jest
        dostepny, ten sam zestaw co karty KPI w naglowku appki, zeby appka
        byla wizualnie spojna. Fallback na stale kolory, gdy motyw jeszcze
        nie jest znany (np. wywolanie przed pelnym zaladowaniem)."""
        palette = getattr(self._theme, "stat_palette", None) if self._theme else None
        if palette:
            return [palette[i % len(palette)] for i in range(3)]
        return ["#4f46e5", "#0891b2", "#d97706"]

    def _new_account(self) -> None:
        if new_account(self._svc, self):
            self.refresh()

    def _new_transaction(self) -> None:
        if new_transaction(self._svc, self):
            self.refresh()

    def _open_accounts_window(self, *_args) -> None:
        dlg = TreasuryAccountsDialog(self._svc, self)
        dlg.exec()
        self.refresh()

    def _open_transactions_window(self, *_args) -> None:
        dlg = TreasuryTransactionsDialog(self._svc, self)
        dlg.exec()
        self.refresh()

    def apply_theme(self, theme) -> None:
        self._theme = theme
        colors = self._kpi_colors()
        for card, color in zip((self._balance_card, self._accounts_card, self._last_tx_card), colors):
            card.setStyleSheet(f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}")

    def refresh(self) -> None:
        accounts = self._svc.list_accounts()
        total = sum(a.balance for a in accounts)

        self._balance_value.setText(fmt_currency(total))
        self._accounts_value.setText(str(len(accounts)))
        self._empty_box.setVisible(not accounts)
        self._accounts_preview.setVisible(bool(accounts))

        self._accounts_preview.setRowCount(len(accounts))
        for row, acc in enumerate(accounts):
            self._accounts_preview.setItem(row, 0, _item(acc.name))
            self._accounts_preview.setItem(
                row, 1, _item("Bank" if acc.account_type == "bank" else "Gotówka")
            )
            self._accounts_preview.setItem(
                row, 2, _item(fmt_currency(acc.balance), _NEG_COLOR if acc.balance < 0 else None, right=True)
            )

        transactions = self._svc.list_transactions()[: self.RECENT_TX_LIMIT]
        self._last_tx_value.setText(transactions[0].date if transactions else "—")

        self._tx_preview.setRowCount(len(transactions))
        for row, tx in enumerate(transactions):
            income = tx.direction == "przychod"
            color = _POS_COLOR if income else _NEG_COLOR
            self._tx_preview.setItem(row, 0, _item(tx.date))
            self._tx_preview.setItem(row, 1, _item(tx.account_name))
            self._tx_preview.setItem(row, 2, _item("Przychód" if income else "Koszt", color))
            self._tx_preview.setItem(
                row, 3, _item(("+" if income else "\u2212") + fmt_currency(tx.amount), color, right=True)
            )
            self._tx_preview.setItem(row, 4, _item(tx.category or ""))


# ---------------------------------------------------------------------------
# Portfel
# ---------------------------------------------------------------------------


class AssetDialog(BaseDialog):
    """Nowe aktywo. Nowa klasa aktywow dodaje sie przyciskiem obok listy klas -
    bez wychodzenia z okna."""

    def __init__(self, portfolio_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self.setWindowTitle("Nowe aktywo")
        self.setMinimumWidth(460)
        self.result_data: dict | None = None

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("np. Złoto, Obrazy, Akcje XYZ")

        self.class_combo = QComboBox()
        new_class_btn = QPushButton("+  Nowa klasa")
        new_class_btn.clicked.connect(self._new_class)
        class_row = QHBoxLayout()
        class_row.addWidget(self.class_combo, 1)
        class_row.addWidget(new_class_btn)

        self.qty_spin = QDoubleSpinBox()
        self.qty_spin.setRange(0.0001, 1_000_000)
        self.qty_spin.setDecimals(4)
        self.qty_spin.setValue(1)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 1_000_000)
        self.price_spin.setDecimals(2)
        self.price_spin.setSuffix(" zł")

        self.note_edit = QLineEdit()

        form = QFormLayout()
        form.addRow("Nazwa", self.name_edit)
        form.addRow("Klasa aktywów", class_row)
        form.addRow("Ilość", self.qty_spin)
        form.addRow("Cena zakupu (za jednostkę)", self.price_spin)
        form.addRow("Notatka", self.note_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

        self._reload_classes()
        self.name_edit.setFocus()

    def _reload_classes(self, select_name: str | None = None) -> None:
        current = self.class_combo.currentData()
        self.class_combo.clear()
        for cls in self._svc.list_asset_classes():
            self.class_combo.addItem(cls.name, cls.id)
        idx = self.class_combo.findText(select_name) if select_name else self.class_combo.findData(current)
        if idx >= 0:
            self.class_combo.setCurrentIndex(idx)

    def _new_class(self) -> None:
        name, ok = ask_text(self, "Nowa klasa aktywów", "Nazwa klasy (np. Surowce, Sztuka):")
        name = name.strip()
        if not ok or not name:
            return
        try:
            self._svc.create_asset_class(name)
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.clear_error()
        self._reload_classes(select_name=name)

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        class_id = self.class_combo.currentData()
        if not name:
            self.show_error("Podaj nazwę aktywa.", self.name_edit)
            return
        if class_id is None:
            self.show_error("Wybierz klasę aktywów albo dodaj nową.", self.class_combo)
            return
        data = {
            "name": name,
            "asset_class_id": class_id,
            "quantity": self.qty_spin.value(),
            "purchase_price": self.price_spin.value(),
            "note": self.note_edit.text().strip(),
        }
        try:
            self._svc.create_asset(**data)
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.result_data = data
        self.accept()


class PortfolioManageDialog(QDialog):
    """Lista aktywow z wyceną. Dodawanie - AssetDialog; dwuklik na wierszu
    (albo przycisk) aktualizuje wycene; Delete usuwa zaznaczone."""

    def __init__(self, portfolio_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self.setWindowTitle("Zarządzanie portfelem")
        self.setMinimumSize(820, 520)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("Twoje aktywa")
        title.setStyleSheet("font-weight:700;")
        top.addWidget(title)
        top.addStretch(1)
        new_btn = QPushButton("+  Nowe aktywo")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._add_asset)
        top.addWidget(new_btn)
        layout.addLayout(top)

        self._summary_label = QLabel()
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)

        self._assets_table = QTableWidget(0, 8)
        self._assets_table.setHorizontalHeaderLabels(
            ["Nazwa", "Klasa", "Ilość", "Cena zakupu", "Wycena", "Wartość", "Zysk", "Zysk %"]
        )
        _style_table(self._assets_table, stretch_col=0)
        self._assets_table.itemSelectionChanged.connect(self._update_buttons)
        self._assets_table.doubleClicked.connect(lambda _idx: self._update_selected_price())
        _add_delete_shortcut(self._assets_table, self._delete_selected_asset)
        layout.addWidget(self._assets_table, 1)

        self._empty_label = QLabel("Portfel jest pusty — dodaj pierwsze aktywo przyciskiem powyżej.")
        self._empty_label.setObjectName("subtitle")
        self._empty_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._empty_label)

        hint = QLabel("Dwuklik na aktywie = aktualizacja wyceny.")
        hint.setObjectName("subtitle")
        layout.addWidget(hint)

        btn_row = QHBoxLayout()
        self._price_btn = QPushButton("Aktualizuj wycenę…")
        self._price_btn.clicked.connect(self._update_selected_price)
        btn_row.addWidget(self._price_btn)
        self._del_btn = QPushButton("Usuń zaznaczone")
        self._del_btn.clicked.connect(self._delete_selected_asset)
        btn_row.addWidget(self._del_btn)
        btn_row.addStretch(1)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.refresh()

    def _add_asset(self) -> None:
        if AssetDialog(self._svc, self).exec() == QDialog.Accepted:
            self.refresh()

    def _update_buttons(self) -> None:
        has_selection = bool(self._assets_table.selectedItems())
        self._price_btn.setEnabled(has_selection)
        self._del_btn.setEnabled(has_selection)

    def _selected_asset_id(self):
        items = self._assets_table.selectedItems()
        if not items:
            return None
        return self._assets_table.item(items[0].row(), 0).data(Qt.UserRole)

    def _update_selected_price(self) -> None:
        asset_id = self._selected_asset_id()
        if asset_id is None:
            return
        current = next((a.current_price for a in self._svc.list_assets() if a.id == asset_id), 0.0)
        value, ok = ask_number(
            self, "Aktualizacja wyceny", "Nowa cena za jednostkę (zł):",
            value=current, minimum=0, maximum=10_000_000, decimals=2,
        )
        if not ok:
            return
        try:
            self._svc.update_current_price(asset_id, value)
        except ValueError as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh()

    def _delete_selected_asset(self) -> None:
        asset_id = self._selected_asset_id()
        if asset_id is None:
            return
        if ask_yes_no(self, "Potwierdź", "Usunąć zaznaczone aktywo?") != QMessageBox.Yes:
            return
        self._svc.delete_asset(asset_id)
        self.refresh()

    def refresh(self) -> None:
        assets = self._svc.list_assets()
        self._assets_table.setRowCount(len(assets))
        for row, asset in enumerate(assets):
            name_item = _item(asset.name)
            name_item.setData(Qt.UserRole, asset.id)
            color = _pnl_color(asset.profit)
            cells = [
                name_item,
                _item(asset.asset_class_name),
                _item(fmt_qty(asset.quantity, 4), right=True),
                _item(fmt_currency(asset.purchase_price), right=True),
                _item(fmt_currency(asset.current_price), right=True),
                _item(fmt_currency(asset.current_value), right=True),
                _item(fmt_currency_signed(asset.profit), color, right=True),
                _item(fmt_pct_signed(asset.profit_pct), color, right=True),
            ]
            for col, cell in enumerate(cells):
                self._assets_table.setItem(row, col, cell)
        self._empty_label.setVisible(not assets)

        summary = self._svc.portfolio_summary()
        lines = [
            f"<b>Wartość portfela: {fmt_currency(summary['total_value'])}</b>  "
            f"(koszt: {fmt_currency(summary['total_cost'])}, "
            f"zysk: {fmt_currency_signed(summary['total_profit'])})"
        ]
        for class_name, bucket in sorted(summary["by_class"].items(), key=lambda kv: -kv[1]["value"]):
            lines.append(
                f"&nbsp;&nbsp;• {class_name}: {fmt_currency(bucket['value'])} "
                f"({bucket['share_pct']:.1f}%, zysk {fmt_currency_signed(bucket['profit'])})"
            )
        self._summary_label.setText("<br>".join(lines) if summary["by_class"] else "")
        self._update_buttons()


class PortfolioTab(QWidget):
    """Karty KPI + widok Analityka (QML) jako glowna zawartosc - to jest to,
    co appka juz umiala pokazac najciekawiej, wiec staje sie domyslnym
    widokiem zamiast bycia "druga strona" za przeciskiem. Dodawanie/edycja/
    usuwanie zyje wylacznie w PortfolioManageDialog."""

    def __init__(self, portfolio_service, parent: QWidget | None = None, theme=None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self._theme = theme
        self._profit_negative = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # --- Karty KPI ---
        kpi_row = QHBoxLayout()
        kpi_colors = self._kpi_colors()
        self._value_card, self._value_value = self._make_kpi_card("Wartość portfela", kpi_colors[0])
        kpi_row.addWidget(self._value_card)
        self._cost_card, self._cost_value = self._make_kpi_card("Koszt nabycia", kpi_colors[1])
        kpi_row.addWidget(self._cost_card)
        self._profit_card, self._profit_value = self._make_kpi_card("Zysk / strata", kpi_colors[2])
        kpi_row.addWidget(self._profit_card)
        layout.addLayout(kpi_row)

        # --- Przycisk zarzadzania ---
        manage_row = QHBoxLayout()
        manage_row.addStretch(1)
        manage_btn = QPushButton("Zarządzaj aktywami…")
        manage_btn.clicked.connect(self._open_manage_window)
        manage_row.addWidget(manage_btn)
        add_btn = QPushButton("+  Nowe aktywo")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add_asset)
        manage_row.addWidget(add_btn)
        layout.addLayout(manage_row)

        # --- Analityka (QML) - glowna zawartosc karty ---
        from PySide6.QtQuickWidgets import QQuickWidget
        from .portfolio_analytics_bridge import PortfolioAnalyticsBridge

        self._analytics_bridge = PortfolioAnalyticsBridge(self._svc)

        self._analytics_view = QQuickWidget()
        self._analytics_view.setResizeMode(QQuickWidget.SizeRootObjectToView)
        self._apply_qml_theme_context(theme)
        self._analytics_view.rootContext().setContextProperty("bridge", self._analytics_bridge)
        qml_path = Path(__file__).parent / "qml" / "PortfolioAnalytics.qml"
        self._analytics_view.setSource(QUrl.fromLocalFile(str(qml_path)))
        if self._analytics_view.status() == QQuickWidget.Error:
            for error in self._analytics_view.errors():
                print(f"[portfolio-qml] {error.toString()}")

        layout.addWidget(self._analytics_view, 1)

        self.refresh()

    def _make_kpi_card(self, title: str, color: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("kpiCard")
        card.setMinimumHeight(84)
        card.setStyleSheet(
            f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}"
        )
        card_layout = QVBoxLayout(card)
        title_label = QLabel(title.upper())
        title_label.setStyleSheet("color: rgba(255,255,255,0.85); font-size: 11px; font-weight: 600; letter-spacing: 0.5px;")
        card_layout.addWidget(title_label)
        value_label = QLabel("—")
        value_font = value_label.font()
        value_font.setPointSize(value_font.pointSize() + 9)
        value_font.setBold(True)
        value_label.setFont(value_font)
        value_label.setStyleSheet("color: white; font-size: 24px; font-weight: 700;")
        card_layout.addWidget(value_label)
        return card, value_label

    def _kpi_colors(self) -> list[str]:
        palette = getattr(self._theme, "stat_palette", None) if self._theme else None
        if palette:
            return [palette[i % len(palette)] for i in range(3)]
        return ["#4f46e5", "#16a34a", "#d97706"]

    def _open_manage_window(self) -> None:
        dlg = PortfolioManageDialog(self._svc, self)
        dlg.exec()
        self.refresh()

    def _add_asset(self) -> None:
        if AssetDialog(self._svc, self).exec() == QDialog.Accepted:
            self.refresh()

    def _restyle_cards(self) -> None:
        colors = self._kpi_colors()
        if self._profit_negative:
            colors[2] = "#dc2626"  # strata = czerwony kafelek
        for card, color in zip((self._value_card, self._cost_card, self._profit_card), colors):
            card.setStyleSheet(f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}")

    def apply_theme(self, theme) -> None:
        self._theme = theme
        self._apply_qml_theme_context(theme)
        self._restyle_cards()

    def _apply_qml_theme_context(self, theme) -> None:
        """Wystawia kolory motywu jako context properties dla QML - ten sam
        motyw co reszta appki (patrz theme.py), QML nie ma wlasnej palety."""
        ctx = self._analytics_view.rootContext() if hasattr(self, "_analytics_view") else None
        if ctx is None:
            return
        if theme:
            ctx.setContextProperty("themeBackground", QColor(theme.background))
            ctx.setContextProperty("themePanel", QColor(theme.panel_background))
            ctx.setContextProperty("themeText", QColor(theme.text))
            ctx.setContextProperty("themeMuted", QColor(theme.muted_text))
            ctx.setContextProperty("themeBorder", QColor(theme.border))
            ctx.setContextProperty("themeDanger", QColor(theme.danger))
            ctx.setContextProperty("themeAccent", QColor(theme.accent))
            ctx.setContextProperty("themePalette", [QColor(c) for c in (theme.stat_palette or [])])
        else:
            for name, fallback in (
                ("themeBackground", "#1c1c1e"), ("themePanel", "#2c2c2e"),
                ("themeText", "#e5e5ea"), ("themeMuted", "#8e8e93"),
                ("themeBorder", "#48484a"), ("themeDanger", "#ff453a"),
                ("themeAccent", "#0a84ff"),
            ):
                ctx.setContextProperty(name, QColor(fallback))
            ctx.setContextProperty("themePalette", [QColor(c) for c in (
                "#0a84ff", "#30d158", "#ffd60a", "#ff9f0a", "#ff375f", "#bf5af2")])

    def refresh(self) -> None:
        summary = self._svc.portfolio_summary()
        self._value_value.setText(fmt_currency(summary["total_value"]))
        self._cost_value.setText(fmt_currency(summary["total_cost"]))
        self._profit_value.setText(fmt_currency_signed(summary["total_profit"]))
        self._profit_negative = summary["total_profit"] < 0
        self._restyle_cards()
        self._analytics_bridge.refresh()
