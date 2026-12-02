"""Kalendarz terminow: w jednym miejscu platnosci (naleznosci, zobowiazania), zamowienia klientow, oferty
oraz wlasne wydarzenia (np. OC, przeglad, urlop) z powtarzaniem miesiecznym/rocznym.
Tabele wlasnych wydarzen tworzone automatycznie (bez migracji). Reszta tylko czyta dane innych modulow."""
from __future__ import annotations

import calendar as _cal
from dataclasses import dataclass
from datetime import date, timedelta

from mini_erp.database import connect

SCHEMA = """
CREATE TABLE IF NOT EXISTS calendar_events (
    id     INTEGER PRIMARY KEY AUTOINCREMENT,
    title  TEXT NOT NULL,
    date   TEXT NOT NULL,
    note   TEXT NOT NULL DEFAULT '',
    repeat TEXT NOT NULL DEFAULT '' CHECK (repeat IN ('', 'miesięcznie', 'rocznie'))
);
CREATE TABLE IF NOT EXISTS calendar_done (
    event_id INTEGER NOT NULL REFERENCES calendar_events(id) ON DELETE CASCADE,
    date     TEXT NOT NULL,
    PRIMARY KEY (event_id, date)
);
"""

# rodzaje terminow: klucz -> (etykieta, kolor, zakladka docelowa)
KINDS = {
    "naleznosc": ("Należność do odebrania", "#16a34a", "receivables"),
    "zobowiazanie": ("Zobowiązanie do zapłaty", "#dc2626", "payables"),
    "zamowienie": ("Zamówienie klienta", "#2563eb", "orders"),
    "oferta": ("Oferta wygasa", "#d97706", "offers"),
    "wlasne": ("Własne wydarzenie", "#7c3aed", ""),
}
REPEATS = ("", "miesięcznie", "rocznie")


class CalendarError(Exception):
    pass


@dataclass
class CalEvent:
    date: str                 # RRRR-MM-DD
    kind: str
    title: str
    detail: str = ""
    amount: float | None = None
    overdue: bool = False
    done: bool = False
    event_id: int | None = None      # tylko wlasne wydarzenia

    @property
    def color(self) -> str:
        return KINDS[self.kind][1]


def _add_months(d: date, months: int) -> date:
    y, m = divmod(d.year * 12 + d.month - 1 + months, 12)
    return date(y, m + 1, min(d.day, _cal.monthrange(y, m + 1)[1]))


def occurrences(base: date, repeat: str, start: date, end: date) -> list[date]:
    """Daty wydarzenia w zakresie [start, end]."""
    if not repeat:
        return [base] if start <= base <= end else []
    out, n = [], 0
    step = 1 if repeat == "miesięcznie" else 12
    while True:
        d = _add_months(base, n * step)
        if d > end:
            break
        if d >= start:
            out.append(d)
        n += 1
        if n > 5000:
            break
    return out


