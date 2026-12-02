from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from mini_erp.costing_service import CostingService
from mini_erp.database import connect
from mini_erp.receivables_service import ReceivablesService

REVENUE, RESULT, MARGIN, OVERDUE = "revenue", "result", "margin_pct", "overdue_max"
TYPE_LABELS = {
    REVENUE: "Przychód netto",
    RESULT: "Wynik (przychód − zakupy)",
    MARGIN: "Marża FIFO (%)",
    OVERDUE: "Zaległe należności (limit)",
}
UNITS = {REVENUE: "zł", RESULT: "zł", MARGIN: "%", OVERDUE: "zł"}
RUNNING, DONE, FAILED = "w toku", "osiągnięty", "nieosiągnięty"


class GoalError(Exception):
    pass


@dataclass
class Goal:
    id: int
    title: str
    goal_type: str
    target: float
    date_from: str
    date_to: str
    value: float = 0.0          # bieżąca wartość miary w okresie celu
    pct: int = 0                # postęp do paska (0-100)
    status: str = RUNNING
    days_left: int = 0
    expected_pct: int = 0       # ile "powinno" być wg upływu czasu (dla celów narastających)
    on_track: bool = True

    @property
    def unit(self) -> str:
        return UNITS[self.goal_type]

    @property
    def is_limit(self) -> bool:
        return self.goal_type == OVERDUE


class GoalsService:
    """Cele finansowe z terminem. Postęp liczony na żywo z istniejących danych (bez osobnego dziennika):
    przychód i wynik z sales_net/purchases, marża z kosztów FIFO, zaległości z Należności."""

    def create_goal(self, title: str, goal_type: str, target: float, date_from: str, date_to: str) -> int:
        title = (title or "").strip()
        if not title:
            raise GoalError("Podaj nazwę celu.")
        if goal_type not in TYPE_LABELS:
            raise GoalError("Nieznany rodzaj celu.")
        if target < 0 or (target == 0 and goal_type != OVERDUE):
            raise GoalError("Wartość docelowa musi być większa od zera.")
        if goal_type == MARGIN and target > 100:
            raise GoalError("Marża docelowa nie może przekraczać 100%.")
        if date_from > date_to:
            raise GoalError("Data „Od” jest późniejsza niż „Do”.")
        with connect() as conn:
            return conn.execute(
                "INSERT INTO goals (title, goal_type, target, date_from, date_to) VALUES (?, ?, ?, ?, ?)",
                (title, goal_type, float(target), date_from, date_to)).lastrowid

    def delete_goal(self, goal_id: int) -> None:
        with connect() as conn:
            conn.execute("DELETE FROM goals WHERE id = ?", (goal_id,))

    def list_goals(self, today: date | None = None) -> list[Goal]:
        today = today or date.today()
        with connect() as conn:
            rows = conn.execute("SELECT * FROM goals ORDER BY date_to, id").fetchall()
        goals = [Goal(r["id"], r["title"], r["goal_type"], float(r["target"]), r["date_from"], r["date_to"])
                 for r in rows]
        if not goals:
            return goals
        costing = None
        overdue = None
        for g in goals:
            if g.goal_type == MARGIN and costing is None:
                costing = CostingService().compute().sales
            if g.goal_type == OVERDUE and overdue is None:
                overdue = sum(i.balance for i in ReceivablesService().list_invoices(today) if i.days_overdue > 0)
            self._evaluate(g, today, costing or [], overdue or 0.0)
        return goals

    # ------------------------------------------------------------------

    @staticmethod
    def _period_sum(conn, sql: str, g: Goal) -> float:
        return float(conn.execute(sql, (g.date_from, g.date_to)).fetchone()[0] or 0.0)

    def _evaluate(self, g: Goal, today: date, sales_costs, overdue: float) -> None:
        with connect() as conn:
            if g.goal_type in (REVENUE, RESULT):
                revenue = self._period_sum(
                    conn, "SELECT SUM(total) FROM sales_net WHERE date(created_at) BETWEEN ? AND ?", g)
                if g.goal_type == REVENUE:
                    g.value = revenue
                else:
                    g.value = revenue - self._period_sum(
                        conn, "SELECT SUM(total) FROM purchases WHERE date(created_at) BETWEEN ? AND ?", g)
        if g.goal_type == MARGIN:
            rows = [s for s in sales_costs if g.date_from <= s.date <= g.date_to and not s.unknown_qty]
            revenue = sum(s.revenue for s in rows)
            g.value = (revenue - sum(s.cost for s in rows)) / revenue * 100 if revenue else 0.0
        elif g.goal_type == OVERDUE:
            g.value = overdue

        end = date.fromisoformat(g.date_to)
        start = date.fromisoformat(g.date_from)
        g.days_left = (end - today).days
        span = max(1, (end - start).days + 1)
        elapsed = min(span, max(0, (today - start).days + 1))
        g.expected_pct = int(elapsed / span * 100)

        if g.is_limit:
            met = g.value <= g.target + 1e-9
            g.pct = 100 if met else (int(g.target / g.value * 100) if g.value else 100)
            g.status = (DONE if met else FAILED) if g.days_left < 0 else RUNNING
            g.on_track = met
        else:
            g.pct = int(g.value / g.target * 100) if g.target else 0
            if g.value >= g.target:
                g.status = DONE
            else:
                g.status = FAILED if g.days_left < 0 else RUNNING
            # margina to srednia, nie suma - "planowy" postep dla niej nie ma sensu
            g.on_track = g.status == DONE or g.goal_type == MARGIN or g.pct >= g.expected_pct - 5
