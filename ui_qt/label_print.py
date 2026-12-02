"""Rysowanie etykiet z kodem Code 128 na arkuszach A4 (siatka) i rolkach (1 etykieta = 1 strona)."""
from __future__ import annotations

import math
from dataclasses import dataclass

from PySide6.QtCore import QMarginsF, QRectF, QSizeF, Qt
from PySide6.QtGui import QColor, QFont, QFontMetricsF, QPageLayout, QPageSize, QPainter, QPen
from PySide6.QtPrintSupport import QPrinter

from ui_qt.code128 import clean, modules


@dataclass(frozen=True)
class Layout:
    name: str
    label_w: float            # mm
    label_h: float
    cols: int = 1
    rows: int = 1
    roll: bool = False        # rolka: strona = etykieta
    gap_x: float = 0.0
    gap_y: float = 0.0

    @property
    def per_page(self) -> int:
        return 1 if self.roll else self.cols * self.rows


LAYOUTS = [
    Layout("A4 — 3×8 (70 × 37 mm)", 70, 37, 3, 8),
    Layout("A4 — 3×7 (70 × 42,3 mm)", 70, 42.3, 3, 7),
    Layout("A4 — 4×10 (52,5 × 29,7 mm)", 52.5, 29.7, 4, 10),
    Layout("A4 — 2×7 (99,1 × 38,1 mm)", 99.1, 38.1, 2, 7),
    Layout("A4 — 2×4 (99,1 × 67,7 mm)", 99.1, 67.7, 2, 4),
    Layout("Rolka — 50 × 30 mm", 50, 30, roll=True),
    Layout("Rolka — 62 × 29 mm", 62, 29, roll=True),
    Layout("Rolka — 100 × 50 mm", 100, 50, roll=True),
]
A4_W, A4_H = 210.0, 297.0


@dataclass
class Options:
    show_name: bool = True
    show_price: bool = False
    show_location: bool = True
    borders: bool = False
    skip: int = 0             # ile pierwszych miejsc na arkuszu pominac (czesciowo zuzyty arkusz)


def configure_printer(printer: QPrinter, layout: Layout) -> None:
    if layout.roll:
        printer.setPageSize(QPageSize(QSizeF(layout.label_w, layout.label_h), QPageSize.Millimeter))
    else:
        printer.setPageSize(QPageSize(QPageSize.A4))
    printer.setPageOrientation(QPageLayout.Portrait)
    printer.setPageMargins(QMarginsF(0, 0, 0, 0), QPageLayout.Millimeter)


def _fit_font(painter: QPainter, text: str, rect: QRectF, start_px: float, min_px: float, bold: bool, wrap: bool) -> QFont:
    px = start_px
    while True:
        f = QFont(painter.font()); f.setPixelSize(max(1, int(px))); f.setBold(bold)
        fm = QFontMetricsF(f)
        flags = int(Qt.TextWordWrap) if wrap else 0
        need = fm.boundingRect(QRectF(0, 0, rect.width(), 10_000), flags, text)
        if (need.height() <= rect.height() + 0.5 and (wrap or need.width() <= rect.width() + 0.5)) or px <= min_px:
            return f
        px -= max(1, px * 0.06)


def _draw_barcode(painter: QPainter, text: str, rect: QRectF) -> None:
    mods = modules(text)
    quiet = max(2, int(rect.width() * 0.04))
    avail = rect.width() - 2 * quiet
    per = max(1.0, math.floor(avail / len(mods)))
    width = per * len(mods)
    x0 = rect.left() + (rect.width() - width) / 2
    painter.save()
    painter.setPen(Qt.NoPen); painter.setBrush(QColor("black")); painter.setRenderHint(QPainter.Antialiasing, False)
    i = 0
    while i < len(mods):
        if mods[i]:
            j = i
            while j < len(mods) and mods[j]:
                j += 1
            painter.drawRect(QRectF(x0 + i * per, rect.top(), (j - i) * per, rect.height()))
            i = j
        else:
            i += 1
    painter.restore()


