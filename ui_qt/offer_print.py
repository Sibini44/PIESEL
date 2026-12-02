from __future__ import annotations

from html import escape

from .stock_count_print import StockCountPrinter, _date, _nb_cur, _nb_qty


def _dmy(iso: str) -> str:
    p = (iso or "")[:10].split("-")
    return ".".join(reversed(p)) if len(p) == 3 else (iso or "")


class OfferPrinter(StockCountPrinter):
    """Wydruk oferty / wyceny: naglowek firmy, dane klienta, tabela pozycji z rabatem, suma, termin waznosci i uwagi."""

    def offer_html(self, offer, lines, client: dict, with_logo: bool = False) -> str:
        accent, on_accent, muted = self._style()
        has_discount = any(l.discount_pct for l in lines)
        th = f"style='color:{on_accent};'"
        rows = []
        for i, l in enumerate(lines, 1):
            cells = [f"<td align='right'>{i}</td>", f"<td>{escape(l.sku)}</td>", f"<td>{escape(l.product_name)}</td>",
                     f"<td align='right'>{escape(_nb_qty(l.quantity))}&nbsp;{escape(l.unit)}</td>",
                     f"<td align='right'>{_nb_cur(l.unit_price)}</td>"]
            if has_discount:
                cells.append(f"<td align='right'>{escape(_nb_qty(l.discount_pct))}%</td>" if l.discount_pct else "<td align='right'>—</td>")
            cells.append(f"<td align='right'><b>{_nb_cur(l.total)}</b></td>")
            rows.append("<tr>" + "".join(cells) + "</tr>")
        total = round(sum(l.total for l in lines), 2)
        head = (f"<th width='7%' {th}>Lp.</th><th width='13%' {th}>Kod</th><th {th}>Nazwa</th>"
                f"<th width='15%' {th}>Ilość</th><th width='14%' {th}>Cena</th>"
                + (f"<th width='9%' {th}>Rabat</th>" if has_discount else "") + f"<th width='15%' {th}>Wartość</th>")
        client_lines = [client.get("name", offer.client_name)]
        if client.get("tax_id"):
            client_lines.append(f"NIP: {client['tax_id']}")
        if client.get("address"):
            client_lines.append(client["address"])
        contact = "  ·  ".join(p for p in (client.get("phone"), client.get("email")) if p)
        if contact:
            client_lines.append(contact)
        client_html = "<br>".join(f"<b>{escape(client_lines[0])}</b>" if k == 0 else escape(t) for k, t in enumerate(client_lines))
        meta = (f"<tr><td style='color:{muted};'>Data oferty&nbsp;&nbsp;</td><td><b>{escape(_dmy(offer.created_at))}</b></td></tr>"
                f"<tr><td style='color:{muted};'>Ważna do&nbsp;&nbsp;</td><td><b>{escape(_dmy(offer.valid_until))}</b></td></tr>")
        company = self._company()
        footer = company.data.footer_note if company is not None and company.data.footer_note else ""
        note = f"<p><b>Uwagi:</b> {escape(offer.note)}</p>" if offer.note else ""
        foot = f"<p style='color:{muted};'>{escape(footer)}</p>" if footer else ""
        return (f"<html><body style='font-family:sans-serif;font-size:10pt;'>{self._header(with_logo)}"
                f"<h2 style='margin-bottom:0;'>Oferta handlowa</h2><h3 style='margin-top:2px;'>{escape(offer.number)}</h3>"
                f"<table width='100%' cellspacing='0' cellpadding='0'><tr><td valign='top' width='55%'>"
                f"<span style='color:{muted};'>Oferta dla:</span><br>{client_html}</td>"
                f"<td valign='top'><table cellspacing='0' cellpadding='2'>{meta}</table></td></tr></table><br>"
                f"<table width='100%' border='1' cellspacing='0' cellpadding='4' style='border-color:{muted};'>"
                f"<tr bgcolor='{accent}'>{head}</tr>{''.join(rows)}</table>"
                f"<p align='right' style='font-size:12pt;'>Razem: <b>{_nb_cur(total)}</b></p>"
                f"{note}<p style='color:{muted};'>Oferta ważna do {escape(_dmy(offer.valid_until))}.</p>{foot}</body></html>")
