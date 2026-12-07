from __future__ import annotations

from PySide6.QtCore import QEvent, Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDoubleSpinBox,
    QFormLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ..formatters import fmt_qty, item_label
from ..searchable_combo import SearchableItemCombo
from ._common import BaseDialog, _save_cancel_buttons
from .sales import SaleDialog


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
        self.product_combo.set_items(products, label_fn=item_label, code_fn=lambda p: p.sku)

        self.material_combo = SearchableItemCombo()
        self.material_combo.set_items(
            materials, code_fn=lambda m: m.sku,
            label_fn=lambda m: m.name + (" (półprodukt)" if getattr(m, "item_type", "") == "produkt" else ""))
        if product is not None:
            match = next((p for p in products if p.id == product.id), None)
            if match is not None:
                self.product_combo.select_object(match)

        self.quantity_spin = QDoubleSpinBox()
        self.quantity_spin.setRange(0.001, 1_000_000)
        self.quantity_spin.setDecimals(3)
        self.quantity_spin.setValue(1)

        self.waste_spin = QDoubleSpinBox()
        self.waste_spin.setRange(0, 500)
        self.waste_spin.setDecimals(1)
        self.waste_spin.setSuffix(" %")
        self.waste_spin.setToolTip("Odpad / zapas doliczany do zużycia, np. 5 % = zużycie ×1,05")

        form = QFormLayout()
        form.addRow("Produkt / materiał", self.product_combo)
        form.addRow("Składnik (materiał lub półprodukt)", self.material_combo)
        form.addRow("Ilość na 1 produkt", self.quantity_spin)
        form.addRow("Odpad / zapas", self.waste_spin)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

    def _save(self) -> None:
        product = self.product_combo.selected_object()
        material = self.material_combo.selected_object()
        if product is None or material is None:
            self.show_error("Wybierz produkt i składnik.", self.product_combo if product is None else self.material_combo)
            return
        if product.id == material.id:
            self.show_error("Pozycja nie może być składnikiem samej siebie.", self.material_combo)
            return
        self.result_data = {
            "product_id": product.id,
            "material_id": material.id,
            "quantity_per_unit": self.quantity_spin.value(),
            "waste_percent": self.waste_spin.value(),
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
                 recipes=None, waste=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nowe zlecenie produkcyjne")
        self.setMinimumWidth(700)
        self.setMinimumHeight(560)
        self.result_data: dict[str, object] | None = None

        self._materials = list(materials)
        self._recipes = list(recipes or [])
        self._waste = dict(waste or {})                     # {id linii receptury: odpad %}
        self._semi_ids = {getattr(r, "product_id", None) for r in self._recipes}   # produkty z receptura = polprodukty do dowyprodukowania
        # {"material": Item, "per_unit": float | None, "quantity": float, "auto": bool}
        # auto=True: pozycja z receptury, nietknięta (przelicza się z ilością produktu)
        self._lines: list[dict] = []
        self._recipe_modified = False   # usunięto pozycję receptury
        self._has_recipe = False
        self._busy = False

        self.product_combo = SearchableItemCombo()
        self.product_combo.set_items(products, label_fn=item_label, code_fn=lambda p: p.sku)
        self.product_combo.setToolTip("Produkt albo materiał (np. transformator odzyskany ze złomu)")
        self.quantity_spin = QDoubleSpinBox()
        self.quantity_spin.setRange(0.001, 1_000_000)
        self.quantity_spin.setDecimals(3)
        self.quantity_spin.setValue(1)
        self.note_edit = QLineEdit()

        form = QFormLayout()
        form.addRow("Co powstaje", self.product_combo)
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
                factor = 1 + float(self._waste.get(getattr(r, "id", None), 0.0)) / 100
                result.append((material, float(r.quantity_per_unit) * factor))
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

    def _auto_semi(self, material) -> bool:
        """Polprodukt z wlasna receptura: brakujaca ilosc serwis dowyprodukuje automatycznie."""
        return getattr(material, "item_type", "") == "produkt" and material.id in self._semi_ids

    def _semi_to_make(self) -> list[tuple]:
        needed = self._needed_by_material()
        result, seen = [], set()
        for line in self._lines:
            m = line["material"]
            if m.id in seen or not self._auto_semi(m):
                continue
            seen.add(m.id)
            missing = needed[m.id] - m.stock_quantity
            if missing > 1e-9:
                result.append((m, missing))
        return result

    def _shortages(self) -> list[tuple]:
        """[(Item, brakujaca ilosc), ...] dla materialow, ktorych nie starcza."""
        needed = self._needed_by_material()
        seen: set = set()
        result = []
        for line in self._lines:
            m = line["material"]
            if m.id in seen or self._auto_semi(m):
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
            short = needed[m.id] > m.stock_quantity + 1e-9 and not self._auto_semi(m)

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
                "Ta pozycja nie ma receptury — dodaj zużywane materiały poniżej "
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
            text = f"✓  Składników do zużycia: {len(self._lines)} — stany wystarczają."
            semi = self._semi_to_make()
            if semi:
                text += ("  ⓘ Półprodukty do dowyprodukowania automatycznie: "
                         + ", ".join(f"{m.name} {fmt_qty(q)} {m.unit}" for m, q in semi)
                         + " (ich materiały zostaną zużyte).")
            self._status.setText(text)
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
        product = self.product_combo.selected_object()
        if product is not None and product.id == material.id:
            self.show_error(f"„{material.name}” właśnie produkujesz — nie może być też zużywany.", self.material_combo)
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
            self.show_error("Wybierz, co produkujesz.", self.product_combo)
            return
        if any(line["material"].id == product.id for line in self._lines):
            self.show_error(f"„{product.name}” jest na liście zużycia — usuń go, nie może powstać z samego siebie.",
                            self.materials_table)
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
