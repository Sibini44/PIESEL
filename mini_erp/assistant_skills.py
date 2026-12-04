"""Dodatkowe umiejetnosci asystentki (mixin do assistant_brain.Brain).

Te pytania i polecenia sa rozpoznawane regulami PRZED modelem intencji, bo model
zna tylko staly zestaw etykiet i takie zdania wpychal w przypadkowe odpowiedzi
(np. "zrob kopie zapasowa" -> "ile moge wyprodukowac").

Polecenia nie zmieniaja danych same z siebie: otwieraja okno programu (akcja
("cmd", ...) wykonywana od razu przez Answer.auto) albo pokazuja przycisk do
klikniecia (przypomnienie w kalendarzu)."""
from __future__ import annotations

import re
from datetime import date, timedelta

from mini_erp.database import connect

EPS = 0.004

# --- polecenia: czasownik + obiekt -> (komenda, tekst potwierdzenia)
CMD_VERBS = ("dodaj", "nowa", "nowy", "nowe", "wystaw", "utworz", "zrob", "zaloz", "wprowadz", "zarejestruj",
             "rozpocznij", "zacznij", "otworz okno", "wyprodukuj", "zamow")
CMD_TOPICS = [  # (prefiksy obiektu, komenda, opis)
    (("kopi", "backup"), "backup", "okno kopii zapasowej"),
    (("brak",), "restock", "zamawianie braków u dostawców"),
    (("sprzedaz", "faktur", "fv"), "new_sale", "nową sprzedaż"),
    (("zakup",), "new_purchase", "nowy zakup"),
    (("klient",), "new_client", "nowego klienta"),
    (("produkcj", "zleceni"), "new_production", "nową produkcję"),
    (("pozycj", "material", "towar", "produkt"), "new_item", "nową pozycję magazynową"),
]
QUESTION_WORDS = ("ile", "czy", "kiedy", "jaki", "jaka", "jakie", "kto", "co", "gdzie", "dlaczego", "czemu", "jak")

# --- "jak zrobic X?" -> krotka instrukcja + zakladka
HOWTO = [
    (("recept", "przepis", "sklad"), "receptury",
     "Receptura: zakładka Receptury → wybierz produkt po lewej → „+ Dodaj składnik”. Podaj materiał, ilość na 1 szt. "
     "i ewentualny % odpadu. Z receptury liczę koszt wytworzenia i marżę produktów z własnej produkcji."),
    (("sprzedaz", "faktur"), "sprzedaz",
     "Sprzedaż: Ctrl+N (albo zakładka Sprzedaż → „+ Nowa sprzedaż”). Wybierz klienta i produkty — cena podpowie się z cennika."),
    (("zakup",), "zakupy",
     "Zakup: Ctrl+Shift+N (albo zakładka Zakupy → „+ Nowy zakup”). Wpisz dostawcę, pozycję, ilość i cenę — z tego liczy się koszt FIFO."),
    (("klient",), "klienci", "Klient: Ctrl+K (albo zakładka Klienci → „+ Dodaj klienta”)."),
    (("produkcj", "wyprodukow"), "produkcja",
     "Produkcja: Ctrl+P (albo Historia produkcji → „+ Utwórz produkcję”). Program zdejmie materiały wg receptury."),
    (("kopi", "backup"), "", "Kopia zapasowa: Ctrl+B (menu Plik → Kopia zapasowa…). Program robi też kopie automatycznie."),
    (("cen", "cennik"), "cennik", "Cena: zakładka Cennik → „+ Dodaj / edytuj cenę”. Cena klienta ma pierwszeństwo przed ogólną."),
    (("inwentaryz", "spis"), "inwentaryzacja",
     "Inwentaryzacja: zakładka Inwentaryzacja → „+ Nowa inwentaryzacja”, wpisz policzone ilości i „Zatwierdź i skoryguj stany”."),
    (("cofn", "przywroc"), "", "Cofnięcie ostatniego usunięcia: Ctrl+Z (menu Plik → Cofnij ostatnie usunięcie)."),
    (("minim", "prog"), "magazyn", "Minimalny zapas: w Magazynie zaznacz pozycję i naciśnij F2 (albo prawy przycisk → „Zmień minimalny zapas…”)."),
    (("zdjec", "obraz"), "magazyn", "Zdjęcie produktu: w Magazynie (widok kafelków) kliknij dwukrotnie kafelek i wybierz plik."),
    (("ukry", "przypn", "menu"), "", "Menu główne (Ctrl+Spacja): prawy klik na kafelku modułu → przypnij do paska albo ukryj w menu."),
]

