from __future__ import annotations

from datetime import date, datetime
from mini_erp.database import connect


def _fmt(value: float) -> str:
    # twarde spacje: kwota nigdy nie zawija sie w polowie ("1 800,00 zł")
    return f"{value:,.2f} zł".replace(",", "\u00a0").replace(" zł", "\u00a0zł")


def _icon(item_type, name, image_path=None) -> str:
    """Ikona pozycji (jak na kafelkach magazynu) + odstep; pusta, gdy brak Qt/obrazka."""
    try:
        from ui_qt.item_icons import icon_img_tag
        return icon_img_tag(item_type or "", name or "", image_path)
    except Exception:
        return ""


def _item_cell(r, name_key="name") -> str:
    """Komorka <td> z ikona i nazwa pozycji (r musi miec item_type i image_path)."""
    return f"<td style='white-space:nowrap;border-bottom:1px solid #e4e7eb'>{_icon(r['item_type'], r[name_key], r['image_path'])}{r[name_key]}</td>"


def _header(title: str, subtitle: str) -> str:
    return f"""<!DOCTYPE html>
<html lang="pl">
<head>
<meta charset="UTF-8">
<title>{title}</title>
<style>
  body {{ font-family: Segoe UI, Arial, sans-serif; font-size: 8.5pt; margin: 0; color: #1b1f3b; }}
  h1   {{ color: #4f46e5; margin-bottom: 4px; }}
  p.sub {{ color: #5b5f86; margin-top: 0; margin-bottom: 24px; }}
  table {{ border-collapse: collapse; width: 100%; margin-bottom: 32px; }}
  th    {{ background: #dfe3fb; color: #1b1f3b; padding: 6px 5px; text-align: left; }}
  td    {{ padding: 5px 5px; border-bottom: 1px solid #e4e7eb; }}
  tr:hover td {{ background: #f4f5fd; }}
  .num  {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  td, th {{ white-space: nowrap; }}
  td.wrap {{ white-space: normal; }}
  .total-row td {{ font-weight: 700; background: #eef0fb; border-top: 2px solid #4f46e5; }}
  .section-title {{ color: #4f46e5; margin-top: 32px; margin-bottom: 8px; font-size: 1.1em; }}
  .badge-pos {{ color: #16a34a; font-weight: 600; }}
  .badge-neg {{ color: #e0344c; font-weight: 600; }}
</style>
</head>
<body>
<h1>{title}</h1>
<p class="sub">{subtitle}</p>
"""


def _footer() -> str:
    ts = datetime.now().strftime("%d.%m.%Y %H:%M")
    return f'<p style="color:#9098b0;font-size:0.85em;margin-top:48px">Wygenerowano: {ts}</p></body></html>'


# ---------------------------------------------------------------------------
# Raport sprzedaży
# ---------------------------------------------------------------------------

