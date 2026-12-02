from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from mini_erp.database import connect

SERVICE_TYPE = "usluga"
EPS = 1e-9

OPEN, APPROVED, CANCELLED = "otwarta", "zatwierdzona", "anulowana"


class StockCountError(Exception):
    pass


@dataclass
class StockCount:
    id: int
    number: str
    status: str
    created_at: str
    approved_at: str
    note: str
    lines_count: int
    counted_count: int
    diff_lines: int          # pozycje policzone z roznica
    diff_value: float        # wartosc roznic (+ nadwyzka / - niedobor), wg ceny z chwili spisu


@dataclass
class StockCountLine:
    id: int
    count_id: int
    item_id: int
    sku: str
    name: str
    unit: str
    system_qty: float
    counted_qty: float | None
    unit_value: float        # srednia cena zakupu z chwili utworzenia spisu (0 gdy brak zakupow)
    item_type: str = ""

    @property
    def diff(self) -> float | None:
        return None if self.counted_qty is None else round(self.counted_qty - self.system_qty, 6)

    @property
    def diff_value(self) -> float | None:
        return None if self.diff is None else self.diff * self.unit_value


class StockCountService:
    """Inwentaryzacja (spis z natury): spis zapisuje migawke stanow, uzytkownik wpisuje policzone
    ilosci, a zatwierdzenie koryguje magazyn o roznice. Korekta jest wzgledna (policzono - stan
    ze spisu), wiec ruchy magazynowe zrobione w trakcie liczenia nie sa nadpisywane."""

    def create_count(self, note: str = "") -> int:
        today = date.today()
        prefix = f"INW/{today.year}/{today.month:02d}/"
        with connect() as conn:
            items = conn.execute(
                "SELECT id, stock_quantity FROM items WHERE item_type != ? ORDER BY name", (SERVICE_TYPE,)
            ).fetchall()
            if not items:
                raise StockCountError("Brak pozycji magazynowych do spisania.")
            avg = {r["item_id"]: float(r["cost"]) / float(r["qty"]) for r in conn.execute(
                "SELECT item_id, SUM(total) AS cost, SUM(quantity) AS qty FROM purchases GROUP BY item_id"
            ) if r["qty"]}
            last = conn.execute(
                "SELECT number FROM stock_counts WHERE number LIKE ? ORDER BY id DESC LIMIT 1", (prefix + "%",)
            ).fetchone()
            number = f"{prefix}{int(last['number'].rsplit('/', 1)[-1]) + 1 if last else 1}"
            cur = conn.execute("INSERT INTO stock_counts (number, note) VALUES (?, ?)", (number, note.strip()))
            count_id = cur.lastrowid
            conn.executemany(
                "INSERT INTO stock_count_lines (count_id, item_id, system_qty, unit_value) VALUES (?, ?, ?, ?)",
                [(count_id, r["id"], float(r["stock_quantity"]), avg.get(r["id"], 0.0)) for r in items])
        return count_id

    def list_counts(self) -> list[StockCount]:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT c.id, c.number, c.status, c.created_at, c.approved_at, c.note,
                       COUNT(l.id) AS lines_count,
                       COALESCE(SUM(CASE WHEN l.counted_qty IS NOT NULL THEN 1 ELSE 0 END), 0) AS counted_count,
                       COALESCE(SUM(CASE WHEN l.counted_qty IS NOT NULL AND ABS(l.counted_qty - l.system_qty) > 1e-9
                                         THEN 1 ELSE 0 END), 0) AS diff_lines,
                       COALESCE(SUM(CASE WHEN l.counted_qty IS NOT NULL
                                         THEN (l.counted_qty - l.system_qty) * l.unit_value ELSE 0 END), 0) AS diff_value
                FROM stock_counts c LEFT JOIN stock_count_lines l ON l.count_id = c.id
                GROUP BY c.id ORDER BY c.id DESC
                """).fetchall()
        return [StockCount(r["id"], r["number"], r["status"], r["created_at"], r["approved_at"], r["note"],
                           r["lines_count"], r["counted_count"], r["diff_lines"], float(r["diff_value"])) for r in rows]

    def list_lines(self, count_id: int) -> list[StockCountLine]:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT l.id, l.count_id, l.item_id, i.sku, i.name, i.unit, l.system_qty, l.counted_qty, l.unit_value, i.item_type
                FROM stock_count_lines l JOIN items i ON i.id = l.item_id
                WHERE l.count_id = ? ORDER BY i.name
                """, (count_id,)).fetchall()
        return [StockCountLine(r["id"], r["count_id"], r["item_id"], r["sku"], r["name"], r["unit"],
                               float(r["system_qty"]), None if r["counted_qty"] is None else float(r["counted_qty"]),
                               float(r["unit_value"]), r["item_type"]) for r in rows]

    def set_counted(self, line_id: int, quantity: float | None) -> None:
        """quantity=None czyści wpis (pozycja niepoliczona - zatwierdzenie jej nie rusza)."""
        if quantity is not None and quantity < 0:
            raise StockCountError("Policzona ilość nie może być ujemna.")
        with connect() as conn:
            row = conn.execute(
                "SELECT c.status FROM stock_count_lines l JOIN stock_counts c ON c.id = l.count_id WHERE l.id = ?",
                (line_id,)).fetchone()
            if row is None:
                raise StockCountError("Nie znaleziono pozycji spisu.")
            if row["status"] != OPEN:
                raise StockCountError("Spis jest zamknięty — nie można zmieniać ilości.")
            conn.execute("UPDATE stock_count_lines SET counted_qty = ? WHERE id = ?", (quantity, line_id))

    def fill_uncounted_with_system(self, count_id: int) -> int:
        """Pozycje niepoliczone = zgodne ze stanem (policzono tyle, ile w systemie). Zwraca liczbe pozycji."""
        with connect() as conn:
            self._require_open(conn, count_id)
            cur = conn.execute(
                "UPDATE stock_count_lines SET counted_qty = system_qty WHERE count_id = ? AND counted_qty IS NULL",
                (count_id,))
            return cur.rowcount

    def approve(self, count_id: int) -> int:
        """Koryguje stany o roznice i zamyka spis. Zwraca liczbe skorygowanych pozycji."""
        with connect() as conn:
            self._require_open(conn, count_id)
            lines = conn.execute(
                "SELECT l.item_id, l.system_qty, l.counted_qty, i.stock_quantity, i.name FROM stock_count_lines l "
                "JOIN items i ON i.id = l.item_id WHERE l.count_id = ? AND l.counted_qty IS NOT NULL",
                (count_id,)).fetchall()
            if not lines:
                raise StockCountError("Nie wpisano żadnej policzonej ilości.")
            changed = 0
            for r in lines:
                delta = float(r["counted_qty"]) - float(r["system_qty"])
                if abs(delta) <= EPS:
                    continue
                new_stock = float(r["stock_quantity"]) + delta
                if new_stock < -EPS:
                    raise StockCountError(
                        f"„{r['name']}”: po korekcie stan byłby ujemny ({new_stock:.3f}) — w trakcie liczenia "
                        "wydano więcej towaru, niż policzono. Popraw policzoną ilość.")
                conn.execute("UPDATE items SET stock_quantity = ? WHERE id = ?", (max(new_stock, 0.0), r["item_id"]))
                changed += 1
            conn.execute("UPDATE stock_counts SET status = ?, approved_at = datetime('now', 'localtime') WHERE id = ?",
                         (APPROVED, count_id))
        return changed

    def cancel(self, count_id: int) -> None:
        with connect() as conn:
            self._require_open(conn, count_id)
            conn.execute("UPDATE stock_counts SET status = ? WHERE id = ?", (CANCELLED, count_id))

    def delete(self, count_id: int) -> None:
        with connect() as conn:
            row = conn.execute("SELECT status FROM stock_counts WHERE id = ?", (count_id,)).fetchone()
            if row is None:
                raise StockCountError("Nie znaleziono spisu.")
            if row["status"] == APPROVED:
                raise StockCountError("Zatwierdzonego spisu nie można usunąć — to dokument korekty stanów.")
            conn.execute("DELETE FROM stock_counts WHERE id = ?", (count_id,))

    @staticmethod
    def _require_open(conn, count_id: int) -> None:
        row = conn.execute("SELECT status FROM stock_counts WHERE id = ?", (count_id,)).fetchone()
        if row is None:
            raise StockCountError("Nie znaleziono spisu.")
        if row["status"] != OPEN:
            raise StockCountError("Ten spis jest już zamknięty.")
