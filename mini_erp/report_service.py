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
