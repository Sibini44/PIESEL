from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from PySide6.QtCore import QAbstractTableModel, QModelIndex, Qt
from PySide6.QtWidgets import QComboBox, QStyledItemDelegate


@dataclass(frozen=True)
class Column:
    """Kolumna tylko do odczytu: naglowek + funkcja pobierajaca (sformatowana)
    wartosc do wyswietlenia z obiektu wiersza."""

    header: str
    accessor: Callable[[Any], Any]


@dataclass(frozen=True)
class EditableColumn(Column):
    """Kolumna edytowalna. `field` to nazwa atrybutu na obiekcie (uzywana do
    odczytu surowej wartosci pod edycje oraz do zbudowania zmiany do zapisu).
    `parser` konwertuje tekst wpisany przez uzytkownika na wlasciwy typ i
    rzuca ValueError przy blednych danych (np. ujemna ilosc)."""

    field: str | None = None
    parser: Callable[[Any], Any] | None = None


class ListTableModel(QAbstractTableModel):
    """Generyczny model tylko do odczytu - jedna klasa obsluguje kazda
    zakladke (Magazyn, Klienci, Sprzedaz, Zakupy, Receptury, Historia
    produkcji). Wystarczy podac liste kolumn i liste obiektow."""

    def __init__(self, columns: Sequence[Column], rows: list[Any] | None = None) -> None:
        super().__init__()
        self._columns = list(columns)
        self._rows: list[Any] = rows or []

    def set_rows(self, rows: list[Any]) -> None:
        self.beginResetModel()
        self._rows = rows
        self.endResetModel()

    def row_object(self, row: int) -> Any:
        return self._rows[row]

    def rowCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._rows)

    def columnCount(self, parent: QModelIndex = QModelIndex()) -> int:
        return 0 if parent.isValid() else len(self._columns)

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole) -> Any:
        if not index.isValid():
            return None
        column = self._columns[index.column()]
        if role == Qt.DisplayRole:
            value = column.accessor(self._rows[index.row()])
            return "" if value is None else str(value)
        if role == Qt.EditRole and isinstance(column, EditableColumn) and column.field:
            return getattr(self._rows[index.row()], column.field)
        return None

    def headerData(self, section: int, orientation: Qt.Orientation, role: int = Qt.DisplayRole) -> Any:
        if role != Qt.DisplayRole or orientation != Qt.Horizontal:
            return None
        return self._columns[section].header


class EditableListTableModel(ListTableModel):
    """Rozszerza ListTableModel o edycje "na zywo" w komorkach tabeli.

    on_edit(obj, field_name, parsed_value) -> bool jest wywolywane po
    udanym sparsowaniu wpisanej wartosci; powinno zapisac zmiane przez
    warstwe serwisowa (np. service.update_item) i zwrocic True/False."""

    def __init__(
        self,
        columns: Sequence[Column],
        rows: list[Any] | None = None,
        on_edit: Callable[[Any, str, Any], bool] | None = None,
    ) -> None:
        super().__init__(columns, rows)
        self._on_edit = on_edit

    def flags(self, index: QModelIndex):
        base = super().flags(index)
        if not index.isValid():
            return base
        column = self._columns[index.column()]
        if isinstance(column, EditableColumn) and column.parser is not None:
            return base | Qt.ItemIsEditable
        return base

    def setData(self, index: QModelIndex, value: Any, role: int = Qt.EditRole) -> bool:
        if role != Qt.EditRole or not index.isValid():
            return False
        column = self._columns[index.column()]
        if not isinstance(column, EditableColumn) or column.parser is None or column.field is None:
            return False
        obj = self._rows[index.row()]
        try:
            parsed = column.parser(value)
        except (ValueError, TypeError):
            return False
        if self._on_edit is None:
            return False
        return self._on_edit(obj, column.field, parsed)


class ComboBoxDelegate(QStyledItemDelegate):
    """Delegat pozwalajacy edytowac komorke za pomoca rozwijanej listy
    zamiast dowolnego tekstu - np. kolumna 'Typ' w Magazynie."""

    def __init__(self, choices: Sequence[str], parent=None) -> None:
        super().__init__(parent)
        self._choices = list(choices)

    def createEditor(self, parent, option, index):
        combo = QComboBox(parent)
        combo.addItems(self._choices)
        return combo

    def setEditorData(self, editor: QComboBox, index: QModelIndex) -> None:
        value = str(index.data(Qt.EditRole) or "")
        position = editor.findText(value)
        if position >= 0:
            editor.setCurrentIndex(position)

    def setModelData(self, editor: QComboBox, model, index: QModelIndex) -> None:
        model.setData(index, editor.currentText(), Qt.EditRole)