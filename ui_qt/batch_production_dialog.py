from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from .formatters import fmt_currency, fmt_qty, item_label
from .searchable_combo import SearchableItemCombo

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)
MODE_QTY, MODE_MANUAL = "qty", "manual"


class BatchProductionDialog(QDialog):
    """Produkcja zbiorcza: kilka produktów z jednego zestawu materiałów (np. rozbiórka kabli → miedź + plastik).

    Wynik w result_data (pod ProductionService.complete_batch): {"outputs": [...], "materials": [...], "note": str}.
    Koszt materiałów dzieli się między produkty proporcjonalnie do ilości albo wg własnych udziałów %."""

    def __init__(self, products, materials, parent: QWidget | None = None, cost_getter=None) -> None:
        super().__init__(parent)
        self._cost_getter = cost_getter      # item_id -> koszt jednostkowy lub None
        self.setWindowTitle("Produkcja zbiorcza")
        self.setMinimumSize(760, 640)
        self.result_data: dict | None = None
        self._products, self._materials = list(products), list(materials)
        self._outputs: list[dict] = []     # {"item": Item, "quantity": float, "share": float}
        self._used: list[dict] = []        # {"item": Item, "quantity": float}

        intro = QLabel("Jedno zlecenie: zużywasz kilka materiałów i otrzymujesz kilka produktów albo materiałów "
                       "(np. ze złomu: transformator, miedź, plastik). Koszt zużytych materiałów zostanie podzielony "
                       "między to, co powstało — każda pozycja wpisuje się do magazynu z własnym kosztem.")
        intro.setWordWrap(True)
        intro.setObjectName("subtitle")

        # ---- produkty
        self._out_combo = SearchableItemCombo()
        self._out_combo.set_items(self._products, label_fn=item_label, code_fn=lambda p: p.sku)
        self._out_qty = self._spin()
        add_out = QPushButton("Dodaj produkt")
        add_out.clicked.connect(self._add_output)
        self._out_table = self._table(["Produkt", "Ilość", "Udział kosztu %", ""])
        self._mode = QComboBox()
        self._mode.addItem("Koszt dzielony proporcjonalnie do ilości", MODE_QTY)
        self._mode.addItem("Koszt dzielony wg własnych udziałów %", MODE_MANUAL)
        self._mode.currentIndexChanged.connect(self._render_outputs)
        self._mode_hint = QLabel("")
        self._mode_hint.setObjectName("subtitle")

        # ---- materiały
        self._mat_combo = SearchableItemCombo()
        self._mat_combo.set_items(self._materials, code_fn=lambda m: m.sku,
                                  label_fn=lambda m: m.name + (" (półprodukt)" if getattr(m, "item_type", "") == "produkt" else ""))
        self._mat_qty = self._spin()
        add_mat = QPushButton("Dodaj materiał")
        add_mat.clicked.connect(self._add_material)
        self._mat_table = self._table(["Materiał", "Dostępne", "Do zużycia", ""])

        self._note = QLineEdit()
        self._note.setPlaceholderText("Notatka (opcjonalnie)")
        self._status = QLabel("")
        self._status.setWordWrap(True)

        buttons = QDialogButtonBox()
        ok = buttons.addButton("Zatwierdź produkcję", QDialogButtonBox.AcceptRole)
        ok.setObjectName("primary")
        buttons.addButton("Anuluj", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)

        root = QVBoxLayout(self)
        root.addWidget(intro)
        root.addWidget(self._title("Wyniki produkcji (powstające produkty i materiały)"))
        root.addLayout(self._row(self._out_combo, QLabel("Ilość:"), self._out_qty, add_out))
        root.addWidget(self._out_table, 1)
        root.addWidget(self._mode)
        root.addWidget(self._mode_hint)
        root.addWidget(self._title("Zużywane materiały (łącznie)"))
        root.addLayout(self._row(self._mat_combo, QLabel("Ilość:"), self._mat_qty, add_mat))
        root.addWidget(self._mat_table, 1)
        root.addWidget(self._note)
        root.addWidget(self._status)
        self._preview = QLabel("")
        self._preview.setWordWrap(True)
        self._preview.setTextFormat(Qt.RichText)
        self._preview.setStyleSheet("border:1px solid palette(mid);border-radius:8px;padding:8px;")
        self._preview.hide()
        root.addWidget(self._preview)
        root.addWidget(buttons)
        self._render_outputs()
        self._render_materials()

    # ------------------------------------------------------------ helpers

    @staticmethod
    def _title(text: str) -> QLabel:
        label = QLabel(text)
        label.setStyleSheet("font-weight:700;")
        return label

    @staticmethod
    def _spin() -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(0, 10_000_000)
        s.setDecimals(3)
        s.setGroupSeparatorShown(True)
        return s

    @staticmethod
    def _row(*widgets) -> QHBoxLayout:
        row = QHBoxLayout()
        for i, w in enumerate(widgets):
            row.addWidget(w, 3 if i == 0 else 0)
        return row

    @staticmethod
    def _table(headers) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers)
        t.verticalHeader().setVisible(False)
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionMode(QAbstractItemView.NoSelection)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        return t

    @staticmethod
    def _remove_button(callback) -> QPushButton:
        b = QPushButton("✕")
        b.setFixedWidth(32)
        b.clicked.connect(callback)
        return b

    # ------------------------------------------------------------ produkty

    def _add_output(self) -> None:
        item, qty = self._out_combo.selected_object(), self._out_qty.value()
        if item is None or qty <= 0:
            self._set_status("Wybierz produkt i podaj ilość większą od zera.", True)
            return
        for row in self._outputs:
            if row["item"].id == item.id:
                row["quantity"] += qty
                break
        else:
            self._outputs.append({"item": item, "quantity": qty, "share": 0.0})
            self._equalize_shares()
        self._out_qty.setValue(0)
        self._render_outputs()

    def _equalize_shares(self) -> None:
        total = sum(r["quantity"] for r in self._outputs) or 1.0
        for r in self._outputs:
            r["share"] = round(r["quantity"] / total * 100, 2)

    def _render_outputs(self) -> None:
        manual = self._mode.currentData() == MODE_MANUAL
        t = self._out_table
        t.setRowCount(0)
        t.setRowCount(len(self._outputs))
        for i, r in enumerate(self._outputs):
            t.setItem(i, 0, QTableWidgetItem(f"{r['item'].name}  ({r['item'].unit})"))
            q = QDoubleSpinBox()
            q.setRange(0.001, 10_000_000)
            q.setDecimals(3)
            q.setValue(r["quantity"])
            q.valueChanged.connect(lambda v, row=r: self._qty_changed(row, v))
            t.setCellWidget(i, 1, q)
            if manual:
                s = QDoubleSpinBox()
                s.setRange(0, 100)
                s.setDecimals(2)
                s.setSuffix(" %")
                s.setValue(r["share"])
                s.valueChanged.connect(lambda v, row=r: self._share_changed(row, v))
                t.setCellWidget(i, 2, s)
            else:
                t.removeCellWidget(i, 2)
                total = sum(x["quantity"] for x in self._outputs) or 1.0
                cell = QTableWidgetItem(f"{r['quantity'] / total * 100:.1f} %".replace(".", ","))
                cell.setTextAlignment(RIGHT)
                t.setItem(i, 2, cell)
            t.setCellWidget(i, 3, self._remove_button(lambda _=False, idx=i: self._remove_output(idx)))
        self._mode_hint.setText(
            "Udziały muszą sumować się do 100 %." if manual else
            "Przy różnych jednostkach (np. kg miedzi i kg plastiku o różnej wartości) wybierz własne udziały.")
        self._update_status()

    def _qty_changed(self, row: dict, value: float) -> None:
        row["quantity"] = value
        if self._mode.currentData() != MODE_MANUAL:
            self._refresh_percent_column()
        self._update_status()

    def _share_changed(self, row: dict, value: float) -> None:
        row["share"] = value
        self._update_status()

    def _refresh_percent_column(self) -> None:
        total = sum(x["quantity"] for x in self._outputs) or 1.0
        for i, r in enumerate(self._outputs):
            item = self._out_table.item(i, 2)
            if item is not None:
                item.setText(f"{r['quantity'] / total * 100:.1f} %".replace(".", ","))

    def _remove_output(self, idx: int) -> None:
        if 0 <= idx < len(self._outputs):
            del self._outputs[idx]
            self._render_outputs()

    # ------------------------------------------------------------ materiały

    def _add_material(self) -> None:
        item, qty = self._mat_combo.selected_object(), self._mat_qty.value()
        if item is None or qty <= 0:
            self._set_status("Wybierz materiał i podaj ilość większą od zera.", True)
            return
        for row in self._used:
            if row["item"].id == item.id:
                row["quantity"] += qty
                break
        else:
            self._used.append({"item": item, "quantity": qty})
        self._mat_qty.setValue(0)
        self._render_materials()

    def _render_materials(self) -> None:
        t = self._mat_table
        t.setRowCount(0)
        t.setRowCount(len(self._used))
        for i, r in enumerate(self._used):
            t.setItem(i, 0, QTableWidgetItem(f"{r['item'].name}  ({r['item'].unit})"))
            avail = QTableWidgetItem(fmt_qty(r["item"].stock_quantity))
            avail.setTextAlignment(RIGHT)
            t.setItem(i, 1, avail)
            q = QDoubleSpinBox()
            q.setRange(0.001, 10_000_000)
            q.setDecimals(3)
            q.setValue(r["quantity"])
            q.valueChanged.connect(lambda v, row=r: self._mat_changed(row, v))
            t.setCellWidget(i, 2, q)
            t.setCellWidget(i, 3, self._remove_button(lambda _=False, idx=i: self._remove_material(idx)))
        self._update_status()

    def _mat_changed(self, row: dict, value: float) -> None:
        row["quantity"] = value
        self._update_status()

    def _remove_material(self, idx: int) -> None:
        if 0 <= idx < len(self._used):
            del self._used[idx]
            self._render_materials()

    # ------------------------------------------------------------ walidacja / zapis

    def _problems(self) -> list[str]:
        problems = []
        if not self._outputs:
            problems.append("Dodaj przynajmniej jeden produkt.")
        if not self._used:
            problems.append("Dodaj przynajmniej jeden materiał.")
        made = {r["item"].id for r in self._outputs}
        for r in self._used:
            if r["item"].id in made:
                problems.append(f"„{r['item'].name}” jest jednocześnie zużywany i produkowany — usuń go z jednej listy.")
        for r in self._used:
            if r["quantity"] > r["item"].stock_quantity + 1e-9:
                problems.append(f"Za mało: {r['item'].name} (potrzeba {fmt_qty(r['quantity'])}, "
                                f"jest {fmt_qty(r['item'].stock_quantity)} {r['item'].unit}).")
        if self._mode.currentData() == MODE_MANUAL and self._outputs:
            total = sum(r["share"] for r in self._outputs)
            if abs(total - 100) > 0.01:
                problems.append(f"Udziały kosztu sumują się do {total:.2f} % — muszą dać 100 %.")
        return problems

    def _set_status(self, text: str, error: bool) -> None:
        self._status.setText(text)
        self._status.setStyleSheet("color:#b91c1c;" if error else "color:#16a34a;")

    def _update_preview(self) -> None:
        """Podgląd skutków przed zatwierdzeniem: stany materiałów po zużyciu, koszt i podział na produkty."""
        if not self._outputs or not self._used:
            self._preview.hide()
            return
        nb = "\u00a0"
        lines = ["<b>Skutki zatwierdzenia</b>"]
        total, known = 0.0, True
        for r in self._used:
            it, q = r["item"], r["quantity"]
            after = it.stock_quantity - q
            color = "#b91c1c" if after < -1e-9 else "#16a34a"
            lines.append(f"▼ {it.name}: {fmt_qty(it.stock_quantity)} → <b style='color:{color}'>{fmt_qty(after)}</b> {it.unit}")
            cost = self._cost_getter(it.id) if self._cost_getter else None
            if cost is None:
                known = False
            else:
                total += cost * q
        qty_sum = sum(o["quantity"] for o in self._outputs) or 1.0
        manual = self._mode.currentData() == MODE_MANUAL
        for o in self._outputs:
            it, q = o["item"], o["quantity"]
            line = f"▲ {it.name}: {fmt_qty(it.stock_quantity)} → <b>{fmt_qty(it.stock_quantity + q)}</b> {it.unit}"
            if known:
                share = (o["share"] / 100.0) if manual else (q / qty_sum)
                part = total * share
                line += f"  ·  koszt {fmt_currency(part)}" + (f" ({fmt_currency(part / q)}{nb}/{nb}{it.unit})" if q else "")
            lines.append(line)
        if known:
            lines.append(f"Łączny koszt materiałów: <b>{fmt_currency(total)}</b>")
        else:
            lines.append("<i>Koszt: brak ceny zakupu któregoś materiału — wycena po zatwierdzeniu.</i>")
        self._preview.setText("<br>".join(lines))
        self._preview.show()

    def _update_status(self) -> None:
        self._update_preview()
        problems = self._problems()
        if problems and (self._outputs or self._used):
            self._set_status("\n".join(problems), True)
        elif not problems:
            self._set_status(f"✓  {len(self._outputs)} produkt(y) z {len(self._used)} materiał(ów) — gotowe do zatwierdzenia.", False)
        else:
            self._status.setText("")

    def _save(self) -> None:
        problems = self._problems()
        if problems:
            self._set_status("\n".join(problems), True)
            return
        manual = self._mode.currentData() == MODE_MANUAL
        self.result_data = {
            "outputs": [{"product_id": r["item"].id, "quantity": r["quantity"],
                         **({"share": r["share"]} if manual else {})} for r in self._outputs],
            "materials": [{"material_id": r["item"].id, "quantity": r["quantity"]} for r in self._used],
            "note": self._note.text().strip(),
        }
        self.accept()
