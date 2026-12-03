from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from mini_erp.costing_service import CostingService
from mini_erp.database import connect
from mini_erp.stock_locations import other_warehouse_qty

SERVICE_TYPE = "usluga"
MM, RW = "MM", "RW"
RW_REASONS = ["Zużycie własne", "Strata / uszkodzenie", "Przeterminowanie", "Próbki / darowizna", "Inny powód"]
EPS = 1e-9


class WarehouseError(Exception):
    pass


@dataclass
class Warehouse:
    id: int
    name: str
    is_main: bool
    note: str
    positions: int = 0       # ile pozycji ma tu stan > 0


@dataclass
class StockRow:
    item_id: int
    sku: str
    name: str
    unit: str
    total: float
    qty: dict[int, float] = field(default_factory=dict)        # {warehouse_id: ilosc}
    location: dict[int, str] = field(default_factory=dict)     # {warehouse_id: lokalizacja}


@dataclass
class StockDoc:
    id: int
    number: str
    doc_type: str
    warehouse: str
    to_warehouse: str
    reason: str
    note: str
    created_at: str
    lines_count: int
    total_qty: float
    cost: float | None       # koszt FIFO rozchodu (RW; dla WZ liczony z kosztu sprzedazy w oknie)


@dataclass
class StockDocLine:
    id: int
    document_id: int
    item_id: int
    sku: str
    name: str
    unit: str
    quantity: float
    cost: float | None = None


