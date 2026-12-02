from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (
    QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHeaderView, QLabel,
    QLineEdit, QMessageBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from mini_erp.returns_service import CORRECTION, RETURN, ReturnsError, ReturnsService

from .formatters import fmt_currency, fmt_qty


class CreditNoteDialog(QDialog):
    """Nowy zwrot towaru / korekta ceny do faktury. invoices: [(numer, opis)]; po akceptacji
    result_number i overpaid (nadplata do zwrotu klientowi) są ustawione."""

    def __init__(self, invoices: list[tuple[str, str]], preselect: str | None = None,
                 service: ReturnsService | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Zwrot / korekta faktury")
        self.setMinimumSize(720, 520)
        self._service = service or ReturnsService()
        self._lines = []
        self._spins: list[QDoubleSpinBox] = []
        self.result_number, self.overpaid = "", 0.0

        self._invoice = QComboBox()
        for number, text in invoices:
            self._invoice.addItem(text, number)
        if preselect:
            idx = self._invoice.findData(preselect)
            if idx >= 0:
                self._invoice.setCurrentIndex(idx)
        self._kind = QComboBox()
        self._kind.addItem("Zwrot towaru (klient oddaje)", RETURN)
        self._kind.addItem("Korekta ceny (obniżka wartości)", CORRECTION)
        self._restock = QCheckBox("Przyjmij zwrócony towar z powrotem na magazyn")
        self._restock.setChecked(True)
        self._reason = QLineEdit()
        self._reason.setPlaceholderText("Powód (np. reklamacja, uszkodzenie, rabat)")
        self._hint = QLabel("")
        self._hint.setObjectName("subtitle")
        self._hint.setWordWrap(True)

        self._table = QTableWidget(0, 6)
        self._table.setHorizontalHeaderLabels(["Pozycja", "Sprzedano", "Cena", "Już skorygowano", "Do zwrotu / korekty", "Wartość"])
        self._table.verticalHeader().setVisible(False)
        self._table.setEditTriggers(QTableWidget.NoEditTriggers)
        self._table.setSelectionMode(QTableWidget.NoSelection)
        self._table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._total = QLabel("")
        self._total.setStyleSheet("font-weight:700;")

        form = QFormLayout()
        form.addRow("Faktura:", self._invoice)
        form.addRow("Rodzaj:", self._kind)
        form.addRow("", self._restock)
        form.addRow("Powód:", self._reason)
        buttons = QDialogButtonBox()
        ok = buttons.addButton("Wystaw korektę", QDialogButtonBox.AcceptRole)
        ok.setObjectName("primary")
        buttons.addButton("Anuluj", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self._accept)
        buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addWidget(self._hint)
        root.addWidget(self._table, 1)
        root.addWidget(self._total)
        root.addWidget(buttons)
        self._invoice.currentIndexChanged.connect(self._load)
        self._kind.currentIndexChanged.connect(self._load)
        self._load()

    def _is_return(self) -> bool:
        return self._kind.currentData() == RETURN

    def _load(self) -> None:
        self._lines = self._service.returnable_lines(self._invoice.currentData() or "")
        ret = self._is_return()
        self._restock.setVisible(ret)
        self._table.horizontalHeader().model().setHeaderData(
            4, Qt.Horizontal, "Ilość do zwrotu" if ret else "Kwota obniżki")
        self._hint.setText(
            "Wpisz ilości zwracane przez klienta. Wartość = ilość × cena z faktury; faktura zostaje bez zmian, "
            "a jej należność i przychód maleją o wartość korekty." if ret else
            "Wpisz kwotę, o którą obniżasz wartość pozycji (np. rabat po fakcie). Magazyn się nie zmienia.")
        self._table.setRowCount(len(self._lines))
        self._spins = []
        for r, l in enumerate(self._lines):
            done = (f"{fmt_qty(l.returned_qty, 3)} / {fmt_currency(l.credited)}" if l.credited else "—")
            for c, text in enumerate([l.name, f"{fmt_qty(l.quantity, 3)} {l.unit}", fmt_currency(l.unit_price), done]):
                self._table.setItem(r, c, QTableWidgetItem(text))
            spin = QDoubleSpinBox()
            spin.setDecimals(3 if ret else 2)
            spin.setMaximum(l.left_qty if ret else l.left_amount)
            spin.setEnabled(l.left_qty > 0 if ret else l.left_amount > 0)
            spin.valueChanged.connect(self._sum)
            self._table.setCellWidget(r, 4, spin)
            self._table.setItem(r, 5, QTableWidgetItem("—"))
            self._spins.append(spin)
        self._sum()

    def _line_value(self, l, v: float) -> float:
        if v <= 0:
            return 0.0
        if not self._is_return():
            return v
        return l.left_amount if abs(v - l.left_qty) < 1e-9 else round(v * l.unit_price, 2)

    def _sum(self) -> None:
        total = 0.0
        for r, (l, spin) in enumerate(zip(self._lines, self._spins)):
            value = self._line_value(l, spin.value())
            total += value
            self._table.item(r, 5).setText(fmt_currency(value) if value else "—")
        self._total.setText(f"Wartość korekty: −{fmt_currency(total)}")

    def _accept(self) -> None:
        ret = self._is_return()
        lines = [{"sale_id": l.sale_id, "quantity": s.value() if ret else 0, "amount": 0 if ret else s.value()}
                 for l, s in zip(self._lines, self._spins)]
        try:
            self.result_number, self.overpaid = self._service.create_note(
                self._invoice.currentData(), self._kind.currentData(), lines,
                restock=self._restock.isChecked(), reason=self._reason.text())
        except ReturnsError as e:
            QMessageBox.warning(self, "Korekta", str(e))
            return
        self.accept()
