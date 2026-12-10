from __future__ import annotations

import csv
import hashlib
import re
from typing import Callable

from PySide6.QtCore import QByteArray, QModelIndex, QSettings, QTimer, Qt
from PySide6.QtGui import QColor, QKeySequence, QPalette
from PySide6.QtWidgets import (
    QAbstractItemView,
    QApplication,
    QFileDialog,
    QHeaderView,
    QLabel,
    QMenu,
    QPushButton, QStyledItemDelegate, QTableView,
)
import logging

_log = logging.getLogger(__name__)


_NUM = re.compile(r"^[+\-−–]?\s*\d[\d\s\u00a0.,]*\s*(zł|PLN|%)?$")
_NEG = re.compile(r"^[\-−–]\s*\d")


class _FormatDelegate(QStyledItemDelegate):
    """Spójne formatowanie w całej aplikacji: kwoty i procenty wyrównane do prawej,
    wartości ujemne na czerwono (gdy widok nie ustawił własnego koloru/wyrównania)."""

    def initStyleOption(self, option, index) -> None:
        super().initStyleOption(option, index)
        text = option.text.strip()
        if not text or not _NUM.match(text):
            return
        if index.data(Qt.TextAlignmentRole) is None and text.endswith(("zł", "PLN", "%")):
            option.displayAlignment = Qt.AlignRight | Qt.AlignVCenter
        if _NEG.match(text) and index.data(Qt.ForegroundRole) is None:
            option.palette.setColor(QPalette.Text, QColor("#dc2626"))
            option.palette.setColor(QPalette.HighlightedText, QColor("#fecaca"))


