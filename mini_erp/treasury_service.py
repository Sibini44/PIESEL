from __future__ import annotations

import sqlite3

from mini_erp.database import connect
from mini_erp.models import TreasuryAccount, TreasuryTransaction


class TreasuryError(Exception):
    pass


class TreasuryService:
    """Prosty treasury dla mikroprzedsiebiorcy - konta + transakcje
    przychod/koszt. Celowo bez planu kont i dekretacji (patrz wczesniejsze
    ustalenia projektowe modulu finansowego). Saldo konta NIE jest trzymane
    w bazie - liczone przy kazdym odczycie jako opening_balance + suma
    przychodow - suma kosztow, zeby nie bylo ryzyka rozjazdu przy usuwaniu/
    edycji transakcji."""

    def create_account(self, *, name: str, account_type: str = "bank",
                        opening_balance: float = 0.0, note: str = "") -> None:
        if not name.strip():
            raise ValueError("Nazwa konta jest wymagana.")
        if account_type not in {"bank", "gotowka"}:
            raise ValueError("Niepoprawny typ konta.")

        with connect() as connection:
            connection.execute(
                """
                INSERT INTO treasury_accounts (name, account_type, opening_balance, note)
                VALUES (?, ?, ?, ?)
                """,
                (name.strip(), account_type, opening_balance, note.strip()),
            )

    def update_account(self, account_id: int, **fields: object) -> None:
        if not fields:
            return
        allowed = {"name", "account_type", "opening_balance", "note"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Nieznane pola: {', '.join(sorted(unknown))}")

        if "name" in fields:
            name = str(fields["name"]).strip()
            if not name:
                raise ValueError("Nazwa konta jest wymagana.")
            fields["name"] = name
        if "account_type" in fields and fields["account_type"] not in {"bank", "gotowka"}:
            raise ValueError("Niepoprawny typ konta.")

        assignments = ", ".join(f"{column} = ?" for column in fields)
        values = [*fields.values(), account_id]
        with connect() as connection:
            cursor = connection.execute(
                f"UPDATE treasury_accounts SET {assignments} WHERE id = ?", values
            )
            if cursor.rowcount == 0:
                raise TreasuryError("Nie znaleziono konta.")

    def delete_account(self, account_id: int) -> None:
        try:
            with connect() as connection:
                connection.execute("DELETE FROM treasury_accounts WHERE id = ?", (account_id,))
        except sqlite3.IntegrityError as exc:
            raise TreasuryError("Nie mozna usunac konta, ktore ma zapisane transakcje.") from exc

    def list_accounts(self) -> list[TreasuryAccount]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    a.id, a.name, a.account_type, a.opening_balance, a.note,
                    a.opening_balance
                        + COALESCE((SELECT SUM(amount) FROM treasury_transactions
                                    WHERE account_id = a.id AND direction = 'przychod'), 0)
                        - COALESCE((SELECT SUM(amount) FROM treasury_transactions
                                    WHERE account_id = a.id AND direction = 'koszt'), 0)
                        AS balance
                FROM treasury_accounts a
                ORDER BY a.name
                """
            ).fetchall()
        return [TreasuryAccount(**dict(row)) for row in rows]

    def record_transaction(self, *, account_id: int, direction: str, amount: float,
                            category: str = "", is_tax_deductible: bool = False,
                            note: str = "", date: str | None = None) -> None:
        if direction not in {"przychod", "koszt"}:
            raise ValueError("Niepoprawny kierunek transakcji.")
        if amount <= 0:
            raise ValueError("Kwota musi byc wieksza od zera.")

        with connect() as connection:
            account = connection.execute(
                "SELECT id FROM treasury_accounts WHERE id = ?", (account_id,)
            ).fetchone()
            if account is None:
                raise TreasuryError("Wybierz poprawne konto.")

            params = (account_id, direction, amount, category.strip(), int(is_tax_deductible), note.strip())
            if date:
                connection.execute(
                    """INSERT INTO treasury_transactions
                       (account_id, direction, amount, category, is_tax_deductible, note, date)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (*params, date),
                )
            else:
                connection.execute(
                    """INSERT INTO treasury_transactions
                       (account_id, direction, amount, category, is_tax_deductible, note)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    params,
                )

    def delete_transaction(self, transaction_id: int) -> None:
        with connect() as connection:
            connection.execute("DELETE FROM treasury_transactions WHERE id = ?", (transaction_id,))

    def list_transactions(self, account_id: int | None = None) -> list[TreasuryTransaction]:
        query = """
            SELECT t.id, t.account_id, a.name AS account_name, t.date, t.direction,
                   t.amount, t.category, t.is_tax_deductible, t.note, t.created_at
            FROM treasury_transactions t
            JOIN treasury_accounts a ON a.id = t.account_id
        """
        params: tuple[object, ...] = ()
        if account_id:
            query += " WHERE t.account_id = ?"
            params = (account_id,)
        query += " ORDER BY t.date DESC, t.id DESC"

        with connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [TreasuryTransaction(**dict(row)) for row in rows]

    def totals(self) -> dict:
        """Sumaryczny przychod/koszt/saldo na wszystkich kontach - do dashboardu."""
        accounts = self.list_accounts()
        return {
            "balance_total": sum(a.balance for a in accounts),
            "accounts_count": len(accounts),
        }
