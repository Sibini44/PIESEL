from __future__ import annotations

from html import escape

from PySide6.QtGui import QTextDocument

from .formatters import fmt_qty
from .stock_count_print import StockCountPrinter, _date


class StockDocPrinter(StockCountPrinter):
    """Wydruki WZ (wydanie zewnętrzne do faktury), MM i RW — nagłówek firmy, tabela pozycji, pola podpisów."""

    def _page(self, title: str, number: str, meta: list[tuple[str, str]], lines: list[tuple[str, str, str]],
              signatures: tuple[str, str], with_logo: bool = False) -> str:
        accent, on_accent, muted = self._style()
        rows = "".join(
            f"<tr><td align='right'>{i}</td><td>{escape(sku)}</td><td>{escape(name)}</td>"
            f"<td align='right'>{escape(qty)}</td></tr>" for i, (sku, name, qty) in enumerate(lines, 1))
        info = "".join(f"<tr><td style='color:{muted};'>{escape(k)}&nbsp;&nbsp;</td><td><b>{escape(v)}</b></td></tr>"
                       for k, v in meta if v)
        sign = "".join(
            f"<td width='45%' align='center'><br><br><br>.................................<br>"
            f"<span style='color:{muted};font-size:9pt;'>{escape(s)}</span></td><td></td>" for s in signatures)
        return (f"<html><body style='font-family:sans-serif;font-size:10pt;'>{self._header(with_logo)}"
                f"<h2 style='margin-bottom:0;'>{escape(title)}</h2><h3 style='margin-top:2px;'>{escape(number)}</h3>"
                f"<table cellspacing='0' cellpadding='2'>{info}</table><br>"
                f"<table width='100%' border='1' cellspacing='0' cellpadding='4' style='border-color:{muted};'>"
                f"<tr bgcolor='{accent}'><th width='6%' style='color:{on_accent};'>Lp.</th><th width='16%' style='color:{on_accent};'>Kod</th>"
                f"<th style='color:{on_accent};'>Nazwa</th><th width='18%' style='color:{on_accent};'>Ilość</th></tr>{rows}</table>"
                f"<br><table width='100%'><tr>{sign}</tr></table></body></html>")

    def wz_html(self, invoice, with_logo: bool = False, catalog: dict | None = None) -> str:
        number = invoice.invoice_number.replace("FV", "WZ", 1)
        catalog = catalog or {}
        lines = []
        for l in invoice.lines:
            sku, unit = catalog.get(getattr(l, "product_id", None), ("", ""))
            lines.append((sku, l.product_name, f"{fmt_qty(l.quantity)} {unit}".strip()))
        meta = [("Do faktury:", invoice.invoice_number), ("Data wydania:", _date(invoice.created_at)),
                ("Odbiorca:", invoice.client_name)]
        return self._page("Wydanie zewnętrzne WZ", number, meta, lines, ("Wydał", "Odebrał"), with_logo)

    def stock_doc_html(self, doc, lines, with_logo: bool = False) -> str:
        if doc.doc_type == "MM":
            title, sig = "Przesunięcie międzymagazynowe MM", ("Wydał", "Przyjął")
            meta = [("Data:", _date(doc.created_at)), ("Z magazynu:", doc.warehouse),
                    ("Do magazynu:", doc.to_warehouse or ""), ("Uwagi:", doc.note)]
        else:
            title, sig = "Rozchód wewnętrzny RW", ("Wydał", "Zatwierdził")
            meta = [("Data:", _date(doc.created_at)), ("Magazyn:", doc.warehouse),
                    ("Powód:", doc.reason), ("Uwagi:", doc.note)]
        rows = [(l.sku, l.name, f"{fmt_qty(l.quantity)} {l.unit}") for l in lines]
        return self._page(title, doc.number, meta, rows, sig, with_logo)
