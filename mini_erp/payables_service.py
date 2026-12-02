from __future__ import annotations

from datetime import date

from mini_erp.database import connect
from mini_erp.receivables_service import (
    EPS, OVERDUE, ClientDebt, InvoiceDebt, Payment, ReceivablesError, compute_status,
)

# Zobowiazania to lustro naleznosci: te same statusy i klasy wynikowe (InvoiceDebt, Payment,
# ClientDebt), dzieki czemu ten sam widok (ReceivablesView) obsluguje obie strony.
# Dokumentem jest zakup; jego "numer" to ZAK/<id>. "Klientem" jest dostawca.

PayablesError = ReceivablesError
PREFIX = "ZAK/"


def doc_number(purchase_id: int) -> str:
    return f"{PREFIX}{purchase_id}"


def purchase_id_of(number: str) -> int:
    try:
        return int(number.rsplit("/", 1)[-1])
    except ValueError:
        raise PayablesError("Niepoprawny numer zakupu.") from None


class PayablesService:
    def list_invoices(self, today: date | None = None) -> list[InvoiceDebt]:
        today = today or date.today()
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT p.id,
                       COALESCE(p.client_id, 0) AS client_id,
                       p.supplier,
                       date(p.created_at) AS issued,
                       COALESCE(t.due_date, date(p.created_at)) AS due_date,
                       p.total,
                       COALESCE((SELECT SUM(x.amount) FROM purchase_payments x
                                 WHERE x.purchase_id = p.id), 0) AS paid
                FROM purchases p
                LEFT JOIN purchase_terms t ON t.purchase_id = p.id
                ORDER BY p.created_at DESC, p.id DESC
                """
            ).fetchall()
        result = []
        for r in rows:
            total, paid = float(r["total"]), float(r["paid"])
            status, days = compute_status(total, paid, r["due_date"], today)
            result.append(InvoiceDebt(doc_number(r["id"]), r["client_id"], r["supplier"] or "(bez nazwy)",
                                      r["issued"], r["due_date"], total, paid, status, days))
        return result

    def client_debts(self, today: date | None = None) -> list[ClientDebt]:
        """Komu ile jestesmy winni - grupowanie po dostawcy (nazwa bez rozroznienia wielkosci liter)."""
        by_supplier: dict[str, ClientDebt] = {}
        for inv in self.list_invoices(today):
            if inv.balance <= EPS:
                continue
            key = inv.client_name.strip().lower()
            debt = by_supplier.setdefault(key, ClientDebt(inv.client_id, inv.client_name, 0, 0.0, 0.0, ""))
            debt.invoices += 1
            debt.balance += inv.balance
            if inv.status == OVERDUE:
                debt.overdue += inv.balance
            if not debt.oldest_due or inv.due_date < debt.oldest_due:
                debt.oldest_due = inv.due_date
        return sorted(by_supplier.values(), key=lambda d: (-d.overdue, -d.balance))

    def list_payments(self, number: str) -> list[Payment]:
        pid = purchase_id_of(number)
        with connect() as connection:
            rows = connection.execute(
                "SELECT id, purchase_id, amount, paid_at, note FROM purchase_payments "
                "WHERE purchase_id = ? ORDER BY paid_at, id", (pid,)).fetchall()
        return [Payment(r["id"], number, r["amount"], r["paid_at"], r["note"]) for r in rows]

    def add_payment(self, number: str, amount: float, paid_at: str | None = None, note: str = "") -> None:
        if amount <= 0:
            raise PayablesError("Kwota płatności musi być większa od zera.")
        pid = purchase_id_of(number)
        with connect() as connection:
            row = connection.execute("SELECT total FROM purchases WHERE id = ?", (pid,)).fetchone()
            if row is None:
                raise PayablesError("Nie znaleziono zakupu.")
            paid = connection.execute(
                "SELECT COALESCE(SUM(amount), 0) FROM purchase_payments WHERE purchase_id = ?", (pid,)
            ).fetchone()[0]
            balance = float(row["total"]) - float(paid)
            if amount > balance + EPS:
                raise PayablesError(
                    f"Płatność ({amount:.2f}) jest większa niż saldo zakupu ({max(balance, 0):.2f}).")
            connection.execute(
                "INSERT INTO purchase_payments (purchase_id, amount, paid_at, note) "
                "VALUES (?, ?, COALESCE(?, date('now', 'localtime')), ?)",
                (pid, round(amount, 2), paid_at, note.strip()))

    def mark_paid(self, number: str, paid_at: str | None = None) -> None:
        inv = next((i for i in self.list_invoices() if i.invoice_number == number), None)
        if inv is None:
            raise PayablesError("Nie znaleziono zakupu.")
        if inv.balance > EPS:
            self.add_payment(number, inv.balance, paid_at, "Rozliczenie salda")

    def delete_payment(self, payment_id: int) -> None:
        with connect() as connection:
            connection.execute("DELETE FROM purchase_payments WHERE id = ?", (payment_id,))

    def set_due_date(self, number: str, due_date: str) -> None:
        try:
            date.fromisoformat(due_date)
        except ValueError:
            raise PayablesError("Niepoprawna data terminu.") from None
        pid = purchase_id_of(number)
        with connect() as connection:
            if connection.execute("SELECT 1 FROM purchases WHERE id = ?", (pid,)).fetchone() is None:
                raise PayablesError("Nie znaleziono zakupu.")
            connection.execute(
                "INSERT INTO purchase_terms (purchase_id, due_date) VALUES (?, ?) "
                "ON CONFLICT(purchase_id) DO UPDATE SET due_date = excluded.due_date", (pid, due_date))

    def overdue_invoices(self, today: date | None = None) -> list[InvoiceDebt]:
        return [i for i in self.list_invoices(today) if i.status == OVERDUE]