class PieselTableView(QTableView):
    """QTableView z ulepszeniami UX stosowanymi w calej aplikacji:

    • Pusty stan — gdy tabela jest pusta widac komunikat zamiast bialej przestrzeni
    • Ctrl+C — kopiuje zaznaczone komorki do schowka jako TSV
    • Delete — wywoluje on_delete_request jesli podano
    • Prawy klik — menu kontekstowe (Edytuj / Usun / Kopiuj)
    • Przenoszenie kolumn — setSectionsMovable(True)
    """

    def __init__(
        self,
        empty_text: str = "Brak danych",
        on_edit_request: Callable | None = None,
        on_delete_request: Callable | None = None,
        parent=None,
    ) -> None:
        super().__init__(parent)
        self._on_edit   = on_edit_request
        self._on_delete = on_delete_request

        # Pusty stan
        self._empty_label = QLabel(empty_text, self)
        self._empty_label.setAlignment(Qt.AlignCenter)
        self._empty_label.setObjectName("subtitle")
        self._empty_label.setWordWrap(True)
        self._empty_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._empty_label.hide()
        # Przycisk akcji pod komunikatem pustego stanu (np. „+ Nowa sprzedaż”)
        self._empty_action = QPushButton(self)
        self._empty_action.setObjectName("primary")
        self._empty_action.setCursor(Qt.PointingHandCursor)
        self._empty_action.hide()
        self._empty_action_cb = None
        self._empty_text = empty_text
        self._empty_action.clicked.connect(lambda: self._empty_action_cb and self._empty_action_cb())

        # Domyslne ustawienia tabeli
        self.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.setSelectionMode(QAbstractItemView.SingleSelection)
        self.setAlternatingRowColors(True)
        # Czytelniej bez siatki: wiersze rozdzielaja paski, a pusty naglowek wierszy (model nie ma
        # numerow) zostawial tylko waski, pusty pasek po lewej.
        self.setShowGrid(False)
        self.verticalHeader().setVisible(False)
        self.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.horizontalHeader().setSectionsMovable(True)  # ruchome kolumny
        self.setSortingEnabled(True)
        self.setItemDelegate(_FormatDelegate(self))
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._context_menu)

        # Dwuklik = edycja
        if on_edit_request:
            self.doubleClicked.connect(lambda _: on_edit_request())

        # Zapamietany uklad (szerokosci, kolejnosc kolumn, sortowanie) - wlaczany po pierwszym pokazaniu,
        # gdy konstruktory widokow skonczyly juz ustawiac tryby kolumn.
        self._layout_key = "table/" + hashlib.md5(empty_text.encode("utf-8")).hexdigest()[:12]
        self._layout_ready = False
        self._save_timer = QTimer(self)
        self._save_timer.setSingleShot(True)
        self._save_timer.setInterval(600)
        self._save_timer.timeout.connect(self._save_layout)

    def set_layout_key(self, key: str) -> None:
        """Wlasny, czytelny klucz zapisu ukladu (domyslnie wyliczany z tekstu pustego stanu)."""
        self._layout_key = f"table/{key}"

    def showEvent(self, event) -> None:
        super().showEvent(event)
        if self._layout_ready or self.model() is None:
            return
        self._layout_ready = True
        header = self.horizontalHeader()
        self._default_state = header.saveState()
        raw = QSettings("PIESEL", "ui_layout").value(self._layout_key)
        if isinstance(raw, (QByteArray, bytes)) and header.count() > 0:
            try:
                header.restoreState(QByteArray(raw))
            except Exception:
                _log.warning("Zignorowany blad", exc_info=True)
            # Po ułożeniu okna sprawdź, czy zapamiętane szerokości mieszczą się w tabeli
            QTimer.singleShot(0, self._drop_overflowing_layout)
        for sig in (header.sectionResized, header.sectionMoved, header.sortIndicatorChanged):
            sig.connect(lambda *_: self._save_timer.start())

    def _drop_overflowing_layout(self) -> None:
        """Zapamiętany układ z szerszego okna potrafi wypchnąć kolumny poza ekran
        (poziomy pasek, ucięte „Koszt FIFO”/„Marża”). Wtedy wracamy do układu
        domyślnego, który zawsze dopasowuje się do szerokości tabeli."""
        header = self.horizontalHeader()
        width = self.viewport().width()
        if width <= 50:
            return
        used = sum(header.sectionSize(i) for i in range(header.count()) if not header.isSectionHidden(i))
        if used > width * 1.05:
            _log.info("Układ tabeli %s nie mieści się - przywracam domyślny", self._layout_key)
            QSettings("PIESEL", "ui_layout").remove(self._layout_key)
            header.restoreState(self._default_state)

    def _save_layout(self) -> None:
        QSettings("PIESEL", "ui_layout").setValue(self._layout_key, self.horizontalHeader().saveState())

    def reset_layout(self) -> None:
        QSettings("PIESEL", "ui_layout").remove(self._layout_key)
        default = getattr(self, "_default_state", None)
        if default is not None:
            self.horizontalHeader().restoreState(default)
        else:
            self.horizontalHeader().resizeSections(QHeaderView.ResizeToContents)

    # ------------------------------------------------------------------
    # Eksport widoku do CSV (z uwzglednieniem filtrow, sortowania i kolejnosci kolumn)
    # ------------------------------------------------------------------

    def export_csv(self, path: str | None = None) -> str | None:
        model = self.model()
        if model is None or model.rowCount() == 0:
            return None
        if path is None:
            path, _ = QFileDialog.getSaveFileName(self, "Eksportuj widok do CSV", "eksport.csv", "CSV (*.csv)")
            if not path:
                return None
        header = self.horizontalHeader()
        order = [header.logicalIndex(v) for v in range(header.count()) if not header.isSectionHidden(header.logicalIndex(v))]
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:      # BOM + ';' - otwiera sie poprawnie w polskim Excelu
            writer = csv.writer(fh, delimiter=";")
            writer.writerow([str(model.headerData(c, Qt.Horizontal) or "") for c in order])
            for r in range(model.rowCount()):
                writer.writerow([str(model.data(model.index(r, c), Qt.DisplayRole) or "").replace("\u202f", " ").replace("\u00a0", " ")
                                 for c in order])
        return path

    def setModel(self, model) -> None:
        super().setModel(model)
        if model is not None:
            model.modelReset.connect(self._update_empty_state)
            model.rowsInserted.connect(lambda *_: self._update_empty_state())
            model.rowsRemoved.connect(lambda *_: self._update_empty_state())
        self._update_empty_state()

    # ------------------------------------------------------------------
    # Pusty stan
    # ------------------------------------------------------------------

    def set_link_provider(self, provider: Callable) -> None:
        """provider(wiersz_proxy:int) -> [(etykieta, akcja)] - „Przejdź do…” w menu kontekstowym
        (klikalne powiązania: faktura → klient, zlecenie → receptura, zakup → pozycja)."""
        self._link_provider = provider

    def set_filtered_empty_text(self, provider: Callable[[], str | None]) -> None:
        """provider() -> wlasny komunikat, gdy dane sa, ale filtr wszystko ukryl (np. „Wszystko zapłacone 🎉”);
        None = komunikat domyslny."""
        self._filtered_empty = provider
        self._update_empty_state()

    def set_empty_action(self, text: str, callback: Callable) -> None:
        """Przycisk w pustej tabeli, np. „+ Nowa sprzedaż” (pokazuje się tylko gdy w ogóle brak danych)."""
        self._empty_action.setText(text)
        self._empty_action_cb = callback
        self._update_empty_state()

    def _update_empty_state(self) -> None:
        model = self.model()
        is_empty = model is None or model.rowCount() == 0
        if is_empty:
            source = model.sourceModel() if hasattr(model, "sourceModel") else None
            filtered_out = source is not None and source.rowCount() > 0
            custom = None
            provider = getattr(self, "_filtered_empty", None)
            if filtered_out and provider is not None:
                try:
                    custom = provider()
                except Exception:
                    custom = None
            self._empty_label.setText(custom or ("Brak wyników dla bieżących filtrów — zmień wyszukiwanie, daty lub chip"
                                                 if filtered_out else self._empty_text))
            geo = self.viewport().geometry()
            show_btn = bool(self._empty_action_cb) and not filtered_out
            self._empty_label.setGeometry(geo.adjusted(0, 0, 0, -28 if show_btn else 0))
            self._empty_label.show()
            self._empty_label.raise_()
            if show_btn:
                width = max(self._empty_action.sizeHint().width(),
                            self._empty_action.fontMetrics().horizontalAdvance(self._empty_action.text()) + 48)
                self._empty_action.setFixedSize(width, max(32, self._empty_action.sizeHint().height()))
                self._empty_action.move(geo.x() + (geo.width() - width) // 2,
                                        geo.y() + geo.height() // 2 + 10)
                self._empty_action.show()
                self._empty_action.raise_()
            else:
                self._empty_action.hide()
        else:
            self._empty_label.hide()
            self._empty_action.hide()

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_empty_state()

    def rowsInserted(self, parent, start, end) -> None:
        super().rowsInserted(parent, start, end)
        self._update_empty_state()

    def rowsRemoved(self, parent, first, last) -> None:
        super().rowsRemoved(parent, first, last)
        self._update_empty_state()

    def reset(self) -> None:
        super().reset()
        self._update_empty_state()

    # ------------------------------------------------------------------
    # Klawiatura
    # ------------------------------------------------------------------

    def keyPressEvent(self, event) -> None:
        if event.matches(QKeySequence.Copy):
            self._copy_selection()
            return
        if event.key() in (Qt.Key_Delete, Qt.Key_Backspace):
            if self._on_delete:
                self._on_delete()
            return
        if event.key() in (Qt.Key_Return, Qt.Key_Enter):
            if self._on_edit:
                self._on_edit()
            return
        super().keyPressEvent(event)

    # ------------------------------------------------------------------
    # Schowek
    # ------------------------------------------------------------------

    def _copy_selection(self) -> None:
        indexes = sorted(
            self.selectionModel().selectedIndexes(),
            key=lambda idx: (idx.row(), idx.column()),
        )
        if not indexes:
            return
        rows: list[list[str]] = []
        cur_row = indexes[0].row()
        cur_cells: list[str] = []
        for idx in indexes:
            if idx.row() != cur_row:
                rows.append(cur_cells)
                cur_cells = []
                cur_row = idx.row()
            value = self.model().data(idx, Qt.DisplayRole) or ""
            cur_cells.append(str(value))
        rows.append(cur_cells)
        text = "\n".join("\t".join(r) for r in rows)
        QApplication.clipboard().setText(text)

    # ------------------------------------------------------------------
    # Menu kontekstowe
    # ------------------------------------------------------------------

    def _context_menu(self, pos) -> None:
        index = self.indexAt(pos)
        menu = QMenu(self)

        if index.isValid() and getattr(self, "_link_provider", None):
            try:
                links = self._link_provider(index.row()) or []
            except Exception:
                links = []
            for label, action in links:
                menu.addAction(f"↗  {label}").triggered.connect(lambda _=False, a=action: a())
            if links:
                menu.addSeparator()

        if index.isValid():
            if self._on_edit:
                act_edit = menu.addAction("✏️  Edytuj")
                act_edit.triggered.connect(self._on_edit)
            if self._on_delete:
                act_del = menu.addAction("🗑️  Usuń")
                act_del.triggered.connect(self._on_delete)
            if self._on_edit or self._on_delete:
                menu.addSeparator()
            act_copy = menu.addAction("📋  Kopiuj wiersz (Ctrl+C)")
            act_copy.triggered.connect(self._copy_selection)

            # Kopiuj wartość konkretnej komorki
            cell_val = self.model().data(index, Qt.DisplayRole)
            if cell_val:
                act_cell = menu.addAction(f'Kopiuj komórkę: "{cell_val}"')
                act_cell.triggered.connect(lambda: QApplication.clipboard().setText(str(cell_val)))

        if menu.actions():
            menu.addSeparator()
        act_csv = menu.addAction("📤  Eksportuj widok do CSV…")
        act_csv.triggered.connect(lambda: self.export_csv())
        act_reset = menu.addAction("↺  Przywróć domyślny układ kolumn")
        act_reset.triggered.connect(self.reset_layout)
        menu.exec(self.viewport().mapToGlobal(pos))
