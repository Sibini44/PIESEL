"""
Reużywalny QComboBox z dynamicznym wyszukiwaniem (autocomplete) — zamiast
przewijania długiej rozwijanej listy, użytkownik wpisuje fragment nazwy albo
krótkiego kodu (SKU), a lista się filtruje w locie.

Uzywane w Sprzedazy (wybor klienta/produktu), Zakupach, Przyjeciach (PZ),
docelowo tez w innych modulach - stad ogolna nazwa i brak zaleznosci od
konkretnego modelu domenowego (Item, Client, ...).

WAZNE: sam combo trzyma dane w QStandardItemModel + QSortFilterProxyModel
(a nie w domyslnym wewnetrznym modelu QComboBox), zeby wpisywany tekst
filtrowal RZECZYWISCIE widoczna liste - takze te pokazywana po kliknieciu
strzalki rozwijajacej, nie tylko podpowiedzi w osobnym popupie completer'a.
Bez tego strzalka zawsze pokazywala pelna, niefiltrowana liste, co wygladalo
jak zwykly dropdown bez wyszukiwania.
"""
from __future__ import annotations

from typing import Any, Callable

from PySide6.QtCore import QSortFilterProxyModel, Qt
from PySide6.QtGui import QStandardItem, QStandardItemModel
from PySide6.QtWidgets import QComboBox, QCompleter


class SearchableItemCombo(QComboBox):
    """
    ComboBox z wpisywalnym polem, gdzie WPISYWANIE FILTRUJE TA SAMA liste,
    ktora pokazuje sie po kliknieciu strzalki - nie tylko oddzielny popup
    podpowiedzi.

    Uzycie:
        combo = SearchableItemCombo()
        combo.set_items(service.list_items(), label_fn=lambda i: i.name,
                        code_fn=lambda i: i.sku)
        ...
        wybrany_produkt = combo.selected_object()  # None jesli nic nie pasuje
    """

    _OBJECT_ROLE = Qt.UserRole + 1

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setEditable(True)
        self.setInsertPolicy(QComboBox.NoInsert)
        self.setMaxVisibleItems(12)

        self._source_model = QStandardItemModel(self)
        self._proxy_model = QSortFilterProxyModel(self)
        self._proxy_model.setSourceModel(self._source_model)
        self._proxy_model.setFilterCaseSensitivity(Qt.CaseInsensitive)
        self._proxy_model.setFilterKeyColumn(0)
        self.setModel(self._proxy_model)

        # Completer korzysta z TEGO SAMEGO (przefiltrowanego) modelu, wiec
        # podpowiedzi pod polem tekstowym i lista pod strzalka sa zawsze
        # spojne ze soba.
        completer = QCompleter(self._proxy_model, self)
        completer.setCompletionMode(QCompleter.PopupCompletion)
        completer.setCaseSensitivity(Qt.CaseInsensitive)
        completer.setFilterMode(Qt.MatchContains)
        self.setCompleter(completer)

        self._objects: list[Any] = []
        self.lineEdit().textEdited.connect(self._on_text_edited)

    def _on_text_edited(self, text: str) -> None:
        # Substring, niewrazliwe na wielkosc liter (zgodnie z ustawieniami
        # filterCaseSensitivity powyzej) - dziala tez dla samego kodu SKU
        # wpisanego w dowolnym miejscu tekstu.
        self._proxy_model.setFilterFixedString(text)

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

        self._proxy_model.setFilterFixedString("")
        self.setCurrentIndex(-1)
        self.lineEdit().clear()

    def selected_object(self) -> Any | None:
        """Zwraca obiekt odpowiadajacy aktualnie wpisanemu/wybranemu tekstowi,
        albo None jesli tekst nie odpowiada zadnej pozycji z listy (np.
        uzytkownik wpisal cos i nie wybral podpowiedzi)."""
        idx = self.currentIndex()
        if idx >= 0 and self.itemText(idx) == self.currentText():
            return self.itemData(idx, self._OBJECT_ROLE)

        text = self.currentText().strip().lower()
        if not text:
            return None

        # Jesli filtr zawezil widoczna liste do JEDNEJ pozycji, traktujemy to
        # jako wybor - uzytkownik nie musi jawnie klikac podpowiedzi, gdy
        # wpisany fragment juz jednoznacznie wskazuje pozycje.
        if self.count() == 1:
            return self.itemData(0, self._OBJECT_ROLE)

        # Szukamy w PELNEJ liscie (nie tylko w aktualnie przefiltrowanym
        # widoku), zeby dokladne dopasowanie zadzialalo nawet gdy filtr
        # proxy z jakiegos powodu akurat nic nie pokazuje.
        for row in range(self._source_model.rowCount()):
            item = self._source_model.item(row)
            if item.text().lower() == text:
                return item.data(self._OBJECT_ROLE)
        return None

    def select_object(self, obj: Any) -> None:
        """Ustawia combo na konkretny obiekt (np. przy edycji istniejacego
        wpisu) - dopasowanie po tozsamosci obiektu w liscie."""
        self._proxy_model.setFilterFixedString("")
        for row in range(self._source_model.rowCount()):
            item = self._source_model.item(row)
            if item.data(self._OBJECT_ROLE) is obj:
                proxy_index = self._proxy_model.mapFromSource(self._source_model.indexFromItem(item))
                self.setCurrentIndex(proxy_index.row())
                return
        self.setCurrentIndex(-1)
