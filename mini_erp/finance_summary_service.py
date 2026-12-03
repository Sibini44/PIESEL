from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from mini_erp.costing_service import CostingService
from mini_erp.database import connect
from mini_erp.payables_service import PayablesService
from mini_erp.receivables_service import EPS, OVERDUE, ReceivablesService

AGING_LABELS = ["W terminie", "1–30 dni", "31–60 dni", "> 60 dni"]
LEGACY_NOTE = "Saldo początkowe"      # wplaty dopisane migracja - nie sa realnym przeplywem pieniedzy


def month_keys(n: int, today: date | None = None) -> list[str]:
    """n ostatnich miesiecy jako 'RRRR-MM' (od najstarszego), liczone kalendarzowo."""
    today = today or date.today()
    year, month = today.year, today.month
    keys = []
    for _ in range(n):
        keys.append(f"{year:04d}-{month:02d}")
        month -= 1
        if month == 0:
            year, month = year - 1, 12
    return keys[::-1]


@dataclass
class Overview:
    receivable_total: float = 0.0
    receivable_overdue: float = 0.0
    receivable_overdue_count: int = 0
    payable_total: float = 0.0
    payable_overdue: float = 0.0
    payable_overdue_count: int = 0
    margin_year: float = 0.0
    margin_year_pct: float | None = None
    margin_unknown_lines: int = 0       # pozycje bez zakupu i receptury - liczone z kosztem 0
    margin_estimated: bool = False      # czesc kosztu szacowana (koszt z receptury / sredniej ceny)
    stock_value_fifo: float = 0.0
    late_orders: int = 0


class FinanceSummaryService:
    """Liczby do dashboardu finansowego: naleznosci, zobowiazania, marza, przeplyw pieniedzy."""

    def __init__(self) -> None:
        self._receivables = ReceivablesService()
        self._payables = PayablesService()
        self._costing = CostingService()

    # ------------------------------------------------------------------
    @staticmethod
    def aging(invoices, today: date | None = None) -> list[float]:
        """Salda nieoplaconych faktur w koszykach wg dni po terminie (4 wartosci, patrz AGING_LABELS)."""
        today = today or date.today()
        buckets = [0.0, 0.0, 0.0, 0.0]
        for inv in invoices:
            if inv.balance <= EPS:
                continue
            days = (today - date.fromisoformat(inv.due_date)).days if inv.due_date else 0
            idx = 0 if days <= 0 else 1 if days <= 30 else 2 if days <= 60 else 3
            buckets[idx] += inv.balance
        return buckets

    @staticmethod
    def monthly_margin(sale_costs, months: list[str]) -> list[float]:
        """Marza wg FIFO per miesiac - tylko pozycje ze znanym kosztem."""
        out = {m: 0.0 for m in months}
        for s in sale_costs:
            key = s.date[:7]
            if key in out:
                out[key] += s.margin
        return [out[m] for m in months]

    # ------------------------------------------------------------------
    def cashflow(self, months: list[str]) -> tuple[list[float], list[float]]:
        """(wplaty od klientow, platnosci dla dostawcow) per miesiac - bez wplat z salda poczatkowego."""
        def fetch(table: str) -> dict[str, float]:
            with connect() as conn:
                rows = conn.execute(
                    f"SELECT strftime('%Y-%m', paid_at) AS m, SUM(amount) FROM {table} "
                    "WHERE note != ? GROUP BY m", (LEGACY_NOTE,)).fetchall()
            return {r[0]: float(r[1]) for r in rows}
        incoming, outgoing = fetch("invoice_payments"), fetch("purchase_payments")
        return [incoming.get(m, 0.0) for m in months], [outgoing.get(m, 0.0) for m in months]

    def top_clients(self, year: int, limit: int = 5) -> list[tuple[str, float]]:
        with connect() as conn:
            rows = conn.execute(
                """
                SELECT c.name, SUM(s.total) AS revenue
                FROM sales_net s JOIN clients c ON c.id = s.client_id
                WHERE strftime('%Y', s.created_at) = ?
                GROUP BY s.client_id ORDER BY revenue DESC LIMIT ?
                """, (str(year), limit)).fetchall()
        return [(r["name"], float(r["revenue"])) for r in rows]

    def overview(self, today: date | None = None) -> Overview:
        today = today or date.today()
        out = Overview()
        invoices = self._receivables.list_invoices(today)
        for inv in invoices:
            if inv.balance > EPS:
                out.receivable_total += inv.balance
                if inv.status == OVERDUE:
                    out.receivable_overdue += inv.balance
                    out.receivable_overdue_count += 1
        for doc in self._payables.list_invoices(today):
            if doc.balance > EPS:
                out.payable_total += doc.balance
                if doc.status == OVERDUE:
                    out.payable_overdue += doc.balance
                    out.payable_overdue_count += 1

        result = self._costing.compute()
        year_sales = [s for s in result.sales if s.date[:4] == str(today.year)]
        revenue = sum(s.revenue for s in year_sales)
        out.margin_year = revenue - sum(s.cost for s in year_sales)
        out.margin_year_pct = out.margin_year / revenue * 100 if revenue else None
        out.margin_unknown_lines = sum(1 for s in year_sales if s.zero_cost)    # koszt przyjety jako 0
        out.margin_estimated = any(s.status == "est" for s in year_sales)

        with connect() as conn:
            stock = conn.execute(
                "SELECT id, stock_quantity FROM items WHERE item_type != 'usluga'").fetchall()
            out.late_orders = conn.execute(
                "SELECT COUNT(*) FROM customer_orders WHERE status IN ('nowe', 'potwierdzone') "
                "AND due_date != '' AND due_date < ?", (today.isoformat(),)).fetchone()[0]
        out.stock_value_fifo = sum(result.fifo_stock_value(r["id"], r["stock_quantity"])[0] for r in stock)
        return out

    def sale_costs(self):
        return self._costing.compute().sales
