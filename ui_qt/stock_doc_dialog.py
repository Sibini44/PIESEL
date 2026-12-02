from __future__ import annotations

from ui_qt.ux_state import recall, remember
from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from mini_erp.warehouse_service import MM, RW, RW_REASONS, WarehouseError, WarehouseService

from .formatters import fmt_qty


class StockDocDialog(QDialog):
    """Nowy dokument MM (przesunięcie między magazynami) lub RW (rozchód wewnętrzny).
    Po akceptacji result_number zawiera numer dokumentu."""

    def __init__(self, kind: str, service: WarehouseService, parent=None) -> None:
        super().__init__(parent)
        self._kind, self._service = kind, service
        self.result_number = ""
        self._lines: list[dict] = []
        self.setWindowTitle("Nowe przesunięcie MM" if kind == MM else "Nowy rozchód wewnętrzny RW")
        self.setMinimumSize(640, 520)
        self._warehouses = service.list_warehouses()
        self._rows = service.stock_matrix()

        self._from = QComboBox()
        for w in self._warehouses:
            self._from.addItem(w.name, w.id)
        self._to = QComboBox()
        for w in self._warehouses:
            self._to.addItem(w.name, w.id)
        if kind == MM and self._to.count() > 1:
            self._to.setCurrentIndex(1)
        self._reason = QComboBox()
        self._reason.addItems(RW_REASONS)
        self._note = QLineEdit()
        self._note.setPlaceholderText("Uwagi (opcjonalnie)")

        self._item = QComboBox()
        self._item.setEditable(True)
        self._item.setInsertPolicy(QComboBox.NoInsert)
        self._avail = QLabel("")
        self._avail.setObjectName("subtitle")
        self._qty = QDoubleSpinBox()
        self._qty.setDecimals(3)
        self._qty.setRange(0, 1_000_000)
        add = QPushButton("Dodaj pozycję")
        add.clicked.connect(self._add_line)

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Kod", "Pozycja", "Ilość", ""])
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)

        form = QFormLayout()
        form.addRow("Z magazynu:" if kind == MM else "Magazyn:", self._from)
        if kind == MM:
            form.addRow("Do magazynu:", self._to)
        else:
            form.addRow("Powód:", self._reason)
        form.addRow("Uwagi:", self._note)
        pick = QHBoxLayout()
        pick.addWidget(self._item, 3)
        pick.addWidget(QLabel("Ilość:"))
        pick.addWidget(self._qty, 1)
        pick.addWidget(add)

        buttons = QDialogButtonBox()
        ok = buttons.addButton("Wystaw dokument", QDialogButtonBox.AcceptRole)
        ok.setObjectName("primary")
        buttons.addButton("Anuluj", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addLayout(pick)
        root.addWidget(self._avail)
        root.addWidget(self._table, 1)
        root.addWidget(buttons)
        self._from.currentIndexChanged.connect(self._source_changed)
        self._item.currentIndexChanged.connect(self._show_avail)
        self._restore_last_choices()
        self._source_changed()

    def _restore_last_choices(self) -> None:
        """Podpowiada to, co użytkownik wybrał poprzednio (magazyn źródłowy/docelowy, powód RW)."""
        for combo, key, by_data in ((self._from, "doc_from", True), (self._to, "doc_to", True),
                                    (self._reason, "rw_reason", False)):
            val = recall(f"{self._kind}/{key}")
            if val is None:
                continue
            idx = combo.findData(val) if by_data else combo.findText(str(val))
            if idx >= 0:
                combo.setCurrentIndex(idx)

    def _remember_choices(self) -> None:
        remember(f"{self._kind}/doc_from", self._from.currentData())
        if self._kind == MM:
            remember(f"{self._kind}/doc_to", self._to.currentData())
        else:
            remember(f"{self._kind}/rw_reason", self._reason.currentText())

    def _source_changed(self) -> None:
        wid = self._from.currentData()
        self._item.clear()
        for r in self._rows:
            qty = self._service.available_for(r.item_id, wid)
            if qty > 1e-9:
                self._item.addItem(f"{r.sku} — {r.name}  ({fmt_qty(qty)} {r.unit})", r.item_id)
        self._lines.clear()
        self._render()
        self._show_avail()

    def _show_avail(self) -> None:
        item_id = self._item.currentData()
        if item_id is None:
            self._avail.setText("Brak pozycji ze stanem w wybranym magazynie.")
            return
        qty = self._service.available_for(item_id, self._from.currentData())
        used = sum(l["quantity"] for l in self._lines if l["item_id"] == item_id)
        self._avail.setText(f"Dostępne w magazynie: {fmt_qty(qty - used)}")

    def _add_line(self) -> None:
        item_id = self._item.currentData()
        qty = self._qty.value()
        if item_id is None or qty <= 0:
            return
        avail = self._service.available_for(item_id, self._from.currentData())
        used = sum(l["quantity"] for l in self._lines if l["item_id"] == item_id)
        if qty + used > avail + 1e-9:
            QMessageBox.warning(self, "Za mało towaru", f"W magazynie dostępne: {fmt_qty(avail - used)}.")
            return
        for l in self._lines:
            if l["item_id"] == item_id:
                l["quantity"] += qty
                break
        else:
            self._lines.append({"item_id": item_id, "quantity": qty})
        self._qty.setValue(0)
        self._render()
        self._show_avail()

    def _render(self) -> None:
        by_id = {r.item_id: r for r in self._rows}
        self._table.setRowCount(len(self._lines))
        for i, l in enumerate(self._lines):
            r = by_id[l["item_id"]]
            self._table.setItem(i, 0, QTableWidgetItem(r.sku))
            self._table.setItem(i, 1, QTableWidgetItem(r.name))
            q = QTableWidgetItem(f"{fmt_qty(l['quantity'])} {r.unit}")
            q.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
            self._table.setItem(i, 2, q)
            btn = QPushButton("Usuń")
            btn.clicked.connect(lambda _=False, idx=i: self._remove(idx))
            self._table.setCellWidget(i, 3, btn)

    def _remove(self, idx: int) -> None:
        if 0 <= idx < len(self._lines):
            del self._lines[idx]
            self._render()
            self._show_avail()

    def _accept(self) -> None:
        if not self._lines:
            QMessageBox.information(self, "Dokument", "Dodaj przynajmniej jedną pozycję.")
            return
        try:
            if self._kind == MM:
                self.result_number = self._service.create_mm(
                    self._from.currentData(), self._to.currentData(), self._lines, self._note.text().strip())
            else:
                self.result_number = self._service.create_rw(
                    self._from.currentData(), self._lines, self._reason.currentText(), self._note.text().strip())
        except WarehouseError as e:
            QMessageBox.warning(self, "Dokument", str(e))
            return
        self._remember_choices()
        self.accept()
