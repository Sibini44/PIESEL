from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from mini_erp.database import connect

PLACED = "zlozone"
RECEIVED = "przyjete"
CANCELLED = "anulowane"
SERVICE_TYPE = "usluga"


class SupplierOrderError(Exception):
    pass


@dataclass
class RestockLine:
    """Propozycja zamowienia: pozycja, ktorej brakuje do progu minimum (z rezerwacjami)."""
    item_id: int
    sku: str
    name: str
    unit: str
    stock: float
    minimum: float
    reserved: float
    on_order: float          # juz zamowione u dostawcow i nieprzyjete
    missing: float           # ile dokupic
    supplier: str            # ostatni dostawca tej pozycji ("" gdy nigdy nie kupowana)
    client_id: int | None
    last_cost: float         # ostatnia cena zakupu


@dataclass
class SupplierOrder:
    id: int
    number: str
    supplier: str
    client_id: int | None
    status: str
    created_at: str
    note: str
    total: float
    lines_count: int


@dataclass
class SupplierOrderLine:
    id: int
    order_id: int
    item_id: int
    item_name: str
    unit: str
    quantity: float
    unit_cost: float

    @property
    def total(self) -> float:
        return self.quantity * self.unit_cost


class SupplierOrderService:
    # ------------------------------------------------------------------
    # Propozycje
    # ------------------------------------------------------------------

    def on_order_quantities(self) -> dict[int, float]:
        """{id_pozycji: ilosc w drodze} z zamowien zlozonych i jeszcze nieprzyjetych."""
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT l.item_id, SUM(l.quantity) AS qty
                FROM supplier_order_lines l JOIN supplier_orders o ON o.id = l.order_id
                WHERE o.status = 'zlozone' GROUP BY l.item_id
                """
            ).fetchall()
        return {r["item_id"]: float(r["qty"]) for r in rows}

    def restock_suggestions(self) -> list[RestockLine]:
        """Pozycje do dokupienia: stan < minimum (min > 0) albo rezerwacje > stan.
        Ilosc = minimum + rezerwacje - stan - to, co jest juz w drodze."""
        from mini_erp.customer_order_service import CustomerOrderService
        reserved = CustomerOrderService().reserved_quantities()
        on_order = self.on_order_quantities()
        with connect() as connection:
            items = connection.execute(
                "SELECT id, sku, name, unit, stock_quantity, min_quantity FROM items WHERE item_type != ? ORDER BY name",
                (SERVICE_TYPE,)).fetchall()
            last = {}
            for r in connection.execute(
                """
                SELECT p.item_id, p.supplier, p.client_id, p.unit_cost
                FROM purchases p
                WHERE p.id = (SELECT MAX(id) FROM purchases WHERE item_id = p.item_id)
                """
            ).fetchall():
                last[r["item_id"]] = r
        result = []
        for it in items:
            stock, minimum = float(it["stock_quantity"]), float(it["min_quantity"] or 0)
            res = reserved.get(it["id"], 0.0)
            low = minimum > 0 and stock < minimum - 1e-9
            if not (low or res > stock):
                continue
            missing = minimum + res - stock - on_order.get(it["id"], 0.0)
            if missing <= 1e-9:
                continue
            p = last.get(it["id"])
            result.append(RestockLine(
                it["id"], it["sku"], it["name"], it["unit"], stock, minimum, res, on_order.get(it["id"], 0.0),
                round(missing, 3), p["supplier"] if p else "", p["client_id"] if p else None,
                float(p["unit_cost"]) if p else 0.0))
        return result

    # ------------------------------------------------------------------
    # Zamowienia
    # ------------------------------------------------------------------

    def create_orders(self, lines: list[dict], note: str = "") -> list[str]:
        """lines: [{"item_id", "quantity", "unit_cost", "supplier", "client_id"}].
        Tworzy po jednym zamowieniu na dostawce. Zwraca numery."""
        if not lines:
            raise SupplierOrderError("Nie wybrano żadnych pozycji.")
        groups: dict[str, dict] = {}
        for line in lines:
            supplier = (line.get("supplier") or "").strip()
            if not supplier:
                raise SupplierOrderError("Każda pozycja musi mieć dostawcę.")
            if line["quantity"] <= 0:
                raise SupplierOrderError("Ilość musi być większa od zera.")
            if line["unit_cost"] < 0:
                raise SupplierOrderError("Cena nie może być ujemna.")
            client_id = line.get("client_id")
            key = f"c{client_id}" if client_id is not None else f"n{supplier.lower()}"   # klient z listy ma pierwszenstwo
            group = groups.setdefault(key, {"supplier": supplier, "client_id": client_id, "lines": []})
            group["lines"].append(line)
        numbers: list[str] = []
        today = date.today()
        prefix = f"ZD/{today.year}/{today.month:02d}/"
        with connect() as connection:
            for group in groups.values():
                last = connection.execute(
                    "SELECT number FROM supplier_orders WHERE number LIKE ? ORDER BY id DESC LIMIT 1",
                    (prefix + "%",)).fetchone()
                number = f"{prefix}{int(last['number'].rsplit('/', 1)[-1]) + 1 if last else 1}"
                cursor = connection.execute(
                    "INSERT INTO supplier_orders (number, supplier, client_id, note) VALUES (?, ?, ?, ?)",
                    (number, group["supplier"], group["client_id"], note.strip()))
                for line in group["lines"]:
                    connection.execute(
                        "INSERT INTO supplier_order_lines (order_id, item_id, quantity, unit_cost) VALUES (?, ?, ?, ?)",
                        (cursor.lastrowid, line["item_id"], line["quantity"], line["unit_cost"]))
                numbers.append(number)
        return numbers

    def list_orders(self) -> list[SupplierOrder]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT o.id, o.number, o.supplier, o.client_id, o.status, o.created_at, o.note,
                       COALESCE(SUM(l.quantity * l.unit_cost), 0) AS total, COUNT(l.id) AS lines_count
                FROM supplier_orders o LEFT JOIN supplier_order_lines l ON l.order_id = o.id
                GROUP BY o.id ORDER BY o.created_at DESC, o.id DESC
                """
            ).fetchall()
        return [SupplierOrder(**dict(r)) for r in rows]

    def list_lines(self, order_id: int) -> list[SupplierOrderLine]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT l.id, l.order_id, l.item_id, i.name AS item_name, i.unit, l.quantity, l.unit_cost
                FROM supplier_order_lines l JOIN items i ON i.id = l.item_id
                WHERE l.order_id = ? ORDER BY l.id
                """, (order_id,)).fetchall()
        return [SupplierOrderLine(**dict(r)) for r in rows]

    def set_status(self, order_id: int, status: str) -> None:
        allowed = {PLACED: {CANCELLED}, CANCELLED: {PLACED}, RECEIVED: set()}
        if status not in (PLACED, CANCELLED):
            raise SupplierOrderError("Niedozwolony status (przyjęcie wykonaj przyciskiem „Przyjmij dostawę”).")
        with connect() as connection:
            row = connection.execute("SELECT status FROM supplier_orders WHERE id = ?", (order_id,)).fetchone()
            if row is None:
                raise SupplierOrderError("Nie znaleziono zamówienia.")
            if status not in allowed.get(row["status"], set()):
                raise SupplierOrderError(f"Nie można zmienić statusu „{row['status']}” na „{status}”.")
            connection.execute("UPDATE supplier_orders SET status = ? WHERE id = ?", (status, order_id))

    def receive_order(self, order_id: int, *, due_days: int = 14, paid_now: bool = False) -> int:
        """Przyjmuje dostawe: kazda pozycja zamowienia staje sie zakupem (stan rosnie,
        powstaje zobowiazanie). Zwraca liczbe zapisanych zakupow."""
        from mini_erp.purchase_service import PurchaseError, PurchaseService
        with connect() as connection:
            order = connection.execute("SELECT * FROM supplier_orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            raise SupplierOrderError("Nie znaleziono zamówienia.")
        if order["status"] != PLACED:
            raise SupplierOrderError(f"Zamówienie ma status „{order['status']}” — nie można przyjąć dostawy.")
        lines = self.list_lines(order_id)
        purchases = PurchaseService()
        try:
            for line in lines:
                purchases.create_purchase(
                    supplier=order["supplier"], item_id=line.item_id, quantity=line.quantity,
                    unit_cost=line.unit_cost, note=f"Zamówienie {order['number']}",
                    client_id=order["client_id"], due_days=due_days, paid_now=paid_now)
        except PurchaseError as exc:
            raise SupplierOrderError(str(exc)) from exc
        with connect() as connection:
            connection.execute("UPDATE supplier_orders SET status = ? WHERE id = ?", (RECEIVED, order_id))
        return len(lines)

    def delete_order(self, order_id: int) -> None:
        with connect() as connection:
            row = connection.execute("SELECT status FROM supplier_orders WHERE id = ?", (order_id,)).fetchone()
            if row is None:
                raise SupplierOrderError("Nie znaleziono zamówienia.")
            if row["status"] == RECEIVED:
                raise SupplierOrderError("Przyjętego zamówienia nie można usunąć — ma zapisane zakupy.")
            connection.execute("DELETE FROM supplier_orders WHERE id = ?", (order_id,))
