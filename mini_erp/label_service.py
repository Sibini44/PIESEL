"""Dane do etykiet magazynowych: SKU, nazwa, lokalizacja (z lokalizacji magazynowych), cena ogolna. Tylko odczyt."""
from __future__ import annotations

from dataclasses import dataclass

from mini_erp.database import connect
import logging

_log = logging.getLogger(__name__)


@dataclass
class LabelItem:
    item_id: int
    sku: str
    name: str
    item_type: str
    unit: str
    price: float | None
    location: str


class LabelService:
    def list_items(self) -> list[LabelItem]:
        with connect() as conn:
            items = conn.execute("SELECT id, sku, name, item_type, unit FROM items WHERE item_type != 'usluga' "
                                 "ORDER BY name COLLATE NOCASE").fetchall()
            prices = {r["product_id"]: float(r["unit_price"]) for r in
                      conn.execute("SELECT product_id, unit_price FROM prices WHERE client_id IS NULL")}
            locs: dict[int, list[str]] = {}
            try:
                for r in conn.execute("SELECT sl.item_id, sl.location, w.name AS wname, w.is_main FROM stock_locations sl "
                                      "JOIN warehouses w ON w.id = sl.warehouse_id WHERE sl.location != '' "
                                      "ORDER BY w.is_main DESC, w.name"):
                    locs.setdefault(r["item_id"], []).append((r["location"] if r["is_main"] else f"{r['wname']}: {r['location']}"))
            except Exception:
                _log.warning("Zignorowany blad", exc_info=True)
        return [LabelItem(i["id"], i["sku"], i["name"], i["item_type"], i["unit"], prices.get(i["id"]),
                          " · ".join(locs.get(i["id"], []))) for i in items]
