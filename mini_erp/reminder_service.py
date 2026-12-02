"""Przypomnienia o platnosciach: gotowe teksty (mail / SMS) dla dluznikow z lista zaleglych faktur
oraz dziennik wyslanych przypomnien. Tabela dziennika tworzona automatycznie (bez migracji).
Program niczego nie wysyla sam - otwiera program pocztowy albo kopiuje tekst, a uzytkownik
potwierdza 'zapisz jako wyslane'."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime

from mini_erp.database import connect
from mini_erp.receivables_service import OVERDUE, InvoiceDebt, ReceivablesService

LEVELS = ("Uprzejme przypomnienie", "Ponaglenie", "Ostateczne wezwanie do zapłaty")
CHANNELS = ("e-mail", "SMS", "telefon", "wydruk")
REPEAT_AFTER_DAYS = 7          # tyle dni bez kolejnego przypomnienia uznajemy za 'swieze'

SCHEMA = """
CREATE TABLE IF NOT EXISTS payment_reminders (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    client_id INTEGER NOT NULL REFERENCES clients(id) ON DELETE CASCADE,
    sent_at   TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    level     INTEGER NOT NULL DEFAULT 1,
    channel   TEXT NOT NULL DEFAULT 'e-mail',
    invoices  TEXT NOT NULL DEFAULT '',
    amount    REAL NOT NULL DEFAULT 0,
    note      TEXT NOT NULL DEFAULT ''
);
"""


def money(value: float) -> str:
    return f"{value:,.2f}".replace(",", " ").replace(".", ",") + " zł"


def dmy(iso: str) -> str:
    p = (iso or "")[:10].split("-")
    return ".".join(reversed(p)) if len(p) == 3 else (iso or "")


@dataclass
class Debtor:
    client_id: int
    client_name: str
    email: str
    phone: str
    invoices: list[InvoiceDebt]               # tylko po terminie
    last_reminder: str = ""                   # data+czas ostatniego
    last_level: int = 0

    @property
    def overdue_total(self) -> float:
        return round(sum(i.balance for i in self.invoices), 2)

    @property
    def max_days(self) -> int:
        return max((i.days_overdue for i in self.invoices), default=0)

    @property
    def days_since_reminder(self) -> int | None:
        if not self.last_reminder:
            return None
        try:
            return (date.today() - datetime.fromisoformat(self.last_reminder).date()).days
        except ValueError:
            return None

    @property
    def needs_reminder(self) -> bool:
        d = self.days_since_reminder
        return d is None or d >= REPEAT_AFTER_DAYS

    @property
    def suggested_level(self) -> int:
        """1-3: rosnie z liczba dni po terminie i z historia przypomnien."""
        level = 1 if self.max_days < 14 else 2 if self.max_days < 30 else 3
        if self.last_level:
            level = max(level, min(3, self.last_level + (1 if self.needs_reminder else 0)))
        return level


class ReminderService:
    def __init__(self, receivables: ReceivablesService | None = None) -> None:
        self._rec = receivables or ReceivablesService()
        self._ready = False

    def _conn(self):
        conn = connect()
        if not self._ready:
            conn.executescript(SCHEMA)
            conn.commit()
            self._ready = True
        return conn

    def debtors(self) -> list[Debtor]:
        overdue = [i for i in self._rec.list_invoices() if i.status == OVERDUE and i.balance > 0.004]
        if not overdue:
            return []
        by: dict[int, list[InvoiceDebt]] = {}
        for i in overdue:
            by.setdefault(i.client_id, []).append(i)
        with self._conn() as conn:
            clients = {r["id"]: r for r in conn.execute("SELECT id, name, email, phone FROM clients")}
            last = {r["client_id"]: r for r in conn.execute(
                "SELECT client_id, sent_at, level FROM payment_reminders WHERE id IN "
                "(SELECT MAX(id) FROM payment_reminders GROUP BY client_id)")}
        out = []
        for cid, invs in by.items():
            c = clients.get(cid)
            if c is None:
                continue
            l = last.get(cid)
            invs.sort(key=lambda x: x.due_date)
            out.append(Debtor(cid, c["name"], c["email"] or "", c["phone"] or "", invs,
                              l["sent_at"] if l else "", int(l["level"]) if l else 0))
        out.sort(key=lambda d: (-d.overdue_total, d.client_name.lower()))
        return out

    def to_remind(self) -> list[Debtor]:
        return [d for d in self.debtors() if d.needs_reminder]

    def history(self, client_id: int, limit: int = 10) -> list[tuple[str, int, str, str]]:
        with self._conn() as conn:
            return [(r["sent_at"], r["level"], r["channel"], r["invoices"]) for r in conn.execute(
                "SELECT sent_at, level, channel, invoices FROM payment_reminders WHERE client_id=? ORDER BY id DESC LIMIT ?",
                (client_id, limit))]

    def log(self, debtor: Debtor, level: int, channel: str) -> None:
        with self._conn() as conn:
            conn.execute("INSERT INTO payment_reminders (client_id, level, channel, invoices, amount) VALUES (?,?,?,?,?)",
                         (debtor.client_id, level, channel, ", ".join(i.invoice_number for i in debtor.invoices),
                          debtor.overdue_total))

    # ----- teksty

    @staticmethod
    def build(level: int, debtor: Debtor, company_name: str = "", bank_account: str = "") -> tuple[str, str, str]:
        """(temat, tresc maila, tresc SMS) dla poziomu 1-3."""
        level = min(3, max(1, level))
        who = company_name.strip() or "nasza firma"
        lines = "\n".join(f"  • {i.invoice_number} — termin {dmy(i.due_date)} ({i.days_overdue} dni po terminie), do zapłaty {money(i.balance)}"
                          for i in debtor.invoices)
        total = money(debtor.overdue_total)
        pay = f"\nNumer rachunku do wpłaty: {bank_account.strip()}" if bank_account.strip() else ""
        sign = f"\n\nPozdrawiam,\n{company_name.strip()}" if company_name.strip() else "\n\nPozdrawiam"
        greet = "Dzień dobry,"
        if level == 1:
            subject = "Przypomnienie o płatności"
            body = (f"{greet}\n\nz ewidencji wynika, że poniższe faktury są po terminie płatności:\n\n{lines}\n\n"
                    f"Łącznie do zapłaty: {total}.{pay}\n\nJeżeli płatność została już dokonana, proszę potraktować tę wiadomość jako nieaktualną. "
                    f"W razie pytań służę pomocą.{sign}")
        elif level == 2:
            subject = "Ponaglenie — zaległa płatność"
            body = (f"{greet}\n\nmimo wcześniejszego przypomnienia nie odnotowaliśmy wpłaty za poniższe faktury:\n\n{lines}\n\n"
                    f"Łącznie zaległość wynosi {total}. Proszę o uregulowanie jej w ciągu 7 dni od otrzymania wiadomości.{pay}\n\n"
                    f"Jeżeli są jakieś trudności z płatnością, proszę o kontakt — chętnie ustalimy dalsze kroki.{sign}")
        else:
            subject = "Ostateczne wezwanie do zapłaty"
            body = (f"{greet}\n\nniniejszym wzywam do zapłaty zaległych należności, mimo wcześniejszych przypomnień pozostających bez odpowiedzi:\n\n{lines}\n\n"
                    f"Łącznie do zapłaty: {total}. Proszę o wpłatę w ciągu 7 dni od otrzymania wezwania.{pay}\n\n"
                    f"W razie braku wpłaty będę zmuszony podjąć dalsze kroki w celu odzyskania należności.{sign}")
        n = len(debtor.invoices)
        faktur = "fakturę" if n == 1 else "faktury" if n < 5 else "faktur"
        sms_pre = {1: "Przypomnienie:", 2: "Ponaglenie:", 3: "Wezwanie do zapłaty:"}[level]
        sms = (f"{sms_pre} {who} — zaległa płatność {total} za {n} {faktur}"
               f" (najstarsza {debtor.invoices[0].invoice_number}, termin {dmy(debtor.invoices[0].due_date)})."
               + (f" Konto: {bank_account.strip()}." if bank_account.strip() else "") + " Prosimy o wpłatę.")
        return subject, body, sms