class WarehouseService:
    """Wiele magazynow. Stan laczny pozycji (items.stock_quantity) zostaje zrodlem prawdy dla sprzedazy, produkcji i
    kosztow; magazyn glowny = stan laczny minus stany pozostalych magazynow. Przesuniecie MM zmienia tylko
    podzial, rozchod RW zmniejsza stan laczny (i koszt FIFO liczy sie w CostingService)."""

    # ------------------------------------------------------------ magazyny

    def main_id(self, conn=None) -> int:
        def run(c):
            return c.execute("SELECT id FROM warehouses WHERE is_main = 1").fetchone()["id"]
        if conn is not None:
            return run(conn)
        with connect() as c:
            return run(c)

    def list_warehouses(self) -> list[Warehouse]:
        with connect() as conn:
            rows = conn.execute("SELECT * FROM warehouses ORDER BY is_main DESC, name").fetchall()
            result = []
            for r in rows:
                if r["is_main"]:
                    n = conn.execute(
                        "SELECT COUNT(*) FROM items i WHERE i.item_type != ? AND "
                        "i.stock_quantity - COALESCE((SELECT SUM(sl.quantity) FROM stock_locations sl "
                        "JOIN warehouses w ON w.id = sl.warehouse_id WHERE sl.item_id = i.id AND w.is_main = 0), 0) > 0",
                        (SERVICE_TYPE,)).fetchone()[0]
                else:
                    n = conn.execute("SELECT COUNT(*) FROM stock_locations WHERE warehouse_id = ? AND quantity > 0",
                                     (r["id"],)).fetchone()[0]
                result.append(Warehouse(r["id"], r["name"], bool(r["is_main"]), r["note"], n))
        return result

    def create_warehouse(self, name: str, note: str = "") -> int:
        name = (name or "").strip()
        if not name:
            raise WarehouseError("Podaj nazwę magazynu.")
        with connect() as conn:
            if conn.execute("SELECT 1 FROM warehouses WHERE lower(name) = lower(?)", (name,)).fetchone():
                raise WarehouseError("Magazyn o takiej nazwie już istnieje.")
            return conn.execute("INSERT INTO warehouses (name, note) VALUES (?, ?)", (name, note.strip())).lastrowid

    def rename_warehouse(self, warehouse_id: int, name: str) -> None:
        name = (name or "").strip()
        if not name:
            raise WarehouseError("Podaj nazwę magazynu.")
        with connect() as conn:
            if conn.execute("SELECT 1 FROM warehouses WHERE lower(name) = lower(?) AND id != ?",
                            (name, warehouse_id)).fetchone():
                raise WarehouseError("Magazyn o takiej nazwie już istnieje.")
            conn.execute("UPDATE warehouses SET name = ? WHERE id = ?", (name, warehouse_id))

    def delete_warehouse(self, warehouse_id: int) -> None:
        with connect() as conn:
            row = conn.execute("SELECT * FROM warehouses WHERE id = ?", (warehouse_id,)).fetchone()
            if row is None:
                raise WarehouseError("Nie znaleziono magazynu.")
            if row["is_main"]:
                raise WarehouseError("Magazynu głównego nie można usunąć.")
            if conn.execute("SELECT 1 FROM stock_locations WHERE warehouse_id = ? AND quantity > 0",
                            (warehouse_id,)).fetchone():
                raise WarehouseError("W magazynie są jeszcze towary — przesuń je (MM) do innego magazynu.")
            if conn.execute("SELECT 1 FROM stock_documents WHERE warehouse_id = ? OR to_warehouse_id = ? LIMIT 1",
                            (warehouse_id, warehouse_id)).fetchone():
                raise WarehouseError("Do magazynu wystawiono dokumenty (MM/RW) — nie można go usunąć.")
            conn.execute("DELETE FROM stock_locations WHERE warehouse_id = ?", (warehouse_id,))
            conn.execute("DELETE FROM warehouses WHERE id = ?", (warehouse_id,))

    # ------------------------------------------------------------ stany

    def stock_matrix(self) -> list[StockRow]:
        with connect() as conn:
            main = self.main_id(conn)
            rows = {r["id"]: StockRow(r["id"], r["sku"], r["name"], r["unit"], float(r["stock_quantity"]))
                    for r in conn.execute("SELECT id, sku, name, unit, stock_quantity FROM items "
                                          "WHERE item_type != ? ORDER BY name", (SERVICE_TYPE,))}
            others: dict[int, float] = {}
            for r in conn.execute("SELECT item_id, warehouse_id, quantity, location FROM stock_locations"):
                row = rows.get(r["item_id"])
                if row is None:
                    continue
                if r["location"]:
                    row.location[r["warehouse_id"]] = r["location"]
                if r["warehouse_id"] != main:
                    row.qty[r["warehouse_id"]] = float(r["quantity"])
                    others[r["item_id"]] = others.get(r["item_id"], 0.0) + float(r["quantity"])
            for item_id, row in rows.items():
                row.qty[main] = round(row.total - others.get(item_id, 0.0), 6)
        return list(rows.values())

    def available(self, conn, item_id: int, warehouse_id: int) -> float:
        if warehouse_id == self.main_id(conn):
            total = conn.execute("SELECT stock_quantity FROM items WHERE id = ?", (item_id,)).fetchone()
            return float(total[0]) - other_warehouse_qty(conn, item_id) if total else 0.0
        row = conn.execute("SELECT quantity FROM stock_locations WHERE item_id = ? AND warehouse_id = ?",
                           (item_id, warehouse_id)).fetchone()
        return float(row[0]) if row else 0.0

    def available_for(self, item_id: int, warehouse_id: int) -> float:
        with connect() as conn:
            return self.available(conn, item_id, warehouse_id)

    def set_location(self, item_id: int, warehouse_id: int, location: str) -> None:
        with connect() as conn:
            conn.execute(
                "INSERT INTO stock_locations (item_id, warehouse_id, quantity, location) VALUES (?, ?, 0, ?) "
                "ON CONFLICT(item_id, warehouse_id) DO UPDATE SET location = excluded.location",
                (item_id, warehouse_id, location.strip()))

    # ------------------------------------------------------------ dokumenty

    @staticmethod
    def _number(conn, doc_type: str) -> str:
        today = date.today()
        prefix = f"{doc_type}/{today.year}/{today.month:02d}/"
        last = conn.execute("SELECT number FROM stock_documents WHERE number LIKE ? ORDER BY id DESC LIMIT 1",
                            (prefix + "%",)).fetchone()
        return f"{prefix}{int(last['number'].rsplit('/', 1)[-1]) + 1 if last else 1}"

    @staticmethod
    def _merge(lines: list[dict]) -> dict[int, float]:
        merged: dict[int, float] = {}
        for l in lines:
            qty = float(l.get("quantity") or 0)
            if qty <= 0:
                continue
            merged[int(l["item_id"])] = merged.get(int(l["item_id"]), 0.0) + qty
        if not merged:
            raise WarehouseError("Dodaj przynajmniej jedną pozycję z ilością większą od zera.")
        return merged

    def _shift(self, conn, item_id: int, warehouse_id: int, delta: float) -> None:
        """Zmienia zapisany stan magazynu niegłownego (dla glownego nic - wynika ze stanu lacznego)."""
        if warehouse_id == self.main_id(conn):
            return
        conn.execute(
            "INSERT INTO stock_locations (item_id, warehouse_id, quantity) VALUES (?, ?, ?) "
            "ON CONFLICT(item_id, warehouse_id) DO UPDATE SET quantity = quantity + ?",
            (item_id, warehouse_id, max(delta, 0.0), delta))

    def create_mm(self, from_id: int, to_id: int, lines: list[dict], note: str = "") -> str:
        if from_id == to_id:
            raise WarehouseError("Magazyn źródłowy i docelowy muszą być różne.")
        merged = self._merge(lines)
        with connect() as conn:
            for item_id, qty in merged.items():
                avail = self.available(conn, item_id, from_id)
                if avail + EPS < qty:
                    name = conn.execute("SELECT name FROM items WHERE id = ?", (item_id,)).fetchone()[0]
                    raise WarehouseError(f"„{name}”: do przesunięcia {qty:g}, dostępne w magazynie {avail:g}.")
            number = self._number(conn, MM)
            doc = conn.execute(
                "INSERT INTO stock_documents (number, doc_type, warehouse_id, to_warehouse_id, note) "
                "VALUES (?, 'MM', ?, ?, ?)", (number, from_id, to_id, note.strip())).lastrowid
            for item_id, qty in merged.items():
                conn.execute("INSERT INTO stock_document_lines (document_id, item_id, quantity) VALUES (?, ?, ?)",
                             (doc, item_id, qty))
                self._shift(conn, item_id, from_id, -qty)
                self._shift(conn, item_id, to_id, qty)
        return number

    def create_rw(self, warehouse_id: int, lines: list[dict], reason: str, note: str = "") -> str:
        merged = self._merge(lines)
        with connect() as conn:
            for item_id, qty in merged.items():
                avail = self.available(conn, item_id, warehouse_id)
                if avail + EPS < qty:
                    name = conn.execute("SELECT name FROM items WHERE id = ?", (item_id,)).fetchone()[0]
                    raise WarehouseError(f"„{name}”: do rozchodu {qty:g}, dostępne w magazynie {avail:g}.")
            number = self._number(conn, RW)
            doc = conn.execute(
                "INSERT INTO stock_documents (number, doc_type, warehouse_id, reason, note) VALUES (?, 'RW', ?, ?, ?)",
                (number, warehouse_id, reason.strip(), note.strip())).lastrowid
            for item_id, qty in merged.items():
                conn.execute("INSERT INTO stock_document_lines (document_id, item_id, quantity) VALUES (?, ?, ?)",
                             (doc, item_id, qty))
                conn.execute("UPDATE items SET stock_quantity = stock_quantity - ? WHERE id = ?", (qty, item_id))
                self._shift(conn, item_id, warehouse_id, -qty)
        return number

    def list_documents(self, doc_type: str | None = None) -> list[StockDoc]:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT d.*, w.name AS wname, t.name AS tname, COUNT(l.id) AS cnt, COALESCE(SUM(l.quantity), 0) AS qty
                FROM stock_documents d JOIN warehouses w ON w.id = d.warehouse_id
                LEFT JOIN warehouses t ON t.id = d.to_warehouse_id
                LEFT JOIN stock_document_lines l ON l.document_id = d.id
                GROUP BY d.id ORDER BY d.id DESC
                """).fetchall()
            line_ids: dict[int, list[int]] = {}
            if any(r["doc_type"] == RW for r in rows):
                for r in conn.execute("SELECT id, document_id FROM stock_document_lines"):
                    line_ids.setdefault(r["document_id"], []).append(r["id"])
        issues = CostingService().compute().issues if any(r["doc_type"] == RW for r in rows) else {}
        docs = []
        for r in rows:
            if doc_type and r["doc_type"] != doc_type:
                continue
            cost = sum(issues.get(i, 0.0) for i in line_ids.get(r["id"], [])) if r["doc_type"] == RW else None
            docs.append(StockDoc(r["id"], r["number"], r["doc_type"], r["wname"], r["tname"] or "",
                                 r["reason"], r["note"], r["created_at"], r["cnt"], float(r["qty"]), cost))
        return docs

    def list_lines(self, document_id: int) -> list[StockDocLine]:
        with connect() as conn:
            doc = conn.execute("SELECT doc_type FROM stock_documents WHERE id = ?", (document_id,)).fetchone()
            rows = conn.execute(
                "SELECT l.id, l.document_id, l.item_id, i.sku, i.name, i.unit, l.quantity FROM stock_document_lines l "
                "JOIN items i ON i.id = l.item_id WHERE l.document_id = ? ORDER BY l.id", (document_id,)).fetchall()
        issues = CostingService().compute().issues if doc and doc["doc_type"] == RW else {}
        return [StockDocLine(r["id"], r["document_id"], r["item_id"], r["sku"], r["name"], r["unit"],
                             float(r["quantity"]), issues.get(r["id"]) if issues else None) for r in rows]

    def delete_document(self, document_id: int) -> None:
        """Cofa dokument: MM wraca towar do magazynu zrodlowego, RW przywraca stan (po cenie z FIFO zniknie koszt)."""
        with connect() as conn:
            doc = conn.execute("SELECT * FROM stock_documents WHERE id = ?", (document_id,)).fetchone()
            if doc is None:
                raise WarehouseError("Nie znaleziono dokumentu.")
            lines = conn.execute("SELECT l.*, i.name FROM stock_document_lines l JOIN items i ON i.id = l.item_id "
                                 "WHERE l.document_id = ?", (document_id,)).fetchall()
            if doc["doc_type"] == "MM":
                for l in lines:
                    avail = self.available(conn, l["item_id"], doc["to_warehouse_id"])
                    if avail + EPS < l["quantity"]:
                        raise WarehouseError(f"Nie można cofnąć MM: „{l['name']}” nie ma już w magazynie docelowym "
                                             f"(dostępne {avail:g}, potrzeba {l['quantity']:g}).")
                for l in lines:
                    self._shift(conn, l["item_id"], doc["to_warehouse_id"], -l["quantity"])
                    self._shift(conn, l["item_id"], doc["warehouse_id"], l["quantity"])
            else:
                for l in lines:
                    conn.execute("UPDATE items SET stock_quantity = stock_quantity + ? WHERE id = ?",
                                 (l["quantity"], l["item_id"]))
                    self._shift(conn, l["item_id"], doc["warehouse_id"], l["quantity"])
            conn.execute("DELETE FROM stock_documents WHERE id = ?", (document_id,))