def report_sprzedaz(date_from: date, date_to: date) -> str:
    df = date_from.strftime("%Y-%m-%d")
    dt = date_to.strftime("%Y-%m-%d 23:59:59")
    label = f"{date_from.strftime('%d.%m.%Y')} – {date_to.strftime('%d.%m.%Y')}"

    with connect() as conn:
        rows = conn.execute("""
            SELECT
                s.created_at, s.invoice_number,
                c.name AS client, i.name AS product, i.item_type, i.image_path,
                s.quantity, i.unit, s.unit_price, s.total, s.note
            FROM sales_net s
            JOIN clients c ON c.id = s.client_id
            JOIN items   i ON i.id = s.product_id
            WHERE s.created_at BETWEEN ? AND ?
            ORDER BY s.created_at
        """, (df, dt)).fetchall()

        by_product = conn.execute("""
            SELECT i.name, i.unit, i.item_type, i.image_path, SUM(s.quantity) AS qty, SUM(s.total) AS total
            FROM sales_net s JOIN items i ON i.id = s.product_id
            WHERE s.created_at BETWEEN ? AND ?
            GROUP BY s.product_id ORDER BY total DESC
        """, (df, dt)).fetchall()

        by_client = conn.execute("""
            SELECT c.name, SUM(s.total > 0) AS cnt, SUM(s.total) AS total
            FROM sales_net s JOIN clients c ON c.id = s.client_id
            WHERE s.created_at BETWEEN ? AND ?
            GROUP BY s.client_id ORDER BY total DESC
        """, (df, dt)).fetchall()

    total_revenue = sum(r["total"] for r in rows)

    html = _header(f"Raport sprzedaży", label)
    html += f'<p>Liczba faktur: <b>{len(rows)}</b> &nbsp;|&nbsp; Łączny przychód: <b class="badge-pos">{_fmt(total_revenue)}</b></p>'

    # Szczegóły
    html += "<h3 class='section-title'>Szczegóły transakcji</h3><table width='100%'>"
    html += "<tr><th>Data</th><th>Faktura</th><th>Klient</th><th>Produkt</th><th class='num'>Ilość</th><th class='num'>Cena</th><th class='num'>Razem</th></tr>"
    for r in rows:
        html += (f"<tr><td>{r['created_at'][:10]}</td><td>{r['invoice_number']}</td>"
                 f"<td class='wrap'>{r['client']}</td>{_item_cell(r, 'product')}"
                 f"<td class='num'>{r['quantity']:.3f}\u00a0{r['unit']}</td>"
                 f"<td class='num'>{_fmt(r['unit_price'])}</td>"
                 f"<td class='num'>{_fmt(r['total'])}</td></tr>")
    html += f"<tr class='total-row'><td colspan='6'>RAZEM</td><td class='num'>{_fmt(total_revenue)}</td></tr></table>"

    # Wg produktu
    html += "<h3 class='section-title'>Wg produktu</h3><table width='100%'>"
    html += "<tr><th>Produkt</th><th class='num'>Ilość</th><th class='num'>Przychód</th></tr>"
    for r in by_product:
        html += (f"<tr>{_item_cell(r)}"
                 f"<td class='num'>{r['qty']:.3f}\u00a0{r['unit']}</td>"
                 f"<td class='num'>{_fmt(r['total'])}</td></tr>")
    html += "</table>"

    # Wg klienta
    html += "<h3 class='section-title'>Wg klienta</h3><table width='100%'>"
    html += "<tr><th>Klient</th><th class='num'>Faktur</th><th class='num'>Przychód</th></tr>"
    for r in by_client:
        html += (f"<tr><td class='wrap'>{r['name']}</td>"
                 f"<td class='num'>{r['cnt']}</td>"
                 f"<td class='num'>{_fmt(r['total'])}</td></tr>")
    html += "</table>"
    return html + _footer()


# ---------------------------------------------------------------------------
# Raport zakupów
# ---------------------------------------------------------------------------

