"""Zdrowie bazy: zestaw kontroli spojnosci danych (tylko odczyt). Kazda kontrola zwraca liste problemow
z opisem; blad pojedynczej kontroli nie przerywa reszty. Nic nie zmienia w bazie."""
from __future__ import annotations

import time
from dataclasses import dataclass, field

from mini_erp.database import connect

ERROR, WARN, INFO = "błąd", "ostrzeżenie", "informacja"
_ORDER = {ERROR: 0, WARN: 1, INFO: 2}
EPS = 0.005


@dataclass
class Issue:
    key: str
    severity: str
    title: str
    advice: str
    tab: str                   # klucz modulu do otwarcia: items, prices, clients, receivables, purchases, orders
    rows: list[str] = field(default_factory=list)

    @property
    def count(self) -> int:
        return len(self.rows)


class HealthService:
    def __init__(self) -> None:
        self._cache: tuple[float, int] | None = None

    # ----- poszczegolne kontrole (kazda -> lista wierszy-opisow)

    @staticmethod
    def _rows(sql: str, fmt, params=()) -> list[str]:
        with connect() as conn:
            return [fmt(r) for r in conn.execute(sql, params).fetchall()]

    def _quick_check(self):
        with connect() as conn:
            res = [r[0] for r in conn.execute("PRAGMA quick_check").fetchall()]
        return [] if res == ["ok"] else res[:50]

    def _fk_check(self):
        with connect() as conn:
            return [f"tabela {r[0]}, wiersz {r[1]}: brak rekordu w „{r[2]}”" for r in conn.execute("PRAGMA foreign_key_check").fetchall()][:200]

    def _neg_stock(self):
        return self._rows("SELECT name, sku, stock_quantity, unit FROM items WHERE stock_quantity < -0.0005 AND item_type != 'usluga' ORDER BY name",
                          lambda r: f"{r['name']} ({r['sku']}): stan {r['stock_quantity']:g} {r['unit']}")

    def _loc_mismatch(self):
        return self._rows(
            "SELECT i.name, i.sku, i.stock_quantity AS st, SUM(sl.quantity) AS loc FROM items i JOIN stock_locations sl ON sl.item_id = i.id JOIN warehouses w ON w.id = sl.warehouse_id AND w.is_main = 0 "
            "GROUP BY i.id HAVING SUM(sl.quantity) > i.stock_quantity + 0.0005 ORDER BY i.name",
            lambda r: f"{r['name']} ({r['sku']}): w magazynach dodatkowych {r['loc']:g}, a stan łączny {r['st']:g}")

    def _overpaid(self):
        return self._rows(
            "SELECT t.invoice_number, t.total - t.credit - t.paid AS bal FROM ("
            " SELECT s.invoice_number, SUM(s.total) AS total,"
            " COALESCE((SELECT SUM(l.total) FROM credit_note_lines l JOIN credit_notes n ON n.id = l.note_id WHERE n.invoice_number = s.invoice_number),0) AS credit,"
            " COALESCE((SELECT SUM(p.amount) FROM invoice_payments p WHERE p.invoice_number = s.invoice_number),0) AS paid"
            " FROM sales s GROUP BY s.invoice_number) t WHERE t.total - t.credit - t.paid < -0.005",
            lambda r: f"{r['invoice_number']}: nadpłata {-r['bal']:.2f} zł")

    def _no_price(self):
        return self._rows(
            "SELECT i.name, i.sku FROM items i WHERE i.item_type = 'produkt' AND NOT EXISTS "
            "(SELECT 1 FROM prices p WHERE p.product_id = i.id AND p.client_id IS NULL) ORDER BY i.name",
            lambda r: f"{r['name']} ({r['sku']})")

    def _mat_no_cost(self):
        return self._rows(
            "SELECT DISTINCT m.name, m.sku FROM recipe_lines rl JOIN items m ON m.id = rl.material_id "
            "WHERE NOT EXISTS (SELECT 1 FROM purchases p WHERE p.item_id = m.id) "
            "AND NOT EXISTS (SELECT 1 FROM recipe_lines r2 WHERE r2.product_id = m.id) ORDER BY m.name",
            lambda r: f"{r['name']} ({r['sku']}) — nigdy nie kupowany, a jest w recepturze")

    def _no_recipe(self):
        return self._rows(
            "SELECT name, sku FROM items i WHERE item_type = 'produkt' AND NOT EXISTS (SELECT 1 FROM recipe_lines r WHERE r.product_id = i.id) "
            "AND NOT EXISTS (SELECT 1 FROM purchases p WHERE p.item_id = i.id) ORDER BY name",
            lambda r: f"{r['name']} ({r['sku']})")

    def _reserved_over(self):
        from mini_erp.customer_order_service import CustomerOrderService
        reserved = CustomerOrderService().reserved_quantities()
        if not reserved:
            return []
        with connect() as conn:
            stock = {r["id"]: r for r in conn.execute("SELECT id, name, sku, stock_quantity, unit FROM items")}
        return [f"{stock[i]['name']} ({stock[i]['sku']}): zarezerwowane {q:g}, na stanie {stock[i]['stock_quantity']:g} {stock[i]['unit']}"
                for i, q in sorted(reserved.items(), key=lambda kv: stock.get(kv[0], {"name": ""})["name"] if kv[0] in stock else "")
                if i in stock and q > float(stock[i]["stock_quantity"]) + 0.0005]

    def _dup_clients(self):
        return self._rows("SELECT MIN(name) AS name, COUNT(*) AS n FROM clients GROUP BY lower(trim(name)) HAVING COUNT(*) > 1 ORDER BY name",
                          lambda r: f"{r['name']} — {r['n']} kartoteki")

    def _dup_items(self):
        return self._rows("SELECT MIN(name) AS name, COUNT(*) AS n FROM items GROUP BY lower(trim(name)) HAVING COUNT(*) > 1 ORDER BY name",
                          lambda r: f"{r['name']} — {r['n']} pozycje")

    def _empty_sku(self):
        return self._rows("SELECT name FROM items WHERE trim(sku) = '' ORDER BY name", lambda r: f"{r['name']} — brak SKU (nie da się wydrukować kodu kreskowego)")

    def _no_terms(self):
        return self._rows(
            "SELECT DISTINCT s.invoice_number FROM sales s WHERE NOT EXISTS (SELECT 1 FROM invoice_terms t WHERE t.invoice_number = s.invoice_number) "
            "ORDER BY s.invoice_number DESC LIMIT 200", lambda r: f"{r['invoice_number']} — brak ustawionego terminu płatności")

    def _overdue_no_contact(self):
        from mini_erp.receivables_service import OVERDUE, ReceivablesService
        ids = {i.client_id for i in ReceivablesService().list_invoices() if i.status == OVERDUE and i.balance > EPS}
        if not ids:
            return []
        q = ",".join("?" * len(ids))
        return self._rows(f"SELECT name FROM clients WHERE id IN ({q}) AND trim(email) = '' AND trim(phone) = '' ORDER BY name",
                          lambda r: f"{r['name']} — zalega, a w karcie nie ma e-maila ani telefonu", tuple(ids))

    # ----- definicje

    def _checks(self, fast: bool):
        c = [
            ("neg_stock", ERROR, "Ujemny stan magazynowy", "Sprawdź ostatnie dokumenty (sprzedaż, produkcja, RW) i popraw stan inwentaryzacją.", "items", self._neg_stock),
            ("loc_mismatch", ERROR, "Stany magazynów dodatkowych większe niż stan łączny", "Przesuń towar dokumentem MM albo popraw stany w Magazynie.", "items", self._loc_mismatch),
            ("overpaid", ERROR, "Faktury z nadpłatą", "Usuń błędną wpłatę w Należnościach albo wystaw korektę.", "receivables", self._overpaid),
            ("no_price", WARN, "Produkty bez ceny ogólnej w cenniku", "Ustaw cenę (Cennik albo Wycena) — bez niej nie da się wystawić oferty ani faktury z podpowiedzią.", "prices", self._no_price),
            ("mat_no_cost", WARN, "Materiały w recepturach bez żadnego zakupu", "Dodaj zakup (nawet historyczny), żeby koszt i marża były policzone.", "purchases", self._mat_no_cost),
            ("reserved_over", WARN, "Rezerwacje większe niż stan", "Zamów towar u dostawcy (Prognoza zapasu) albo zrealizuj produkcję.", "orders", self._reserved_over),
            ("dup_clients", WARN, "Podwójni klienci (ta sama nazwa)", "Połącz lub usuń duplikaty — rozbijają historię sprzedaży i należności.", "clients", self._dup_clients),
            ("dup_items", WARN, "Pozycje magazynowe o tej samej nazwie", "Sprawdź, czy to pomyłka; duplikaty rozbijają stany i raporty.", "items", self._dup_items),
            ("empty_sku", WARN, "Pozycje bez SKU", "Uzupełnij SKU — jest potrzebny m.in. do etykiet i kodów kreskowych.", "items", self._empty_sku),
            ("overdue_no_contact", INFO, "Dłużnicy bez danych kontaktowych", "Uzupełnij e-mail lub telefon w karcie klienta, żeby wysłać przypomnienie.", "clients", self._overdue_no_contact),
            ("no_terms", INFO, "Faktury bez ustawionego terminu płatności", "Program liczy termin domyślnie; ustaw własny w Należnościach, jeśli się różni.", "receivables", self._no_terms),
            ("no_recipe", INFO, "Produkty bez receptury i bez zakupów", "Bez receptury ani zakupu koszt liczy się jako 0 (marża 100%), a produkcja nie zużywa materiałów. Jeśli to nie tak — dodaj recepturę lub zakup.", "items", self._no_recipe),
        ]
        if not fast:
            c = [("integrity", ERROR, "Uszkodzenie pliku bazy (SQLite)", "Zrób kopię zapasową i przywróć ostatnią dobrą wersję.", "items", self._quick_check),
                 ("fk", ERROR, "Rekordy wskazujące na nieistniejące dane", "Skontaktuj się z autorem programu; zrób kopię zapasową przed zmianami.", "items", self._fk_check)] + c
        return c

    def run(self, fast: bool = False) -> list[Issue]:
        """Zwraca tylko kontrole, ktore cos znalazly (posortowane: bledy, ostrzezenia, informacje)."""
        out = []
        for key, sev, title, advice, tab, fn in self._checks(fast):
            try:
                rows = fn()
            except Exception as exc:                       # pojedyncza kontrola nie moze wywrocic ekranu
                out.append(Issue(key, WARN, f"Nie udało się wykonać kontroli: {title}", "Zgłoś autorowi programu.", tab, [str(exc)]))
                continue
            if rows:
                out.append(Issue(key, sev, title, advice, tab, rows))
        out.sort(key=lambda i: (_ORDER[i.severity], -i.count))
        return out

    def error_count(self, max_age_s: int = 300) -> int:
        """Liczba bledow (szybkie kontrole) z cache'em - do Pulpitu."""
        now = time.time()
        if self._cache and now - self._cache[0] < max_age_s:
            return self._cache[1]
        n = sum(i.count for i in self.run(fast=True) if i.severity == ERROR)
        self._cache = (now, n)
        return n

    def invalidate(self) -> None:
        self._cache = None
