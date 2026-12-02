"""Konkretne odpowiedzi asystentki dla wybranych kart (należności, zobowiązania, zamówienia, magazyn).

Funkcje są czyste: dostają usługę i formatter kwot, zwracają (tekst, numer_do_otwarcia | None).
Numer służy do otwarcia rekordu (main_window zamienia go na akcję)."""
from __future__ import annotations

from datetime import date, timedelta


def _money(fmt, v: float) -> str:
    return fmt(v)


def oldest_overdue(service, fmt, who: str = "Klient"):
    late = [i for i in service.overdue_invoices() if i.balance > 0.004]
    if not late:
        return "Nic nie jest po terminie. 👏", None
    i = max(late, key=lambda x: (x.days_overdue, x.balance))
    return (f"Najstarsza zaległość: {i.invoice_number}\n{who}: {i.client_name}\n"
            f"{_money(fmt, i.balance)}, {i.days_overdue} dni po terminie (termin {i.due_date})."), i.invoice_number


def top_debtors(service, fmt, title: str = "Najwięcej Ci zalegają"):
    debts = [d for d in service.client_debts() if d.balance > 0.004]
    if not debts:
        return "Brak otwartych sald. 🎉", None
    debts.sort(key=lambda d: d.balance, reverse=True)
    lines = [f"{n}. {d.client_name} — {_money(fmt, d.balance)}" + (f" (po terminie {_money(fmt, d.overdue)})" if d.overdue > 0.004 else "")
             for n, d in enumerate(debts[:3], 1)]
    return f"{title}:\n" + "\n".join(lines), None


def due_soon(service, fmt, days: int = 7):
    today = date.today().isoformat()
    until = (date.today() + timedelta(days=days)).isoformat()
    soon = sorted((i for i in service.list_invoices() if i.balance > 0.004 and today <= i.due_date <= until),
                  key=lambda i: i.due_date)
    if not soon:
        return f"W najbliższych {days} dniach nie ma żadnych terminów.", None
    lines = [f"• {i.due_date}: {i.client_name} — {_money(fmt, i.balance)}" for i in soon[:4]]
    more = f"\n…i jeszcze {len(soon) - 4}." if len(soon) > 4 else ""
    return (f"Terminy w {days} dni ({len(soon)}, razem {_money(fmt, sum(i.balance for i in soon))}):\n"
            + "\n".join(lines) + more), soon[0].invoice_number


def oldest_late_order(service):
    late = [o for o in service.list_orders() if o.is_overdue]
    if not late:
        return "Żadne zamówienie nie jest po terminie realizacji. 👍", None
    o = min(late, key=lambda x: x.due_date)
    days = (date.today() - date.fromisoformat(o.due_date)).days
    return (f"Najbardziej spóźnione: {o.number}\nKlient: {o.client_name}\n"
            f"Termin był {o.due_date} ({days} dni temu). Odezwij się do klienta albo zrealizuj."), o.number


def lowest_stock(rows):
    rows = list(rows)
    if not rows:
        return "Wszystko powyżej minimum. 📦✅", None

    def ratio(r):
        return (r["stock_quantity"] / r["min_quantity"]) if r["min_quantity"] else 1.0

    worst = sorted(rows, key=ratio)[:3]
    lines = [f"• {r['name']}: {r['stock_quantity']:g} {r['unit'] or ''} (minimum {r['min_quantity']:g})".replace("  ", " ")
             for r in worst]
    return "Najpilniejsze braki:\n" + "\n".join(lines), None
