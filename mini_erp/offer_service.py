"""Oferty / wyceny dla klientow: cennik -> oferta (PDF) -> zamowienie klienta.

Serwis jest samodzielny: tabele tworzy sam (CREATE TABLE IF NOT EXISTS), bez nowej migracji.
Oferta nie rezerwuje towaru i nie zmienia stanow. Dopiero 'Zamien na zamowienie' tworzy zwykle
zamowienie klienta (CustomerOrderService), ktore dalej idzie standardowa sciezka (rezerwacja -> faktura)."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, timedelta

from mini_erp.customer_order_service import CustomerOrderService, OrderError
from mini_erp.database import connect

DRAFT, SENT, ACCEPTED, REJECTED = "szkic", "wysłana", "zaakceptowana", "odrzucona"
STATUSES = (DRAFT, SENT, ACCEPTED, REJECTED)
DEFAULT_VALID_DAYS = 14

SCHEMA = """
CREATE TABLE IF NOT EXISTS offers (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    number       TEXT NOT NULL UNIQUE,
    client_id    INTEGER NOT NULL REFERENCES clients(id),
    created_at   TEXT NOT NULL DEFAULT (date('now','localtime')),
    valid_until  TEXT NOT NULL DEFAULT '',
    status       TEXT NOT NULL DEFAULT 'szkic' CHECK (status IN ('szkic','wysłana','zaakceptowana','odrzucona')),
    note         TEXT NOT NULL DEFAULT '',
    order_number TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS offer_lines (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    offer_id     INTEGER NOT NULL REFERENCES offers(id) ON DELETE CASCADE,
    product_id   INTEGER NOT NULL REFERENCES items(id),
    quantity     REAL NOT NULL CHECK (quantity > 0),
    unit_price   REAL NOT NULL CHECK (unit_price >= 0),
    discount_pct REAL NOT NULL DEFAULT 0 CHECK (discount_pct >= 0 AND discount_pct < 100)
);
"""


class OfferError(Exception):
    pass


@dataclass
class OfferLine:
    product_id: int
    product_name: str = ""
    sku: str = ""
    unit: str = "szt."
    quantity: float = 1.0
    unit_price: float = 0.0
    discount_pct: float = 0.0

    @property
    def net_price(self) -> float:
        return self.unit_price * (1 - self.discount_pct / 100)

    @property
    def total(self) -> float:
        return round(self.quantity * self.net_price, 2)


@dataclass
class Offer:
    id: int
    number: str
    client_id: int
    client_name: str
    created_at: str
    valid_until: str
    status: str
    note: str
    order_number: str
    total: float = 0.0
    lines_count: int = 0

    @property
    def is_expired(self) -> bool:
        return bool(self.valid_until) and self.status in (DRAFT, SENT) and self.valid_until < date.today().isoformat()

    @property
    def status_label(self) -> str:
        return self.status + (" · wygasła" if self.is_expired else "")


@dataclass
class ProductRef:
    id: int
    name: str
    sku: str
    unit: str
    stock: float


class OfferService:
    def __init__(self) -> None:
        self._ready = False

    def _conn(self):
        conn = connect()
        if not self._ready:
            conn.executescript(SCHEMA)
            conn.commit()
            self._ready = True
        return conn

    # ----- slowniki

    def list_clients(self) -> list[tuple[int, str]]:
        with self._conn() as conn:
            return [(r["id"], r["name"]) for r in conn.execute("SELECT id, name FROM clients ORDER BY name COLLATE NOCASE")]

    def list_products(self) -> list[ProductRef]:
        with self._conn() as conn:
            return [ProductRef(r["id"], r["name"], r["sku"], r["unit"], float(r["stock_quantity"])) for r in conn.execute(
                "SELECT id, name, sku, unit, stock_quantity FROM items WHERE item_type IN ('produkt', 'material') "
                "ORDER BY name COLLATE NOCASE")]

    def price_for(self, product_id: int, client_id: int | None) -> tuple[float | None, str]:
        """Cena z cennika: indywidualna klienta, a gdy brak - ogolna. Zwraca (cena, zrodlo)."""
        with self._conn() as conn:
            if client_id:
                r = conn.execute("SELECT unit_price FROM prices WHERE product_id=? AND client_id=?", (product_id, client_id)).fetchone()
                if r:
                    return float(r["unit_price"]), "cena klienta"
            r = conn.execute("SELECT unit_price FROM prices WHERE product_id=? AND client_id IS NULL", (product_id,)).fetchone()
            if r:
                return float(r["unit_price"]), "cena ogólna"
        return None, "brak w cenniku"

    # ----- oferty

    def _validate(self, lines: list[OfferLine], valid_until: str) -> None:
        if not lines:
            raise OfferError("Oferta musi mieć co najmniej jedną pozycję.")
        for l in lines:
            if l.quantity <= 0:
                raise OfferError("Ilość musi być większa od zera.")
            if l.unit_price < 0:
                raise OfferError("Cena nie może być ujemna.")
            if not 0 <= l.discount_pct < 100:
                raise OfferError("Rabat musi być w zakresie 0–99%.")
        if valid_until:
            try:
                date.fromisoformat(valid_until)
            except ValueError:
                raise OfferError("Niepoprawna data ważności.") from None

    def create_offer(self, *, client_id: int, lines: list[OfferLine], valid_until: str = "", note: str = "") -> str:
        self._validate(lines, valid_until)
        if not valid_until:
            valid_until = (date.today() + timedelta(days=DEFAULT_VALID_DAYS)).isoformat()
        with self._conn() as conn:
            if conn.execute("SELECT 1 FROM clients WHERE id=?", (client_id,)).fetchone() is None:
                raise OfferError("Nie znaleziono klienta.")
            today = date.today()
            prefix = f"OF/{today.year}/{today.month:02d}/"
            last = conn.execute("SELECT number FROM offers WHERE number LIKE ? ORDER BY id DESC LIMIT 1", (prefix + "%",)).fetchone()
            number = f"{prefix}{int(last['number'].rsplit('/', 1)[-1]) + 1 if last else 1}"
            cur = conn.execute("INSERT INTO offers (number, client_id, valid_until, note) VALUES (?,?,?,?)",
                               (number, client_id, valid_until, note.strip()))
            self._write_lines(conn, cur.lastrowid, lines)
        return number

    @staticmethod
    def _write_lines(conn, offer_id: int, lines: list[OfferLine]) -> None:
        conn.execute("DELETE FROM offer_lines WHERE offer_id = ?", (offer_id,))
        for l in lines:
            conn.execute("INSERT INTO offer_lines (offer_id, product_id, quantity, unit_price, discount_pct) VALUES (?,?,?,?,?)",
                         (offer_id, l.product_id, l.quantity, l.unit_price, l.discount_pct))

    def update_offer(self, offer_id: int, *, client_id: int, lines: list[OfferLine], valid_until: str, note: str) -> None:
        self._validate(lines, valid_until)
        with self._conn() as conn:
            row = conn.execute("SELECT status FROM offers WHERE id=?", (offer_id,)).fetchone()
            if row is None:
                raise OfferError("Nie znaleziono oferty.")
            if row["status"] == ACCEPTED:
                raise OfferError("Zaakceptowanej oferty (zamienionej na zamówienie) nie można edytować.")
            conn.execute("UPDATE offers SET client_id=?, valid_until=?, note=? WHERE id=?",
                         (client_id, valid_until, note.strip(), offer_id))
            self._write_lines(conn, offer_id, lines)

    def list_offers(self) -> list[Offer]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT o.*, c.name AS client_name, COALESCE(SUM(l.quantity*l.unit_price*(1-l.discount_pct/100.0)),0) AS total, "
                "COUNT(l.id) AS lines_count FROM offers o JOIN clients c ON c.id=o.client_id "
                "LEFT JOIN offer_lines l ON l.offer_id=o.id GROUP BY o.id ORDER BY o.created_at DESC, o.id DESC").fetchall()
        return [Offer(r["id"], r["number"], r["client_id"], r["client_name"], r["created_at"], r["valid_until"], r["status"],
                      r["note"], r["order_number"], round(float(r["total"]), 2), r["lines_count"]) for r in rows]

    def list_lines(self, offer_id: int) -> list[OfferLine]:
        with self._conn() as conn:
            return [OfferLine(r["product_id"], r["name"], r["sku"], r["unit"], float(r["quantity"]), float(r["unit_price"]),
                              float(r["discount_pct"])) for r in conn.execute(
                "SELECT l.*, i.name, i.sku, i.unit FROM offer_lines l JOIN items i ON i.id=l.product_id "
                "WHERE l.offer_id=? ORDER BY l.id", (offer_id,))]

    def client_info(self, client_id: int) -> dict:
        with self._conn() as conn:
            r = conn.execute("SELECT name, tax_id, email, phone, address FROM clients WHERE id=?", (client_id,)).fetchone()
        return dict(r) if r else {}

    def set_status(self, offer_id: int, status: str) -> None:
        if status not in (DRAFT, SENT, REJECTED):
            raise OfferError("Status „zaakceptowana” ustawia się przez zamianę na zamówienie.")
        with self._conn() as conn:
            row = conn.execute("SELECT status FROM offers WHERE id=?", (offer_id,)).fetchone()
            if row is None:
                raise OfferError("Nie znaleziono oferty.")
            if row["status"] == ACCEPTED:
                raise OfferError("Oferta jest już zamieniona na zamówienie.")
            conn.execute("UPDATE offers SET status=? WHERE id=?", (status, offer_id))

    def duplicate(self, offer_id: int) -> str:
        offers = {o.id: o for o in self.list_offers()}
        o = offers.get(offer_id)
        if o is None:
            raise OfferError("Nie znaleziono oferty.")
        return self.create_offer(client_id=o.client_id, lines=self.list_lines(offer_id), note=o.note)

    def delete_undoable(self, offer_id: int):
        """Usuwa oferte i zwraca migawke do cofniecia (Snapshot.restore())."""
        from mini_erp.undo_helper import Snapshot
        snap = Snapshot.take(self._conn, [("offers", "id=?", (offer_id,)), ("offer_lines", "offer_id=?", (offer_id,))])
        self.delete(offer_id)
        return snap

    def delete(self, offer_id: int) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM offers WHERE id=?", (offer_id,))

    def convert_to_order(self, offer_id: int, order_service: CustomerOrderService | None = None) -> str:
        """Tworzy zamowienie klienta z oferty (te same pozycje, ceny po rabacie). Zwraca numer zamowienia."""
        offer = next((o for o in self.list_offers() if o.id == offer_id), None)
        if offer is None:
            raise OfferError("Nie znaleziono oferty.")
        if offer.status == ACCEPTED:
            raise OfferError(f"Oferta jest już zamieniona na zamówienie {offer.order_number}.")
        if offer.status == REJECTED:
            raise OfferError("Oferta została odrzucona — przywróć ją do szkicu, jeśli klient jednak chce zamówić.")
        lines = [{"product_id": l.product_id, "quantity": l.quantity, "unit_price": round(l.net_price, 2)}
                 for l in self.list_lines(offer_id)]
        svc = order_service or CustomerOrderService()
        try:
            number = svc.create_order(client_id=offer.client_id, lines=lines, note=f"Z oferty {offer.number}. {offer.note}".strip())
        except OrderError as exc:
            raise OfferError(str(exc)) from exc
        with self._conn() as conn:
            conn.execute("UPDATE offers SET status=?, order_number=? WHERE id=?", (ACCEPTED, number, offer_id))
        return number

    # ----- alerty

    def expiring(self, days: int = 3) -> list[Offer]:
        """Wyslane oferty, ktore wygasaja w ciagu `days` dni (albo juz wygasly) - warto zapytac klienta."""
        limit = (date.today() + timedelta(days=days)).isoformat()
        return [o for o in self.list_offers() if o.status == SENT and o.valid_until and o.valid_until <= limit]