def report_zakupy(date_from: date, date_to: date) -> str:
    df = date_from.strftime("%Y-%m-%d")
    dt = date_to.strftime("%Y-%m-%d 23:59:59")
    label = f"{date_from.strftime('%d.%m.%Y')} – {date_to.strftime('%d.%m.%Y')}"

    with connect() as conn:
        rows = conn.execute("""
            SELECT p.created_at, p.supplier, i.name AS item, i.unit, i.item_type, i.image_path,
                   p.quantity, p.unit_cost, p.total, p.note
            FROM purchases p JOIN items i ON i.id = p.item_id
            WHERE p.created_at BETWEEN ? AND ?
            ORDER BY p.created_at
        """, (df, dt)).fetchall()

        by_supplier = conn.execute("""
            SELECT p.supplier, COUNT(*) AS cnt, SUM(p.total) AS total
            FROM purchases p
            WHERE p.created_at BETWEEN ? AND ?
            GROUP BY p.supplier ORDER BY total DESC
        """, (df, dt)).fetchall()

        by_item = conn.execute("""
            SELECT i.name, i.unit, i.item_type, i.image_path, SUM(p.quantity) AS qty, SUM(p.total) AS total
            FROM purchases p JOIN items i ON i.id = p.item_id
            WHERE p.created_at BETWEEN ? AND ?
            GROUP BY p.item_id ORDER BY total DESC
        """, (df, dt)).fetchall()

    total_cost = sum(r["total"] for r in rows)

    html = _header("Raport zakupów", label)
    html += f'<p>Liczba zakupów: <b>{len(rows)}</b> &nbsp;|&nbsp; Łączny koszt: <b class="badge-neg">{_fmt(total_cost)}</b></p>'

    html += "<h3 class='section-title'>Szczegóły zakupów</h3><table width='100%'>"
    html += "<tr><th>Data</th><th>Dostawca</th><th>Pozycja</th><th class='num'>Ilość</th><th class='num'>Koszt/szt.</th><th class='num'>Razem</th></tr>"
    for r in rows:
        html += (f"<tr><td>{r['created_at'][:10]}</td><td class='wrap'>{r['supplier']}</td>"
                 f"{_item_cell(r, 'item')}"
                 f"<td class='num'>{r['quantity']:.3f}\u00a0{r['unit']}</td>"
                 f"<td class='num'>{_fmt(r['unit_cost'])}</td>"
                 f"<td class='num'>{_fmt(r['total'])}</td></tr>")
    html += f"<tr class='total-row'><td colspan='5'>RAZEM</td><td class='num'>{_fmt(total_cost)}</td></tr></table>"

    html += "<h3 class='section-title'>Wg dostawcy</h3><table width='100%'>"
    html += "<tr><th>Dostawca</th><th class='num'>Zakupów</th><th class='num'>Koszt</th></tr>"
    for r in by_supplier:
        html += (f"<tr><td class='wrap'>{r['supplier'] or '(brak)'}</td>"
                 f"<td class='num'>{r['cnt']}</td>"
                 f"<td class='num'>{_fmt(r['total'])}</td></tr>")
    html += "</table>"

    html += "<h3 class='section-title'>Wg pozycji</h3><table width='100%'>"
    html += "<tr><th>Pozycja</th><th class='num'>Ilość</th><th class='num'>Koszt</th></tr>"
    for r in by_item:
        html += (f"<tr>{_item_cell(r)}"
                 f"<td class='num'>{r['qty']:.3f}\u00a0{r['unit']}</td>"
                 f"<td class='num'>{_fmt(r['total'])}</td></tr>")
    html += "</table>"
    return html + _footer()


# ---------------------------------------------------------------------------
# Raport stanu magazynu
# ---------------------------------------------------------------------------

