from __future__ import annotations

from mini_erp.database import connect


def find_low_stock_items() -> list:
    """Pozycje, ktorym ustawiono prog (min_quantity > 0) i ktore spadly ponizej niego (rowno z minimum = jeszcze ok)."""
    with connect() as conn:
        return conn.execute(
            """
            SELECT id, name, stock_quantity, unit, min_quantity
            FROM items
            WHERE min_quantity > 0 AND stock_quantity < min_quantity - 1e-9 AND item_type != 'usluga'
            """
        ).fetchall()


def find_vehicles_due_service() -> list:
    """Pojazdy, ktorych aktualny przebieg (najnowszy km_total z fuel_logs)
    osiagnal lub przekroczyl next_service_km z ostatniego wpisu serwisowego."""
    with connect() as conn:
        rows = conn.execute(
            """
            SELECT
                v.id, v.name,
                (SELECT MAX(km_total) FROM fuel_logs f WHERE f.vehicle_id = v.id) AS km_total,
                (SELECT next_service_km FROM maintenance_logs m
                 WHERE m.vehicle_id = v.id AND m.next_service_km > 0
                 ORDER BY m.date DESC, m.id DESC LIMIT 1) AS next_service_km
            FROM vehicles v
            """
        ).fetchall()
    return [
        r for r in rows
        if r["km_total"] is not None and r["next_service_km"] and r["km_total"] >= r["next_service_km"]
    ]
