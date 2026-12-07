from __future__ import annotations

from mini_erp.database import connect
from mini_erp.models import Purchase


class PurchaseError(Exception):
    pass


# Usluga to pozycja magazynowa bez stanu: zakup tylko ksieguje koszt.
SERVICE_TYPE = "usluga"


class PurchaseService:
    def create_purchase(
        self,
        *,
        supplier: str,
        item_id: int,
        quantity: float,
        unit_cost: float,
        note: str,
        client_id: int | None = None,
        due_days: int = 14,
        paid_now: bool = False,
    ) -> int:
        """Zapisuje zakup i zwraca jego id. due_days: termin platnosci dla dostawcy
        (dni od dzis); paid_now: zakup oplacony od razu (pelna platnosc)."""
        if due_days < 0:
            raise PurchaseError("Termin płatności nie może być ujemny.")
        if quantity <= 0:
            raise PurchaseError("Ilosc zakupu musi byc wieksza od zera.")
        if unit_cost < 0:
            raise PurchaseError("Koszt jednostkowy nie moze byc ujemny.")

        with connect() as connection:
            item = connection.execute(
                "SELECT id FROM items WHERE id = ?", (item_id,)
            ).fetchone()
            if item is None:
                raise PurchaseError("Wybierz poprawny material lub produkt.")

            if client_id is not None:
                client = connection.execute(
                    "SELECT id FROM clients WHERE id = ?", (client_id,)
                ).fetchone()
                if client is None:
                    raise PurchaseError("Wybrany klient/dostawca nie istnieje.")

            total = round(quantity * unit_cost + 1e-9, 2)   # wartosc w groszach, jak na fakturze zakupu

            cursor = connection.execute(
                """
                INSERT INTO purchases (supplier, item_id, quantity, unit_cost, total, note, client_id)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (supplier.strip(), item_id, quantity, unit_cost, total, note.strip(), client_id),
            )
            purchase_id = cursor.lastrowid
            connection.execute(
                "INSERT INTO purchase_terms (purchase_id, due_date) VALUES (?, date('now', 'localtime', ?))",
                (purchase_id, f"+{int(due_days)} days"),
            )
            if paid_now and total > 0:
                connection.execute(
                    "INSERT INTO purchase_payments (purchase_id, amount, note) VALUES (?, ?, ?)",
                    (purchase_id, total, "Zapłacono przy zakupie"),
                )
            connection.execute(
                "UPDATE items SET stock_quantity = stock_quantity + ? WHERE id = ? AND item_type != ?",
                (quantity, item_id, SERVICE_TYPE),
            )
            # Zakup powiazany z klientem -> dolicz koszt do jego karty
            if client_id is not None:
                connection.execute(
                    "UPDATE clients SET costs = costs + ? WHERE id = ?",
                    (total, client_id),
                )
        return purchase_id

    def list_purchases(self) -> list[Purchase]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    p.id,
                    p.supplier,
                    p.item_id,
                    i.name  AS item_name,
                    p.quantity,
                    p.unit_cost,
                    p.total,
                    p.note,
                    p.created_at,
                    p.client_id
                FROM purchases p
                JOIN items i ON i.id = p.item_id
                ORDER BY p.created_at DESC, p.id DESC
                """
            ).fetchall()
        return [Purchase(**dict(row)) for row in rows]

    def total_cost(self) -> float:
        with connect() as connection:
            row = connection.execute(
                "SELECT COALESCE(SUM(total), 0) AS total FROM purchases"
            ).fetchone()
        return float(row["total"])

    def delete_purchase(self, purchase_id: int) -> None:
        with connect() as connection:
            purchase = connection.execute(
                "SELECT * FROM purchases WHERE id = ?", (purchase_id,)
            ).fetchone()
            if purchase is None:
                return
            item = connection.execute(
                "SELECT stock_quantity, unit, item_type FROM items WHERE id = ?",
                (purchase["item_id"],),
            ).fetchone()
            if item is None:
                raise PurchaseError(
                    "Nie mozna cofnac zakupu, bo pozycja magazynowa juz nie istnieje."
                )
            if item["item_type"] != SERVICE_TYPE:
                if item["stock_quantity"] < purchase["quantity"]:
                    raise PurchaseError(
                        f"Nie mozna usunac zakupu, bo na magazynie jest tylko "
                        f"{item['stock_quantity']:.3f} {item['unit']}."
                    )
                connection.execute(
                    "UPDATE items SET stock_quantity = stock_quantity - ? WHERE id = ?",
                    (purchase["quantity"], purchase["item_id"]),
                )
            # Cofnij koszt z karty klienta jesli byl powiazany
            if purchase["client_id"] is not None:
                connection.execute(
                    "UPDATE clients SET costs = MAX(0, costs - ?) WHERE id = ?",
                    (purchase["total"], purchase["client_id"]),
                )
            connection.execute("DELETE FROM purchases WHERE id = ?", (purchase_id,))
            connection.execute("DELETE FROM purchase_terms WHERE purchase_id = ?", (purchase_id,))
            connection.execute("DELETE FROM purchase_payments WHERE purchase_id = ?", (purchase_id,))
