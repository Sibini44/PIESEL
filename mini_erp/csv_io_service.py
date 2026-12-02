from __future__ import annotations

import csv
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from mini_erp.database import connect
from mini_erp.payables_service import PayablesService
from mini_erp.receivables_service import ReceivablesService

DELIMITER = ";"          # Excel w polskim Windows otwiera CSV z ';' i przecinkiem dziesietnym
SERVICE_TYPE = "usluga"

# klucz eksportu -> (etykieta w oknie, nazwa pliku)
EXPORTS = {
    "sales_register":     ("Rejestr sprzedaży (faktury)", "rejestr_sprzedazy"),
    "purchases_register": ("Rejestr zakupów (dokumenty ZAK)", "rejestr_zakupow"),
    "sales_lines":        ("Sprzedaż – pozycje faktur", "sprzedaz_pozycje"),
    "purchases_lines":    ("Zakupy – pozycje", "zakupy_pozycje"),
    "clients":            ("Klienci", "klienci"),
    "prices":             ("Cennik", "cennik"),
    "items":              ("Magazyn (stany i minima)", "magazyn"),
}
PERIOD_EXPORTS = {"sales_register", "purchases_register", "sales_lines", "purchases_lines"}


# ----------------------------------------------------------------------
# Pomocnicze
# ----------------------------------------------------------------------

def _fold(text: str) -> str:
    text = unicodedata.normalize("NFKD", (text or "").replace("ł", "l").replace("Ł", "L"))
    return re.sub(r"[^a-z0-9]+", "", "".join(c for c in text if not unicodedata.combining(c)).lower())


def _money(value: float) -> str:
    return f"{float(value):.2f}".replace(".", ",")


def _qty(value: float) -> str:
    text = f"{float(value):.3f}".rstrip("0").rstrip(".")
    return (text or "0").replace(".", ",")


def _text(value: object) -> str:
    """Tekst do CSV; zabezpiecza przed formulami (=, +, -, @) interpretowanymi przez Excela."""
    text = "" if value is None else str(value)
    return "'" + text if text[:1] in ("=", "+", "@") or (text[:1] == "-" and not text[1:2].isdigit()) else text


def parse_number(raw: str) -> float:
    text = (raw or "").strip().replace(" ", "").replace(" ", "").replace("zł", "").replace("PLN", "")
    if not text:
        raise ValueError("pusta liczba")
    if "," in text and "." in text:                 # 1.234,56 albo 1,234.56
        text = text.replace(".", "").replace(",", ".") if text.rfind(",") > text.rfind(".") else text.replace(",", "")
    else:
        text = text.replace(",", ".")
    return float(text)


def _read_rows(path: Path) -> tuple[list[str], list[dict[str, str]]]:
    """Wczytuje CSV (UTF-8 z BOM-em lub Windows-1250; separator ; , lub tabulator).
    Zwraca (naglowki, wiersze) - klucze wierszy to nazwy zlozone do postaci ASCII."""
    raw = Path(path).read_bytes()
    try:
        content = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        content = raw.decode("cp1250", errors="replace")
    first = next((ln for ln in content.splitlines() if ln.strip()), "")
    delimiter = max((";", ",", "\t"), key=first.count)
    reader = csv.reader(content.splitlines(), delimiter=delimiter)
    header: list[str] | None = None
    rows: list[dict[str, str]] = []
    for line_no, cells in enumerate(reader, start=1):
        if not any(c.strip() for c in cells):
            continue
        if header is None:
            header = [_fold(c) for c in cells]
            continue
        row = {header[i]: cells[i].strip() for i in range(min(len(header), len(cells))) if header[i]}
        row["_line"] = str(line_no)
        rows.append(row)
    if header is None:
        raise ValueError("Plik jest pusty.")
    return header, rows


def _pick(row: dict[str, str], aliases: tuple[str, ...]) -> str:
    for name in aliases:
        if row.get(name):
            return row[name]
    return ""


def _has(header: list[str], aliases: tuple[str, ...]) -> bool:
    return any(a in header for a in aliases)


