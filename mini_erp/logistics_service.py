from __future__ import annotations

from mini_erp.database import connect
from mini_erp.models import LogisticsItem, LogisticsNorm, LogisticsUsage


class LogisticsError(Exception):
    pass


class LogisticsService:
    # ------------------------------------------------------------------
    # Katalog
    # ------------------------------------------------------------------

    def create_item(self, *, name: str, unit: str = "szt.",
                    category: str = "", note: str = "",
                    cost_per_unit: float = 0.0) -> None:
        if not name.strip():
            raise LogisticsError("Nazwa jest wymagana.")
        if cost_per_unit < 0:
            raise LogisticsError("Cena jednostkowa nie moze byc ujemna.")
        with connect() as conn:
            conn.execute(
                "INSERT INTO logistics_items "
                "(name, unit, category, note, cost_per_unit) VALUES (?,?,?,?,?)",
                (name.strip(), unit.strip() or "szt.",
                 category.strip(), note.strip(), cost_per_unit),
            )

    def update_item(self, item_id: int, **fields) -> None:
        allowed = {"name", "unit", "category", "note", "cost_per_unit"}
        bad = set(fields) - allowed
        if bad:
            raise LogisticsError(f"Nieznane pola: {', '.join(bad)}")
        if "cost_per_unit" in fields and float(fields["cost_per_unit"]) < 0:
            raise LogisticsError("Cena jednostkowa nie moze byc ujemna.")
        if not fields:
            return
        assignments = ", ".join(f"{c}=?" for c in fields)
        with connect() as conn:
            conn.execute(
                f"UPDATE logistics_items SET {assignments} WHERE id=?",
                [*fields.values(), item_id],
            )

    def delete_item(self, item_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM logistics_items WHERE id=?", (item_id,))

    def list_items(self) -> list[LogisticsItem]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM logistics_items ORDER BY category, name"
            ).fetchall()
        return [LogisticsItem(**dict(r)) for r in rows]

    # ------------------------------------------------------------------
    # Normy
    # ------------------------------------------------------------------

    def set_norm(self, item_id: int, norm_qty: float,
                 norm_per: str = "zmiana") -> None:
        if norm_qty <= 0:
            raise LogisticsError("Norma musi byc wieksza od zera.")
        valid = {"zmiana", "dzień", "dzien", "tydzień", "tydzien", "szt_produkcji"}
        if norm_per not in valid:
            raise LogisticsError(
                f"Nieprawidlowy okres normy. Dozwolone: {', '.join(sorted(valid))}"
            )
        with connect() as conn:
            conn.execute(
                "UPDATE logistics_norms SET active=0 WHERE item_id=?", (item_id,)
            )
            conn.execute(
                "INSERT INTO logistics_norms "
                "(item_id, norm_qty, norm_per, active) VALUES (?,?,?,1)",
                (item_id, norm_qty, norm_per),
            )

    def delete_norm(self, norm_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM logistics_norms WHERE id=?", (norm_id,))

    def list_norms(self, active_only: bool = True) -> list[LogisticsNorm]:
        where = "WHERE ln.active=1" if active_only else ""
        with connect() as conn:
            rows = conn.execute(f"""
                SELECT ln.id, ln.item_id, li.name AS item_name,
                       li.unit AS item_unit, ln.norm_qty, ln.norm_per, ln.active
                FROM logistics_norms ln
                JOIN logistics_items li ON li.id = ln.item_id
                {where}
                ORDER BY li.category, li.name
            """).fetchall()
        return [LogisticsNorm(**dict(r)) for r in rows]

    def get_norm(self, item_id: int) -> LogisticsNorm | None:
        with connect() as conn:
            row = conn.execute("""
                SELECT ln.id, ln.item_id, li.name AS item_name,
                       li.unit AS item_unit, ln.norm_qty, ln.norm_per, ln.active
                FROM logistics_norms ln
                JOIN logistics_items li ON li.id = ln.item_id
                WHERE ln.item_id=? AND ln.active=1
                ORDER BY ln.id DESC LIMIT 1
            """, (item_id,)).fetchone()
        return LogisticsNorm(**dict(row)) if row else None

    # ------------------------------------------------------------------
    # Dziennik zuzycia
    # ------------------------------------------------------------------

    def add_usage(self, *, item_id: int, date: str,
                  quantity: float, cost: float | None = None,
                  note: str = "") -> None:
        """cost=None -> auto: quantity * cost_per_unit z karty pozycji."""
        if quantity <= 0:
            raise LogisticsError("Zuzycie musi byc wieksze od zera.")
        with connect() as conn:
            item = conn.execute(
                "SELECT id, cost_per_unit FROM logistics_items WHERE id=?",
                (item_id,)
            ).fetchone()
            if not item:
                raise LogisticsError("Nie znaleziono pozycji.")
            if cost is None:
                cost = round(quantity * float(item["cost_per_unit"]), 2)
            elif cost < 0:
                raise LogisticsError("Koszt nie moze byc ujemny.")
            conn.execute(
                "INSERT INTO logistics_usage "
                "(item_id, date, quantity, cost, note) VALUES (?,?,?,?,?)",
                (item_id, date, quantity, cost, note.strip()),
            )

    def update_usage(self, usage_id: int, quantity: float,
                     cost: float | None = None, note: str = "") -> None:
        if quantity <= 0:
            raise LogisticsError("Zuzycie musi byc wieksze od zera.")
        with connect() as conn:
            if cost is None:
                row = conn.execute(
                    "SELECT lu.item_id, li.cost_per_unit "
                    "FROM logistics_usage lu "
                    "JOIN logistics_items li ON li.id=lu.item_id "
                    "WHERE lu.id=?", (usage_id,)
                ).fetchone()
                cost = round(quantity * float(row["cost_per_unit"]), 2) if row else 0.0
            conn.execute(
                "UPDATE logistics_usage "
                "SET quantity=?, cost=?, note=? WHERE id=?",
                (quantity, cost, note.strip(), usage_id),
            )

    def delete_usage(self, usage_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM logistics_usage WHERE id=?", (usage_id,))

    def list_usage(self, item_id: int | None = None,
                   date_from: str = "", date_to: str = "") -> list[LogisticsUsage]:
        where_parts, params = [], []
        if item_id:
            where_parts.append("lu.item_id=?"); params.append(item_id)
        if date_from:
            where_parts.append("lu.date>=?"); params.append(date_from)
        if date_to:
            where_parts.append("lu.date<=?"); params.append(date_to)
        where = ("WHERE " + " AND ".join(where_parts)) if where_parts else ""
        with connect() as conn:
            rows = conn.execute(f"""
                SELECT lu.id, lu.item_id, li.name AS item_name,
                       li.unit AS item_unit, lu.date,
                       lu.quantity, lu.cost, lu.note
                FROM logistics_usage lu
                JOIN logistics_items li ON li.id = lu.item_id
                {where}
                ORDER BY lu.date DESC, lu.id DESC
            """, params).fetchall()
        return [LogisticsUsage(**dict(r)) for r in rows]

    def total_cost(self, date_from: str = "", date_to: str = "") -> dict:
        """Laczne koszty logistyki — ogolem i per kategoria."""
        parts, params = [], []
        if date_from:
            parts.append("lu.date>=?"); params.append(date_from)
        if date_to:
            parts.append("lu.date<=?"); params.append(date_to)
        where = ("WHERE " + " AND ".join(parts)) if parts else ""
        with connect() as conn:
            total = conn.execute(
                f"SELECT COALESCE(SUM(lu.cost),0) "
                f"FROM logistics_usage lu {where}", params
            ).fetchone()[0]
            by_cat = conn.execute(f"""
                SELECT li.category, COALESCE(SUM(lu.cost),0) AS cat_cost
                FROM logistics_usage lu
                JOIN logistics_items li ON li.id=lu.item_id
                {where}
                GROUP BY li.category ORDER BY cat_cost DESC
            """, params).fetchall()
        return {
            "total": float(total),
            "by_category": [
                {"category": r["category"] or "(bez kategorii)",
                 "cost": float(r["cat_cost"])}
                for r in by_cat
            ],
        }

    # ------------------------------------------------------------------
    # Raport kosztow zuzycia (dowolny zakres dat)
    # ------------------------------------------------------------------

    GROUPINGS = ("item", "category", "month")

    def usage_report(self, date_from: str = "", date_to: str = "",
                     group_by: str = "item") -> dict:
        """Zuzycie i koszty w zakresie dat, zgrupowane wg pozycji / kategorii / miesiaca.
        Zwraca {"rows": [...], "total_cost", "entries", "items_used", "days"}.
        Wiersz: label, unit (tylko gdy grupowanie wg pozycji), quantity, cost, entries, share (% kosztu).
        Ilosci sumujemy tylko przy grupowaniu wg pozycji - w innych ukladach jednostki sa mieszane (quantity=None)."""
        if group_by not in self.GROUPINGS:
            raise LogisticsError("Nieznane grupowanie raportu.")
        parts, params = [], []
        if date_from:
            parts.append("lu.date>=?"); params.append(date_from)
        if date_to:
            parts.append("lu.date<=?"); params.append(date_to)
        where = ("WHERE " + " AND ".join(parts)) if parts else ""
        label_sql = {
            "item": "li.name",
            "category": "COALESCE(NULLIF(li.category, ''), '(bez kategorii)')",
            "month": "substr(lu.date, 1, 7)",
        }[group_by]
        order = "label DESC" if group_by == "month" else "cost DESC, label"
        with connect() as conn:
            rows = conn.execute(f"""
                SELECT {label_sql} AS label, MIN(li.unit) AS unit,
                       SUM(lu.quantity) AS quantity, COALESCE(SUM(lu.cost), 0) AS cost,
                       COUNT(*) AS entries
                FROM logistics_usage lu JOIN logistics_items li ON li.id = lu.item_id
                {where} GROUP BY label ORDER BY {order}
            """, params).fetchall()
            totals = conn.execute(f"""
                SELECT COALESCE(SUM(lu.cost), 0) AS cost, COUNT(*) AS entries,
                       COUNT(DISTINCT lu.item_id) AS items_used, COUNT(DISTINCT lu.date) AS days
                FROM logistics_usage lu {where}
            """, params).fetchone()
        total = float(totals["cost"])
        result = [{
            "label": r["label"] or "(brak)",
            "unit": r["unit"] if group_by == "item" else "",
            "quantity": float(r["quantity"]) if group_by == "item" else None,
            "cost": float(r["cost"]),
            "entries": int(r["entries"]),
            "share": float(r["cost"]) / total * 100 if total > 0 else 0.0,
        } for r in rows]
        return {"rows": result, "total_cost": total, "entries": int(totals["entries"]),
                "items_used": int(totals["items_used"]), "days": int(totals["days"])}

    # ------------------------------------------------------------------
    # Plan vs wykonanie (z kosztami)
    # ------------------------------------------------------------------

    def usage_vs_norm(self, month: str) -> list[dict]:
        items = self.list_items()
        norms = {n.item_id: n for n in self.list_norms(active_only=True)}
        date_from = f"{month}-01"
        date_to   = f"{month}-31"
        with connect() as conn:
            rows = conn.execute("""
                SELECT item_id,
                       SUM(quantity) AS total_qty,
                       SUM(cost)     AS total_cost
                FROM logistics_usage
                WHERE date BETWEEN ? AND ?
                GROUP BY item_id
            """, (date_from, date_to)).fetchall()
        actual_qty  = {r["item_id"]: float(r["total_qty"])  for r in rows}
        actual_cost = {r["item_id"]: float(r["total_cost"]) for r in rows}

        result = []
        for item in items:
            norm = norms.get(item.id)
            used_qty  = actual_qty.get(item.id,  0.0)
            used_cost = actual_cost.get(item.id, 0.0)
            if norm:
                if norm.norm_per == "zmiana":
                    planned_qty = norm.norm_qty * 44
                elif norm.norm_per in ("dzień", "dzien"):
                    planned_qty = norm.norm_qty * 22
                elif norm.norm_per in ("tydzień", "tydzien"):
                    planned_qty = norm.norm_qty * 4.3
                else:
                    planned_qty = 0.0
                planned_cost = round(planned_qty * item.cost_per_unit, 2)
            else:
                planned_qty = planned_cost = 0.0

            result.append({
                "item_id":       item.id,
                "name":          item.name,
                "unit":          item.unit,
                "category":      item.category,
                "cost_per_unit": item.cost_per_unit,
                "used_qty":      used_qty,
                "planned_qty":   planned_qty,
                "diff_qty":      used_qty - planned_qty,
                "used_cost":     used_cost,
                "planned_cost":  planned_cost,
                "diff_cost":     used_cost - planned_cost,
                "has_norm":      norm is not None,
                "norm_qty":      norm.norm_qty if norm else 0,
                "norm_per":      norm.norm_per if norm else "—",
                # aliasy dla kompatybilnosci z logistyka_tab
                "used":    used_qty,
                "planned": planned_qty,
                "diff":    used_qty - planned_qty,
            })
        return result
