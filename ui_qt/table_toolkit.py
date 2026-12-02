"""Wspolny zestaw wygody dla zakladek z tabela: Ctrl+F (szukaj), Esc (wyczysc szukanie), Ctrl+C (kopiuj zaznaczone
wiersze jako TSV do Excela) i zapamietany wybor filtra miedzy uruchomieniami. Nic nie zmienia w danych."""
from __future__ import annotations

from PySide6.QtCore import Qt
from PySide6.QtGui import QKeySequence, QShortcut
from PySide6.QtWidgets import QAbstractItemView, QApplication, QComboBox, QLineEdit, QTableWidget, QWidget

from . import ux_state


def table_to_tsv(table: QAbstractItemView, only_selected: bool = True) -> str:
    m = table.model()
    sel = {i.row() for i in table.selectionModel().selectedRows()} if only_selected else set()
    rows = sorted(sel) if sel else range(m.rowCount())
    cols = [c for c in range(m.columnCount()) if not table.isColumnHidden(c)]
    head = "\t".join(str(m.headerData(c, Qt.Horizontal) or "") for c in cols)
    body = ["\t".join(str(m.data(m.index(r, c), Qt.DisplayRole) or "").replace("\t", " ").replace("\n", " ") for c in cols) for r in rows]
    return "\n".join([head] + body)


def attach(tab: QWidget, table: QTableWidget, *, search: QLineEdit | None = None, filter_combo: QComboBox | None = None,
           key: str = "") -> None:
    """tab - widget zakladki (skroty dzialaja tylko w jej obrebie); key - nazwa do zapamietania filtra."""
    def sc(seq, fn):
        s = QShortcut(QKeySequence(seq), tab); s.setContext(Qt.WidgetWithChildrenShortcut); s.activated.connect(fn); return s

    def copy():
        QApplication.clipboard().setText(table_to_tsv(table))
    sc(QKeySequence.Copy, copy)
    if search is not None:
        def focus_search():
            search.setFocus(); search.selectAll()
        sc("Ctrl+F", focus_search)

        def clear_search():
            if search.text():
                search.clear()
            table.setFocus()
        sc("Esc", clear_search)
        search.setToolTip((search.toolTip() + "\n" if search.toolTip() else "") + "Ctrl+F — szukaj, Esc — wyczyść")
    if filter_combo is not None and key:
        saved = ux_state.recall(f"filter/{key}", None)
        if isinstance(saved, int) and 0 <= saved < filter_combo.count():
            filter_combo.blockSignals(True); filter_combo.setCurrentIndex(saved); filter_combo.blockSignals(False)
        filter_combo.activated.connect(lambda i: ux_state.remember(f"filter/{key}", i))      # tylko wybor uzytkownika
