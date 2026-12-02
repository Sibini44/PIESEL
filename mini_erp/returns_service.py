from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from mini_erp.database import connect

SERVICE_TYPE = "usluga"
EPS = 0.005
RETURN, CORRECTION = "zwrot", "korekta"
KIND_LABELS = {RETURN: "Zwrot towaru", CORRECTION: "Korekta ceny"}


class ReturnsError(Exception):
    pass


@dataclass
class ReturnableLine:
    """Pozycja faktury z informacja, ile da sie jeszcze zwrocic / skorygowac."""
    sale_id: int
    product_id: int
    sku: str
    name: str
    unit: str
    is_service: bool
    quantity: float
    unit_price: float
    total: float
    returned_qty: float
    credited: float

    @property
    def left_qty(self) -> float:
        return max(0.0, round(self.quantity - self.returned_qty, 6))

    @property
    def left_amount(self) -> float:
        return max(0.0, round(self.total - self.credited, 2))


@dataclass
class CreditNote:
    id: int
    number: str
    invoice_number: str
    client_id: int
    client_name: str
    kind: str
    restock: bool
    reason: str
    created_at: str
    total: float
    lines_count: int


@dataclass
class CreditNoteLine:
    id: int
    note_id: int
    sale_id: int
    product_id: int
    sku: str
    name: str
    unit: str
    quantity: float
    total: float


