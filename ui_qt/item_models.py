"""Modele i walidatory pozycji magazynowych (wydzielone z main_window.py)."""
from __future__ import annotations

from typing import Any
from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor, QFont
from .formatters import fmt_qty
from .models import EditableColumn, EditableListTableModel


# ---------------------------------------------------------------------------
# Walidatory edycji inline
# ---------------------------------------------------------------------------

def parse_required_text(value: Any) -> str:
    text = str(value).strip()
    if not text:
        raise ValueError("Pole nie może być puste.")
    return text

def parse_optional_text(value: Any) -> str:
    return str(value).strip()

def parse_non_negative_float(value: Any) -> float:
    number = float(str(value).strip().replace(" ", "").replace("\xa0", "").replace(" ", "").replace(",", "."))
    if number < 0:
        raise ValueError("Wartość nie może być ujemna.")
    return number

# ---------------------------------------------------------------------------
# Kolumny tabel
# ---------------------------------------------------------------------------

def is_low_stock(item) -> bool:
    """Pozycja do uzupełnienia: ma ustawiony próg i stan spadł poniżej niego (równo z progiem = ok)
    (ta sama reguła co alert w erp_checks.find_low_stock_items; usługi pomijamy)."""
    return (item.item_type != "usluga" and (item.min_quantity or 0) > 0
            and item.stock_quantity < item.min_quantity - 1e-9)

class ItemsModel(EditableListTableModel):
    """Magazyn: kolumny wyceny (ostatnie dwie) wyrównane do prawej, a stan
    poniżej minimum podświetlony na czerwono."""

    VALUE_COLUMNS = (6, 7, 8, 9, 10)
    STOCK_COLUMN = 3
    RESERVED_COLUMN = 8
    reserved: dict = {}      # {id_pozycji: ilosc zarezerwowana} - ustawiane w MainWindow.refresh

    def data(self, index, role=Qt.DisplayRole):
        if role == Qt.TextAlignmentRole and index.isValid() and index.column() in self.VALUE_COLUMNS:
            return int(Qt.AlignRight | Qt.AlignVCenter)
        if index.isValid() and index.column() == self.RESERVED_COLUMN and role == Qt.ForegroundRole:
            item = self.row_object(index.row())
            if self.reserved.get(item.id, 0.0) > item.stock_quantity + 1e-9:
                return QColor("#dc2626")     # zarezerwowano wiecej niz jest na stanie
        if index.isValid() and index.column() == self.STOCK_COLUMN and role in (
                Qt.ForegroundRole, Qt.FontRole, Qt.ToolTipRole):
            item = self.row_object(index.row())
            if is_low_stock(item):
                if role == Qt.ForegroundRole:
                    return QColor("#dc2626")
                if role == Qt.FontRole:
                    font = QFont()
                    font.setBold(True)
                    return font
                return f"Do uzupełnienia: stan {fmt_qty(item.stock_quantity)}, minimum {fmt_qty(item.min_quantity)}"
        return super().data(index, role)

class ItemsProxy(QSortFilterProxyModel):
    """Kolumny wyceny sortują się po liczbie, a nie po tekście „1 234,56 zł”."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.number_keys: dict = {}   # {kolumna: funkcja(obiekt_pozycji) -> liczba}
        self.only_low = False         # filtr "Do uzupełnienia"

    def filterAcceptsRow(self, source_row, source_parent) -> bool:
        if self.only_low and not is_low_stock(self.sourceModel().row_object(source_row)):
            return False
        return super().filterAcceptsRow(source_row, source_parent)

    def lessThan(self, left, right) -> bool:
        key = self.number_keys.get(left.column())
        if key is not None:
            model = self.sourceModel()
            return key(model.row_object(left.row())) < key(model.row_object(right.row()))
        return super().lessThan(left, right)

# Usluga: pozycja magazynowa bez stanu (sprzedawana i kupowana, ale nie liczona w magazynie)
SERVICE = "usluga"

ITEM_COLUMNS = [
    EditableColumn("Kod",   lambda i: i.sku,           field="sku",            parser=parse_required_text),
    EditableColumn("Nazwa", lambda i: i.name,          field="name",           parser=parse_required_text),
    EditableColumn("Typ",   lambda i: i.item_type,     field="item_type",      parser=parse_required_text),
    EditableColumn("Stan",  lambda i: "—" if i.item_type == SERVICE else fmt_qty(i.stock_quantity), field="stock_quantity", parser=parse_non_negative_float),
    EditableColumn("Jedn.", lambda i: i.unit,          field="unit",           parser=parse_optional_text),
    EditableColumn("Min.",  lambda i: "—" if i.item_type == SERVICE else fmt_qty(i.min_quantity), field="min_quantity", parser=parse_non_negative_float),
]
