from __future__ import annotations

import sqlite3

from mini_erp.database import connect
from mini_erp.stock_locations import main_available
from mini_erp.models import Client, Sale


class SalesError(Exception):
    pass


# Usluga to pozycja magazynowa bez stanu: sprzedaz nie sprawdza ani nie zmienia ilosci.
SERVICE_TYPE = "usluga"


class SalesService:
    def create_client(
        self,
        *,
        name: str,
        tax_id: str = "",
        email: str = "",
        phone: str = "",
        address: str = "",
        revenue: float = 0.0,
        costs: float = 0.0,
    ) -> None:
        if not name.strip():
            raise ValueError("Nazwa klienta jest wymagana.")
        with connect() as connection:
            connection.execute(
                """
                INSERT INTO clients (name, tax_id, email, phone, address, revenue, costs)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (name.strip(), tax_id.strip(), email.strip(), phone.strip(), address.strip(), revenue, costs),
            )

    def update_client(self, client_id: int, **fields: object) -> None:
        """Aktualizuje wybrane pola klienta. Uzywane przez edycje 'na zywo'
        w tabeli (Qt UI) - wywolywane zwykle z jednym polem naraz."""
        if not fields:
            return

        allowed = {"name", "tax_id", "email", "phone", "address", "revenue", "costs"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Nieznane pola: {', '.join(sorted(unknown))}")

        if "name" in fields:
            name = str(fields["name"]).strip()
            if not name:
                raise ValueError("Nazwa klienta jest wymagana.")
            fields["name"] = name

        for text_field in ("tax_id", "email", "phone", "address"):
            if text_field in fields:
                fields[text_field] = str(fields[text_field]).strip()

        for num_field in ("revenue", "costs"):
            if num_field in fields and float(fields[num_field]) < 0:
                raise ValueError(f"Pole '{num_field}' nie moze byc ujemne.")

        # Nazwy kolumn pochodza wylacznie z whitelisty `allowed` powyzej.
        assignments = ", ".join(f"{col} = ?" for col in fields)
        values = [*fields.values(), client_id]

        with connect() as connection:
            cursor = connection.execute(
                f"UPDATE clients SET {assignments} WHERE id = ?",
                values,
            )
            if cursor.rowcount == 0:
                raise SalesError("Nie znaleziono klienta.")

    def delete_client(self, client_id: int) -> None:
        try:
            with connect() as connection:
                connection.execute("DELETE FROM clients WHERE id = ?", (client_id,))
        except sqlite3.IntegrityError as exc:
            raise SalesError(
                "Nie można usunąć klienta, który ma zapisaną sprzedaż lub ceny w cenniku."
            ) from exc

    def list_clients(self) -> list[Client]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT * FROM clients ORDER BY name"
            ).fetchall()
        return [Client(**dict(row)) for row in rows]

    def record_sale(
        self,
        *,
        client_id: int,
        lines: list[dict],
        note: str = "",
        due_days: int = 14,
        paid_now: bool = False,
    ) -> str:
        """Zapisuje sprzedaz z jedna lub wieloma pozycjami na JEDNEJ fakturze
        (wspolny invoice_number). Kazda pozycja to osobny wiersz w tabeli
        sales - nie trzeba bylo zmieniac schematu bazy, bo invoice_number
        i tak jest zwyklym tekstem, wiec kilka wierszy moze go dzielic.

        lines: lista slownikow {"product_id": int, "quantity": float,
        "unit_price": float}. Zwraca wygenerowany numer faktury.

        due_days: termin platnosci w dniach od dzis (0 = platne od razu).
        paid_now: faktura oplacona w dniu wystawienia (zapisuje pelna wplate)."""
        if due_days < 0:
            raise SalesError("Termin płatności nie może być ujemny.")
        if not lines:
            raise SalesError("Faktura musi miec co najmniej jedna pozycje.")
        for line in lines:
            if line["quantity"] <= 0:
                raise SalesError("Ilosc musi byc wieksza od zera.")
            if line["unit_price"] < 0:
                raise SalesError("Cena nie moze byc ujemna.")

        with connect() as connection:
            client = connection.execute(
                "SELECT id FROM clients WHERE id = ?", (client_id,)
            ).fetchone()
            if client is None:
                raise SalesError("Nie znaleziono klienta.")

            # Walidacja stanow PRZED jakimkolwiek zapisem - i to zsumowana
            # per produkt, na wypadek gdyby ten sam produkt pojawil sie na
            # kilku pozycjach tej samej faktury (nie tylko pojedynczo).
            needed_per_product: dict[int, float] = {}
            for line in lines:
                needed_per_product[line["product_id"]] = (
                    needed_per_product.get(line["product_id"], 0.0) + line["quantity"]
                )
            for product_id, needed_qty in needed_per_product.items():
                product = connection.execute(
                    "SELECT stock_quantity, item_type FROM items WHERE id = ?", (product_id,)
                ).fetchone()
                if product is None:
                    raise SalesError(f"Nie znaleziono produktu (id={product_id}).")
                if product["item_type"] == SERVICE_TYPE:
                    continue
                available = main_available(connection, product_id, product["stock_quantity"])
                if available < needed_qty:
                    raise SalesError(
                        f"Za mało towaru na stanie (id={product_id}): potrzeba "
                        f"{needed_qty:.3f}, dostępne {available:.3f} (magazyn główny)."
                    )

            # Numer faktury: FV/RRRR/MM/N (auto-inkrement w obrebie
            # miesiaca, nie calego roku) - WSPOLNY dla wszystkich pozycji
            # tej faktury. LIKE-pattern musi zawierac miesiac, inaczej
            # numeracja liczylaby sie po calym roku jak poprzednio.
            from datetime import date
            today = date.today()
            year, month = today.year, today.month
            last = connection.execute(
                "SELECT invoice_number FROM sales WHERE invoice_number LIKE ? ORDER BY id DESC LIMIT 1",
                (f"FV/{year}/{month:02d}/%",),
            ).fetchone()
            if last:
                next_n = int(last["invoice_number"].rsplit("/", 1)[-1]) + 1
            else:
                next_n = 1
            invoice_number = f"FV/{year}/{month:02d}/{next_n}"

            invoice_total = 0.0
            for line in lines:
                line_total = line["quantity"] * line["unit_price"]
                invoice_total += line_total
                connection.execute(
                    """
                    INSERT INTO sales
                        (invoice_number, client_id, product_id, quantity, unit_price, total, note)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (invoice_number, client_id, line["product_id"], line["quantity"],
                     line["unit_price"], line_total, note.strip()),
                )
                connection.execute(
                    "UPDATE items SET stock_quantity = stock_quantity - ? WHERE id = ? AND item_type != ?",
                    (line["quantity"], line["product_id"], SERVICE_TYPE),
                )

            connection.execute(
                "UPDATE clients SET revenue = revenue + ? WHERE id = ?",
                (invoice_total, client_id),
            )

            # Termin platnosci i (opcjonalnie) wplata w dniu wystawienia
            connection.execute(
                "INSERT INTO invoice_terms (invoice_number, due_date) "
                "VALUES (?, date('now', 'localtime', ?))",
                (invoice_number, f"+{int(due_days)} days"),
            )
            if paid_now and invoice_total > 0:
                connection.execute(
                    "INSERT INTO invoice_payments (invoice_number, amount, note) VALUES (?, ?, ?)",
                    (invoice_number, invoice_total, "Zapłacono przy sprzedaży"),
                )

        return invoice_number

    def delete_sale(self, sale_id: int) -> None:
        with connect() as connection:
            sale = connection.execute(
                "SELECT * FROM sales WHERE id = ?", (sale_id,)
            ).fetchone()
            if sale is None:
                raise SalesError("Nie znaleziono sprzedazy.")
            self._require_no_credit_notes(connection, sale["invoice_number"])
            # przywracamy stan magazynowy i przychod klienta
            connection.execute(
                "UPDATE items SET stock_quantity = stock_quantity + ? WHERE id = ? AND item_type != ?",
                (sale["quantity"], sale["product_id"], SERVICE_TYPE),
            )
            connection.execute(
                "UPDATE clients SET revenue = revenue - ? WHERE id = ?",
                (sale["total"], sale["client_id"]),
            )
            connection.execute("DELETE FROM sales WHERE id = ?", (sale_id,))
            self._cleanup_invoice(connection, sale["invoice_number"])

    def delete_invoice(self, invoice_number: str) -> None:
        """Usuwa cala fakture (wszystkie jej pozycje) w jednej transakcji,
        przywracajac stany magazynowe i przychod klienta."""
        with connect() as connection:
            rows = connection.execute(
                "SELECT * FROM sales WHERE invoice_number = ?", (invoice_number,)
            ).fetchall()
            if not rows:
                raise SalesError("Nie znaleziono faktury.")
            self._require_no_credit_notes(connection, invoice_number)
            for sale in rows:
                connection.execute(
                    "UPDATE items SET stock_quantity = stock_quantity + ? WHERE id = ? AND item_type != ?",
                    (sale["quantity"], sale["product_id"], SERVICE_TYPE),
                )
                connection.execute(
                    "UPDATE clients SET revenue = revenue - ? WHERE id = ?",
                    (sale["total"], sale["client_id"]),
                )
            connection.execute(
                "DELETE FROM sales WHERE invoice_number = ?", (invoice_number,)
            )
            self._cleanup_invoice(connection, invoice_number)

    @staticmethod
    def _require_no_credit_notes(connection, invoice_number: str) -> None:
        if connection.execute("SELECT 1 FROM credit_notes WHERE invoice_number = ? LIMIT 1",
                              (invoice_number,)).fetchone():
            raise SalesError("Do tej faktury wystawiono zwrot/korektę (KOR). Najpierw usuń korekty w zakładce Korekty.")

    @staticmethod
    def _cleanup_invoice(connection, invoice_number: str) -> None:
        """Gdy z faktury nie zostala zadna pozycja - usuwa jej termin i wplaty."""
        left = connection.execute(
            "SELECT 1 FROM sales WHERE invoice_number = ? LIMIT 1", (invoice_number,)
        ).fetchone()
        if left is None:
            connection.execute("DELETE FROM invoice_terms WHERE invoice_number = ?", (invoice_number,))
            connection.execute("DELETE FROM invoice_payments WHERE invoice_number = ?", (invoice_number,))

    def list_sales(self) -> list[Sale]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    s.id,
                    s.invoice_number,
                    s.client_id,
                    c.name AS client_name,
                    s.product_id,
                    i.name  AS product_name,
                    s.quantity,
                    s.unit_price,
                    s.total,
                    s.note,
                    s.created_at
                FROM sales s
                JOIN clients c ON c.id = s.client_id
                JOIN items   i ON i.id = s.product_id
                ORDER BY s.created_at DESC, s.id DESC
                """
            ).fetchall()
        return [Sale(**dict(row)) for row in rows]

    def totals(self) -> tuple[float, float, int]:
        """Zwraca (suma_przychodow_ze_sprzedazy, suma_kosztow_klientow, liczba_sprzedazy)."""
        with connect() as connection:
            revenue = connection.execute("SELECT COALESCE(SUM(total), 0) FROM sales_net").fetchone()[0]
            costs = connection.execute("SELECT COALESCE(SUM(costs), 0) FROM clients").fetchone()[0]
            count = connection.execute("SELECT COUNT(*) FROM sales").fetchone()[0]
        return float(revenue), float(costs), int(count)