def report_magazyn() -> str:
    """Stan magazynu z wyceną.

    Średnia cena zakupu = suma kosztów zakupów / suma kupionych ilości (średnia
    ważona ilością, a nie zwykła średnia cen). Średnia cena sprzedaży liczona
    jest tak samo z faktur. Wartość magazynu = stan × średnia cena zakupu,
    wartość sprzedażowa = stan × średnia cena sprzedaży."""
    with connect() as conn:
        items = conn.execute("""
            SELECT id, name, sku, item_type, image_path, stock_quantity, unit
            FROM items ORDER BY item_type, name
        """).fetchall()

        avg_costs = {
            r["item_id"]: r["avg_price"]
            for r in conn.execute("""
                SELECT item_id, SUM(total) * 1.0 / SUM(quantity) AS avg_price
                FROM purchases GROUP BY item_id HAVING SUM(quantity) > 0
            """).fetchall()
        }
        avg_prices = {
            r["product_id"]: r["avg_price"]
            for r in conn.execute("""
                SELECT product_id, SUM(total) * 1.0 / SUM(quantity) AS avg_price
                FROM sales GROUP BY product_id HAVING SUM(quantity) > 0
            """).fetchall()
        }

    label = f"Stan na dzień {date.today().strftime('%d.%m.%Y')}"
    html = _header("Stan magazynu", label)

    sections = []
    for typ, heading in [("material", "Materiały"), ("produkt", "Produkty gotowe")]:
        subset = [r for r in items if r["item_type"] == typ]
        if not subset:
            continue
        rows_html = ""
        total_cost = total_sale = 0.0
        no_price = 0
        for r in subset:
            qty = r["stock_quantity"]
            cost = avg_costs.get(r["id"])
            price = avg_prices.get(r["id"])
            cost_val = qty * cost if cost is not None else None
            sale_val = qty * price if price is not None else None
            if cost_val is not None:
                total_cost += cost_val
            else:
                no_price += 1
            if sale_val is not None:
                total_sale += sale_val
            cls = "badge-neg" if qty == 0 else ""
            rows_html += (f"<tr><td>{r['sku']}</td>"
                          f"<td style='white-space:nowrap;border-bottom:1px solid #e4e7eb'>{_icon(r['item_type'], r['name'], r['image_path'])}<span class='{cls}'>{r['name']}</span></td>"
                          f"<td class='num'>{qty:.3f}</td>"
                          f"<td>{r['unit']}</td>"
                          f"<td class='num'>{_fmt(cost) if cost is not None else '—'}</td>"
                          f"<td class='num'>{_fmt(cost_val) if cost_val is not None else '—'}</td>"
                          f"<td class='num'>{_fmt(price) if price is not None else '—'}</td>"
                          f"<td class='num'>{_fmt(sale_val) if sale_val is not None else '—'}</td></tr>")
        sections.append((heading, rows_html, total_cost, total_sale, no_price))

    grand_cost = sum(sec[2] for sec in sections)
    grand_sale = sum(sec[3] for sec in sections)
    html += (f'<p>Wartość magazynu (wg cen zakupu): <b>{_fmt(grand_cost)}</b>'
             f' &nbsp;|&nbsp; Wartość sprzedażowa: <b class="badge-pos">{_fmt(grand_sale)}</b></p>')

    for heading, rows_html, total_cost, total_sale, no_price in sections:
        html += f"<h3 class='section-title'>{heading}</h3><table width='100%'>"
        html += ("<tr><th>Kod</th><th>Nazwa</th><th class='num'>Stan</th><th>Jedn.</th>"
                 "<th class='num'>Śr. cena zakupu</th><th class='num'>Wartość (zakup)</th>"
                 "<th class='num'>Śr. cena sprzedaży</th><th class='num'>Wartość (sprzedaż)</th></tr>")
        html += rows_html
        html += (f"<tr class='total-row'><td colspan='5'>RAZEM</td>"
                 f"<td class='num'>{_fmt(total_cost)}</td><td></td>"
                 f"<td class='num'>{_fmt(total_sale)}</td></tr></table>")
        if no_price:
            html += (f"<p style='color:#9098b0;font-size:0.85em;margin-top:-24px'>"
                     f"{no_price} poz. bez historii zakupów (—) nie wchodzi do wartości wg cen zakupu.</p>")

    html += ("<p style='color:#9098b0;font-size:0.85em'>Średnie ceny są ważone ilością "
             "(suma kwot / suma ilości) z całej historii zakupów i sprzedaży.</p>")
    return html + _footer()


# ---------------------------------------------------------------------------
# Raport wynikowy (P&L)
# ---------------------------------------------------------------------------

