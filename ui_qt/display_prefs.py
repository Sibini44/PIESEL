"""Rozmiar czcionki i gestosc tabel: dwa suwaki wygladu niezalezne od motywu kolorow.
Dziala jako nakladka na gotowy arkusz QSS (transform), wiec motywy zostaja bez zmian."""
from __future__ import annotations

import re
from typing import Callable

from PySide6.QtCore import QEvent, QObject
from PySide6.QtWidgets import QAbstractItemView, QApplication, QWidget, QHeaderView, QTableView, QButtonGroup, QDialog, QDialogButtonBox, QGroupBox, QLabel, QRadioButton, QVBoxLayout

from . import ux_state

FONT_SCALES = [(90, "Mała (90%)"), (100, "Normalna (100%)"), (115, "Duża (115%)"), (130, "Bardzo duża (130%)")]
# (etykieta, dopelnienie komorki tabeli px, dopelnienie naglowka px)
DENSITIES = {"compact": ("Zwarta — więcej wierszy na ekranie", 1, 3),
             "normal": ("Normalna", 4, 6),
             "comfortable": ("Przestronna — łatwiej trafić myszą", 8, 10)}
DEFAULT_FONT, DEFAULT_DENSITY = 100, "normal"
_FONT_RE = re.compile(r"font-size:\s*(\d+)px")


def load() -> tuple[int, str]:
    f = ux_state.recall("display_font", DEFAULT_FONT)
    d = ux_state.recall("display_density", DEFAULT_DENSITY)
    return (f if f in {v for v, _ in FONT_SCALES} else DEFAULT_FONT, d if d in DENSITIES else DEFAULT_DENSITY)


def save(font: int, density: str) -> None:
    ux_state.remember("display_font", font)
    ux_state.remember("display_density", density)


def transform(css: str, font: int | None = None, density: str | None = None) -> str:
    """Skaluje wszystkie font-size w px i dopisuje reguly gestosci tabel na koncu arkusza."""
    if font is None or density is None:
        lf, ld = load()
        font, density = font or lf, density or ld
    if font != 100:
        css = _FONT_RE.sub(lambda m: f"font-size: {max(8, round(int(m.group(1)) * font / 100))}px", css)
    if density != DEFAULT_DENSITY:
        _l, cell, head = DENSITIES[density]
        css += f"\nQTableView::item {{ padding: {cell}px 4px; }}\nQHeaderView::section {{ padding: {head}px; }}\n"
    return css


def _row_height(view: QTableView, density: str) -> int:
    return view.fontMetrics().height() + 2 * DENSITIES[density][1] + 8


def apply_rows(view: QTableView) -> None:
    """Qt nie przelicza domyslnej wysokosci wiersza po zmianie QSS - ustawiamy ja sami.
    Tabele z wlasna wysokoscia (ResizeToContents) pomijamy; oryginal jest zapamietany i wraca przy gestosci Normalna."""
    vh = view.verticalHeader()
    if vh is None or vh.sectionResizeMode(0) == QHeaderView.ResizeToContents:
        return
    if view.property("_pz_row0") is None:
        view.setProperty("_pz_row0", vh.defaultSectionSize())
    _f, density = load()
    vh.setDefaultSectionSize(int(view.property("_pz_row0")) if density == DEFAULT_DENSITY else _row_height(view, density))


def _scale_css(css: str, font: int) -> str:
    if font == 100:
        return css
    return _FONT_RE.sub(lambda m: f"font-size: {max(8, round(int(m.group(1)) * font / 100))}px", css)


def scale_inline(w: QWidget) -> None:
    """Skaluje font-size w stylach ustawionych bezposrednio na widzecie (kafelki Pulpitu itp.),
    bo arkusz aplikacji ich nie obejmuje. Oryginal zostaje w property, wiec skala jest odwracalna."""
    css = w.styleSheet()
    if not css or "font-size" not in css:
        return
    out_prev = w.property("_pz_out")
    src = w.property("_pz_src") if (out_prev is not None and css == out_prev) else css
    out = _scale_css(src, load()[0])
    w.setProperty("_pz_src", src); w.setProperty("_pz_out", out)
    if out != css:
        w.setStyleSheet(out)


class _RowFilter(QObject):
    def eventFilter(self, obj, ev):                                  # noqa: N802
        t = ev.type()
        if t == QEvent.Show and isinstance(obj, QTableView):
            apply_rows(obj)
        if t in (QEvent.Show, QEvent.StyleChange) and isinstance(obj, QWidget) and not isinstance(obj, QTableView):
            scale_inline(obj)
        return False


_filter: _RowFilter | None = None


def install(app: QApplication) -> None:
    """Wywolaj raz: nowo pokazywane tabele (takze w oknach dialogowych) dostaja wlasciwa wysokosc wierszy."""
    global _filter
    if _filter is None:
        _filter = _RowFilter(app); app.installEventFilter(_filter)


def refresh_all(app: QApplication) -> None:
    for w in app.allWidgets():
        if isinstance(w, QTableView):
            apply_rows(w)
        elif isinstance(w, QWidget):
            scale_inline(w)


class DisplayDialog(QDialog):
    """Zmiany widac od razu (podglad); Anuluj przywraca poprzednie ustawienia."""

    def __init__(self, on_change: Callable[[], None], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Rozmiar i gęstość")
        self._on_change = on_change
        self._orig = load()
        font, density = self._orig
        lay = QVBoxLayout(self)
        self._fonts = QButtonGroup(self); self._dens = QButtonGroup(self)
        g1 = QGroupBox("Rozmiar tekstu"); l1 = QVBoxLayout(g1)
        for v, label in FONT_SCALES:
            b = QRadioButton(label); b.setChecked(v == font); b.toggled.connect(self._changed); self._fonts.addButton(b, v); l1.addWidget(b)
        g2 = QGroupBox("Gęstość tabel"); l2 = QVBoxLayout(g2)
        self._dkeys = list(DENSITIES)
        for i, k in enumerate(self._dkeys):
            b = QRadioButton(DENSITIES[k][0]); b.setChecked(k == density); b.toggled.connect(self._changed); self._dens.addButton(b, i); l2.addWidget(b)
        note = QLabel("Ustawienie działa niezależnie od motywu kolorów i jest zapamiętywane."); note.setObjectName("subtitle"); note.setWordWrap(True)
        bb = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel | QDialogButtonBox.RestoreDefaults)
        bb.button(QDialogButtonBox.Ok).setText("Zapisz"); bb.button(QDialogButtonBox.Cancel).setText("Anuluj")
        bb.button(QDialogButtonBox.RestoreDefaults).setText("Domyślne")
        bb.accepted.connect(self.accept); bb.rejected.connect(self.reject)
        bb.button(QDialogButtonBox.RestoreDefaults).clicked.connect(self._defaults)
        for w in (g1, g2, note, bb):
            lay.addWidget(w)

    def _current(self) -> tuple[int, str]:
        return self._fonts.checkedId(), self._dkeys[max(0, self._dens.checkedId())]

    def _changed(self, checked: bool = True) -> None:
        if checked:
            save(*self._current()); self._on_change()

    def _defaults(self) -> None:
        self._fonts.button(DEFAULT_FONT).setChecked(True)
        self._dens.button(self._dkeys.index(DEFAULT_DENSITY)).setChecked(True)

    def reject(self) -> None:
        save(*self._orig); self._on_change(); super().reject()
