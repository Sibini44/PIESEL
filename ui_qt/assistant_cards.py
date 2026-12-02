"""Odpowiedzi asystentki o bieżącej karcie: liczby, sumy i największe pozycje z widocznej tabeli.

Czyta to, co użytkownik widzi (po filtrach i sortowaniu) - bez zapytań do bazy, więc działa
w każdej zakładce z tabelą. Funkcje zwracają (tekst, akcja); akcja to None."""
from __future__ import annotations

import re
from typing import Callable

from PySide6.QtCore import QAbstractItemModel, QAbstractProxyModel, QModelIndex, Qt
from PySide6.QtWidgets import QAbstractItemView, QTableView, QWidget

MAX_ROWS = 5000
MONEY_WORDS = ("wart", "kwot", "suma", "saldo", "brutto", "netto", "koszt", "przych", "marż", "marz",
               "cena", "należ", "nalez", "zapłac", "zaplac", "obrót", "obrot", "zysk")
_NUM = re.compile(r"^-?\d+(?:\.\d+)?$")


def parse_amount(text) -> float | None:
    """„1 234,50 zł” / „-12,3” / „5” -> liczba; inne teksty -> None."""
    if text is None:
        return None
    t = str(text).replace(" ", "").replace(" ", "").replace(" ", "")
    t = re.sub(r"(zł|pln|eur|usd|€|\$|%)$", "", t, flags=re.IGNORECASE).replace(",", ".")
    return float(t) if _NUM.match(t) else None


def visible_table(root: QWidget | None) -> QTableView | None:
    """Pierwsza widoczna tabela na bieżącej karcie (preferuje taką, w której coś jest)."""
    if root is None:
        return None
    tables = [t for t in root.findChildren(QTableView) if t.isVisible() and t.model() is not None]
    tables.sort(key=lambda t: t.model().rowCount() == 0)
    return tables[0] if tables else None


def _base_total(model: QAbstractItemModel) -> int:
    while isinstance(model, QAbstractProxyModel) and model.sourceModel() is not None:
        model = model.sourceModel()
    return model.rowCount()


class Snapshot:
    def __init__(self, table: QTableView) -> None:
        model = table.model()
        self.table = table
        self.headers = [str(model.headerData(c, Qt.Horizontal, Qt.DisplayRole) or "") for c in range(model.columnCount())]
        self.visible = model.rowCount()
        self.total = _base_total(model)
        self.rows: list[list[str]] = []
        for r in range(min(self.visible, MAX_ROWS)):
            self.rows.append([str(model.index(r, c).data(Qt.DisplayRole) or "") for c in range(len(self.headers))])
        self.sel_row = table.currentIndex().row() if table.currentIndex().isValid() else -1
        self.label_col = next((c for c in range(len(self.headers)) if self._is_text_col(c)), 0)

    def _is_text_col(self, c: int) -> bool:
        vals = [row[c] for row in self.rows[:50] if row[c].strip()]
        return bool(vals) and sum(parse_amount(v) is None for v in vals) > len(vals) / 2

    def money_cols(self) -> list[int]:
        out = []
        for c, h in enumerate(self.headers):
            if not any(w in h.lower() for w in MONEY_WORDS):
                continue
            vals = [row[c] for row in self.rows if row[c].strip()]
            if vals and sum(parse_amount(v) is not None for v in vals) >= 0.6 * len(vals):
                out.append(c)
        return out

    def label(self, row: list[str]) -> str:
        return row[self.label_col].strip() or "—"


def _snap(table: QTableView | None) -> Snapshot | None:
    return Snapshot(table) if table is not None and table.model() is not None else None


def count_answer(table: QTableView | None) -> tuple[str, Callable | None]:
    s = _snap(table)
    if s is None:
        return "Na tej karcie nie widzę tabeli, więc nie mam co policzyć.", None
    if s.visible == 0:
        return "W tym widoku jest pusto" + (" (filtr może coś ukrywać)." if s.total else "."), None
    if s.visible == s.total:
        return f"W widoku jest {s.visible} pozycji.", None
    return f"W widoku jest {s.visible} z {s.total} pozycji. Reszta jest schowana przez filtr lub wyszukiwanie.", None


def sums_answer(table: QTableView | None, fmt: Callable[[float], str]) -> tuple[str, Callable | None]:
    s = _snap(table)
    if s is None or not s.rows:
        return "Nie mam tu czego zsumować.", None
    cols = s.money_cols()[:4]
    if not cols:
        return f"W widoku jest {s.visible} pozycji, ale nie widzę kolumn z kwotami do zsumowania.", None
    lines = []
    for c in cols:
        total = sum(v for row in s.rows if (v := parse_amount(row[c])) is not None)
        lines.append(f"• {s.headers[c]}: {fmt(total)}")
    note = "" if s.visible <= MAX_ROWS else f"\n(policzone z pierwszych {MAX_ROWS} wierszy)"
    return f"Suma z widoku ({s.visible} poz.):\n" + "\n".join(lines) + note, None


def top_answer(table: QTableView | None, fmt: Callable[[float], str], n: int = 3) -> tuple[str, Callable | None]:
    s = _snap(table)
    if s is None or not s.rows:
        return "Nie mam tu czego porównać.", None
    cols = s.money_cols()
    if not cols:
        return "Nie widzę kolumny z kwotami, więc nie wskażę największych pozycji.", None
    c = cols[0]
    ranked = sorted(((parse_amount(r[c]) or 0.0, r) for r in s.rows if parse_amount(r[c]) is not None),
                    key=lambda x: x[0], reverse=True)[:n]
    lines = [f"{i}. {s.label(r)} — {fmt(v)}" for i, (v, r) in enumerate(ranked, 1)]
    return f"Największe wg „{s.headers[c]}”:\n" + "\n".join(lines), None


def selected_answer(table: QTableView | None) -> tuple[str, Callable | None]:
    s = _snap(table)
    if s is None:
        return "Na tej karcie nie widzę tabeli.", None
    if not (0 <= s.sel_row < len(s.rows)):
        return "Zaznacz najpierw wiersz w tabeli, a opowiem, co w nim jest. 👆", None
    row = s.rows[s.sel_row]
    parts = [f"{s.headers[c]}: {row[c]}" for c in range(len(row)) if row[c].strip() and c != s.label_col][:5]
    return f"{s.label(row)}\n" + "\n".join("• " + p for p in parts), None