class ReturnsService:
    """Zwroty towaru i korekty cen do faktur sprzedazy (dokument KOR/RRRR/MM/N).

    Faktura zostaje bez zmian; korekta obniza jej wartosc netto (naleznosc), przychod klienta, a w
    raportach i wycenie liczy sie w dniu wystawienia korekty. Zwrot z przyjeciem na magazyn zwieksza
    stan i cofa koszt wg FIFO; zwrot bez przyjecia (towar zniszczony) cofa tylko przychod."""

    def returnable_lines(self, invoice_number: str) -> list[ReturnableLine]:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT s.id, s.product_id, i.sku, i.name, i.unit, i.item_type, s.quantity, s.unit_price, s.total,
                       COALESCE((SELECT SUM(l.quantity) FROM credit_note_lines l WHERE l.sale_id = s.id), 0) AS rq,
                       COALESCE((SELECT SUM(l.total) FROM credit_note_lines l WHERE l.sale_id = s.id), 0) AS rt
                FROM sales s JOIN items i ON i.id = s.product_id
                WHERE s.invoice_number = ? ORDER BY s.id
                """, (invoice_number,)).fetchall()
        return [ReturnableLine(r["id"], r["product_id"], r["sku"], r["name"], r["unit"],
                               r["item_type"] == SERVICE_TYPE, float(r["quantity"]), float(r["unit_price"]),
                               float(r["total"]), float(r["rq"]), float(r["rt"])) for r in rows]

    def create_note(self, invoice_number: str, kind: str, lines: list[dict], restock: bool = False,
                    reason: str = "") -> tuple[str, float]:
        """lines: [{"sale_id", "quantity", "amount"}] - dla zwrotu wystarczy quantity (kwota = ilosc x cena),
        dla korekty ceny podaj amount (kwota obnizenia). Zwraca (numer korekty, nadplata do zwrotu klientowi)."""
        if kind not in KIND_LABELS:
            raise ReturnsError("Nieznany rodzaj dokumentu.")
        lines = [l for l in lines if (l.get("quantity") or 0) > 0 or (l.get("amount") or 0) > 0]
        if not lines:
            raise ReturnsError("Wpisz ilość (zwrot) lub kwotę (korekta) przynajmniej dla jednej pozycji.")
        with connect() as conn:
            sales = {r["id"]: r for r in conn.execute(
                "SELECT s.*, i.item_type FROM sales s JOIN items i ON i.id = s.product_id "
                "WHERE s.invoice_number = ?", (invoice_number,))}
            if not sales:
                raise ReturnsError("Nie znaleziono faktury.")
            client_id = next(iter(sales.values()))["client_id"]
            prepared = []
            seen = set()
            for l in lines:
                sid = int(l["sale_id"])
                if sid in seen:
                    raise ReturnsError("Ta sama pozycja występuje dwa razy.")
                seen.add(sid)
                sale = sales.get(sid)
                if sale is None:
                    raise ReturnsError("Pozycja nie należy do tej faktury.")
                done_q, done_t = conn.execute(
                    "SELECT COALESCE(SUM(quantity),0), COALESCE(SUM(total),0) FROM credit_note_lines WHERE sale_id = ?",
                    (sid,)).fetchone()
                left_q = round(float(sale["quantity"]) - float(done_q), 6)
                left_t = round(float(sale["total"]) - float(done_t), 2)
                if kind == RETURN:
                    qty = float(l.get("quantity") or 0)
                    if qty > left_q + 1e-9:
                        raise ReturnsError(f"Zwrot przekracza sprzedaną ilość (zostało {left_q:g}).")
                    amount = left_t if abs(qty - left_q) <= 1e-9 else round(qty * float(sale["unit_price"]), 2)
                else:
                    qty = 0.0
                    amount = round(float(l.get("amount") or 0), 2)
                    if amount > left_t + EPS:
                        raise ReturnsError(f"Korekta przekracza wartość pozycji (zostało {left_t:.2f}).")
                if amount <= 0:
                    raise ReturnsError("Kwota korekty musi być większa od zera.")
                prepared.append((sale, qty, min(amount, left_t) if left_t > 0 else amount))
            today = date.today()
            prefix = f"KOR/{today.year}/{today.month:02d}/"
            last = conn.execute("SELECT number FROM credit_notes WHERE number LIKE ? ORDER BY id DESC LIMIT 1",
                                (prefix + "%",)).fetchone()
            number = f"{prefix}{int(last['number'].rsplit('/', 1)[-1]) + 1 if last else 1}"
            do_restock = bool(restock) and kind == RETURN
            cur = conn.execute(
                "INSERT INTO credit_notes (number, invoice_number, client_id, kind, restock, reason) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (number, invoice_number, client_id, kind, 1 if do_restock else 0, reason.strip()))
            note_id, total = cur.lastrowid, 0.0
            for sale, qty, amount in prepared:
                conn.execute("INSERT INTO credit_note_lines (note_id, sale_id, product_id, quantity, total) "
                             "VALUES (?, ?, ?, ?, ?)", (note_id, sale["id"], sale["product_id"], qty, amount))
                total += amount
                if do_restock and sale["item_type"] != SERVICE_TYPE:
                    conn.execute("UPDATE items SET stock_quantity = stock_quantity + ? WHERE id = ?",
                                 (qty, sale["product_id"]))
            conn.execute("UPDATE clients SET revenue = revenue - ? WHERE id = ?", (total, client_id))
            overpaid = self._overpayment(conn, invoice_number)
        return number, overpaid

    @staticmethod
    def _overpayment(conn, invoice_number: str) -> float:
        net = conn.execute(
            "SELECT COALESCE(SUM(total),0) - COALESCE((SELECT SUM(l.total) FROM credit_note_lines l "
            "JOIN credit_notes n ON n.id = l.note_id WHERE n.invoice_number = ?), 0) FROM sales WHERE invoice_number = ?",
            (invoice_number, invoice_number)).fetchone()[0]
        paid = conn.execute("SELECT COALESCE(SUM(amount),0) FROM invoice_payments WHERE invoice_number = ?",
                            (invoice_number,)).fetchone()[0]
        return max(0.0, round(float(paid) - float(net), 2))

    def list_notes(self) -> list[CreditNote]:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT n.id, n.number, n.invoice_number, n.client_id, c.name AS client_name, n.kind, n.restock,
                       n.reason, n.created_at, COALESCE(SUM(l.total), 0) AS total, COUNT(l.id) AS cnt
                FROM credit_notes n JOIN clients c ON c.id = n.client_id
                LEFT JOIN credit_note_lines l ON l.note_id = n.id
                GROUP BY n.id ORDER BY n.id DESC
                """).fetchall()
        return [CreditNote(r["id"], r["number"], r["invoice_number"], r["client_id"], r["client_name"], r["kind"],
                           bool(r["restock"]), r["reason"], r["created_at"], float(r["total"]), r["cnt"])
                for r in rows]

    def list_lines(self, note_id: int) -> list[CreditNoteLine]:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT l.id, l.note_id, l.sale_id, l.product_id, i.sku, i.name, i.unit, l.quantity, l.total
                FROM credit_note_lines l JOIN items i ON i.id = l.product_id WHERE l.note_id = ? ORDER BY l.id
                """, (note_id,)).fetchall()
        return [CreditNoteLine(r["id"], r["note_id"], r["sale_id"], r["product_id"], r["sku"], r["name"], r["unit"],
                               float(r["quantity"]), float(r["total"])) for r in rows]

    def delete_note(self, note_id: int) -> None:
        """Cofa korekte: stan (jesli zwrot byl przyjety), przychod klienta; pozycje znikaja z raportow."""
        with connect() as conn:
            note = conn.execute("SELECT * FROM credit_notes WHERE id = ?", (note_id,)).fetchone()
            if note is None:
                raise ReturnsError("Nie znaleziono korekty.")
            lines = conn.execute(
                "SELECT l.*, i.item_type, i.name, i.stock_quantity FROM credit_note_lines l "
                "JOIN items i ON i.id = l.product_id WHERE l.note_id = ?", (note_id,)).fetchall()
            total = 0.0
            for l in lines:
                total += float(l["total"])
                if note["restock"] and l["item_type"] != SERVICE_TYPE:
                    if float(l["stock_quantity"]) + 1e-9 < float(l["quantity"]):
                        raise ReturnsError(f"Nie można usunąć: towar „{l['name']}” z tego zwrotu został już "
                                           "wydany ze stanu.")
                    conn.execute("UPDATE items SET stock_quantity = stock_quantity - ? WHERE id = ?",
                                 (l["quantity"], l["product_id"]))
            conn.execute("UPDATE clients SET revenue = revenue + ? WHERE id = ?", (total, note["client_id"]))
            conn.execute("DELETE FROM credit_notes WHERE id = ?", (note_id,))

    def notes_for_invoice(self, invoice_number: str) -> int:
        with connect() as conn:
            return conn.execute("SELECT COUNT(*) FROM credit_notes WHERE invoice_number = ?",
                                (invoice_number,)).fetchone()[0]
