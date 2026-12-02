"""Prognoza zapasu: na ile dni starczy kazdej pozycji przy dotychczasowym tempie zuzycia
(produkcja + sprzedaz z ostatnich N dni) i ile dokupic, zeby pokryc zadany czas.
Tylko czyta dane i - na zadanie - tworzy zwykle zamowienia u dostawcow (SupplierOrderService)."""
from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date, timedelta

from mini_erp.database import connect

SERVICE_TYPE = "usluga"
DEFAULT_WINDOW = 60       # z ilu ostatnich dni liczymy srednie zuzycie
DEFAULT_LEAD = 7          # typowy czas dostawy [dni]
DEFAULT_COVER = 30        # na ile dni chcemy miec zapas po dostawie

URGENT, SOON, OK, NONE = "pilne", "wkrótce", "ok", "brak danych"


@dataclass
class ForecastRow:
    item_id: int
    sku: str
    name: str
    item_type: str
    unit: str
    stock: float
    reserved: float
    on_order: float
    minimum: float
    daily_use: float          # srednie dzienne zuzycie
    supplier: str
    client_id: int | None
    last_cost: float
    window_days: int
    lead_days: int
    cover_days: int

    @property
    def available(self) -> float:
        return self.stock - self.reserved

    @property
    def days_left(self) -> float | None:
        if self.daily_use <= 1e-9:
            return None
        return max(0.0, self.available / self.daily_use)

    @property
    def runs_out_on(self) -> date | None:
        d = self.days_left
        return None if d is None else date.today() + timedelta(days=int(d))

    @property
    def status(self) -> str:
        d = self.days_left
        if d is None:
            return NONE
        if d < self.lead_days:
            return URGENT
        if d < 2 * self.lead_days:
            return SOON
        return OK

    @property
    def suggested(self) -> float:
        """Ile zamowic: pokrycie (czas dostawy + zapas) + rezerwacje + minimum - stan - w drodze."""
        if self.daily_use <= 1e-9:
            need = self.minimum + self.reserved - self.stock - self.on_order
        else:
            need = self.daily_use * (self.lead_days + self.cover_days) + self.reserved + self.minimum - self.stock - self.on_order
        if need <= 1e-9:
            return 0.0
        return math.ceil(need) if self.unit in ("szt.", "szt", "kpl.", "kpl", "op.", "op") else round(need, 2)


class ForecastService:
    def usage(self, window_days: int) -> dict[int, float]:
        """{id_pozycji: laczne zuzycie w oknie} = zuzycie w produkcji + sprzedaz."""
        since = (date.today() - timedelta(days=window_days)).isoformat()
        out: dict[int, float] = {}
        with connect() as conn:
            for r in conn.execute(
                    "SELECT c.material_id AS id, SUM(c.quantity) AS q FROM production_consumptions c "
                    "JOIN production_orders o ON o.id = c.order_id WHERE date(o.created_at) >= ? GROUP BY c.material_id", (since,)):
                out[r["id"]] = out.get(r["id"], 0.0) + float(r["q"])
            for r in conn.execute("SELECT product_id AS id, SUM(quantity) AS q FROM sales WHERE date(created_at) >= ? GROUP BY product_id", (since,)):
                out[r["id"]] = out.get(r["id"], 0.0) + float(r["q"])
        return out

    def rows(self, window_days: int = DEFAULT_WINDOW, lead_days: int = DEFAULT_LEAD, cover_days: int = DEFAULT_COVER) -> list[ForecastRow]:
        from mini_erp.customer_order_service import CustomerOrderService
        from mini_erp.supplier_order_service import SupplierOrderService
        reserved = CustomerOrderService().reserved_quantities()
        on_order = SupplierOrderService().on_order_quantities()
        usage = self.usage(window_days)
        with connect() as conn:
            items = conn.execute("SELECT id, sku, name, item_type, unit, stock_quantity, min_quantity FROM items "
                                 "WHERE item_type != ? ORDER BY name COLLATE NOCASE", (SERVICE_TYPE,)).fetchall()
            last = {r["item_id"]: r for r in conn.execute(
                "SELECT p.item_id, p.supplier, p.client_id, p.unit_cost FROM purchases p "
                "WHERE p.id = (SELECT MAX(id) FROM purchases WHERE item_id = p.item_id)")}
        out = []
        for it in items:
            p = last.get(it["id"])
            out.append(ForecastRow(
                it["id"], it["sku"], it["name"], it["item_type"], it["unit"], float(it["stock_quantity"]),
                reserved.get(it["id"], 0.0), on_order.get(it["id"], 0.0), float(it["min_quantity"] or 0),
                usage.get(it["id"], 0.0) / max(1, window_days), p["supplier"] if p else "",
                p["client_id"] if p else None, float(p["unit_cost"]) if p else 0.0, window_days, lead_days, cover_days))
        return out

    def create_orders(self, rows: list[ForecastRow], supplier_override: str = "") -> list[str]:
        """Zamowienia u dostawcow dla zaznaczonych pozycji (po jednym na dostawce). Zwraca numery."""
        from mini_erp.supplier_order_service import SupplierOrderService
        lines = [{"item_id": r.item_id, "quantity": r.suggested, "unit_cost": r.last_cost,
                  "supplier": r.supplier or supplier_override, "client_id": r.client_id if r.supplier else None}
                 for r in rows if r.suggested > 0]
        return SupplierOrderService().create_orders(lines, note="Z prognozy zapasu")

    def urgent(self, window_days: int = DEFAULT_WINDOW, lead_days: int = DEFAULT_LEAD) -> list[ForecastRow]:
        """Pozycje, ktorym zapas starczy na krocej niz czas dostawy (i nie ma zamowienia w drodze)."""
        return [r for r in self.rows(window_days, lead_days) if r.status == URGENT and r.on_order <= 0]
