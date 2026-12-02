"""Zakladka Etykiety: etykiety z kodem kreskowym (Code 128 z SKU), nazwa, lokalizacja i cena - arkusze A4 lub rolka."""
from __future__ import annotations

import unicodedata
from typing import Callable

from PySide6.QtCore import QSettings, Qt
from PySide6.QtPrintSupport import QPrinter, QPrintPreviewDialog
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QFileDialog, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QLineEdit,
    QMessageBox, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from mini_erp.label_service import LabelItem, LabelService
from ui_qt.label_print import LAYOUTS, Options, paint_labels

TYPES = ["Produkty i materiały", "Produkty", "Materiały"]


def _fold(text) -> str:
    text = str(text or "").lower().replace("ł", "l")
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


class LabelsTab(QWidget):
    COLS = ["SKU", "Nazwa", "Typ", "Lokalizacja", "Cena", "Etykiet"]

    def __init__(self, service: LabelService | None = None, on_notify: Callable[[str], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._svc = service or LabelService()
        self._notify = on_notify or (lambda _t: None)
        self._items: list[LabelItem] = []
        self._shown: list[LabelItem] = []
        self._copies: dict[int, int] = {}
        st = QSettings("PIESEL", "labels")
        self._st = st

        self._search = QLineEdit(); self._search.setPlaceholderText("Szukaj (nazwa, SKU, lokalizacja…)"); self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(300); self._search.textChanged.connect(self._apply)
        self._type = QComboBox(); self._type.addItems(TYPES); self._type.currentIndexChanged.connect(self._apply)
        self._count = QLabel(""); self._count.setObjectName("subtitle")

        self._layout = QComboBox()
        for l in LAYOUTS:
            self._layout.addItem(l.name)
        try:
            self._layout.setCurrentIndex(int(st.value("layout", 0)))
        except (TypeError, ValueError):
            pass
        self._layout.currentIndexChanged.connect(self._on_layout)
        self._skip = QSpinBox(); self._skip.setRange(0, 99); self._skip.setToolTip("Ile pierwszych miejsc na arkuszu pominąć (gdy część naklejek jest już użyta).")
        self._chk_name = QCheckBox("Nazwa"); self._chk_name.setChecked(str(st.value("name", "true")) == "true")
        self._chk_loc = QCheckBox("Lokalizacja"); self._chk_loc.setChecked(str(st.value("loc", "true")) == "true")
        self._chk_price = QCheckBox("Cena"); self._chk_price.setChecked(str(st.value("price", "false")) == "true")
        self._chk_border = QCheckBox("Ramki (do próby)")
        for cb, key in ((self._chk_name, "name"), (self._chk_loc, "loc"), (self._chk_price, "price")):
            cb.toggled.connect(lambda v, k=key: st.setValue(k, "true" if v else "false"))

        self._table = QTableWidget(0, len(self.COLS)); self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.verticalHeader().hide()
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows); self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        h = self._table.horizontalHeader(); h.setSectionResizeMode(QHeaderView.ResizeToContents); h.setSectionResizeMode(1, QHeaderView.Stretch)
        from ui_qt.empty_state import attach
        self._empty = attach(self._table, self._empty_text)
        from ui_qt import table_toolkit
        table_toolkit.attach(self, self._table, search=self._search, filter_combo=self._type, key="etykiety")
        self._table.itemChanged.connect(self._on_edit)
        self._loading = False

        b_set = QPushButton("Ustaw ilość dla zaznaczonych…"); b_set.clicked.connect(self._set_copies)
        b_stock = QPushButton("Wyczyść ilości"); b_stock.clicked.connect(self._clear)
        self._b_prev = QPushButton("Podgląd i druk…"); self._b_prev.setObjectName("primary"); self._b_prev.clicked.connect(self.preview)
        self._b_pdf = QPushButton("Zapisz PDF…"); self._b_pdf.clicked.connect(self.save_pdf)
        self._total = QLabel(""); self._total.setObjectName("subtitle")

        top = QHBoxLayout(); top.setSpacing(8)
        for w in (self._search, self._type, self._count):
            top.addWidget(w)
        top.addStretch(1)
        opt = QHBoxLayout(); opt.setSpacing(8)
        opt.addWidget(QLabel("Układ")); opt.addWidget(self._layout)
        opt.addWidget(QLabel("Pomiń pierwsze")); opt.addWidget(self._skip)
        for w in (self._chk_name, self._chk_loc, self._chk_price, self._chk_border):
            opt.addWidget(w)
        opt.addStretch(1)
        bar = QHBoxLayout(); bar.setSpacing(8)
        for w in (b_set, b_stock, self._b_prev, self._b_pdf):
            bar.addWidget(w)
        bar.addStretch(1); bar.addWidget(self._total)
        info = QLabel("Kliknij dwukrotnie w kolumnę „Etykiet” (albo zaznacz wiersze i użyj „Ustaw ilość…”), by wybrać, ile naklejek wydrukować. "
                      "Kod kreskowy to Code 128 z numeru SKU — czyta go każdy skaner. Polskie litery w SKU są w kodzie zamieniane na łacińskie. "
                      "Lokalizacja pochodzi z lokalizacji magazynowych pozycji.")
        info.setObjectName("subtitle"); info.setWordWrap(True)
        root = QVBoxLayout(self); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(6)
        root.addLayout(top); root.addLayout(opt); root.addLayout(bar); root.addWidget(self._table, 1); root.addWidget(info)
        self._on_layout()

    # ----- dane

    def refresh(self, *_a) -> None:
        self._items = self._svc.list_items()
        self._apply()

    def _empty_text(self):
        if not getattr(self, "_items", None):
            return ("Brak pozycji do etykiet", "Dodaj produkty lub materiały w Magazynie — wtedy wydrukujesz dla nich kody kreskowe.", None, None)
        return ("Brak wyników", "Zmień typ pozycji albo wyczyść wyszukiwanie.", "Wyczyść filtry", lambda: (self._search.clear(), self._type.setCurrentIndex(0)))

    def _apply(self, *_a) -> None:
        tokens = _fold(self._search.text()).split(); t = self._type.currentIndex()
        self._shown = [i for i in self._items
                       if (t == 0 or (t == 1 and i.item_type == "produkt") or (t == 2 and i.item_type == "material"))
                       and all(k in _fold(f"{i.name} {i.sku} {i.location}") for k in tokens)]
        self._loading = True
        self._table.setRowCount(len(self._shown))
        for r, i in enumerate(self._shown):
            vals = [i.sku, i.name, "produkt" if i.item_type == "produkt" else "materiał", i.location or "—",
                    f"{i.price:.2f}".replace(".", ",") + " zł" if i.price is not None else "—", str(self._copies.get(i.item_id, 0) or "")]
            for c, v in enumerate(vals):
                it = QTableWidgetItem(v)
                if c != 5:
                    it.setFlags(it.flags() & ~Qt.ItemIsEditable)
                else:
                    it.setTextAlignment(int(Qt.AlignCenter))
                self._table.setItem(r, c, it)
        self._loading = False
        self._count.setText(f"Pozycji: {len(self._shown)}")
        self._update_total()
        self._empty.update_state()

    def _on_edit(self, item: QTableWidgetItem) -> None:
        if self._loading or item.column() != 5 or not 0 <= item.row() < len(self._shown):
            return
        try:
            n = max(0, min(999, int(item.text().strip() or 0)))
        except ValueError:
            n = 0
        self._copies[self._shown[item.row()].item_id] = n
        self._loading = True; item.setText(str(n) if n else ""); self._loading = False
        self._update_total()

    def _set_copies(self) -> None:
        idx = sorted({i.row() for i in self._table.selectedIndexes()})
        if not idx:
            QMessageBox.information(self, "Etykiety", "Zaznacz pozycje w tabeli (Ctrl/Shift)."); return
        n, ok = QInputDialog.getInt(self, "Ilość etykiet", f"Ile etykiet dla każdej z {len(idx)} pozycji?", 1, 0, 999)
        if not ok:
            return
        for r in idx:
            self._copies[self._shown[r].item_id] = n
        self._apply()

    def _clear(self) -> None:
        self._copies.clear(); self._apply()

    def _on_layout(self, *_a) -> None:
        lay = LAYOUTS[max(0, self._layout.currentIndex())]
        self._st.setValue("layout", self._layout.currentIndex())
        self._skip.setEnabled(not lay.roll)
        if lay.roll:
            self._skip.setValue(0)
        self._update_total()

    def _entries(self):
        by_id = {i.item_id: i for i in self._items}
        return [(by_id[k], n) for k, n in self._copies.items() if n > 0 and k in by_id]

    def _update_total(self) -> None:
        total = sum(n for _i, n in self._entries())
        lay = LAYOUTS[max(0, self._layout.currentIndex())]
        pages = total if lay.roll else (-(-(total + self._skip.value()) // lay.per_page) if total else 0)
        self._total.setText(f"Do wydruku: {total} etykiet" + (f"  ·  {pages} {'etykiet na rolce' if lay.roll else 'str. A4'}" if total and not lay.roll else ""))
        for b in (self._b_prev, self._b_pdf):
            b.setEnabled(total > 0)

    def _options(self) -> Options:
        return Options(self._chk_name.isChecked(), self._chk_price.isChecked(), self._chk_loc.isChecked(),
                       self._chk_border.isChecked(), self._skip.value())

    # ----- wydruk

    def _guard(self):
        entries = self._entries()
        if not entries:
            QMessageBox.information(self, "Etykiety", "Najpierw ustaw ilość etykiet przy wybranych pozycjach.")
            return None
        return entries

    def preview(self) -> None:
        entries = self._guard()
        if entries is None:
            return
        lay, opts = LAYOUTS[self._layout.currentIndex()], self._options()
        printer = QPrinter(QPrinter.HighResolution)
        dlg = QPrintPreviewDialog(printer, self)
        dlg.setWindowTitle("Etykiety — podgląd"); dlg.resize(940, 780)
        error: list[str] = []

        def draw(p: QPrinter) -> None:
            try:
                paint_labels(p, entries, lay, opts)
            except ValueError as exc:
                error.append(str(exc))
        dlg.paintRequested.connect(draw)
        dlg.exec()
        if error:
            QMessageBox.warning(self, "Etykiety", error[0])

    def save_pdf(self) -> None:
        entries = self._guard()
        if entries is None:
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz etykiety jako PDF", "etykiety.pdf", "PDF (*.pdf)")
        if not path:
            return
        printer = QPrinter(QPrinter.HighResolution)
        printer.setOutputFormat(QPrinter.PdfFormat); printer.setOutputFileName(path)
        try:
            n = paint_labels(printer, entries, LAYOUTS[self._layout.currentIndex()], self._options())
        except (ValueError, RuntimeError) as exc:
            QMessageBox.warning(self, "Etykiety", str(exc)); return
        self._notify(f"Zapisano PDF z etykietami: {n}")