@dataclass
class ImportReport:
    added: int = 0
    updated: int = 0
    skipped: int = 0                       # duplikaty / wiersze bez zmian
    errors: list[tuple[int, str]] = field(default_factory=list)    # (nr linii w pliku, komunikat)
    applied: bool = False

    @property
    def total(self) -> int:
        return self.added + self.updated + self.skipped + len(self.errors)

    def summary(self) -> str:
        parts = [f"nowych: {self.added}"]
        if self.updated:
            parts.append(f"zaktualizowanych: {self.updated}")
        parts.append(f"pominiętych: {self.skipped}")
        parts.append(f"błędnych: {len(self.errors)}")
        return ", ".join(parts)


# ----------------------------------------------------------------------
# Import
# ----------------------------------------------------------------------

CLIENT_ALIASES = {
    "name":    ("nazwa", "klient", "nazwaklienta", "name", "firma", "nazwafirmy"),
    "tax_id":  ("nip", "taxid", "numernip"),
    "email":   ("email", "mail", "adresemail"),
    "phone":   ("telefon", "tel", "phone", "nrtelefonu"),
    "address": ("adres", "address", "adresklienta"),
}
PRICE_ALIASES = {
    "sku":    ("sku", "kod", "kodtowaru", "symbol", "indeks"),
    "client": ("klient", "nazwaklienta", "client", "kontrahent"),
    "price":  ("cena", "cenanetto", "price", "unitprice", "cenajednostkowa"),
    "valid":  ("odkiedy", "waznaod", "validfrom", "data"),
}