def report_wynik(date_from: date, date_to: date) -> str:
    df = date_from.strftime("%Y-%m-%d")
    dt = date_to.strftime("%Y-%m-%d 23:59:59")
    label = f"{date_from.strftime('%d.%m.%Y')} – {date_to.strftime('%d.%m.%Y')}"

    with connect() as conn:
        revenue = conn.execute(
            "SELECT COALESCE(SUM(total),0) FROM sales_net WHERE created_at BETWEEN ? AND ?",
            (df, dt)).fetchone()[0]
        purchase_cost = conn.execute(
            "SELECT COALESCE(SUM(total),0) FROM purchases WHERE created_at BETWEEN ? AND ?",
            (df, dt)).fetchone()[0]
        n_sales = conn.execute(
            "SELECT COUNT(*) FROM sales WHERE created_at BETWEEN ? AND ?",
            (df, dt)).fetchone()[0]
        n_purchases = conn.execute(
            "SELECT COUNT(*) FROM purchases WHERE created_at BETWEEN ? AND ?",
            (df, dt)).fetchone()[0]

        top_products = conn.execute("""
            SELECT i.name, i.item_type, i.image_path, SUM(s.total) AS total, SUM(s.quantity) AS qty, i.unit
            FROM sales_net s JOIN items i ON i.id = s.product_id
            WHERE s.created_at BETWEEN ? AND ?
            GROUP BY s.product_id ORDER BY total DESC LIMIT 5
        """, (df, dt)).fetchall()

        top_clients = conn.execute("""
            SELECT c.name, SUM(s.total) AS total, SUM(s.total > 0) AS cnt
            FROM sales_net s JOIN clients c ON c.id = s.client_id
            WHERE s.created_at BETWEEN ? AND ?
            GROUP BY s.client_id ORDER BY total DESC LIMIT 5
        """, (df, dt)).fetchall()

    profit = revenue - purchase_cost
    profit_cls = "badge-pos" if profit >= 0 else "badge-neg"
    margin = (profit / revenue * 100) if revenue else 0

    html = _header("Raport wynikowy", label)
    html += f"""
    <table style="width:auto;margin-bottom:32px">
      <tr><td style="padding:10px 24px 10px 0"><b>Przychód ze sprzedaży</b></td>
          <td class="num badge-pos" style="padding:10px 0">{_fmt(revenue)}</td></tr>
      <tr><td style="padding:4px 24px 4px 0">Koszty zakupów</td>
          <td class="num" style="padding:4px 0">{_fmt(purchase_cost)}</td></tr>
      <tr style="border-top:2px solid #4f46e5">
          <td style="padding:10px 24px 4px 0"><b>Wynik brutto</b></td>
          <td class="num {profit_cls}" style="padding:10px 0"><b>{_fmt(profit)}</b></td></tr>
      <tr><td style="color:#5b5f86;padding:4px 24px 0 0">Marża</td>
          <td class="num {profit_cls}" style="padding:4px 0">{margin:.1f}%</td></tr>
      <tr><td style="color:#5b5f86;padding:16px 24px 0 0">Liczba faktur / zakupów</td>
          <td style="padding:16px 0">{n_sales} / {n_purchases}</td></tr>
    </table>"""

    if top_products:
        html += "<h3 class='section-title'>Top 5 produktów</h3><table width='100%'>"
        html += "<tr><th>Produkt</th><th class='num'>Sprzedaż</th><th class='num'>Przychód</th></tr>"
        for r in top_products:
            html += (f"<tr>{_item_cell(r)}"
                     f"<td class='num'>{r['qty']:.3f}\u00a0{r['unit']}</td>"
                     f"<td class='num'>{_fmt(r['total'])}</td></tr>")
        html += "</table>"

    if top_clients:
        html += "<h3 class='section-title'>Top 5 klientów</h3><table width='100%'>"
        html += "<tr><th>Klient</th><th class='num'>Faktur</th><th class='num'>Przychód</th></tr>"
        for r in top_clients:
            html += (f"<tr><td>{r['name']}</td>"
                     f"<td class='num'>{r['cnt']}</td>"
                     f"<td class='num'>{_fmt(r['total'])}</td></tr>")
        html += "</table>"

    return html + _footer()


# ---------------------------------------------------------------------------
# Zyski wg kategorii (firma + portfel osobisty)
# ---------------------------------------------------------------------------

def _esc(text) -> str:
    from html import escape
    return escape(str(text or ""))


def _dmy(iso: str) -> str:
    try:
        return datetime.strptime((iso or "")[:10], "%Y-%m-%d").strftime("%d.%m.%Y")
    except ValueError:
        return _esc(iso)


def _signed(value: float) -> str:
    cls = "badge-pos" if value > 0.005 else "badge-neg" if value < -0.005 else ""
    sign = "+" if value > 0.005 else "−" if value < -0.005 else ""
    return f"<span class='{cls}'>{sign}{_fmt(abs(value))}</span>"