WEEKDAYS = {"poniedzialek": 0, "wtorek": 1, "sroda": 2, "srode": 2, "czwartek": 3, "piatek": 4, "sobota": 5, "sobote": 5,
            "niedziela": 6, "niedziele": 6}


def _starts(q: list[str], *prefixes: str) -> bool:
    return any(t.startswith(prefixes) for t in q)


class SkillsMixin:
    """Wymaga od klasy: self.persona, self._fmt, self._entity(q), self._period(q), self.ctx."""

    # ------------------------------------------------------------------ wejscie
    def _special(self, q: list[str], text: str):
        """Zwraca (Answer, intencja) albo None, gdy pytanie ma isc zwykla droga."""
        from mini_erp.assistant_brain import Answer  # noqa: F401  (import cykliczny tylko w czasie wywolania)
        for check in (self._sk_howto, self._sk_remind, self._sk_command, self._sk_explain, self._sk_summary,
                      self._sk_stock_value, self._sk_accounts, self._sk_suppliers, self._sk_invoices,
                      self._sk_compare, self._sk_last_purchase):
            res = check(q, text)
            if res is not None:
                return res
        return None

    # ------------------------------------------------------------------ jak zrobic...
    def _sk_howto(self, q, text):
        from mini_erp.assistant_brain import Answer
        if not q or q[0] != "jak" or len(q) < 2:
            return None
        if q[1] in ("idzie", "tam", "sie"):                  # "jak idzie firma" - to nie instrukcja
            return None
        for prefixes, tab, howto in HOWTO:
            if _starts(q[1:], *prefixes):
                return Answer(howto, "talk", actions=[("tab", tab)] if tab else []), "howto"
        return None

    # ------------------------------------------------------------------ przypomnienia
    @staticmethod
    def _parse_day(q: list[str], raw: str = "") -> tuple[date | None, set[str]]:
        today = date.today()
        used: set[str] = set()
        for i, t in enumerate(q):
            if t in ("dzis", "dzisiaj"):
                return today, {t}
            if t == "jutro":
                return today + timedelta(days=1), {t}
            if t == "pojutrze":
                return today + timedelta(days=2), {t}
            if t == "za" and i + 2 < len(q) and q[i + 1].isdigit() and q[i + 2].startswith(("dni", "dzien", "tydz", "tygod")):
                n = int(q[i + 1]) * (7 if q[i + 2].startswith(("tydz", "tygod")) else 1)
                return today + timedelta(days=n), {t, q[i + 1], q[i + 2]}
            if t == "za" and i + 1 < len(q) and q[i + 1] in ("tydzien", "tygodzien"):
                return today + timedelta(days=7), {t, q[i + 1]}
            if t in WEEKDAYS:
                delta = (WEEKDAYS[t] - today.weekday()) % 7 or 7
                return today + timedelta(days=delta), {t, "w", "we"}
        m = re.search(r"\b(\d{1,2})[./-](\d{1,2})(?:[./-](\d{2,4}))?\b", raw)
        if m:
            d, mo = int(m.group(1)), int(m.group(2))
            y = int(m.group(3)) if m.group(3) else today.year
            y = y + 2000 if y < 100 else y
            try:
                day = date(y, mo, d)
                if not m.group(3) and day < today:
                    day = date(y + 1, mo, d)
                return day, set()
            except ValueError:
                pass
        return None, used

    def _sk_remind(self, q, text):
        from mini_erp.assistant_brain import Answer
        if not _starts(q, "przypomn", "przypomin"):
            return None
        day, used = self._parse_day(q, text)
        if day is None:
            return Answer("Kiedy mam przypomnieć? Napisz np. „przypomnij mi jutro o fakturze dla OLX” albo „przypomnij 15.12 o przeglądzie”.",
                          "talk"), "remind"
        from mini_erp.assistant_brain import fold
        drop = {"przypomnij", "przypomnienie", "przypomniec", "mi", "mnie", "prosze", "ze", "zeby", "aby", "w", "we", "na"} | used
        title_words = []
        for w in re.findall(r"[\w./-]+", text, flags=re.UNICODE):
            fw = fold(w).strip(".,!?")
            if fw.startswith("przypom") or fw in drop or re.fullmatch(r"\d{1,2}[./-]\d{1,2}([./-]\d{2,4})?", fw):
                continue
            title_words.append(w)
        title = " ".join(title_words).strip(" .,!?")
        if fold(title).startswith("o "):
            title = "Pamiętaj " + title                       # "przypomnij o fakturze" -> "Pamiętaj o fakturze"
        title = (title[:1].upper() + title[1:]) if title else "Przypomnienie"
        return (Answer(f"Dodać do kalendarza na {day.strftime('%d.%m.%Y')}: „{title}”?", "talk",
                       actions=[("cmd", "remind", day.isoformat(), title)]), "remind")

    # ------------------------------------------------------------------ polecenia
    def _sk_command(self, q, text):
        from mini_erp.assistant_brain import Answer
        if q[0] in QUESTION_WORDS:
            return None
        joined = " ".join(q)
        if not (q[0].startswith(CMD_VERBS) or joined.startswith(("otworz okno",)) or
                (len(q) <= 3 and q[0] in ("kopia", "backup"))):
            return None
        if q[0] == "wyprodukuj":
            return Answer("Otwieram okno produkcji. 🏭", "happy", auto=("cmd", "new_production")), "command"
        for prefixes, cmd, label in CMD_TOPICS:
            if _starts(q, *prefixes):
                extra = None
                if cmd == "new_sale":
                    ent = self._entity([t for t in q if not t.startswith(("sprzedaz", "faktur", "fv"))] or q)
                    if isinstance(ent, tuple) and ent[0] == "client":
                        extra = ent[1]
                        label = f"nową sprzedaż dla: {ent[2]}"
                return Answer(f"Otwieram {label}.{self.persona.paw}", "happy", auto=("cmd", cmd, extra)), "command"
        return None

    # ------------------------------------------------------------------ dlaczego...
    def _sk_explain(self, q, text):
        from mini_erp.assistant_brain import Answer
        if not _starts(q, "dlaczego", "czemu", "skad", "wytlumacz", "wyjasnij"):
            return None
        f = self._fmt
        if _starts(q, "wynik", "minus", "strat", "ujemn", "traci"):
            year = date.today().year
            with connect() as conn:
                rev = conn.execute("SELECT COALESCE(SUM(total),0) FROM sales_net WHERE strftime('%Y',created_at)=?", (str(year),)).fetchone()[0]
                pur = conn.execute("SELECT COALESCE(SUM(total),0) FROM purchases WHERE strftime('%Y',created_at)=?", (str(year),)).fetchone()[0]
                top = conn.execute("SELECT i.name, SUM(p.total) AS t FROM purchases p JOIN items i ON i.id=p.item_id "
                                   "WHERE strftime('%Y',p.created_at)=? GROUP BY p.item_id ORDER BY t DESC LIMIT 2", (str(year),)).fetchall()
            ov = self._overview()
            lines = [f"Wynik to przychód minus WSZYSTKIE zakupy w roku: {f(rev)} − {f(pur)} = {f(rev - pur)}."]
            if top:
                lines.append("Najwięcej poszło na: " + ", ".join(f"{r['name']} ({f(r['t'])})" for r in top) + ".")
            if ov is not None:
                lines.append(f"Ale zakupiony towar nie przepadł — w magazynie leży go za {f(ov.stock_value_fifo)} (wg FIFO). "
                             f"Zarobek na tym, co już sprzedane, pokazuje marża: {'~' if ov.margin_estimated else ''}{f(ov.margin_year)}.")
            return Answer("\n".join(lines), "talk", actions=[("tab", "pulpit"), ("tab", "zakupy")]), "explain"
        if _starts(q, "marz", "zysk", "100"):
            ov = self._overview()
            with connect() as conn:
                zero = conn.execute("SELECT DISTINCT i.name FROM purchases p JOIN items i ON i.id=p.item_id "
                                    "WHERE p.unit_cost <= 0 ORDER BY i.name LIMIT 4").fetchall()
            lines = ["Koszt biorę z zakupu, produkcji albo receptury. Towar bez żadnego z nich ma koszt 0, czyli marżę 100%."]
            if ov is not None and ov.margin_unknown_lines:
                lines.append(f"{ov.margin_unknown_lines} poz. sprzedaży w tym roku nie ma zakupu ani receptury — liczę je z kosztem 0, czyli marżą 100%.")
            if zero:
                lines.append("Zakupy za 0 zł dają koszt 0, więc marża wychodzi ~100%: " + ", ".join(r["name"] for r in zero) + ".")
            lines.append("Jeśli któryś towar jednak ma koszt — wpisz cenę zakupu albo dodaj recepturę.")
            return Answer("\n".join(lines), "talk", actions=[("tab", "zdrowie"), ("tab", "receptury")]), "explain"
        return None

    def _overview(self):
        try:
            from mini_erp.finance_summary_service import FinanceSummaryService
            return FinanceSummaryService().overview()
        except Exception:
            return None

    # ------------------------------------------------------------------ podsumowanie
    def _sk_summary(self, q, text):
        from mini_erp.assistant_brain import Answer
        joined = " ".join(q)
        if not (joined.startswith(("jak idzie", "jak tam", "jak interes", "jak firma", "jak biznes")) or
                _starts(q, "podsumuj", "podsumowan", "raport") and len(q) <= 4):
            return None
        f = self._fmt
        today = date.today()
        with connect() as conn:
            def rev(a, b):
                return conn.execute("SELECT COALESCE(SUM(total),0) FROM sales_net WHERE date(created_at) BETWEEN ? AND ?",
                                    (a.isoformat(), b.isoformat())).fetchone()[0]
            first = today.replace(day=1)
            prev_end = first - timedelta(days=1)
            m_now, m_prev = rev(first, today), rev(prev_end.replace(day=1), prev_end)
            y_now = rev(date(today.year, 1, 1), today)
            low = conn.execute("SELECT name FROM items WHERE item_type!='usluga' AND min_quantity>0 AND stock_quantity<min_quantity-1e-9").fetchall()
        ov = self._overview()
        lines = [f"Ten miesiąc: {f(m_now)} sprzedaży (poprzedni: {f(m_prev)}).", f"Od początku roku: {f(y_now)}."]
        if ov is not None:
            lines.append(f"Marża w roku: {'~' if ov.margin_estimated else ''}{f(ov.margin_year)}"
                         + (f" ({ov.margin_unknown_lines} poz. z kosztem 0)" if ov.margin_unknown_lines else "") + ".")
            lines.append(f"Należności: {f(ov.receivable_total)}" + (f", po terminie {f(ov.receivable_overdue)}" if ov.receivable_overdue > EPS else "")
                         + f" · zobowiązania: {f(ov.payable_total)}.")
            lines.append(f"Magazyn wart {f(ov.stock_value_fifo)} (FIFO).")
        if low:
            lines.append("Do uzupełnienia: " + ", ".join(r["name"] for r in low[:3]) + (f" i {len(low) - 3} inne" if len(low) > 3 else "") + ".")
        mood = "happy" if m_now >= m_prev and m_now > EPS else "talk"
        return Answer(self.persona.wrap("found", "\n".join(lines)), mood, actions=[("tab", "pulpit")],
                      chips=["czemu wynik jest na minusie?", "co się kończy?"]), "summary"

    # ------------------------------------------------------------------ wartosc magazynu
    def _sk_stock_value(self, q, text):
        from mini_erp.assistant_brain import Answer
        if not (_starts(q, "wart", "warty", "wycen") and _starts(q, "magazyn", "zapas", "stan", "towar")):
            return None
        from mini_erp.costing_service import CostingService
        f = self._fmt
        res = CostingService().compute()
        rows = []
        with connect() as conn:
            for r in conn.execute("SELECT id, name, stock_quantity FROM items WHERE item_type!='usluga' AND stock_quantity>0"):
                v, st = res.fifo_stock_value(r["id"], r["stock_quantity"])
                rows.append((v, r["name"], st))
        total = sum(v for v, _n, _s in rows)
        unknown = [n for v, n, s in rows if s == "unknown"]
        rows.sort(reverse=True)
        lines = [f"Magazyn wart {f(total)} (wg FIFO — po cenach, za które towar kupiono lub wyprodukowano)."]
        if rows:
            lines.append("Najwięcej: " + ", ".join(f"{n} ({f(v)})" for v, n, _s in rows[:3]) + ".")
        if unknown:
            lines.append(f"Bez ceny ({len(unknown)}): " + ", ".join(unknown[:3]) + ("…" if len(unknown) > 3 else "") + " — nie wliczone.")
        return Answer(self.persona.wrap("found", "\n".join(lines)), "talk", actions=[("tab", "magazyn")]), "stock_value"

    # ------------------------------------------------------------------ konta firmowe
    def _sk_accounts(self, q, text):
        from mini_erp.assistant_brain import Answer
        forms = {"konto", "konta", "koncie", "kont", "kontach", "kontem", "kontami", "kasa", "kasie", "kasy", "saldo"}
        if not (any(t in forms for t in q) or _starts(q, "bank", "gotowk", "skarbc", "pieniadz", "srodk")):
            return None
        if "saldo" in q and isinstance(self._entity(q), tuple):     # "saldo OLX" - to pytanie o klienta
            return None
        if _starts(q, "klient", "kontakt", "kontrol"):
            return None
        from mini_erp.treasury_service import TreasuryService
        f = self._fmt
        accounts = TreasuryService().list_accounts()
        if not accounts:
            return Answer("Nie masz jeszcze żadnych kont firmowych — dodasz je w module Konta firmowe.", "talk"), "accounts"
        lines = [f"• {a.name}: {f(a.balance)}" for a in accounts]
        total = sum(a.balance for a in accounts)
        return (Answer(self.persona.wrap("found", f"Na kontach firmowych: {f(total)}\n" + "\n".join(lines)), "talk",
                       actions=[("tab", "konta")]), "accounts")

    # ------------------------------------------------------------------ dostawcy
    def _sk_suppliers(self, q, text):
        from mini_erp.assistant_brain import Answer
        joined = " ".join(q)
        if not (_starts(q, "dostawc") or ("od kogo" in joined and _starts(q, "kup", "zamawi", "bior"))):
            return None
        s, e, label = (self._period(q) if self._has_period(q) else (date(date.today().year, 1, 1), date.today(), "od początku roku"))
        f = self._fmt
        with connect() as conn:
            rows = conn.execute("SELECT COALESCE(NULLIF(supplier,''),'(bez nazwy)') AS s, SUM(total) AS t, COUNT(*) AS n FROM purchases "
                                "WHERE date(created_at) BETWEEN ? AND ? GROUP BY 1 ORDER BY t DESC LIMIT 5",
                                (s.isoformat(), e.isoformat())).fetchall()
        if not rows:
            return Answer(f"Brak zakupów {label}.", "talk", actions=[("tab", "zakupy")]), "suppliers"
        lines = [f"{n}. {r['s']} — {f(r['t'])} ({r['n']} zak.)" for n, r in enumerate(rows, 1)]
        return Answer(self.persona.wrap("found", f"Najwięcej kupujesz u ({label}):\n" + "\n".join(lines)), "talk",
                      actions=[("tab", "zakupy")]), "suppliers"

    # ------------------------------------------------------------------ liczba faktur
    def _sk_invoices(self, q, text):
        from mini_erp.assistant_brain import Answer
        if not (_starts(q, "faktur") and (q[0] in ("ile", "liczba") or _starts(q, "liczb"))):
            return None
        s, e, label = self._period(q)
        f = self._fmt
        with connect() as conn:
            r = conn.execute("SELECT COUNT(DISTINCT invoice_number) AS n, COALESCE(SUM(total),0) AS t FROM sales "
                             "WHERE date(created_at) BETWEEN ? AND ?", (s.isoformat(), e.isoformat())).fetchone()
        n = r["n"]
        word = "faktura" if n == 1 else "faktury" if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14 else "faktur"
        return Answer(f"{label.capitalize()}: {n} {word} na {f(r['t'])} netto.", "talk",
                      actions=[("tab", "sprzedaz")], chips=["a w zeszłym miesiącu?"]), "sales"

    # ------------------------------------------------------------------ porownanie okresow
    def _sk_compare(self, q, text):
        from mini_erp.assistant_brain import MONTH_LOC, _month_in, Answer
        if not _starts(q, "porown", "zestaw") and "vs" not in q:
            return None
        today = date.today()
        months = []
        for t in q:
            m = _month_in([t])
            if m and m not in months:
                months.append(m)

        def rng(m):
            y = today.year if m <= today.month else today.year - 1
            end = (date(y + 1, 1, 1) if m == 12 else date(y, m + 1, 1)) - timedelta(days=1)
            return date(y, m, 1), min(end, today), f"{MONTH_LOC[m]} {y}"
        if len(months) >= 2:
            a, b = rng(months[0]), rng(months[1])
        else:
            first = today.replace(day=1)
            pe = first - timedelta(days=1)
            a = (first, today, "tym miesiącu")
            b = (pe.replace(day=1), pe, "zeszłym miesiącu")
        what = "purchases" if _starts(q, "zakup", "wydat") else "sales_net"
        f = self._fmt
        with connect() as conn:
            def tot(r):
                return conn.execute(f"SELECT COALESCE(SUM(total),0), COUNT(*) FROM {what} WHERE date(created_at) BETWEEN ? AND ?",
                                    (r[0].isoformat(), r[1].isoformat())).fetchone()
            ta, tb = tot(a), tot(b)
        noun = "Zakupy" if what == "purchases" else "Sprzedaż"
        diff = ta[0] - tb[0]
        pct = f" ({diff / tb[0] * 100:+.0f}%)" if tb[0] > EPS else ""
        text_ = (f"{noun}:\n• w {a[2]}: {f(ta[0])} ({ta[1]} poz.)\n• w {b[2]}: {f(tb[0])} ({tb[1]} poz.)\n"
                 f"Różnica: {'+' if diff >= 0 else '−'}{f(abs(diff))}{pct}.")
        return Answer(self.persona.wrap("found", text_), "talk",
                      actions=[("tab", "zakupy" if what == "purchases" else "sprzedaz")]), "compare"

    # ------------------------------------------------------------------ ostatni zakup towaru
    def _sk_last_purchase(self, q, text):
        from mini_erp.assistant_brain import Answer
        if not (_starts(q, "ostatni", "ostatnio", "kiedy") and _starts(q, "zakup", "kupil", "kupow", "kupi")):
            return None
        ent = self._entity(q)
        if not (isinstance(ent, tuple) and ent[0] == "item"):
            return None                                      # np. "kiedy ostatnio kupowal OLX" -> karta klienta
        f = self._fmt
        with connect() as conn:
            rows = conn.execute("SELECT supplier, quantity, unit_cost, total, created_at FROM purchases WHERE item_id=? "
                                "ORDER BY created_at DESC, id DESC LIMIT 3", (ent[1],)).fetchall()
            unit = conn.execute("SELECT unit FROM items WHERE id=?", (ent[1],)).fetchone()["unit"] or ""
        self.ctx["item"] = (ent[1], ent[2])
        if not rows:
            return Answer(f"{ent[2]}: nie ma żadnego zakupu.", "talk", actions=[("tab", "zakupy")]), "buy"
        r = rows[0]
        line = (f"Ostatni zakup {ent[2]}: {str(r['created_at'])[:10]}, {r['supplier'] or 'bez dostawcy'} — "
                f"{str(round(r['quantity'], 3)).rstrip('0').rstrip('.').replace('.', ',')} {unit.rstrip('.')} "
                f"po {f(r['unit_cost'])} (razem {f(r['total'])}).")
        if len(rows) > 1 and rows[1]["unit_cost"] and abs(rows[1]["unit_cost"] - r["unit_cost"]) > EPS:
            ch = (r["unit_cost"] - rows[1]["unit_cost"]) / rows[1]["unit_cost"] * 100
            line += f"\nPoprzednio {f(rows[1]['unit_cost'])} — cena {'wzrosła' if ch > 0 else 'spadła'} o {abs(ch):.0f}%."
        if r["unit_cost"] <= 0:
            line += "\nUwaga: cena 0 zł — taki zakup zaniża koszt i zawyża marżę."
        return Answer(self.persona.wrap("found", line), "talk", actions=[("tab", "zakupy")]), "buy"