class CsvIoService:
    # ------------------------------------------------------------------
    # Import klientow
    # ------------------------------------------------------------------
    def import_clients(self, path: Path, apply: bool = False) -> ImportReport:
        """Klienci z CSV. Wymagana kolumna: Nazwa. Opcjonalne: NIP, Email, Telefon, Adres.
        Duplikat (ten sam NIP albo ta sama nazwa) nie tworzy nowego klienta - uzupelnia tylko
        puste pola istniejacego. apply=False to podglad (nic nie jest zapisywane)."""
        header, rows = _read_rows(path)
        if not _has(header, CLIENT_ALIASES["name"]):
            raise ValueError("Brak kolumny „Nazwa” w nagłówku pliku.")
        report = ImportReport()
        with connect() as conn:
            existing = conn.execute("SELECT id, name, tax_id, email, phone, address FROM clients").fetchall()
            by_name = {_fold(r["name"]): dict(r) for r in existing}
            by_nip = {re.sub(r"\D", "", r["tax_id"]): dict(r) for r in existing if re.sub(r"\D", "", r["tax_id"])}
            for row in rows:
                line = int(row["_line"])
                name = _pick(row, CLIENT_ALIASES["name"])
                if not name:
                    report.errors.append((line, "brak nazwy klienta"))
                    continue
                data = {k: _pick(row, CLIENT_ALIASES[k]) for k in ("tax_id", "email", "phone", "address")}
                nip = re.sub(r"\D", "", data["tax_id"])
                if nip and len(nip) != 10:
                    report.errors.append((line, f"NIP „{data['tax_id']}” nie ma 10 cyfr"))
                    continue
                if data["email"] and "@" not in data["email"]:
                    report.errors.append((line, f"niepoprawny email „{data['email']}”"))
                    continue
                found = (by_nip.get(nip) if nip else None) or by_name.get(_fold(name))
                if found is None:
                    cur = conn.execute(
                        "INSERT INTO clients (name, tax_id, email, phone, address) VALUES (?, ?, ?, ?, ?)",
                        (name, data["tax_id"], data["email"], data["phone"], data["address"]))
                    record = {"id": cur.lastrowid, "name": name, **data}
                    by_name[_fold(name)] = record
                    if nip:
                        by_nip[nip] = record
                    report.added += 1
                    continue
                fill = {k: v for k, v in data.items() if v and not found.get(k)}
                if fill:
                    conn.execute(f"UPDATE clients SET {', '.join(f'{k} = ?' for k in fill)} WHERE id = ?",
                                 [*fill.values(), found["id"]])
                    found.update(fill)
                    report.updated += 1
                else:
                    report.skipped += 1
            if apply:
                conn.commit()
                report.applied = True
            else:
                conn.rollback()
        return report

    # ------------------------------------------------------------------
    # Import cennika
    # ------------------------------------------------------------------
    def import_prices(self, path: Path, apply: bool = False) -> ImportReport:
        """Cennik z CSV. Kolumny: Kod (SKU), Cena; opcjonalnie Klient (puste = cena ogólna)
        i Od kiedy (RRRR-MM-DD). Istniejaca cena dla pary produkt+klient jest nadpisywana."""
        header, rows = _read_rows(path)
        for key, label in (("sku", "Kod (SKU)"), ("price", "Cena")):
            if not _has(header, PRICE_ALIASES[key]):
                raise ValueError(f"Brak kolumny „{label}” w nagłówku pliku.")
        report = ImportReport()
        today = date.today().isoformat()
        with connect() as conn:
            items = {_fold(r["sku"]): r["id"] for r in conn.execute("SELECT id, sku FROM items")}
            clients: dict[str, list[int]] = {}
            for r in conn.execute("SELECT id, name FROM clients"):
                clients.setdefault(_fold(r["name"]), []).append(r["id"])
            for row in rows:
                line = int(row["_line"])
                sku, client_name = _pick(row, PRICE_ALIASES["sku"]), _pick(row, PRICE_ALIASES["client"])
                product_id = items.get(_fold(sku))
                if product_id is None:
                    report.errors.append((line, f"nie ma pozycji o kodzie „{sku}”"))
                    continue
                try:
                    price = parse_number(_pick(row, PRICE_ALIASES["price"]))
                    if price < 0:
                        raise ValueError
                except ValueError:
                    report.errors.append((line, f"niepoprawna cena „{_pick(row, PRICE_ALIASES['price'])}”"))
                    continue
                valid_from = _pick(row, PRICE_ALIASES["valid"]) or today
                try:
                    date.fromisoformat(valid_from)
                except ValueError:
                    report.errors.append((line, f"data „{valid_from}” — oczekiwany format RRRR-MM-DD"))
                    continue
                client_id = None
                if client_name:
                    ids = clients.get(_fold(client_name), [])
                    if len(ids) != 1:
                        report.errors.append((line, f"klient „{client_name}” "
                                              + ("nie istnieje" if not ids else "jest niejednoznaczny")))
                        continue
                    client_id = ids[0]
                current = conn.execute(
                    "SELECT id, unit_price FROM prices WHERE product_id = ? AND client_id IS ?",
                    (product_id, client_id)).fetchone()
                if current is None:
                    conn.execute("INSERT INTO prices (product_id, client_id, unit_price, valid_from) VALUES (?, ?, ?, ?)",
                                 (product_id, client_id, price, valid_from))
                    report.added += 1
                elif abs(float(current["unit_price"]) - price) < 1e-9:
                    report.skipped += 1
                else:
                    conn.execute("UPDATE prices SET unit_price = ?, valid_from = ? WHERE id = ?",
                                 (price, valid_from, current["id"]))
                    report.updated += 1
            if apply:
                conn.commit()
                report.applied = True
            else:
                conn.rollback()
        return report

    # ------------------------------------------------------------------
    # Eksport
    # ------------------------------------------------------------------
    def export(self, kind: str, path: Path, start: date | None = None, end: date | None = None) -> int:
        """Zapisuje CSV (UTF-8 z BOM, separator ';', przecinek dziesietny). Zwraca liczbe wierszy danych."""
        if kind not in EXPORTS:
            raise ValueError(f"Nieznany eksport: {kind}")
        header, rows = getattr(self, f"_rows_{kind}")(start, end)
        with open(path, "w", newline="", encoding="utf-8-sig") as handle:
            writer = csv.writer(handle, delimiter=DELIMITER)
            writer.writerow(header)
            writer.writerows(rows)
        return len(rows)

    @staticmethod
    def _in_period(day: str, start: date | None, end: date | None) -> bool:
        day = (day or "")[:10]
        return (not start or day >= start.isoformat()) and (not end or day <= end.isoformat())

    def _rows_sales_register(self, start, end):
        header = ["Numer faktury", "Data wystawienia", "Termin płatności", "Klient", "NIP",
                  "Wartość netto", "Zapłacono", "Do zapłaty", "Status"]
        with connect() as conn:
            nips = {r["name"]: r["tax_id"] for r in conn.execute("SELECT name, tax_id FROM clients")}
        rows = []
        for d in sorted(ReceivablesService().list_invoices(), key=lambda x: (x.issued, x.invoice_number)):
            if self._in_period(d.issued, start, end):
                rows.append([_text(d.invoice_number), d.issued, d.due_date, _text(d.client_name),
                             _text(nips.get(d.client_name, "")), _money(d.total), _money(d.paid),
                             _money(d.balance), d.status])
        return header, rows

    def _rows_purchases_register(self, start, end):
        header = ["Dokument", "Data zakupu", "Termin płatności", "Dostawca",
                  "Wartość netto", "Zapłacono", "Do zapłaty", "Status"]
        rows = []
        for d in sorted(PayablesService().list_invoices(), key=lambda x: (x.issued, x.invoice_number)):
            if self._in_period(d.issued, start, end):
                rows.append([_text(d.invoice_number), d.issued, d.due_date, _text(d.client_name),
                             _money(d.total), _money(d.paid), _money(d.balance), d.status])
        return header, rows

    def _rows_sales_lines(self, start, end):
        header = ["Numer faktury", "Data", "Klient", "NIP", "Kod", "Pozycja", "Ilość", "Jm",
                  "Cena netto", "Wartość netto", "Uwagi"]
        with connect() as conn:
            data = conn.execute(
                """
                SELECT s.invoice_number, s.created_at, c.name AS client, c.tax_id, i.sku, i.name AS item,
                       s.quantity, i.unit, s.unit_price, s.total, s.note
                FROM sales_net s JOIN clients c ON c.id = s.client_id JOIN items i ON i.id = s.product_id
                ORDER BY s.created_at, s.id
                """).fetchall()
        rows = [[_text(r["invoice_number"]), r["created_at"][:10], _text(r["client"]), _text(r["tax_id"]),
                 _text(r["sku"]), _text(r["item"]), _qty(r["quantity"]), r["unit"], _money(r["unit_price"]),
                 _money(r["total"]), _text(r["note"])]
                for r in data if self._in_period(r["created_at"], start, end)]
        return header, rows

    def _rows_purchases_lines(self, start, end):
        header = ["Dokument", "Data", "Dostawca", "Kod", "Pozycja", "Ilość", "Jm",
                  "Cena netto", "Wartość netto", "Uwagi"]
        with connect() as conn:
            data = conn.execute(
                """
                SELECT p.id, p.created_at, p.supplier, i.sku, i.name AS item, p.quantity, i.unit,
                       p.unit_cost, p.total, p.note
                FROM purchases p JOIN items i ON i.id = p.item_id ORDER BY p.created_at, p.id
                """).fetchall()
        rows = [[f"ZAK/{r['id']}", r["created_at"][:10], _text(r["supplier"]), _text(r["sku"]), _text(r["item"]),
                 _qty(r["quantity"]), r["unit"], _money(r["unit_cost"]), _money(r["total"]), _text(r["note"])]
                for r in data if self._in_period(r["created_at"], start, end)]
        return header, rows

    def _rows_clients(self, start, end):
        header = ["Nazwa", "NIP", "Email", "Telefon", "Adres"]
        with connect() as conn:
            data = conn.execute("SELECT name, tax_id, email, phone, address FROM clients ORDER BY name").fetchall()
        return header, [[_text(r[k]) for k in ("name", "tax_id", "email", "phone", "address")] for r in data]

    def _rows_prices(self, start, end):
        header = ["Kod", "Pozycja", "Klient", "Cena", "Od kiedy"]
        with connect() as conn:
            data = conn.execute(
                """
                SELECT i.sku, i.name AS item, c.name AS client, p.unit_price, p.valid_from
                FROM prices p JOIN items i ON i.id = p.product_id LEFT JOIN clients c ON c.id = p.client_id
                ORDER BY i.name, c.name
                """).fetchall()
        return header, [[_text(r["sku"]), _text(r["item"]), _text(r["client"] or ""), _money(r["unit_price"]),
                         r["valid_from"]] for r in data]

    def _rows_items(self, start, end):
        header = ["Kod", "Nazwa", "Typ", "Jm", "Stan", "Minimum"]
        with connect() as conn:
            data = conn.execute(
                "SELECT sku, name, item_type, unit, stock_quantity, min_quantity FROM items ORDER BY name").fetchall()
        return header, [[_text(r["sku"]), _text(r["name"]), r["item_type"], r["unit"], _qty(r["stock_quantity"]),
                         _qty(r["min_quantity"])] for r in data]

    @staticmethod
    def default_filename(kind: str) -> str:
        return f"{EXPORTS[kind][1]}_{date.today():%Y-%m-%d}.csv"