def draw_label(painter: QPainter, rect: QRectF, dpmm: float, item, opts: Options) -> None:
    pad = 1.6 * dpmm
    inner = rect.adjusted(pad, pad * 0.8, -pad, -pad * 0.8)
    if opts.borders:
        painter.save(); painter.setPen(QPen(QColor("#9ca3af"), max(1, dpmm * 0.1), Qt.DotLine)); painter.setBrush(Qt.NoBrush)
        painter.drawRect(rect.adjusted(1, 1, -1, -1)); painter.restore()
    H = inner.height()
    has_bottom = (opts.show_location and item.location) or (opts.show_price and item.price is not None)
    name_h = H * (0.30 if opts.show_name else 0.0)
    bottom_h = H * (0.16 if has_bottom else 0.0)
    code_txt_h = H * 0.15
    bar_h = H - name_h - bottom_h - code_txt_h - (H * 0.04)
    painter.setPen(QColor("black"))
    y = inner.top()
    if opts.show_name:
        r = QRectF(inner.left(), y, inner.width(), name_h)
        f = _fit_font(painter, item.name, r, name_h * 0.5, 2.0 * dpmm, True, True)
        painter.setFont(f)
        painter.drawText(r, int(Qt.TextWordWrap | Qt.AlignLeft | Qt.AlignTop), item.name)
        y += name_h
    _draw_barcode(painter, item.sku, QRectF(inner.left(), y, inner.width(), bar_h))
    y += bar_h
    r = QRectF(inner.left(), y, inner.width(), code_txt_h)
    f = _fit_font(painter, item.sku, r, code_txt_h * 0.85, 1.8 * dpmm, False, False)
    painter.setFont(f)
    painter.drawText(r, int(Qt.AlignHCenter | Qt.AlignVCenter), item.sku)
    y += code_txt_h + H * 0.04
    if has_bottom:
        r = QRectF(inner.left(), y, inner.width(), bottom_h)
        if opts.show_price and item.price is not None:
            price = f"{item.price:.2f}".replace(".", ",") + " zł"
            f = _fit_font(painter, price, r, bottom_h * 0.9, 2.0 * dpmm, True, False)
            painter.setFont(f)
            painter.drawText(r, int(Qt.AlignRight | Qt.AlignVCenter), price)
            r = QRectF(r.left(), r.top(), r.width() - QFontMetricsF(f).horizontalAdvance(price) - dpmm, r.height())
        if opts.show_location and item.location:
            f = _fit_font(painter, "Lok.: " + item.location, r, bottom_h * 0.85, 1.7 * dpmm, False, False)
            painter.setFont(f)
            painter.drawText(r, int(Qt.AlignLeft | Qt.AlignVCenter), painter.fontMetrics().elidedText("Lok.: " + item.location, Qt.ElideRight, int(r.width())))


def expand(entries) -> list:
    """[(LabelItem, liczba_kopii)] -> plaska lista etykiet."""
    out = []
    for item, n in entries:
        out += [item] * max(0, int(n))
    return out


def paint_labels(printer: QPrinter, entries, layout: Layout, opts: Options) -> int:
    """Rysuje wszystkie etykiety na drukarce / do PDF. Zwraca liczbe wydrukowanych etykiet."""
    labels = expand(entries)
    for it in labels:
        if not clean(it.sku):
            raise ValueError(f"Pozycja „{it.name}” ma pusty lub nieczytelny SKU — kod kreskowy nie powstanie.")
    configure_printer(printer, layout)
    painter = QPainter()
    if not painter.begin(printer):
        raise RuntimeError("Nie udało się rozpocząć drukowania.")
    try:
        dpmm = printer.resolution() / 25.4
        page = printer.pageRect(QPrinter.DevicePixel)
        per = layout.per_page
        slots = ([None] * (0 if layout.roll else max(0, min(opts.skip, per - 1)))) + labels
        if layout.roll:
            for n, item in enumerate(slots):
                if n:
                    printer.newPage()
                draw_label(painter, QRectF(0, 0, page.width(), page.height()), dpmm, item, opts)
            return len(labels)
        gw = layout.cols * layout.label_w + (layout.cols - 1) * layout.gap_x
        gh = layout.rows * layout.label_h + (layout.rows - 1) * layout.gap_y
        left, top = (A4_W - gw) / 2, (A4_H - gh) / 2
        for n, item in enumerate(slots):
            idx = n % per
            if n and idx == 0:
                printer.newPage()
            if item is None:
                continue
            c, r = idx % layout.cols, idx // layout.cols
            rect = QRectF((left + c * (layout.label_w + layout.gap_x)) * dpmm, (top + r * (layout.label_h + layout.gap_y)) * dpmm,
                          layout.label_w * dpmm, layout.label_h * dpmm)
            draw_label(painter, rect, dpmm, item, opts)
        return len(labels)
    finally:
        painter.end()
