"""
Reużywalny widget wyboru pozycji z prostym polem wyszukiwania nad zwykłym,
nieedytowalnym QComboBox — zamiast przewijania długiej rozwijanej listy,
użytkownik wpisuje fragment nazwy albo krótkiego kodu (SKU) w polu nad
listą, a sama lista rozwijana się zawęża. Dropdown dziala dokladnie tak
jak zwykly QComboBox (klik -> lista -> wybor) - nie jest edytowalny, wiec
nie ma tu autocomplete/popupow, tylko proste filtrowanie widocznych pozycji.

Uzywane w Sprzedazy (wybor klienta/produktu), Zakupach, Przyjeciach (PZ),
docelowo tez w innych modulach.
"""
from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QSortFilterProxyModel, Qt, Signal
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QComboBox, QLineEdit, QVBoxLayout, QWidget


class SearchableItemCombo(QWidget):
    """
    Pole wyszukiwania + zwykly (nieedytowalny) QComboBox pod spodem. Wpisanie
    tekstu w pole wyszukiwania zaweza liste pozycji widocznych w combo -
    sam combo dziala normalnie (klik strzalka -> lista -> wybor myszka lub
    strzalkami).

    Uzycie:
        combo = SearchableItemCombo()
        combo.set_items(service.list_items(), label_fn=lambda i: i.name,
                        code_fn=lambda i: i.sku)
        ...
        wybrany_produkt = combo.selected_object()  # None jesli nic nie wybrano

    Dla kompatybilnosci z kodem pisanym pod zwykly QComboBox udostepnia
    rowniez: insertItem(), setCurrentIndex(), currentIndex(), count() oraz
    sygnal currentIndexChanged (przekazywane do/z wewnetrznego QComboBox).
    """

    _OBJECT_ROLE = Qt.UserRole + 1
    currentIndexChanged = Signal(int)

    def __init__(self, parent=None) -> None:
        super().__init__(parent)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(3)

        self._search_edit = QLineEdit()
        self._search_edit.setPlaceholderText("Szukaj (nazwa lub kod)…")
        self._search_edit.setClearButtonEnabled(True)
        layout.addWidget(self._search_edit)

        self._combo = QComboBox()
        self._combo.setEditable(False)
        layout.addWidget(self._combo)

        self._source_model = QStandardItemModel(self)
        self._proxy_model = QSortFilterProxyModel(self)
        self._proxy_model.setSourceModel(self._source_model)
        self._proxy_model.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self._proxy_model.setFilterKeyColumn(0)
        self._combo.setModel(self._proxy_model)

        self._objects: list[Any] = []

        self._search_edit.textChanged.connect(self._on_search_changed)
        self._combo.currentIndexChanged.connect(self.currentIndexChanged)

    def _on_search_changed(self, text: str) -> None:
        self._proxy_model.setFilterFixedString(text)
        if self._combo.count() > 0:
            self._combo.setCurrentIndex(0)

    def set_items(
        self,
        objects: list[Any],
        label_fn: Callable[[Any], str],
        code_fn: Callable[[Any], str] | None = None,
    ) -> None:
        """Wypelnia liste. code_fn (opcjonalne) dopisuje kod przed nazwa,
        np. 'SR-1 — Śruba M6x20', zeby mozna bylo szukac po jednym i drugim."""
        self._objects = list(objects)
        self._source_model.clear()
        for obj in self._objects:
            label = label_fn(obj)
            if code_fn:
                code = code_fn(obj)
                display = f"{code} — {label}" if code else label
            else:
                display = label
            item = QStandardItem(display)
            item.setData(obj, self._OBJECT_ROLE)
            self._source_model.appendRow(item)

        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        self._proxy_model.setFilterFixedString("")

    def selected_object(self) -> Any | None:
        """Zwraca obiekt aktualnie zaznaczony w combo, albo None jesli lista
        jest pusta (np. filtr wyszukiwania nic nie zostawil)."""
        idx = self._combo.currentIndex()
        if idx < 0:
            return None
        return self._combo.itemData(idx, self._OBJECT_ROLE)

    def select_object(self, obj: Any) -> None:
        """Ustawia combo na konkretny obiekt (np. przy edycji istniejacego
        wpisu) - dopasowanie po tozsamosci obiektu w liscie. Czysci filtr
        wyszukiwania, zeby dana pozycja na pewno byla widoczna."""
        self._search_edit.blockSignals(True)
        self._search_edit.clear()
        self._search_edit.blockSignals(False)
        self._proxy_model.setFilterFixedString("")

        for row in range(self._source_model.rowCount()):
            item = self._source_model.item(row)
            if item.data(self._OBJECT_ROLE) is obj:
                proxy_index = self._proxy_model.mapFromSource(self._source_model.indexFromItem(item))
                self._combo.setCurrentIndex(proxy_index.row())
                return
        self._combo.setCurrentIndex(-1)

    # -- kompatybilnosc z API zwyklego QComboBox, uzywana w istniejacych
    #    dialogach (PurchaseDialog dodaje recznie pozycje "brak klienta") --

    def insertItem(self, index: int, text: str, data: Any = None) -> None:
        item = QStandardItem(text)
        item.setData(data, self._OBJECT_ROLE)
        self._source_model.insertRow(index, item)

    def setCurrentIndex(self, index: int) -> None:
        self._combo.setCurrentIndex(index)

    def currentIndex(self) -> int:
        return self._combo.currentIndex()

    def count(self) -> int:
        return self._combo.count()