def _qty(value: float) -> str:
    # jak _fmt: kropka dziesietna, twarde spacje w tysiacach - spojnie z kwotami w raportach
    return f"{value:,.4f}".rstrip("0").rstrip(".").replace(",", " ")


def report_zyski(date_from: date, date_to: date) -> str:
    """Zysk zrealizowany w okresie: sprzedaz firmowa, sprzedaz aktywow, dywidendy, odsetki - podsumowanie,
    wynik na aktywach i szczegoly kazdej kategorii."""
    from mini_erp.portfolio_service import PROFIT_CATEGORIES, PortfolioService

    label = f"{date_from.strftime('%d.%m.%Y')} – {date_to.strftime('%d.%m.%Y')}"
    rep = PortfolioService().profit_report(date_from=date_from.isoformat(), date_to=date_to.isoformat())
    cats = rep["categories"]

    html = _header("Zyski wg kategorii", label)
    html += "<table><tr><th>Kategoria</th><th class='num'>Przychód</th><th class='num'>Koszt</th>" \
            "<th class='num'>Zysk</th><th class='num'>Pozycji</th></tr>"
    for key, name in PROFIT_CATEGORIES:
        c = cats[key]
        html += (f"<tr><td>{name}</td><td class='num'>{_fmt(c['revenue'])}</td>"
                 f"<td class='num'>{_fmt(c['cost']) if c['cost'] else '—'}</td>"
                 f"<td class='num'>{_signed(c['profit'])}</td><td class='num'>{c['count']}</td></tr>")
    html += (f"<tr class='total-row'><td>Razem zysk zrealizowany</td><td></td><td></td>"
             f"<td class='num'>{_signed(rep['total_profit'])}</td><td></td></tr></table>")
    notes = [f"Zysk niezrealizowany (aktywa w portfelu wg bieżącej wyceny, stan na dziś): "
             f"<b>{_signed(rep['unrealized'])}</b> — nie wchodzi do sumy."]
    if cats["dywidendy"]["count"]:
        notes.append(f"Dywidendy podane netto; podatek pobrany: {_fmt(cats['dywidendy']['tax'])}.")
    if cats["sprzedaz"].get("estimated"):
        notes.append("Część kosztu sprzedaży firmowej jest szacowana (z receptury / średniej ceny zakupu).")
    html += "<p class='sub'>" + "<br>".join(notes) + "</p>"

    if rep["by_asset"]:
        html += "<h3 class='section-title'>Wynik na aktywach</h3><table>" \
                "<tr><th>Aktywo</th><th class='num'>Sprzedaż</th><th class='num'>Dywidendy</th>" \
                "<th class='num'>Odsetki</th><th class='num'>Razem</th></tr>"
        for name, r in rep["by_asset"].items():
            html += (f"<tr><td>{_esc(name)}</td>"
                     + "".join(f"<td class='num'>{_signed(r[k]) if r[k] else '—'}</td>"
                               for k in ("aktywa", "dywidendy", "odsetki"))
                     + f"<td class='num'><b>{_signed(r['total'])}</b></td></tr>")
        html += "</table>"

    if rep["sales"]:
        html += "<h3 class='section-title'>Sprzedaż aktywów</h3><table>" \
                "<tr><th>Data</th><th>Aktywo</th><th class='num'>Ilość</th><th class='num'>Cena</th>" \
                "<th class='num'>Prowizja</th><th class='num'>Przychód</th><th class='num'>Koszt (FIFO)</th>" \
                "<th class='num'>Zysk</th></tr>"
        for s in rep["sales"]:
            html += (f"<tr><td>{_dmy(s.sold_on)}</td><td class='wrap'>{_esc(s.asset_name)}</td>"
                     f"<td class='num'>{_qty(s.quantity)}</td><td class='num'>{_fmt(s.unit_price)}</td>"
                     f"<td class='num'>{_fmt(s.fee) if s.fee else '—'}</td><td class='num'>{_fmt(s.proceeds)}</td>"
                     f"<td class='num'>{_fmt(s.cost_basis)}</td><td class='num'>{_signed(s.profit)}</td></tr>")
        c = cats["aktywa"]
        html += (f"<tr class='total-row'><td colspan='5'>Razem</td><td class='num'>{_fmt(c['revenue'])}</td>"
                 f"<td class='num'>{_fmt(c['cost'])}</td><td class='num'>{_signed(c['profit'])}</td></tr></table>")

    if rep["dividends"]:
        html += "<h3 class='section-title'>Dywidendy</h3><table>" \
                "<tr><th>Data</th><th>Aktywo</th><th class='num'>Brutto</th><th class='num'>Podatek</th>" \
                "<th class='num'>Netto</th><th>Notatka</th></tr>"
        for i in rep["dividends"]:
            html += (f"<tr><td>{_dmy(i.received_on)}</td><td class='wrap'>{_esc(i.asset_name)}</td>"
                     f"<td class='num'>{_fmt(i.gross)}</td><td class='num'>{_fmt(i.tax)}</td>"
                     f"<td class='num'>{_fmt(i.amount)}</td><td class='wrap'>{_esc(i.note)}</td></tr>")
        c = cats["dywidendy"]
        html += (f"<tr class='total-row'><td colspan='2'>Razem</td><td class='num'>{_fmt(c['revenue'] + c['tax'])}"
                 f"</td><td class='num'>{_fmt(c['tax'])}</td><td class='num'>{_fmt(c['revenue'])}</td><td></td>"
                 "</tr></table>")

    if rep["interest"]:
        html += "<h3 class='section-title'>Odsetki</h3><table>" \
                "<tr><th>Data</th><th>Konto / aktywo</th><th class='num'>Kwota</th><th>Sposób</th>" \
                "<th>Notatka</th></tr>"
        for i in rep["interest"]:
            html += (f"<tr><td>{_dmy(i.received_on)}</td><td class='wrap'>{_esc(i.asset_name)}</td>"
                     f"<td class='num'>{_fmt(i.amount)}</td>"
                     f"<td>{'dopisane do salda' if i.capitalized else 'wypłacone'}</td>"
                     f"<td class='wrap'>{_esc(i.note)}</td></tr>")
        html += (f"<tr class='total-row'><td colspan='2'>Razem</td><td class='num'>{_fmt(cats['odsetki']['revenue'])}"
                 "</td><td></td><td></td></tr></table>")

    if rep["company"]:
        months: dict[str, list[float]] = {}
        for s in rep["company"]:
            m = months.setdefault(s.date[:7], [0.0, 0.0])
            m[0] += s.revenue
            m[1] += s.cost
        html += "<h3 class='section-title'>Sprzedaż (firma) — wg miesięcy</h3><table>" \
                "<tr><th>Miesiąc</th><th class='num'>Przychód netto</th><th class='num'>Koszt (FIFO)</th>" \
                "<th class='num'>Marża</th></tr>"
        for key in sorted(months):
            rev, cost = months[key]
            html += (f"<tr><td>{key[5:7]}.{key[:4]}</td><td class='num'>{_fmt(rev)}</td>"
                     f"<td class='num'>{_fmt(cost)}</td><td class='num'>{_signed(rev - cost)}</td></tr>")
        c = cats["sprzedaz"]
        html += (f"<tr class='total-row'><td>Razem</td><td class='num'>{_fmt(c['revenue'])}</td>"
                 f"<td class='num'>{_fmt(c['cost'])}</td><td class='num'>{_signed(c['profit'])}</td></tr></table>")

    if not any(c["count"] for c in cats.values()):
        html += "<p>Brak sprzedaży, dywidend i odsetek w tym okresie.</p>"
    return html + _footer()


