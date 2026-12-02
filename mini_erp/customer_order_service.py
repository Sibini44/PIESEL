from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import date

from mini_erp.database import connect

NEW = "nowe"
CONFIRMED = "potwierdzone"
DONE = "zrealizowane"
CANCELLED = "anulowane"
STATUSES = (NEW, CONFIRMED, DONE, CANCELLED)
ACTIVE = (NEW, CONFIRMED)          # zamowienia, ktore rezerwuja towar

# dozwolone zmiany statusu (realizacja tylko przez realize_order)
TRANSITIONS = {
    NEW: {CONFIRMED, CANCELLED},
    CONFIRMED: {NEW, CANCELLED},
    CANCELLED: {NEW},
    DONE: set(),
}


class OrderError(Exception):
    pass


@dataclass
class OrderLine:
    id: int
    order_id: int
    product_id: int
    product_name: str
    unit: str
    quantity: float
    unit_price: float

    @property
    def total(self) -> float:
        return self.quantity * self.unit_price


@dataclass
class CustomerOrder:
    id: int
    number: str
    client_id: int
    client_name: str
    status: str
    created_at: str
    due_date: str
    note: str
    invoice_number: str
    total: float
    lines_count: int

    @property
    def is_overdue(self) -> bool:
        """Termin realizacji minal, a zamowienie nadal czeka."""
        return bool(self.due_date) and self.status in ACTIVE and self.due_date < date.today().isoformat()


class CustomerOrderService:
    def create_order(self, *, client_id: int, lines: list[dict], note: str = "", due_date: str = "") -> str:
        """lines: [{"product_id", "quantity", "unit_price"}]. Zwraca numer ZAM/RRRR/MM/N."""
        if not lines:
            raise OrderError("Zamówienie musi mieć co najmniej jedną pozycję.")
        for line in lines:
            if line["quantity"] <= 0:
                raise OrderError("Ilość musi być większa od zera.")
            if line["unit_price"] < 0:
                raise OrderError("Cena nie może być ujemna.")
        if due_date:
            try:
                date.fromisoformat(due_date)
            except ValueError:
                raise OrderError("Niepoprawna data realizacji.") from None

        with connect() as connection:
            if connection.execute("SELECT 1 FROM clients WHERE id = ?", (client_id,)).fetchone() is None:
                raise OrderError("Nie znaleziono klienta.")
            today = date.today()
            prefix = f"ZAM/{today.year}/{today.month:02d}/"
            last = connection.execute(
                "SELECT number FROM customer_orders WHERE number LIKE ? ORDER BY id DESC LIMIT 1",
                (prefix + "%",),
            ).fetchone()
            number = f"{prefix}{int(last['number'].rsplit('/', 1)[-1]) + 1 if last else 1}"
            cursor = connection.execute(
                "INSERT INTO customer_orders (number, client_id, due_date, note) VALUES (?, ?, ?, ?)",
                (number, client_id, due_date, note.strip()),
            )
            order_id = cursor.lastrowid
            for line in lines:
                connection.execute(
                    "INSERT INTO customer_order_lines (order_id, product_id, quantity, unit_price) "
                    "VALUES (?, ?, ?, ?)",
                    (order_id, line["product_id"], line["quantity"], line["unit_price"]),
                )
        return number

    def list_orders(self) -> list[CustomerOrder]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT o.id, o.number, o.client_id, c.name AS client_name, o.status, o.created_at,
                       o.due_date, o.note, o.invoice_number,
                       COALESCE(SUM(l.quantity * l.unit_price), 0) AS total,
                       COUNT(l.id) AS lines_count
                FROM customer_orders o
                JOIN clients c ON c.id = o.client_id
                LEFT JOIN customer_order_lines l ON l.order_id = o.id
                GROUP BY o.id
                ORDER BY o.created_at DESC, o.id DESC
                """
            ).fetchall()
        return [CustomerOrder(**dict(r)) for r in rows]

    def list_lines(self, order_id: int) -> list[OrderLine]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT l.id, l.order_id, l.product_id, i.name AS product_name, i.unit,
                       l.quantity, l.unit_price
                FROM customer_order_lines l
                JOIN items i ON i.id = l.product_id
                WHERE l.order_id = ?
                ORDER BY l.id
                """,
                (order_id,),
            ).fetchall()
        return [OrderLine(**dict(r)) for r in rows]

    def reserved_quantities(self) -> dict[int, float]:
        """{id_pozycji: ilosc zarezerwowana} przez aktywne zamowienia (uslugi pomijamy)."""
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT l.product_id, SUM(l.quantity) AS qty
                FROM customer_order_lines l
                JOIN customer_orders o ON o.id = l.order_id
                JOIN items i ON i.id = l.product_id
                WHERE o.status IN ('nowe', 'potwierdzone') AND i.item_type != 'usluga'
                GROUP BY l.product_id
                """
            ).fetchall()
        return {r["product_id"]: float(r["qty"]) for r in rows}

    def set_status(self, order_id: int, status: str) -> None:
        if status not in STATUSES or status == DONE:
            raise OrderError("Niedozwolony status (realizację wykonaj przyciskiem „Realizuj”).")
        with connect() as connection:
            row = connection.execute("SELECT status FROM customer_orders WHERE id = ?", (order_id,)).fetchone()
            if row is None:
                raise OrderError("Nie znaleziono zamówienia.")
            if status not in TRANSITIONS.get(row["status"], set()):
                raise OrderError(f"Nie można zmienić statusu „{row['status']}” na „{status}”.")
            connection.execute("UPDATE customer_orders SET status = ? WHERE id = ?", (status, order_id))

    def realize_order(self, order_id: int, *, due_days: int = 14, paid_now: bool = False) -> str:
        """Wystawia fakture z pozycji zamowienia (zdejmuje stan, liczy naleznosc)
        i oznacza zamowienie jako zrealizowane. Zwraca numer faktury."""
        from mini_erp.sales_service import SalesError, SalesService

        with connect() as connection:
            order = connection.execute(
                "SELECT * FROM customer_orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise OrderError("Nie znaleziono zamówienia.")
        if order["status"] not in ACTIVE:
            raise OrderError(f"Zamówienie ma status „{order['status']}” — nie można go zrealizować.")
        lines = [{"product_id": l.product_id, "quantity": l.quantity, "unit_price": l.unit_price}
                 for l in self.list_lines(order_id)]
        try:
            invoice = SalesService().record_sale(
                client_id=order["client_id"], lines=lines,
                note=f"Zamówienie {order['number']}", due_days=due_days, paid_now=paid_now)
        except SalesError as exc:
            raise OrderError(str(exc)) from exc
        with connect() as connection:
            connection.execute(
                "UPDATE customer_orders SET status = ?, invoice_number = ? WHERE id = ?",
                (DONE, invoice, order_id))
        return invoice

    def delete_order(self, order_id: int) -> None:
        with connect() as connection:
            row = connection.execute("SELECT status FROM customer_orders WHERE id = ?", (order_id,)).fetchone()
            if row is None:
                raise OrderError("Nie znaleziono zamówienia.")
            if row["status"] == DONE:
                raise OrderError("Zrealizowanego zamówienia nie można usunąć — ma wystawioną fakturę.")
            try:
                connection.execute("DELETE FROM customer_orders WHERE id = ?", (order_id,))
            except sqlite3.IntegrityError as exc:
                raise OrderError("Nie można usunąć zamówienia.") from exc
