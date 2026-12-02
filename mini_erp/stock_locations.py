from __future__ import annotations


def other_warehouse_qty(connection, item_id: int) -> float:
    """Ilosc pozycji lezaca w magazynach innych niz glowny (nie jest dostepna do sprzedazy ani produkcji)."""
    row = connection.execute(
        "SELECT COALESCE(SUM(sl.quantity), 0) FROM stock_locations sl "
        "JOIN warehouses w ON w.id = sl.warehouse_id WHERE sl.item_id = ? AND w.is_main = 0", (item_id,)).fetchone()
    return float(row[0] or 0.0)


def main_available(connection, item_id: int, total: float) -> float:
    """Stan magazynu glownego = stan laczny - stany pozostalych magazynow."""
    return float(total) - other_warehouse_qty(connection, item_id)