# ---------------------------------------------------------------------------
# Portfel - stan aktywow (na dzis)
# ---------------------------------------------------------------------------

def report_portfel() -> str:
    from mini_erp.portfolio_service import INTEREST_CLASS, PortfolioService

    svc = PortfolioService()
    assets = svc.list_assets()
    summary = svc.portfolio_summary()
    lots_by_asset: dict[int, list] = {}
    for lot in svc.list_lots():
        lots_by_asset.setdefault(lot.asset_id, []).append(lot)

    html = _header("Portfel — stan aktywów", f"Stan na {date.today().strftime('%d.%m.%Y')}")
    html += (f"<table style='width:auto'><tr><td>Wartość portfela</td><td class='num'><b>"
             f"{_fmt(summary['total_value'])}</b></td></tr><tr><td>Koszt nabycia</td><td class='num'>"
             f"{_fmt(summary['total_cost'])}</td></tr><tr><td>Zysk niezrealizowany</td><td class='num'>"
             f"{_signed(summary['total_profit'])}</td></tr></table>")

    if summary["by_class"]:
        html += "<h3 class='section-title'>Struktura wg klas</h3><table><tr><th>Klasa</th>" \
                "<th class='num'>Wartość</th><th class='num'>Udział</th><th class='num'>Koszt</th>" \
                "<th class='num'>Zysk</th></tr>"
        for name, b in sorted(summary["by_class"].items(), key=lambda kv: -kv[1]["value"]):
            html += (f"<tr><td>{_esc(name)}</td><td class='num'>{_fmt(b['value'])}</td>"
                     f"<td class='num'>{b['share_pct']:.1f}%</td><td class='num'>{_fmt(b['cost'])}</td>"
                     f"<td class='num'>{_signed(b['profit'])}</td></tr>")
        html += "</table>"

    if assets:
        html += "<h3 class='section-title'>Aktywa i zakupy</h3><table><tr><th>Aktywo / zakup</th>" \
                "<th class='num'>Ilość</th><th class='num'>Cena zakupu</th><th class='num'>Wycena</th>" \
                "<th class='num'>Wartość</th><th class='num'>Zysk</th><th class='num'>Zysk %</th></tr>"
        current_class = None
        for a in assets:                    # list_assets sortuje po klasie - naglowek przy zmianie klasy
            if a.asset_class_name != current_class:
                current_class = a.asset_class_name
                html += (f"<tr><td colspan='7' style='color:#4f46e5;font-weight:700;padding-top:10px'>"
                         f"{_esc(current_class)}</td></tr>")
            html += (f"<tr style='background:#f4f5fd'><td class='wrap'><b>{_esc(a.name)}</b></td>"
                     f"<td class='num'>{_qty(a.quantity)}</td>"
                     f"<td class='num'>{_fmt(a.purchase_price)}</td><td class='num'>{_fmt(a.current_price)}</td>"
                     f"<td class='num'><b>{_fmt(a.current_value)}</b></td><td class='num'>{_signed(a.profit)}</td>"
                     f"<td class='num'>{a.profit_pct:+.1f}%</td></tr>")
            lots = lots_by_asset.get(a.id, [])
            if len(lots) > 1:
                for lot in lots:
                    profit = lot.profit(a.current_price)
                    pct = profit / lot.cost * 100 if lot.cost else 0.0
                    if lot.note == "odsetki":
                        what = f"odsetki {_dmy(lot.bought_on)}"
                    else:
                        what = (("wpłata " if a.asset_class_name == INTEREST_CLASS else "zakup ")
                                + _dmy(lot.bought_on) + (" — " + _esc(lot.note) if lot.note else ""))
                    html += (f"<tr><td style='padding-left:18px;color:#5b5f86'>{what}</td>"
                             f"<td class='num'>{_qty(lot.quantity)}</td><td class='num'>{_fmt(lot.unit_price)}</td>"
                             f"<td></td><td class='num'>{_fmt(lot.value(a.current_price))}</td>"
                             f"<td class='num'>{_signed(profit)}</td><td class='num'>{pct:+.1f}%</td></tr>")
        html += "</table>"
    else:
        html += "<p>Portfel jest pusty.</p>"
    return html + _footer()