class CalendarService:
    def __init__(self, receivables=None, payables=None, orders=None, offers=None) -> None:
        self._rec, self._pay, self._orders, self._offers = receivables, payables, orders, offers
        self._ready = False

    def _conn(self):
        conn = connect()
        if not self._ready:
            conn.executescript(SCHEMA)
            conn.commit()
            self._ready = True
        return conn

    # ----- wlasne wydarzenia

    def add_event(self, title: str, day: str, note: str = "", repeat: str = "") -> int:
        title = title.strip()
        if not title:
            raise CalendarError("Wpisz nazwę wydarzenia.")
        try:
            date.fromisoformat(day)
        except ValueError:
            raise CalendarError("Niepoprawna data.") from None
        if repeat not in REPEATS:
            raise CalendarError("Nieznany sposób powtarzania.")
        with self._conn() as conn:
            return int(conn.execute("INSERT INTO calendar_events (title,date,note,repeat) VALUES (?,?,?,?)",
                                    (title, day, note.strip(), repeat)).lastrowid)

    def update_event(self, event_id: int, title: str, day: str, note: str, repeat: str) -> None:
        if not title.strip():
            raise CalendarError("Wpisz nazwę wydarzenia.")
        try:
            date.fromisoformat(day)
        except ValueError:
            raise CalendarError("Niepoprawna data.") from None
        with self._conn() as conn:
            conn.execute("UPDATE calendar_events SET title=?, date=?, note=?, repeat=? WHERE id=?",
                         (title.strip(), day, note.strip(), repeat, event_id))

    def get_event(self, event_id: int):
        with self._conn() as conn:
            r = conn.execute("SELECT * FROM calendar_events WHERE id=?", (event_id,)).fetchone()
        return dict(r) if r else None

    def delete_event_undoable(self, event_id: int):
        """Usuwa wydarzenie (z odhaczeniami) i zwraca migawke do cofniecia."""
        from mini_erp.undo_helper import Snapshot
        snap = Snapshot.take(self._conn, [("calendar_events", "id=?", (event_id,)), ("calendar_done", "event_id=?", (event_id,))])
        self.delete_event(event_id)
        return snap

    def delete_event(self, event_id: int) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM calendar_events WHERE id=?", (event_id,))

    def set_done(self, event_id: int, day: str, done: bool = True) -> None:
        with self._conn() as conn:
            if done:
                conn.execute("INSERT OR IGNORE INTO calendar_done (event_id, date) VALUES (?,?)", (event_id, day))
            else:
                conn.execute("DELETE FROM calendar_done WHERE event_id=? AND date=?", (event_id, day))

    # ----- zbiorczo

    def events_between(self, start: date, end: date, kinds: set[str] | None = None, today: date | None = None) -> list[CalEvent]:
        today = today or date.today()
        s, e = start.isoformat(), end.isoformat()
        out: list[CalEvent] = []
        want = lambda k: kinds is None or k in kinds

        def overdue(day: str) -> bool:
            return day < today.isoformat()

        if self._rec is not None and want("naleznosc"):
            for i in self._rec.list_invoices(today):
                if i.balance > 0.004 and s <= i.due_date <= e:
                    out.append(CalEvent(i.due_date, "naleznosc", f"{i.client_name} — {i.invoice_number}",
                                        f"{i.status}", i.balance, overdue(i.due_date)))
        if self._pay is not None and want("zobowiazanie"):
            for i in self._pay.list_invoices(today):
                if i.balance > 0.004 and s <= i.due_date <= e:
                    out.append(CalEvent(i.due_date, "zobowiazanie", f"{i.client_name} — {i.invoice_number}",
                                        f"{i.status}", i.balance, overdue(i.due_date)))
        if self._orders is not None and want("zamowienie"):
            for o in self._orders.list_orders():
                if o.due_date and o.status in ("nowe", "potwierdzone") and s <= o.due_date <= e:
                    out.append(CalEvent(o.due_date, "zamowienie", f"{o.client_name} — {o.number}", o.status, o.total, overdue(o.due_date)))
        if self._offers is not None and want("oferta"):
            for o in self._offers.list_offers():
                if o.status == "wysłana" and o.valid_until and s <= o.valid_until <= e:
                    out.append(CalEvent(o.valid_until, "oferta", f"{o.client_name} — {o.number}", "oferta wysłana", o.total, overdue(o.valid_until)))
        if want("wlasne"):
            with self._conn() as conn:
                events = conn.execute("SELECT * FROM calendar_events").fetchall()
                done = {(r["event_id"], r["date"]) for r in conn.execute("SELECT event_id, date FROM calendar_done")}
            for ev in events:
                for d in occurrences(date.fromisoformat(ev["date"]), ev["repeat"], start, end):
                    iso = d.isoformat()
                    is_done = (ev["id"], iso) in done
                    detail = ev["note"] + (f" ({ev['repeat']})" if ev["repeat"] else "")
                    out.append(CalEvent(iso, "wlasne", ev["title"], detail.strip(), None, overdue(iso) and not is_done, is_done, ev["id"]))
        out.sort(key=lambda x: (x.date, x.kind, x.title.lower()))
        return out

    def open_overdue(self, today: date | None = None, horizon_days: int = 365) -> list[CalEvent]:
        """Terminy, ktore juz minely, a sprawa jest otwarta (do 'Zaleglych')."""
        today = today or date.today()
        return [e for e in self.events_between(today - timedelta(days=horizon_days), today - timedelta(days=1), today=today)
                if e.overdue and not e.done]

    def due_own_events(self, today: date | None = None) -> list[CalEvent]:
        """Wlasne wydarzenia na dzis i zalegle niezrobione - do Pulpitu."""
        today = today or date.today()
        return [e for e in self.events_between(today - timedelta(days=30), today, kinds={"wlasne"}, today=today) if not e.done]
