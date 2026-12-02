from __future__ import annotations

from datetime import date, timedelta

from PySide6.QtCore import QDate, QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QWidget,
)


class DateRangeProxyModel(QSortFilterProxyModel):
    """Proxy model filtrujacy wiersze wedlug zakresu dat ORAZ tekstu wyszukiwania
    (dowolna kolumna). Oba filtry dzialaja jednoczesnie (logiczne AND).

    Zaklada, ze data jest w kolumnie `date_column` (domyslnie 0) jako string
    w formacie SQLite: 'YYYY-MM-DD HH:MM:SS' lub 'YYYY-MM-DD'.
    """

    def __init__(self, date_column: int = 0, parent=None) -> None:
        super().__init__(parent)
        self._date_col = date_column
        self._date_from: str | None = None
        self._date_to: str | None = None
        self._search_text: str = ""
        self._predicate = None          # funkcja(obiekt_wiersza) -> bool; None = bez filtra

    def set_predicate(self, predicate) -> None:
        """Dodatkowy filtr na obiekcie wiersza (np. szybkie chipy: nieopłacone)."""
        self._predicate = predicate
        self.invalidateFilter()

    # --- daty ---
    def set_range(self, date_from: date | None, date_to: date | None) -> None:
        self._date_from = date_from.strftime("%Y-%m-%d") if date_from else None
        self._date_to   = date_to.strftime("%Y-%m-%d 23:59:59") if date_to else None
        self.invalidateFilter()

    def clear_range(self) -> None:
        self._date_from = None
        self._date_to   = None
        self.invalidateFilter()

    # --- tekst ---
    def set_search_text(self, text: str) -> None:
        self._search_text = text.strip().lower()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        model = self.sourceModel()

        if self._predicate is not None:
            try:
                if not self._predicate(model.row_object(source_row)):
                    return False
            except Exception:
                pass

        # Filtr daty
        if self._date_from is not None or self._date_to is not None:
            idx = model.index(source_row, self._date_col, source_parent)
            value = str(model.data(idx, Qt.DisplayRole) or "")
            if not value:
                return False
            if self._date_from and value < self._date_from:
                return False
            if self._date_to and value > self._date_to:
                return False

        # Filtr tekstowy — przeszukuje wszystkie kolumny wiersza
        if self._search_text:
            found = False
            for col in range(model.columnCount()):
                idx = model.index(source_row, col, source_parent)
                cell = str(model.data(idx, Qt.DisplayRole) or "").lower()
                if self._search_text in cell:
                    found = True
                    break
            if not found:
                return False

        return True


class DateFilterBar(QWidget):
    """Prosty pasek filtra nad tabela: pole wyszukiwania + jedna lista okresow.

    Wszystko dziala na biezaco (bez przyciskow). Pola Od/Do pokazuja sie
    dopiero po wybraniu "Wlasny zakres...".

    Uzycie (bez zmian wzgledem poprzedniej wersji):
        bar = DateFilterBar(self._proxy)
    """

    _PRESETS = ["Cały okres", "Ten miesiąc", "Ostatnie 30 dni", "Ten rok", "Własny zakres…"]

    def __init__(self, proxy: DateRangeProxyModel, parent=None,
                 search_placeholder: str = "Szukaj…") -> None:
        super().__init__(parent)
        self._proxy = proxy

        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(8)

        self._search = QLineEdit()
        self._search.setPlaceholderText(search_placeholder)
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(340)
        self._search.setMinimumWidth(230)
        self._search.textChanged.connect(self._on_search_changed)
        layout.addWidget(self._search)

        self._preset = QComboBox()
        self._preset.addItems(self._PRESETS)
        self._preset.currentIndexChanged.connect(self._on_preset_changed)
        layout.addWidget(self._preset)

        # Pola wlasnego zakresu - ukryte, dopoki ich nie potrzeba
        self._custom = QWidget()
        custom_lay = QHBoxLayout(self._custom)
        custom_lay.setContentsMargins(0, 0, 0, 0)
        custom_lay.setSpacing(6)
        custom_lay.addWidget(QLabel("Od:"))
        self._from = QDateEdit()
        self._from.setCalendarPopup(True)
        self._from.setDate(QDate(date.today().year, 1, 1))
        self._from.setDisplayFormat("dd.MM.yyyy")
        custom_lay.addWidget(self._from)
        custom_lay.addWidget(QLabel("Do:"))
        self._to = QDateEdit()
        self._to.setCalendarPopup(True)
        self._to.setDate(QDate.currentDate())
        self._to.setDisplayFormat("dd.MM.yyyy")
        custom_lay.addWidget(self._to)
        self._custom.hide()
        self._from.dateChanged.connect(self._apply_custom)
        self._to.dateChanged.connect(self._apply_custom)
        layout.addWidget(self._custom)

        self._count_label = QLabel("")
        self._count_label.setObjectName("subtitle")
        layout.addWidget(self._count_label)
        layout.addStretch(1)

        proxy.rowsInserted.connect(self._update_count)
        proxy.rowsRemoved.connect(self._update_count)
        proxy.modelReset.connect(self._update_count)

    def _on_search_changed(self, text: str) -> None:
        self._proxy.set_search_text(text)
        self._update_count()

    def _on_preset_changed(self, index: int) -> None:
        today = date.today()
        self._custom.setVisible(index == 4)
        if index == 0:
            self._proxy.clear_range()
        elif index == 1:
            self._proxy.set_range(today.replace(day=1), today)
        elif index == 2:
            self._proxy.set_range(today - timedelta(days=30), today)
        elif index == 3:
            self._proxy.set_range(date(today.year, 1, 1), today)
        else:
            self._apply_custom()
        self._update_count()

    def _apply_custom(self, *_args) -> None:
        if self._preset.currentIndex() != 4:
            return
        self._proxy.set_range(self._from.date().toPython(), self._to.date().toPython())
        self._update_count()

    def _update_count(self, *_args) -> None:
        visible = self._proxy.rowCount()
        total = self._proxy.sourceModel().rowCount() if self._proxy.sourceModel() else 0
        active = bool(self._proxy._date_from or self._proxy._date_to or self._proxy._search_text)
        self._count_label.setText(f"Wyników: {visible} z {total}" if active else "")
