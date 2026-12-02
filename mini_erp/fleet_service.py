from __future__ import annotations

from mini_erp.database import connect
from mini_erp.models import FuelLog, MaintenanceLog, Vehicle


class FleetError(Exception):
    pass


class FleetService:
    # ------------------------------------------------------------------
    # Pojazdy
    # ------------------------------------------------------------------

    def create_vehicle(self, *, name: str, brand: str = "", model: str = "",
                       plate: str = "", year: int = 0, note: str = "") -> None:
        if not name.strip():
            raise FleetError("Nazwa pojazdu jest wymagana.")
        with connect() as conn:
            conn.execute(
                "INSERT INTO vehicles (name,brand,model,plate,year,note) VALUES (?,?,?,?,?,?)",
                (name.strip(), brand.strip(), model.strip(), plate.strip(), year, note.strip()),
            )

    def update_vehicle(self, vehicle_id: int, **fields) -> None:
        allowed = {"name", "brand", "model", "plate", "year", "note"}
        unknown = set(fields) - allowed
        if unknown:
            raise FleetError(f"Nieznane pola: {', '.join(sorted(unknown))}")
        if not fields:
            return
        assignments = ", ".join(f"{col}=?" for col in fields)
        with connect() as conn:
            conn.execute(f"UPDATE vehicles SET {assignments} WHERE id=?",
                         [*fields.values(), vehicle_id])

    def delete_vehicle(self, vehicle_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM vehicles WHERE id=?", (vehicle_id,))

    def list_vehicles(self) -> list[Vehicle]:
        with connect() as conn:
            rows = conn.execute("SELECT * FROM vehicles ORDER BY name").fetchall()
        return [Vehicle(**dict(r)) for r in rows]

    # ------------------------------------------------------------------
    # Dziennik paliwa
    # ------------------------------------------------------------------

    def add_fuel_log(self, *, vehicle_id: int, date: str, liters: float,
                     cost_per_liter: float, km_total: float, note: str = "") -> None:
        if liters <= 0:
            raise FleetError("Ilość paliwa musi być większa od zera.")
        if cost_per_liter < 0:
            raise FleetError("Cena paliwa nie może być ujemna.")
        total_cost = round(liters * cost_per_liter, 2)
        with connect() as conn:
            last = conn.execute(
                "SELECT km_total FROM fuel_logs WHERE vehicle_id=? ORDER BY date DESC, id DESC LIMIT 1",
                (vehicle_id,),
            ).fetchone()
            km_prev = float(last["km_total"]) if last else 0.0
            km_since = max(0.0, km_total - km_prev)
            conn.execute(
                """INSERT INTO fuel_logs
                   (vehicle_id, date, liters, cost_per_liter, total_cost, km_total, km_since_last, note)
                   VALUES (?,?,?,?,?,?,?,?)""",
                (vehicle_id, date, liters, cost_per_liter, total_cost, km_total, km_since, note.strip()),
            )

    def delete_fuel_log(self, log_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM fuel_logs WHERE id=?", (log_id,))

    def list_fuel_logs(self, vehicle_id: int | None = None) -> list[FuelLog]:
        if vehicle_id:
            query = """
                SELECT f.*, v.name AS vehicle_name FROM fuel_logs f
                JOIN vehicles v ON v.id=f.vehicle_id
                WHERE f.vehicle_id=? ORDER BY f.date DESC, f.id DESC"""
            params = (vehicle_id,)
        else:
            query = """
                SELECT f.*, v.name AS vehicle_name FROM fuel_logs f
                JOIN vehicles v ON v.id=f.vehicle_id
                ORDER BY f.date DESC, f.id DESC"""
            params = ()
        with connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [FuelLog(**dict(r)) for r in rows]

    def fuel_stats(self, vehicle_id: int) -> dict:
        """Zwraca statystyki paliwa dla pojazdu: łączny koszt, śr. spalanie, liczba tankowań."""
        with connect() as conn:
            row = conn.execute(
                """SELECT COUNT(*) AS count,
                          COALESCE(SUM(total_cost),0) AS total_cost,
                          COALESCE(SUM(liters),0) AS total_liters,
                          COALESCE(SUM(km_since_last),0) AS total_km
                   FROM fuel_logs WHERE vehicle_id=?""",
                (vehicle_id,),
            ).fetchone()
        km = row["total_km"] or 0
        liters = row["total_liters"] or 0
        avg_burn = (liters / km * 100) if km > 0 else 0.0
        return {
            "count": row["count"],
            "total_cost": row["total_cost"],
            "total_liters": liters,
            "total_km": km,
            "avg_burn_per_100km": round(avg_burn, 2),
        }

    # ------------------------------------------------------------------
    # Serwisy / naprawy
    # ------------------------------------------------------------------

    def add_maintenance(self, *, vehicle_id: int, date: str, description: str,
                        cost: float = 0.0, next_service_km: float = 0.0,
                        note: str = "") -> None:
        if not description.strip():
            raise FleetError("Opis serwisu jest wymagany.")
        if cost < 0:
            raise FleetError("Koszt nie może być ujemny.")
        with connect() as conn:
            conn.execute(
                """INSERT INTO maintenance_logs
                   (vehicle_id, date, description, cost, next_service_km, note)
                   VALUES (?,?,?,?,?,?)""",
                (vehicle_id, date, description.strip(), cost, next_service_km, note.strip()),
            )

    def delete_maintenance(self, log_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM maintenance_logs WHERE id=?", (log_id,))

    def list_maintenance(self, vehicle_id: int | None = None) -> list[MaintenanceLog]:
        if vehicle_id:
            query = """
                SELECT m.*, v.name AS vehicle_name FROM maintenance_logs m
                JOIN vehicles v ON v.id=m.vehicle_id
                WHERE m.vehicle_id=? ORDER BY m.date DESC, m.id DESC"""
            params = (vehicle_id,)
        else:
            query = """
                SELECT m.*, v.name AS vehicle_name FROM maintenance_logs m
                JOIN vehicles v ON v.id=m.vehicle_id
                ORDER BY m.date DESC, m.id DESC"""
            params = ()
        with connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [MaintenanceLog(**dict(r)) for r in rows]

    def total_fleet_cost(self) -> dict:
        """Łączne koszty floty: paliwo + serwis."""
        with connect() as conn:
            fuel = conn.execute(
                "SELECT COALESCE(SUM(total_cost),0) FROM fuel_logs"
            ).fetchone()[0]
            maint = conn.execute(
                "SELECT COALESCE(SUM(cost),0) FROM maintenance_logs"
            ).fetchone()[0]
        return {"fuel": float(fuel), "maintenance": float(maint), "total": float(fuel + maint)}
