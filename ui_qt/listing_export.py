"""Zapis ogloszen do PDF - kazde ogloszenie na osobnej stronie A4.

Uzywa tylko Qt (QTextDocument + QPdfWriter), wiec nie wymaga nowej biblioteki ani nowego .exe."""
from __future__ import annotations

from html import escape

from PySide6.QtCore import QMarginsF
from PySide6.QtGui import QPageLayout, QPageSize, QPdfWriter, QTextDocument

from mini_erp.listing_service import ItemRow, _fmt_money


def listings_html(rows: list[ItemRow], with_price: bool = True) -> str:
    parts = []
    for i, r in enumerate(rows):
        d = r.draft
        brk = ' style="page-break-before: always;"' if i else ""
        price = (f'<p style="font-size:13pt; margin:4px 0 12px 0;"><b>Cena: {escape(_fmt_money(d.price))}</b></p>'
                 if with_price and d.price is not None else "")
        # Opis to zwykly tekst: akapity rozdzielone pusta linia, punkty w osobnych liniach.
        paras = "".join(
            f'<p style="margin:0 0 9px 0;">{"<br>".join(escape(line) for line in block.splitlines())}</p>'
            for block in d.description.strip().split("\n\n") if block.strip())
        parts.append(f'<div{brk}><h2 style="margin:0 0 4px 0;">{escape(d.title)}</h2>{price}{paras}</div>')
    return ('<html><body style="font-family: \'Segoe UI\', Arial, sans-serif; font-size: 11pt;">'
            + "".join(parts) + "</body></html>")


def export_pdf(path: str, rows: list[ItemRow], with_price: bool = True) -> int:
    """Zapisuje ogloszenia z gotowym opisem do PDF. Zwraca liczbe zapisanych ogloszen."""
    ready = [r for r in rows if r.draft and r.draft.has_content]
    if not ready:
        return 0
    writer = QPdfWriter(path)
    writer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait,
                                     QMarginsF(18, 18, 18, 18), QPageLayout.Millimeter))
    writer.setResolution(300)
    writer.setTitle("Ogłoszenia")
    doc = QTextDocument()
    doc.setHtml(listings_html(ready, with_price))
    doc.print_(writer)
    return len(ready)
