from __future__ import annotations

from mini_erp.database import connect
from mini_erp.models import Contact


class ContactError(Exception):
    pass


class ContactService:
    def create_contact(
        self,
        *,
        first_name: str = "",
        last_name: str = "",
        company: str = "",
        phone: str = "",
        email: str = "",
        address: str = "",
        note: str = "",
    ) -> None:
        first_name = first_name.strip()
        last_name = last_name.strip()
        company = company.strip()
        if not first_name and not last_name and not company:
            raise ValueError("Podaj imię i nazwisko lub nazwę firmy.")
        with connect() as connection:
            connection.execute(
                """
                INSERT INTO contacts
                    (first_name, last_name, company, phone, email, address, note)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (first_name, last_name, company,
                 phone.strip(), email.strip(), address.strip(), note.strip()),
            )

    def update_contact(self, contact_id: int, **fields: object) -> None:
        if not fields:
            return
        allowed = {"first_name", "last_name", "company", "phone", "email", "address", "note"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Nieznane pola: {', '.join(sorted(unknown))}")

        for key in ("first_name", "last_name", "company", "phone", "email", "address", "note"):
            if key in fields:
                fields[key] = str(fields[key]).strip()

        assignments = ", ".join(f"{col} = ?" for col in fields)
        values = [*fields.values(), contact_id]
        with connect() as connection:
            cursor = connection.execute(
                f"UPDATE contacts SET {assignments} WHERE id = ?", values
            )
            if cursor.rowcount == 0:
                raise ContactError("Nie znaleziono kontaktu.")

    def delete_contact(self, contact_id: int) -> None:
        with connect() as connection:
            connection.execute("DELETE FROM contacts WHERE id = ?", (contact_id,))

    def list_contacts(self, search: str = "") -> list[Contact]:
        search = search.strip()
        if search:
            pattern = f"%{search}%"
            query = """
                SELECT * FROM contacts
                WHERE first_name LIKE ? OR last_name LIKE ?
                   OR company LIKE ? OR phone LIKE ? OR email LIKE ?
                ORDER BY last_name, first_name, company
            """
            params = (pattern, pattern, pattern, pattern, pattern)
        else:
            query = "SELECT * FROM contacts ORDER BY last_name, first_name, company"
            params = ()
        with connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [Contact(**dict(row)) for row in rows]
