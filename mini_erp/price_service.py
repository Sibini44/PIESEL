from __future__ import annotations

from mini_erp.database import connect
from mini_erp.models import Price


class PriceError(Exception):
    pass


class PriceService:
    """Cennik produktow z obslugas cen ogolnych i klientowskich.

    Priorytet przy pobieraniu ceny:
    1. Cena indywidualna dla konkretnego klienta i produktu
    2. Cena ogolna dla produktu (client_id IS NULL)
    3. None — brak ceny w cenniku
    """

    # ------------------------------------------------------------------
    # Odczyt
    # ------------------------------------------------------------------

    def get_price(self, product_id: int,
                  client_id: int | None = None) -> float | None:
        """Najlepsza dostepna cena dla produktu (+ opcjonalnie klienta)."""
        with connect() as conn:
            if client_id is not None:
                row = conn.execute(
                    "SELECT unit_price FROM prices "
                    "WHERE product_id=? AND client_id=?",
                    (product_id, client_id),
                ).fetchone()
                if row:
                    return float(row["unit_price"])
            row = conn.execute(
                "SELECT unit_price FROM prices "
                "WHERE product_id=? AND client_id IS NULL",
                (product_id,),
            ).fetchone()
            return float(row["unit_price"]) if row else None

    def list_prices(self) -> list[Price]:
        with connect() as conn:
            rows = conn.execute("""
                SELECT
                    p.id, p.product_id, i.name AS product_name,
                    p.client_id,
                    COALESCE(c.name, '— ogolny —') AS client_name,
                    p.unit_price, p.valid_from
                FROM prices p
                JOIN items i ON i.id = p.product_id
                LEFT JOIN clients c ON c.id = p.client_id
                ORDER BY i.name, c.name NULLS FIRST
            """).fetchall()
        return [Price(**dict(r)) for r in rows]

    # ------------------------------------------------------------------
    # Zapis / usuniecie
    # ------------------------------------------------------------------

    def set_price(self, product_id: int, unit_price: float,
                  client_id: int | None = None) -> None:
        """Ustawia cene (upsert). client_id=None => cena ogolna."""
        if unit_price < 0:
            raise PriceError("Cena nie moze byc ujemna.")
        with connect() as conn:
            if not conn.execute(
                "SELECT id FROM items WHERE id=?", (product_id,)
            ).fetchone():
                raise PriceError("Nie znaleziono produktu.")
            if client_id is not None and not conn.execute(
                "SELECT id FROM clients WHERE id=?", (client_id,)
            ).fetchone():
                raise PriceError("Nie znaleziono klienta.")

            # SQLite ON CONFLICT dziala przez UNIQUE(product_id, client_id).
            # NULL != NULL w SQL, wiec dwa wiersze z client_id=NULL i tym
            # samym product_id naruszylyby constraint tylko jesli dodamy
            # osobny warunek — zamiast tego robimy reczny upsert.
            existing = conn.execute(
                "SELECT id FROM prices WHERE product_id=? AND "
                + ("client_id=?" if client_id is not None else "client_id IS NULL"),
                (product_id, client_id) if client_id is not None else (product_id,),
            ).fetchone()

            if existing:
                conn.execute(
                    "UPDATE prices SET unit_price=?, valid_from=date('now','localtime') "
                    "WHERE id=?",
                    (unit_price, existing["id"]),
                )
            else:
                conn.execute(
                    "INSERT INTO prices (product_id, client_id, unit_price) "
                    "VALUES (?, ?, ?)",
                    (product_id, client_id, unit_price),
                )

    def delete_price(self, price_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM prices WHERE id=?", (price_id,))
