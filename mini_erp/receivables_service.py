from __future__ import annotations

from dataclasses import dataclass
from datetime import date

from mini_erp.database import connect

PAID = "Opłacona"
PARTIAL = "Częściowo"
UNPAID = "Nieopłacona"
OVERDUE = "Po terminie"

EPS = 0.005   # tolerancja groszowa przy porownywaniu kwot


class ReceivablesError(Exception):
    pass


@dataclass
class InvoiceDebt:
    invoice_number: str
    client_id: int
    client_name: str
    issued: str          # RRRR-MM-DD
    due_date: str        # RRRR-MM-DD
    total: float
    paid: float
    status: str
    days_overdue: int    # > 0 tylko dla faktur po terminie

    @property
    def balance(self) -> float:
        return max(0.0, round(self.total - self.paid, 2))


@dataclass
class Payment:
    id: int
    invoice_number: str
    amount: float
    paid_at: str
    note: str


@dataclass
class ClientDebt:
    client_id: int
    client_name: str
    invoices: int          # liczba faktur z saldem > 0
    balance: float         # razem do zaplaty
    overdue: float         # w tym po terminie
    oldest_due: str        # najstarszy termin (RRRR-MM-DD) lub ""


def compute_status(total: float, paid: float, due_date: str, today: date) -> tuple[str, int]:
    """(status, dni_po_terminie). Po terminie ma pierwszenstwo przed 'Czesciowo'."""
    balance = total - paid
    if balance <= EPS:
        return PAID, 0
    try:
        overdue_days = (today - date.fromisoformat(due_date)).days
    except ValueError:
        overdue_days = 0
    if overdue_days > 0:
        return OVERDUE, overdue_days
    return (PARTIAL if paid > EPS else UNPAID), 0


class ReceivablesService:
    def list_invoices(self, today: date | None = None) -> list[InvoiceDebt]:
        today = today or date.today()
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT s.invoice_number,
                       s.client_id,
                       c.name AS client_name,
                       date(MIN(s.created_at)) AS issued,
                       COALESCE(t.due_date, date(MIN(s.created_at))) AS due_date,
                       SUM(s.total) - COALESCE((SELECT SUM(l.total) FROM credit_note_lines l JOIN credit_notes n ON n.id = l.note_id WHERE n.invoice_number = s.invoice_number), 0) AS total,
                       COALESCE((SELECT SUM(p.amount) FROM invoice_payments p
                                 WHERE p.invoice_number = s.invoice_number), 0) AS paid
                FROM sales s
                JOIN clients c ON c.id = s.client_id
                LEFT JOIN invoice_terms t ON t.invoice_number = s.invoice_number
                GROUP BY s.invoice_number
                ORDER BY MIN(s.created_at) DESC, s.invoice_number DESC
                """
            ).fetchall()
        result = []
        for r in rows:
            total, paid = float(r["total"]), float(r["paid"])
            status, days = compute_status(total, paid, r["due_date"], today)
            result.append(InvoiceDebt(r["invoice_number"], r["client_id"], r["client_name"],
                                      r["issued"], r["due_date"], total, paid, status, days))
        return result

    def client_debts(self, today: date | None = None) -> list[ClientDebt]:
        """Kto ile jest winien - tylko klienci z saldem > 0, najwieksze zadluzenie na gorze."""
        by_client: dict[int, ClientDebt] = {}
        for inv in self.list_invoices(today):
            if inv.balance <= EPS:
                continue
            debt = by_client.setdefault(inv.client_id, ClientDebt(inv.client_id, inv.client_name, 0, 0.0, 0.0, ""))
            debt.invoices += 1
            debt.balance += inv.balance
            if inv.status == OVERDUE:
                debt.overdue += inv.balance
            if not debt.oldest_due or inv.due_date < debt.oldest_due:
                debt.oldest_due = inv.due_date
        return sorted(by_client.values(), key=lambda d: (-d.overdue, -d.balance))

    def list_payments(self, invoice_number: str) -> list[Payment]:
        with connect() as connection:
            rows = connection.execute(
                "SELECT id, invoice_number, amount, paid_at, note FROM invoice_payments "
                "WHERE invoice_number = ? ORDER BY paid_at, id",
                (invoice_number,),
            ).fetchall()
        return [Payment(**dict(r)) for r in rows]

    def add_payment(self, invoice_number: str, amount: float, paid_at: str | None = None,
                    note: str = "") -> None:
        if amount <= 0:
            raise ReceivablesError("Kwota wpłaty musi być większa od zera.")
        with connect() as connection:
            row = connection.execute(
                "SELECT SUM(s.total) - "+"COALESCE((SELECT SUM(l.total) FROM credit_note_lines l JOIN credit_notes n ON n.id = l.note_id WHERE n.invoice_number = ?), 0)"+" AS total FROM sales s WHERE s.invoice_number = ?", (invoice_number, invoice_number)
            ).fetchone()
            if row is None or row["total"] is None:
                raise ReceivablesError("Nie znaleziono faktury.")
            paid = connection.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM invoice_payments WHERE invoice_number = ?",
                (invoice_number,),
            ).fetchone()[0]
            balance = float(row["total"]) - float(paid)
            if amount > balance + EPS:
                raise ReceivablesError(
                    f"Wpłata ({amount:.2f}) jest większa niż saldo faktury ({max(balance, 0):.2f}).")
            connection.execute(
                "INSERT INTO invoice_payments (invoice_number, amount, paid_at, note) "
                "VALUES (?, ?, COALESCE(?, date('now', 'localtime')), ?)",
                (invoice_number, round(amount, 2), paid_at, note.strip()),
            )

    def mark_paid(self, invoice_number: str, paid_at: str | None = None) -> None:
        """Wplata na cale pozostale saldo."""
        inv = next((i for i in self.list_invoices() if i.invoice_number == invoice_number), None)
        if inv is None:
            raise ReceivablesError("Nie znaleziono faktury.")
        if inv.balance <= EPS:
            return
        self.add_payment(invoice_number, inv.balance, paid_at, "Rozliczenie salda")

    def delete_payment(self, payment_id: int) -> None:
        with connect() as connection:
            connection.execute("DELETE FROM invoice_payments WHERE id = ?", (payment_id,))

    def set_due_date(self, invoice_number: str, due_date: str) -> None:
        try:
            date.fromisoformat(due_date)
        except ValueError:
            raise ReceivablesError("Niepoprawna data terminu.") from None
        with connect() as connection:
            exists = connection.execute(
                "SELECT 1 FROM sales WHERE invoice_number = ? LIMIT 1", (invoice_number,)
            ).fetchone()
            if exists is None:
                raise ReceivablesError("Nie znaleziono faktury.")
            connection.execute(
                "INSERT INTO invoice_terms (invoice_number, due_date) VALUES (?, ?) "
                "ON CONFLICT(invoice_number) DO UPDATE SET due_date = excluded.due_date",
                (invoice_number, due_date),
            )

    def overdue_invoices(self, today: date | None = None) -> list[InvoiceDebt]:
        return [i for i in self.list_invoices(today) if i.status == OVERDUE]
