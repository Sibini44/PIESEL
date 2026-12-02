from __future__ import annotations

from mini_erp.database import connect
from mini_erp.models import ExternalReceipt, ExternalReceiptLine


class ReceiptError(Exception):
    pass


class ReceiptService:
    # ------------------------------------------------------------------
    # Nagłówki dokumentów PZ
    # ------------------------------------------------------------------

    def create_receipt(self, *, supplier: str = "", date: str = "",
                       doc_number: str = "", note: str = "") -> int:
        with connect() as conn:
            # Auto-numer jeśli nie podano
            if not doc_number.strip():
                from datetime import date as dt
                year = dt.today().year
                last = conn.execute(
                    "SELECT doc_number FROM external_receipts "
                    "WHERE doc_number LIKE ? ORDER BY id DESC LIMIT 1",
                    (f"PZ/{year}/%",),
                ).fetchone()
                n = int(last["doc_number"].rsplit("/", 1)[-1]) + 1 if last else 1
                doc_number = f"PZ/{year}/{n}"

            from datetime import date as dt2
            used_date = date or dt2.today().strftime("%Y-%m-%d")

            cur = conn.execute(
                "INSERT INTO external_receipts (doc_number, supplier, date, status, note) "
                "VALUES (?,?,?,'robocze',?)",
                (doc_number.strip(), supplier.strip(), used_date, note.strip()),
            )
            return cur.lastrowid

    def update_receipt(self, receipt_id: int, **fields) -> None:
        allowed = {"doc_number", "supplier", "date", "note"}
        bad = set(fields) - allowed
        if bad:
            raise ReceiptError(f"Nieznane pola: {', '.join(bad)}")
        receipt = self._get(receipt_id)
        if receipt["status"] == "zatwierdzone":
            raise ReceiptError("Nie można edytować zatwierdzonego dokumentu.")
        if not fields:
            return
        assignments = ", ".join(f"{c}=?" for c in fields)
        with connect() as conn:
            conn.execute(
                f"UPDATE external_receipts SET {assignments} WHERE id=?",
                [*fields.values(), receipt_id],
            )

    def delete_receipt(self, receipt_id: int) -> None:
        receipt = self._get(receipt_id)
        if receipt["status"] == "zatwierdzone":
            raise ReceiptError(
                "Nie można usunąć zatwierdzonego dokumentu. "
                "Cofnij zatwierdzenie przed usunięciem."
            )
        with connect() as conn:
            conn.execute("DELETE FROM external_receipts WHERE id=?", (receipt_id,))

    def confirm_receipt(self, receipt_id: int) -> None:
        """Zatwierdza dokument PZ — dodaje ilości do stanów magazynowych.
        Operacja jest idempotentna: dwukrotne zatwierdzenie zgłosi błąd."""
        receipt = self._get(receipt_id)
        if receipt["status"] == "zatwierdzone":
            raise ReceiptError("Dokument jest już zatwierdzony.")
        with connect() as conn:
            lines = conn.execute(
                "SELECT * FROM external_receipt_lines WHERE receipt_id=?",
                (receipt_id,),
            ).fetchall()
            if not lines:
                raise ReceiptError("Dokument nie ma żadnych pozycji.")
            for line in lines:
                conn.execute(
                    "UPDATE items SET stock_quantity = stock_quantity + ? WHERE id=?",
                    (line["quantity"], line["item_id"]),
                )
            conn.execute(
                "UPDATE external_receipts SET status='zatwierdzone' WHERE id=?",
                (receipt_id,),
            )

    def unconfirm_receipt(self, receipt_id: int) -> None:
        """Cofa zatwierdzenie — odejmuje ilości z magazynu."""
        receipt = self._get(receipt_id)
        if receipt["status"] != "zatwierdzone":
            raise ReceiptError("Dokument nie jest zatwierdzony.")
        with connect() as conn:
            lines = conn.execute(
                "SELECT * FROM external_receipt_lines WHERE receipt_id=?",
                (receipt_id,),
            ).fetchall()
            for line in lines:
                item = conn.execute(
                    "SELECT stock_quantity, unit FROM items WHERE id=?",
                    (line["item_id"],),
                ).fetchone()
                if item and item["stock_quantity"] < line["quantity"]:
                    raise ReceiptError(
                        f"Nie można cofnąć — stan magazynu jest niższy niż "
                        f"ilość na dokumencie ({item['stock_quantity']:.3f} {item['unit']})."
                    )
                conn.execute(
                    "UPDATE items SET stock_quantity = stock_quantity - ? WHERE id=?",
                    (line["quantity"], line["item_id"]),
                )
            conn.execute(
                "UPDATE external_receipts SET status='robocze' WHERE id=?",
                (receipt_id,),
            )

    def list_receipts(self) -> list[ExternalReceipt]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM external_receipts ORDER BY date DESC, id DESC"
            ).fetchall()
        return [ExternalReceipt(**dict(r)) for r in rows]

    # ------------------------------------------------------------------
    # Pozycje dokumentów PZ
    # ------------------------------------------------------------------

    def add_line(self, *, receipt_id: int, item_id: int,
                 quantity: float, note: str = "") -> None:
        if quantity <= 0:
            raise ReceiptError("Ilość musi być większa od zera.")
        receipt = self._get(receipt_id)
        if receipt["status"] == "zatwierdzone":
            raise ReceiptError("Nie można dodać pozycji do zatwierdzonego dokumentu.")
        with connect() as conn:
            item = conn.execute(
                "SELECT id, item_type FROM items WHERE id=?", (item_id,)
            ).fetchone()
            if not item:
                raise ReceiptError("Nie znaleziono pozycji magazynowej.")
            conn.execute(
                "INSERT INTO external_receipt_lines "
                "(receipt_id, item_id, quantity, note) VALUES (?,?,?,?)",
                (receipt_id, item_id, quantity, note.strip()),
            )

    def update_line(self, line_id: int, quantity: float,
                    note: str = "") -> None:
        if quantity <= 0:
            raise ReceiptError("Ilość musi być większa od zera.")
        with connect() as conn:
            line = conn.execute(
                "SELECT receipt_id FROM external_receipt_lines WHERE id=?",
                (line_id,),
            ).fetchone()
            if not line:
                raise ReceiptError("Nie znaleziono pozycji.")
            receipt = self._get(line["receipt_id"])
            if receipt["status"] == "zatwierdzone":
                raise ReceiptError("Nie można edytować pozycji zatwierdzonego dokumentu.")
            conn.execute(
                "UPDATE external_receipt_lines SET quantity=?, note=? WHERE id=?",
                (quantity, note.strip(), line_id),
            )

    def delete_line(self, line_id: int) -> None:
        with connect() as conn:
            line = conn.execute(
                "SELECT receipt_id FROM external_receipt_lines WHERE id=?",
                (line_id,),
            ).fetchone()
            if not line:
                return
            receipt = self._get(line["receipt_id"])
            if receipt["status"] == "zatwierdzone":
                raise ReceiptError("Nie można usunąć pozycji zatwierdzonego dokumentu.")
            conn.execute("DELETE FROM external_receipt_lines WHERE id=?", (line_id,))

    def list_lines(self, receipt_id: int) -> list[ExternalReceiptLine]:
        with connect() as conn:
            rows = conn.execute("""
                SELECT
                    erl.id, erl.receipt_id,
                    er.doc_number,
                    erl.item_id, i.name AS item_name, i.unit AS item_unit,
                    erl.quantity, erl.note
                FROM external_receipt_lines erl
                JOIN external_receipts er ON er.id = erl.receipt_id
                JOIN items i ON i.id = erl.item_id
                WHERE erl.receipt_id=?
                ORDER BY erl.id
            """, (receipt_id,)).fetchall()
        return [ExternalReceiptLine(**dict(r)) for r in rows]

    def list_all_lines(self) -> list[ExternalReceiptLine]:
        """Wszystkie pozycje — do widoku zbiorczego."""
        with connect() as conn:
            rows = conn.execute("""
                SELECT
                    erl.id, erl.receipt_id,
                    er.doc_number,
                    erl.item_id, i.name AS item_name, i.unit AS item_unit,
                    erl.quantity, erl.note
                FROM external_receipt_lines erl
                JOIN external_receipts er ON er.id = erl.receipt_id
                JOIN items i ON i.id = erl.item_id
                ORDER BY er.date DESC, erl.id DESC
            """).fetchall()
        return [ExternalReceiptLine(**dict(r)) for r in rows]

    # ------------------------------------------------------------------
    # Pomocnicze
    # ------------------------------------------------------------------

    def _get(self, receipt_id: int):
        with connect() as conn:
            row = conn.execute(
                "SELECT * FROM external_receipts WHERE id=?", (receipt_id,)
            ).fetchone()
        if not row:
            raise ReceiptError("Nie znaleziono dokumentu PZ.")
        return row
