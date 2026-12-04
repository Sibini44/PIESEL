"""Mozg asystentki "a'la lokalne AI": rozumie pytania po polsku (slowa kluczowe + odmiana + dopasowanie nazw klientow
i towarow), odpowiada z danych programu i ma wlasna osobowosc. Dziala w pelni offline, tylko czyta dane.

Brain.ask(tekst) -> Answer(text, mood, actions, chips). Akcje to krotki:
  ("tab", "naleznosci") | ("record", "naleznosci", "FV/1") | ("ask", "tekst pytania")
Interfejs (ui_qt/assistant_chat.py) zamienia je na klikniecia."""
from __future__ import annotations

import json
import os
import random
import re
import threading
import unicodedata
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from difflib import SequenceMatcher
from typing import Callable

from mini_erp.assistant_skills import SkillsMixin
from mini_erp.database import connect
import logging

_log = logging.getLogger(__name__)

EPS = 0.004


def fold(s: str) -> str:
    s = (s or "").lower().replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def toks(s: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(s))


def _same(a: str, b: str) -> bool:
    """Ta sama odmiana: rowne, wspolne pierwsze 4 znaki (szafka/szafki/szafek) albo podobne mimo literowki (kowlaski/kowalski)."""
    if a == b or (min(len(a), len(b)) >= 4 and a[:4] == b[:4]):
        return True
    return min(len(a), len(b)) >= 5 and abs(len(a) - len(b)) <= 2 and SequenceMatcher(None, a, b).ratio() >= 0.84


def _money(v: float) -> str:
    return f"{v:,.2f}".replace(",", " ").replace(".", ",") + " zł"


def _qty(v: float) -> str:
    return f"{v:g}".replace(".", ",")


@dataclass
class Answer:
    text: str
    mood: str = "talk"            # talk | happy | worry
    actions: list[tuple] = field(default_factory=list)
    chips: list[str] = field(default_factory=list)
    intent: str = ""              # jak zrozumialem pytanie (do przycisku "to nie to")
    query: str = ""
    auto: tuple | None = None     # akcja wykonywana od razu (polecenia: "dodaj sprzedaz" -> okno sprzedazy)


# ----------------------------------------------------------------------------- osobowosc

ASSISTANT, DOG = "asystentka", "piesel"
PERSONA_KINDS = (ASSISTANT, DOG)


class Persona:
    """Charakter rozmowy. kind: "asystentka" (domyslna postac, mowi w rodzaju zenskim, bez psich zwrotow)
    albo "piesel" (pies, rodzaj meski, merda ogonem). level: 0 = rzeczowy (bez dodatkow), 1 = normalny,
    2 = zywiolowy. Postac wybiera sie razem z wygladem asystentki (preset), patrz ui_qt/assistant.py."""

    POOLS_BY_KIND = {
        DOG: {
            "found": ["Mam to! 🐾", "Chwilka… jest.", "Aport! Oto odpowiedź:", "Poszukałem — wygląda to tak:"],
            "good": ["Ogon macha! 🐕", "Same dobre wieści:", "Czysto — aż miło."],
            "cheer": ["Ogon macha! 🐕", "Nieźle idzie!", "Ładnie to wygląda:"],
            "worry": ["Hmm, to mi się nie podoba… 🐾", "Tu trzeba zerknąć:", "Uszy mi opadły, ale spokojnie:"],
            "unknown": ["Tego jeszcze nie wywęszyłem. 🐾", "Nie jestem pewien, o co chodzi. 🤔", "Hmm, tu mnie zagiąłeś."],
            "thanks": ["Do usług! 🐕", "Zawsze chętnie. Aport za darmo!", "Nie ma sprawy!"],
            "ambiguous": ["Mam kilka tropów — o który chodzi?", "Wywęszyłem parę pasujących:"],
            "greet_morning": ["Dzień dobry! ☀️ Gotowy do pracy.", "Dzień dobry! Już po spacerze, możemy zaczynać."],
            "greet_day": ["Cześć! 🐕 Czego szukamy?", "Hej! Słucham."],
            "greet_evening": ["Dobry wieczór! 🌙 Jeszcze pracujemy?", "Cześć! Wieczorna zmiana?"],
            "closer": ["Coś jeszcze?", "Węszyć dalej?", "Mam jeszcze trochę energii — pytaj."],
        },
        ASSISTANT: {
            "found": ["Mam to! ✨", "Chwilka… jest.", "Już sprawdziłam:", "Poszukałam — wygląda to tak:"],
            "good": ["Same dobre wieści! ✨", "Wszystko gra:", "Czysto — aż miło."],
            "cheer": ["Świetnie idzie! ✨", "Nieźle idzie!", "Ładnie to wygląda:"],
            "worry": ["Hmm, to mi się nie podoba…", "Tu trzeba zerknąć:", "Bez paniki, ale spójrz:"],
            "unknown": ["Tego jeszcze nie umiem znaleźć. 🤔", "Nie jestem pewna, o co chodzi. 🤔", "Hmm, tu mnie zagiąłeś."],
            "thanks": ["Do usług! 😊", "Zawsze chętnie!", "Nie ma sprawy!"],
            "ambiguous": ["Pasuje kilka rzeczy — o którą chodzi?", "Znalazłam parę pasujących:"],
            "greet_morning": ["Dzień dobry! ☀️ Gotowa do pracy.", "Dzień dobry! Kawa wypita, możemy zaczynać. ☕"],
            "greet_day": ["Cześć! 😊 Czego szukamy?", "Hej! Słucham."],
            "greet_evening": ["Dobry wieczór! 🌙 Jeszcze pracujemy?", "Cześć! Wieczorna zmiana?"],
            "closer": ["Coś jeszcze?", "Sprawdzić coś jeszcze?", "Mam jeszcze trochę energii — pytaj."],
        },
    }
    JOKES_BY_KIND = {
        DOG: [
            "Co robi pieseł, gdy magazyn się zgadza? Merda ogonem. A gdy się nie zgadza? Robi inwentaryzację — węszy do skutku. 🐕",
            "Faktura bez terminu płatności jest jak aport bez rzutu: niby coś się dzieje, ale nikt nie wie, kiedy to się skończy.",
            "Księgowość jest jak spacer: jak nie wyprowadzisz na czas, robi się bałagan. 🐾",
            "Dlaczego pieseł nie wystawia ofert bez terminu ważności? Bo wie, że świeża kość też się kiedyś psuje.",
        ],
        ASSISTANT: [
            "Co robię, gdy magazyn się zgadza? Uśmiecham się. A gdy się nie zgadza? Robię inwentaryzację — liczę do skutku. ✨",
            "Faktura bez terminu płatności jest jak spotkanie bez godziny: niby jest, ale nikt nie wie, kiedy się skończy.",
            "Księgowość jest jak porządki w szafie: jak odłożysz na później, robi się bałagan. 😉",
            "Dlaczego nie wystawiam ofert bez terminu ważności? Bo nawet najlepsza cena kiedyś wygasa.",
        ],
    }

    def __init__(self, level: int = 1, rng: random.Random | None = None, kind: str = ASSISTANT) -> None:
        self.level = max(0, min(2, level))
        self._rng = rng or random.Random()
        self._last: dict[str, str] = {}
        self.kind = kind if kind in PERSONA_KINDS else ASSISTANT

    # --- kim jest postac
    @property
    def is_dog(self) -> bool:
        return self.kind == DOG

    @property
    def NAME(self) -> str:                       # zgodnosc wstecz (dawniej stala "Pieseł")
        return "Pieseł" if self.is_dog else "Asystentka"

    @property
    def POOLS(self) -> dict:
        return self.POOLS_BY_KIND[self.kind]

    def g(self, masc: str, fem: str) -> str:
        """Forma zalezna od rodzaju postaci: Pieseł - meska, asystentka - zenska ("znalazłem"/"znalazłam")."""
        return masc if self.is_dog else fem

    @property
    def paw(self) -> str:
        """Drobny znaczek na koncu krotkich komunikatow: lapka u piesela, u asystentki nic."""
        return " 🐾" if self.is_dog else ""

    def pick(self, kind: str) -> str:
        pool = self.POOLS[kind]
        choices = [p for p in pool if p != self._last.get(kind)] or pool
        v = self._rng.choice(choices)
        self._last[kind] = v
        return v

    def opener(self, kind: str) -> str:
        return "" if self.level == 0 else self.pick(kind)

    def closer(self) -> str:
        return self.pick("closer") if self.level == 2 and self._rng.random() < 0.35 else ""

    def wrap(self, kind: str, core: str) -> str:
        o = self.opener(kind)
        c = self.closer()
        return "\n".join(p for p in (o, core, c) if p)

    def joke(self) -> str:
        return self._rng.choice(self.JOKES_BY_KIND[self.kind])


# ----------------------------------------------------------------------------- slownik

TABS = {  # fraza (po fold) -> klucz akcji zakladki
    "naleznosc": "naleznosci", "sprzedaz": "sprzedaz", "sprzedaj": "sprzedaz", "magazyn": "magazyn", "zakup": "zakupy",
    "klient": "klienci", "ofert": "oferty", "ogloszen": "ogloszenia", "kalendarz": "kalendarz", "prognoz": "prognoza",
    "wycen": "wycena", "etykiet": "etykiety", "zdrowi": "zdrowie", "pulpit": "pulpit", "dashboard": "pulpit",
    "produkcj": "produkcja", "recept": "receptury", "cennik": "cennik", "zamowieni": "zamowienia", "zobowiaz": "zobowiazania",
    "flot": "flota", "inwentaryz": "inwentaryzacja", "korekt": "korekty", "rentown": "rentownosc",
}
TAB_LABEL = {"naleznosci": "Należności", "sprzedaz": "Sprzedaż", "magazyn": "Magazyn", "zakupy": "Zakupy", "klienci": "Klienci",
             "oferty": "Oferty", "ogloszenia": "Ogłoszenia", "kalendarz": "Kalendarz", "prognoza": "Prognoza", "wycena": "Wycena",
             "etykiety": "Etykiety", "zdrowie": "Zdrowie bazy", "pulpit": "Pulpit", "produkcja": "Produkcja", "receptury": "Receptury",
             "cennik": "Cennik", "zamowienia": "Zamówienia", "zobowiazania": "Zobowiązania", "flota": "Flota",
             "inwentaryzacja": "Inwentaryzacja", "korekty": "Zwroty i korekty", "rentownosc": "Rentowność",
             "konta": "Konta firmowe"}

INTENTS: dict[str, list[tuple[str, float]]] = {
    "greet": [("czesc", 3), ("hej", 3), ("witaj", 3), ("siema", 3), ("elo", 2), ("dobry", 1)],
    "thanks": [("dziek", 4), ("thx", 3), ("super", 1), ("swietn", 1)],
    "who": [("kim", 2), ("umiesz", 3), ("potrafi", 3), ("pomoc", 3), ("help", 3), ("funkcj", 2), ("jestes", 1.5), ("nazywa", 2)],
    "joke": [("zart", 4), ("dowcip", 4), ("smiesz", 3), ("rozweses", 3)],
    "debt": [("wisi", 3), ("wisz", 3), ("winien", 3), ("winna", 3), ("winni", 3), ("dlug", 3), ("zalega", 3), ("zaleg", 3),
             ("naleznos", 2.5), ("dluz", 3), ("wplyn", 2), ("zaplac", 1.5), ("nieoplac", 3)],
    "stock": [("stan", 2), ("mam", 1.2), ("zostal", 2), ("sztuk", 2), ("dostepn", 2), ("zapas", 1.5), ("lezy", 2), ("ile", 0.5)],
    "runout": [("starczy", 4), ("skonczy", 4), ("zabraknie", 4), ("wystarcz", 4), ("braku", 2), ("brak", 1.5), ("uzupel", 2)],
    "price": [("koszt", 2.5), ("cena", 3), ("cen", 2), ("cennik", 1), ("policz", 1.5)],
    "sales": [("sprzed", 3), ("przychod", 3), ("utarg", 3), ("zarobi", 2.5), ("obrot", 3), ("fakturow", 1.5)],
    "buy": [("kupil", 3), ("wydal", 3), ("zakup", 2.5), ("zakupy", 1), ("wydatk", 3)],
    "todo": [("zrobienia", 3), ("zadan", 3), ("pali", 3), ("priorytet", 3), ("dzis", 1), ("pilne", 3), ("zacznij", 2), ("zaczac", 2)],
    "calendar": [("kalendarz", 3), ("wydarzen", 3), ("tydzien", 1.5), ("jutro", 2), ("czeka", 2), ("terminy", 1.5), ("plan", 1.5)],
    "offers": [("ofert", 3.5)],
    "orders": [("zamowien", 3)],
    "health": [("zdrow", 3), ("bled", 3), ("spojn", 3), ("integral", 3), ("poprawic", 2), ("dane", 1)],
    "production": [("wyprodukow", 3.5), ("produkcj", 2.5), ("wytworz", 1.5)],
    "recipe": [("receptur", 3.5), ("przepis", 3.5), ("skladaj", 3), ("skladnik", 3), ("skladzie", 3), ("rozpisk", 3)],
    "profit": [("marz", 3), ("zysk", 3), ("oplacal", 3), ("rentown", 3), ("traci", 2.5), ("nierentown", 3)],
    "open": [("otworz", 3), ("przejdz", 3), ("idz", 3), ("pokaz", 1), ("wyswietl", 2), ("zabierz", 3), ("wejdz", 3)],
}
STOP = set("""a i o w z u na do dla po od za ze co to jak czy ile jest sa mam mi mnie moj moje moja nasz ten ta te tego tej tym tych
sie by bym bys byl byla kto komu kogo czego czym kiedy gdzie ktory ktora ktore tez juz jeszcze tylko moze mozesz mozna prosze
pokaz powiedz podaj daj sprawdz klient klienta klienci produkt produktu towar towaru pozycja nazwa faktur faktura faktury
dzis dzisiaj wczoraj tydzien tygodniu miesiac miesiacu rok roku ostatni ostatnio zeszly zeszlym poprzedni biezacy tym
wszystko wszystkie wszystkich razem lacznie lacznie jaka jaki jakie jakiej jakim jakich ktorego ktorej moim mojej mojego
twoj twoja twoje teraz obecnie aktualnie byl bylo byly bedzie jej jego ich go nim niej nich nia""".split())

# Nazwy miesiecy po fold() - dokladne formy tam, gdzie krotki rdzen myli sie z innym slowem (marzec / marza)
_MONTH_EXACT = {1: (), 2: ("luty", "lutego", "lutym"), 3: ("marzec", "marca", "marcu"), 5: ("maj", "maja", "maju")}
_MONTH_PREFIX = {1: ("stycz",), 4: ("kwie",), 6: ("czerw",), 7: ("lipc", "lipiec"), 8: ("sierp",), 9: ("wrzes",),
                 10: ("pazdzier",), 11: ("listopad",), 12: ("grudz", "grudn")}
MONTH_LOC = {1: "styczniu", 2: "lutym", 3: "marcu", 4: "kwietniu", 5: "maju", 6: "czerwcu", 7: "lipcu", 8: "sierpniu",
             9: "wrześniu", 10: "październiku", 11: "listopadzie", 12: "grudniu"}


def _month_in(q: list[str]) -> int | None:
    for t in q:
        for m, forms in _MONTH_EXACT.items():
            if t in forms:
                return m
        for m, prefixes in _MONTH_PREFIX.items():
            if t.startswith(prefixes):
                return m
    return None


def _year_in(q: list[str]) -> int | None:
    return next((int(t) for t in q if re.fullmatch(r"20\d\d", t)), None)


def _explicit_period(q: list[str]) -> bool:
    return (any(t in ("dzis", "dzisiaj", "wczoraj") or t.startswith(("tygod", "miesi", "rok", "zeszl", "poprzedn", "ubieg"))
                for t in q) or _month_in(q) is not None or _year_in(q) is not None)


def _is_general(q: list[str]) -> bool:
    """Pytanie o wszystko ("kto wisi", "co sie konczy", "dluznicy") - nie doklejamy klienta/towaru z poprzedniego pytania."""
    return any(t in ("kto", "co", "czego", "jakie", "ktore", "ktorzy") or
               t.startswith(("wszyst", "dluznic", "dluznik", "lista", "najwiec", "najstar", "najdluz")) for t in q)


SUGGESTIONS = ["Co dziś do zrobienia?", "Kto najwięcej wisi?", "Ile sprzedałem w tym miesiącu?", "Na czym najwięcej zarabiam?", "Co skończy się najszybciej?",
               "Co mnie czeka w tym tygodniu?", "Czy w danych są błędy?"]


MODEL_CONF = 0.5          # ponizej tej pewnosci model nie rozstrzyga - wchodza reguly slow kluczowych albo pytanie "o co chodzi?"
_BUILTIN = None


def _builtin_model():
    global _BUILTIN
    if _BUILTIN is None:
        from mini_erp.intent_model import IntentModel
        from mini_erp.intent_model_data import DATA
        _BUILTIN = IntentModel.from_b64(DATA)
    return _BUILTIN


def _data_dir() -> str | None:
    try:
        from mini_erp.paths import get_app_dir
        return str(get_app_dir())
    except Exception:
        return None


class Brain(SkillsMixin):
    def __init__(self, persona: Persona | None = None, todo_provider: Callable[[], list[tuple[str, str, str]]] | None = None,
                 fmt: Callable[[float], str] | None = None) -> None:
        self.persona = persona or Persona()
        self._todo = todo_provider or (lambda: [])
        self._fmt = fmt or _money
        self.ctx: dict[str, tuple[int, str]] = {}      # ostatni klient / towar - do pytan uzupelniajacych
        self.last_intent = ""
        self._tab_hint = ""
        self._dir = _data_dir()
        self._lock = threading.Lock()
        self._need_rebuild = False
        self.model = self._load_model()
        if self._need_rebuild:
            threading.Thread(target=self._retrain, daemon=True).start()

    # ----- model: wbudowany + douczony lokalnie z Twoich poprawek
    def _user_paths(self) -> tuple[str, str] | None:
        return (os.path.join(self._dir, "assistant_learned.jsonl"), os.path.join(self._dir, "assistant_intent_user.json")) if self._dir else None

    def _load_model(self):
        from mini_erp.intent_model import IntentModel
        up = self._user_paths()
        if up and os.path.exists(up[1]):
            try:
                with open(up[1], encoding="utf-8") as fh:
                    m = IntentModel.from_json(fh.read())
                if m.intent.labels == _builtin_model().intent.labels:      # model z innej wersji programu ignorujemy
                    self._need_rebuild = False
                    return m
            except Exception:
                _log.warning("Zignorowany blad", exc_info=True)
        try:
            base = _builtin_model()
        except Exception:
            return None                                              # bez modelu dzialaja same reguly
        self._need_rebuild = bool(up and self.learned_count() > 0)   # poprawki sa, a model douczony zniknal / jest ze starej wersji
        return base

    def learned_count(self) -> int:
        up = self._user_paths()
        try:
            with open(up[0], encoding="utf-8") as fh:
                return sum(1 for _ in fh)
        except Exception:
            return 0

    def reset_learning(self) -> None:
        up = self._user_paths()
        for p in up or ():
            try:
                os.remove(p)
            except OSError:
                pass
        self.model = self._load_model()

    def _retrain(self) -> None:
        """Douczanie z zapisanych poprawek (assistant_learned.jsonl); tez odbudowuje model po zmianie wersji."""
        up = self._user_paths()
        if not up or self.model is None:
            return
        try:
            from mini_erp.intent_data import generate
            from mini_erp.intent_model import IntentModel
            with self._lock:
                with open(up[0], encoding="utf-8") as fh:
                    known = set(self.model.intent.labels)
                    user = [(d["t"], d["i"], d.get("tab", "")) for d in map(json.loads, fh) if d.get("i") in known]
                if not user:
                    return
                try:
                    with connect() as conn:
                        cl = [r["name"] for r in conn.execute("SELECT name FROM clients LIMIT 200").fetchall()]
                        it = [r["name"] for r in conn.execute("SELECT name FROM items LIMIT 300").fetchall()]
                except Exception:
                    cl, it = None, None
                m = IntentModel.from_json(self.model.to_json())
                m.finetune(user, generate(1500, seed=random.randrange(10_000), clients=cl, items=it), epochs=4)
                m.intent.prune(); m.tab.prune()
                tmp = up[1] + ".tmp"
                with open(tmp, "w", encoding="utf-8") as fh:
                    fh.write(m.to_json())
                os.replace(tmp, up[1])
                self.model = m
        except Exception:
            _log.warning("Zignorowany blad", exc_info=True)

    def learn(self, text: str, label: str, background: bool = True) -> None:
        """Zapamietuje poprawke (tekst -> intencja) i douczha model; zapis w folderze danych obok programu."""
        up = self._user_paths()
        if not up or self.model is None or not text.strip():
            return
        tab = self._tab(toks(text)) or "" if label == "open" else ""
        try:
            with open(up[0], "a", encoding="utf-8") as fh:
                fh.write(json.dumps({"t": text.strip(), "i": label, "tab": tab}, ensure_ascii=False) + "\n")
        except OSError:
            return

        def work() -> None:
            self._retrain()

        if background:
            threading.Thread(target=work, daemon=True).start()
        else:
            work()

    def suggest_fix(self, text: str, current: str = "") -> Answer:
        """Przycisk "to nie to": lista najbardziej prawdopodobnych intencji do wyboru."""
        from mini_erp.intent_data import LABEL_NAMES
        ranked = [l for l, _p in self.model.predict(text)[2]] if self.model else list(LABEL_NAMES)
        labels = [l for l in ranked if l != current and l in LABEL_NAMES][:4]
        return Answer(f"Przepraszam, źle {self.persona.g('zrozumiałem', 'zrozumiałam')}.{self.persona.paw} O co Ci chodziło?", "worry",
                      actions=[("learn", text, l, LABEL_NAMES[l]) for l in labels])

    # ----- glowne wejscie
    def greeting(self) -> Answer:
        h = datetime.now().hour
        kind = "greet_morning" if h < 11 else "greet_day" if h < 18 else "greet_evening"
        return Answer(self.persona.opener(kind) or "Słucham.", "happy", chips=SUGGESTIONS[:4])

    ENTITY_INTENTS = {"debt", "stock", "runout", "price", "orders", "offers", "recipe", "cost", "canmake", "profit", "other", "",
                      "sales", "buy"}
    _unmatched = False

    def _content_words(self, q: list[str]) -> list[str]:
        kw = {pre for kws in INTENTS.values() for pre, _w in kws}
        return [t for t in q if t not in STOP and not any(t.startswith(p) for p in kw if len(p) >= 4)
                and (len(t) >= 3 or t.isdigit()) and not _month_in([t]) and not re.fullmatch(r"20\d\d", t)]

    def _carry(self, q: list[str]) -> bool:
        """Czy wolno dokleic klienta/towar z poprzedniego pytania."""
        return not _is_general(q) and not self._unmatched

    def ask(self, text: str, force: str | None = None) -> Answer:
        """force - intencja wskazana przez uzytkownika (po 'to nie to' / wyborze przy niepewnosci)."""
        q = toks(text)
        if not q:
            return Answer(f"Napisz, o co chcesz zapytać.{self.persona.paw}", chips=SUGGESTIONS[:4])
        if not force:
            try:
                sp = self._special(q, text)
            except Exception as exc:                               # asystentka nigdy nie wywraca programu
                _log.warning("Blad umiejetnosci asystentki", exc_info=True)
                sp = (Answer(f"Coś mi się pomieszało przy liczeniu ({exc}). Spróbuj inaczej.{self.persona.paw}", "worry"), "other")
            if sp is not None:
                a, it = sp
                a.intent, a.query = it, text
                self.last_intent = it if it in ("sales", "buy") else self.last_intent
                return a
        kw_intent, kw_score = self._intent(q)
        label, prob, rank = (self.model.predict(text) if self.model else ("", 0.0, []))
        self._tab_hint = ""
        low = False
        if force:
            intent, score = ("" if force == "other" else force), 3.0
        elif prob >= MODEL_CONF and not (label == "other" and kw_score >= 3):
            intent, score = ("" if label == "other" else label), 3.0
        elif kw_intent:
            intent, score = kw_intent, kw_score                     # model niepewny - reguly slow kluczowych
        else:
            intent, score, low = "", 0.0, True
        # marza/zysk w pytaniu wygrywa z "cena"/"stan" (np. "jaka jest marza na grze psp")
        if intent in ("price", "stock", "sales", "other", "") and any(t.startswith(("marz", "zysk", "rentown")) for t in q) and not force:
            intent, score, low = "profit", 3.0, False
        if intent == "open" and self.model:
            tl, tp = self.model.predict_tab(text)
            self._tab_hint = tl if tp >= 0.4 else ""
        ent = self._entity(q, self.PREFER.get(intent)) if intent in self.ENTITY_INTENTS else None
        # Pytanie ma wlasne slowa, ktorych nie dopasowalem (np. "ile mam na KONCIE") - wtedy NIE doklejam
        # towaru/klienta z poprzedniej rozmowy. Kontekst tylko dla krotkich dopytan ("a ile jej mam?").
        self._unmatched = ent is None and bool(self._content_words(q))
        if isinstance(ent, list):                                      # niejednoznaczne
            return Answer(self.persona.wrap("ambiguous", "Podaj dokładniejszą nazwę albo wybierz:"), "talk",
                          actions=[("ask", f"{text.strip()} {e[2]}", e[2]) for e in ent[:4]])
        if not intent and not ent and self.last_intent in ("sales", "buy") and _explicit_period(q):
            intent, score, low = self.last_intent, 2.0, False         # "a w zeszlym miesiacu?" po pytaniu o sprzedaz
        if low and not ent:                                            # nie wiem - pytam i uczę się z odpowiedzi
            return self._unsure(text, rank)
        self.last_intent = intent or self.last_intent
        try:
            a = self._dispatch(intent, score, q, ent, text)
        except Exception as exc:                                       # asystentka nigdy nie wywraca programu
            return Answer(f"Coś mi się pomieszało przy liczeniu ({exc}). Spróbuj inaczej.{self.persona.paw}", "worry")
        a.intent, a.query = (intent or "other"), text
        return a

    def _unsure(self, text: str, rank: list[tuple[str, float]]) -> Answer:
        from mini_erp.intent_data import LABEL_NAMES
        labels = [l for l, _p in rank if l in LABEL_NAMES and l not in ("other", "greet", "thanks")][:3]
        if not labels:
            return Answer(self.persona.opener("unknown") + "\nSpróbuj np.: „ile wisi Kowalski?”, „stan szafki”, „co dziś?” albo napisz „co umiesz”.",
                          "worry", chips=SUGGESTIONS[:4])
        return Answer(self.persona.wrap("unknown", "Chodziło o któreś z tych? Zapamiętam wybór na przyszłość."), "worry",
                      actions=[("learn", text, l, LABEL_NAMES[l]) for l in labels])

    # ----- rozpoznawanie
    def _intent(self, q: list[str]) -> tuple[str, float]:
        best, best_s = "", 0.0
        for name, kws in INTENTS.items():
            s = sum(w for pre, w in kws if any(t.startswith(pre) for t in q))
            if s > best_s:
                best, best_s = name, s
        if best in ("greet", "thanks", "who", "joke") and len(q) > 6:
            return "", 0.0
        if best_s < 1.5 and best not in ("stock",):
            return "", best_s
        return best, best_s

    PREFER = {"debt": "client", "topclients": "client", "sales": "item", "buy": "item", "stock": "item", "runout": "item",
              "price": "item", "recipe": "item", "cost": "item", "canmake": "item", "profit": "item"}

    def _entity(self, q: list[str], prefer: str | None = None):
        """Zwraca (typ, id, nazwa) | lista niejednoznacznych | None. Tokeny intencji i slowa pomocnicze sa pomijane."""
        words = self._content_words(q)
        if not words:
            return None
        cands = []
        with connect() as conn:
            for r in conn.execute("SELECT id, name FROM clients").fetchall():
                cands.append(("client", r["id"], r["name"], toks(r["name"])))
            for r in conn.execute("SELECT id, name, sku FROM items").fetchall():
                cands.append(("item", r["id"], r["name"], toks(r["name"]) + toks(r["sku"] or "")))
        scored = []
        for kind, id_, name, ntoks in cands:
            hits = sum(1 for w in words if any(_same(w, n) for n in ntoks))
            exact = sum(1 for w in words if w in ntoks)
            if hits:
                scored.append((hits / len(words) + 0.1 * hits / max(1, len(ntoks)) + 0.2 * exact / len(words), hits, kind, id_, name))
        if not scored:
            return None
        scored.sort(key=lambda s: (-s[0], -s[1]))
        if prefer and scored[0][2] != prefer:
            # "ile sprzedalem kaucji": towar "Kaucja" i klient "Skup kaucji" pasuja tym samym slowem -
            # przy pytaniu o sprzedaz/stan wygrywa towar, przy pytaniu o dlug - klient
            alt = next((x for x in scored if x[2] == prefer and x[1] >= scored[0][1] and x[0] >= 0.45), None)
            if alt is not None:
                return (alt[2], alt[3], alt[4])
        top = [s for s in scored if abs(s[0] - scored[0][0]) < 0.001]
        if len(top) > 1:
            return [(s[2], s[3], s[4]) for s in top[:5]]
        s = scored[0]
        if s[0] < 0.45:
            return None
        return (s[2], s[3], s[4])

    # ----- obsluga intencji
    def _dispatch(self, intent: str, score: float, q: list[str], ent, text: str) -> Answer:
        P = self.persona
        if intent == "greet":
            return self.greeting()
        if intent == "thanks":
            return Answer(P.opener("thanks") or "Proszę.", "happy")
        if intent == "joke":
            return Answer(P.joke(), "happy")
        if intent == "who":
            core = (P.g("Jestem Pieseł — asystent tego programu.", "Jestem Twoją asystentką w programie PIESEŁ.")
                    + " Działam lokalnie, bez internetu, i znam Twoje dane. Zapytaj mnie np.:\n"
                    "• ile wisi klient (np. „ile wisi Kowalski?”)\n• stan towaru („ile mam szafek?”)\n• na ile dni starczy towaru\n"
                    "• sprzedaż za dziś, tydzień, miesiąc, najlepsi klienci\n• marża i na czym zarabiasz\n• receptura, koszt wytworzenia, ile mogę wyprodukować\n"
                    "• co mnie czeka w tym tygodniu\n• czy w danych są błędy\n• „otwórz należności”")
            if not P.level:
                core = core.replace("Pieseł — asystent", "asystent").replace("Twoją asystentką", "asystentką")
            return Answer(core, "happy", chips=SUGGESTIONS[:4])
        if intent == "open":
            tab = self._tab_hint or self._tab(q)
            if tab:
                return Answer(f"Proszę, otwieram: {TAB_LABEL[tab]}.", "happy", actions=[("tab", tab)])
        if intent == "todo":
            return self._todo_answer()
        if intent == "calendar":
            return self._calendar(q)
        if intent == "offers":
            return self._offers()
        if intent == "orders":
            return self._orders()
        if intent == "health":
            return self._health()
        if intent == "production":
            return self._production(q)
        if intent == "recipe":
            return self._recipe(ent)
        if intent == "cost":
            return self._cost(ent)
        if intent == "canmake":
            return self._canmake(ent, q)
        if intent == "profit":
            return self._profit(q, ent)
        if intent == "topclients":
            return self._topclients(q)
        if intent == "sales":
            return self._sum(q, "sales", ent)
        if intent == "buy":
            return self._sum(q, "purchases", ent)
        if intent == "runout":
            return self._runout(ent, q)
        if intent == "price":
            return self._price(ent)
        if intent == "debt":
            return self._debt(ent, q)
        if intent == "stock":
            if ent and ent[0] == "item":
                return self._stock(ent)
            if ent is None and "item" in self.ctx and score >= 1.5 and self._carry(q):
                return self._stock(("item", *self.ctx["item"]), carry=True)
            if ent and ent[0] == "client":
                return self._client_card(ent)
            if ent is None:
                return Answer(f"Nie {self.persona.g('znalazłem', 'znalazłam')} w magazynie pozycji pasującej do pytania.{self.persona.paw} "
                              "Podaj nazwę albo SKU, np. „stan szafki”.", "worry",
                              actions=[("tab", "magazyn")])
        if ent:
            return self._client_card(ent) if ent[0] == "client" else self._item_card(ent)
        tab = self._tab(q)
        if tab and len(q) <= 3:
            return Answer(f"Chodzi Ci o {TAB_LABEL[tab]}? Mogę tam zabrać.", "talk", actions=[("tab", tab)])
        return Answer(P.opener("unknown") + "\nSpróbuj np.: „ile wisi Kowalski?”, „stan szafki”, „co dziś?” albo napisz „co umiesz”.",
                      "worry", chips=SUGGESTIONS[:4])

    def _tab(self, q: list[str]) -> str | None:
        for t in q:
            for frag, key in TABS.items():
                if t.startswith(frag[:5]) and len(t) >= 4:
                    return key
        return None

    # ----- należności
    def _debt(self, ent, q: list[str]) -> Answer:
        from mini_erp.receivables_service import ReceivablesService
        P, f = self.persona, self._fmt
        rec = ReceivablesService()
        debts = [d for d in rec.client_debts() if d.balance > EPS]
        if any(t.startswith(("najstarsz", "najdluzej")) for t in q):
            late = [i for i in rec.overdue_invoices() if i.balance > EPS]
            if not late:
                return Answer(P.wrap("good", "Nic nie jest po terminie. 👏"), "happy")
            i = max(late, key=lambda x: (x.days_overdue, x.balance))
            return Answer(P.wrap("worry", f"Najstarsza zaległość: {i.invoice_number}\nKlient: {i.client_name}\n{f(i.balance)}, "
                                          f"{i.days_overdue} dni po terminie (termin {i.due_date})."), "worry",
                          actions=[("record", "naleznosci", i.invoice_number)])
        if ent is None and "client" in self.ctx and self._carry(q):
            ent = ("client", *self.ctx["client"])
        if ent and ent[0] == "client":
            self.ctx["client"] = (ent[1], ent[2])
            mine = [d for d in debts if d.client_id == ent[1]]
            if not mine:
                return Answer(P.wrap("good", f"{ent[2]} nic nie zalega — saldo zero. ✅"), "happy",
                              actions=[("tab", "klienci")])
            d = mine[0]
            tail = f" W tym po terminie: {f(d.overdue)}." if d.overdue > EPS else " Nic po terminie."
            return Answer(P.wrap("worry" if d.overdue > EPS else "found", f"{d.client_name} wisi {f(d.balance)} "
                                                                       f"({d.invoices} fakt.).{tail}"),
                          "worry" if d.overdue > EPS else "talk",
                          actions=[("tab", "naleznosci")] + ([("ask", "przypomnij o płatności")] if False else []),
                          chips=["a najstarsza zaległość?"])
        if any(t.startswith("wplyn") or t.startswith("termin") for t in q):
            today, until = date.today().isoformat(), (date.today() + timedelta(days=7)).isoformat()
            soon = sorted((i for i in rec.list_invoices() if i.balance > EPS and today <= i.due_date <= until), key=lambda i: i.due_date)
            if not soon:
                return Answer("W najbliższych 7 dniach nie ma terminów płatności.", "talk")
            lines = [f"• {i.due_date}: {i.client_name} — {f(i.balance)}" for i in soon[:5]]
            return Answer(P.wrap("found", f"Terminy w 7 dni ({len(soon)}, razem {f(sum(i.balance for i in soon))}):\n" + "\n".join(lines)),
                          actions=[("tab", "naleznosci")])
        if not debts:
            return Answer(P.wrap("good", "Nikt nic nie zalega. 🎉"), "happy")
        total, over = sum(d.balance for d in debts), sum(d.overdue for d in debts)
        debts.sort(key=lambda d: d.balance, reverse=True)
        lines = [f"{n}. {d.client_name} — {f(d.balance)}" + (f" (po terminie {f(d.overdue)})" if d.overdue > EPS else "")
                 for n, d in enumerate(debts[:3], 1)]
        core = f"Do zapłaty: {f(total)}, w tym po terminie {f(over)}.\nNajwięcej wiszą:\n" + "\n".join(lines)
        return Answer(P.wrap("worry" if over > EPS else "found", core), "worry" if over > EPS else "talk",
                      actions=[("tab", "naleznosci")], chips=["która zaległość jest najstarsza?"])

    # ----- magazyn
    def _find_item(self, item_id: int):
        with connect() as conn:
            return conn.execute("SELECT id, name, sku, unit, stock_quantity, min_quantity FROM items WHERE id=?", (item_id,)).fetchone()

    def _stock(self, ent, carry: bool = False) -> Answer:
        P = self.persona
        r = self._find_item(ent[1])
        if not r:
            return Answer("Nie widzę już tej pozycji w magazynie.", "worry")
        self.ctx["item"] = (r["id"], r["name"])
        try:
            from mini_erp.customer_order_service import CustomerOrderService
            reserved = CustomerOrderService().reserved_quantities().get(r["id"], 0.0)
        except Exception:
            reserved = 0.0
        st, unit = float(r["stock_quantity"]), r["unit"] or ""
        low = r["min_quantity"] and st < float(r["min_quantity"]) - 1e-9
        lines = [f"{r['name']} ({r['sku']}): {_qty(st)} {unit}".strip()]
        if reserved > EPS:
            lines.append(f"Zarezerwowane: {_qty(reserved)}, wolne: {_qty(max(0.0, st - reserved))}.")
        if low:
            lines.append(f"Poniżej minimum ({_qty(float(r['min_quantity']))}) — czas uzupełnić.")
        if st <= 0:
            lines.append("Na stanie pusto.")
        pre = "(mówimy o tej samej pozycji) " if carry else ""
        return Answer(P.wrap("worry" if (low or st <= 0) else "found", pre + "\n".join(lines)), "worry" if (low or st <= 0) else "talk",
                      actions=[("tab", "magazyn")], chips=["na ile dni starczy?", "ile kosztuje?"])

    def _runout(self, ent, q) -> Answer:
        from mini_erp.forecast_service import ForecastService
        P = self.persona
        rows = ForecastService().rows()
        if ent is None and "item" in self.ctx and self._carry(q):
            ent = ("item", *self.ctx["item"])
        if ent and ent[0] == "item":
            r = next((x for x in rows if x.item_id == ent[1]), None)
            self.ctx["item"] = (ent[1], ent[2])
            if r is None or r.daily_use <= 0:
                return Answer(f"{ent[2]}: brak zużycia w ostatnim okresie, więc nie umiem przewidzieć, kiedy się skończy.", "talk",
                              actions=[("tab", "prognoza")])
            days = r.days_left
            word = "dni" if days != 1 else "dzień"
            return Answer(P.wrap("worry" if days <= r.lead_days else "found",
                                 f"{r.name}: zapas wystarczy na ok. {days:.0f} {word} (zużycie {_qty(round(r.daily_use, 2))}/dzień, "
                                 f"dostawa trwa ~{r.lead_days} dni)."), "worry" if days <= r.lead_days else "talk",
                          actions=[("tab", "prognoza")])
        urgent = [r for r in rows if r.daily_use > 0 and r.days_left <= r.lead_days]
        with connect() as conn:
            below = conn.execute("SELECT name, stock_quantity, min_quantity, unit FROM items WHERE item_type != 'usluga' "
                                 "AND min_quantity > 0 AND stock_quantity < min_quantity - 1e-9 ORDER BY name").fetchall()
        if not urgent and not below:
            return Answer(P.wrap("good", "Nic nie kończy się szybciej, niż dojdzie dostawa, i nic nie jest poniżej minimum."), "happy",
                          actions=[("tab", "prognoza")])
        parts = []
        if below:
            parts.append(f"Poniżej minimum ({len(below)}):\n" + "\n".join(
                f"• {r['name']}: {_qty(round(float(r['stock_quantity']), 3))} (min. {_qty(float(r['min_quantity']))}) {(r['unit'] or '').rstrip('.')}".rstrip()
                for r in below[:5]))
        if urgent:
            urgent.sort(key=lambda r: r.days_left)
            parts.append(f"Skończy się szybciej niż dojdzie dostawa ({len(urgent)}):\n" + "\n".join(f"• {r.name}: {r.days_left:.0f} dni" for r in urgent[:5]))
        return Answer(P.wrap("worry", "\n".join(parts)), "worry",
                      actions=[("cmd", "restock", None), ("tab", "prognoza")])

    def _price(self, ent) -> Answer:
        P, f = self.persona, self._fmt
        if ent is None and "item" in self.ctx and not self._unmatched:
            ent = ("item", *self.ctx["item"])
        if not ent or ent[0] != "item":
            return Answer("Którego produktu cena Cię interesuje? Napisz np. „cena szafki”.", "talk")
        self.ctx["item"] = (ent[1], ent[2])
        with connect() as conn:
            gen = conn.execute("SELECT unit_price FROM prices WHERE product_id=? AND client_id IS NULL ORDER BY id DESC LIMIT 1", (ent[1],)).fetchone()
            cost = conn.execute("SELECT unit_cost FROM purchases WHERE item_id=? ORDER BY created_at DESC, id DESC LIMIT 1", (ent[1],)).fetchone()
        if not gen:
            return Answer(f"{ent[2]} nie ma ceny ogólnej w cenniku." + (f" Ostatni zakup: {f(cost['unit_cost'])}." if cost else ""),
                          "worry", actions=[("tab", "wycena"), ("tab", "cennik")])
        line = f"{ent[2]}: cena w cenniku {f(gen['unit_price'])}."
        if cost and cost["unit_cost"]:
            m = (gen["unit_price"] - cost["unit_cost"]) / gen["unit_price"] * 100 if gen["unit_price"] else 0
            line += f" Ostatni koszt zakupu {f(cost['unit_cost'])} (marża ok. {m:.0f}%)."
        return Answer(P.wrap("found", line), actions=[("tab", "cennik"), ("tab", "wycena")])

    def _client_card(self, ent) -> Answer:
        self.ctx["client"] = (ent[1], ent[2])
        a = self._debt(ent, [])
        with connect() as conn:
            last = conn.execute("SELECT invoice_number, created_at FROM sales WHERE client_id=? ORDER BY created_at DESC, id DESC LIMIT 1", (ent[1],)).fetchone()
        if last:
            a.text += f"\nOstatnia faktura: {last['invoice_number']} ({str(last['created_at'])[:10]})."
        return a

    def _item_card(self, ent) -> Answer:
        return self._stock(ent)

    # ----- sprzedaz i zakupy
    @staticmethod
    def _period(q: list[str]) -> tuple[date, date, str]:
        today = date.today()
        prev = any(t.startswith(("zeszl", "poprzedn", "ubieg")) for t in q)
        if "dzis" in q or "dzisiaj" in q:
            return today, today, "dziś"
        if "wczoraj" in q:
            y = today - timedelta(days=1)
            return y, y, "wczoraj"
        for i, t in enumerate(q):
            if t.startswith("ostatni") and i + 1 < len(q):
                nxt = q[i + 1]
                if nxt.isdigit() and i + 2 < len(q) and q[i + 2].startswith(("dni", "dzien")):
                    n = max(1, int(nxt))
                    return today - timedelta(days=n - 1), today, f"w ostatnich {n} dniach"
                if nxt.startswith(("tydz", "tygod")):
                    return today - timedelta(days=6), today, "w ostatnich 7 dniach"
                if nxt.startswith("miesi"):
                    return today - timedelta(days=29), today, "w ostatnich 30 dniach"
        month, year = _month_in(q), _year_in(q)
        if month:
            y = year or (today.year if month <= today.month else today.year - 1)
            end = (date(y + 1, 1, 1) if month == 12 else date(y, month + 1, 1)) - timedelta(days=1)
            return date(y, month, 1), end, f"w {MONTH_LOC[month]} {y}"
        if year:
            return date(year, 1, 1), date(year, 12, 31), f"w {year} r."
        if any(t.startswith("tydzien") or t.startswith("tygod") for t in q):
            mon = today - timedelta(days=today.weekday())
            return (mon - timedelta(days=7), mon - timedelta(days=1), "w zeszłym tygodniu") if prev else (mon, today, "w tym tygodniu")
        if any(t.startswith("rok") or t == "roku" for t in q):
            return (date(today.year - 1, 1, 1), date(today.year - 1, 12, 31), "w zeszłym roku") if prev else (date(today.year, 1, 1), today, "w tym roku")
        first = today.replace(day=1)
        if prev:
            last_prev = first - timedelta(days=1)
            return last_prev.replace(day=1), last_prev, "w zeszłym miesiącu"
        return first, today, "w tym miesiącu"

    RANK_WORDS = ("najlep", "najwiec", "najczesc", "top", "ranking", "hit", "bestsel")

    def _top_products(self, q: list[str]) -> Answer:
        P, f = self.persona, self._fmt
        if self._has_period(q):
            s, e, label = self._period(q)
        else:
            s, e, label = date(date.today().year, 1, 1), date.today(), "od początku roku"
        with connect() as conn:
            rows = conn.execute(
                "SELECT i.name, i.unit, SUM(s.quantity) AS qty, SUM(s.total) AS val FROM sales_net s "
                "JOIN items i ON i.id = s.product_id WHERE date(s.created_at) BETWEEN ? AND ? "
                "GROUP BY s.product_id HAVING SUM(s.total) > 0 ORDER BY val DESC LIMIT 5",
                (s.isoformat(), e.isoformat())).fetchall()
        if not rows:
            return Answer(f"Brak sprzedaży {label}, więc nie ułożę rankingu.", "talk", actions=[("tab", "sprzedaz")])
        lines = [f"{n}. {r['name']} — {f(float(r['val']))} ({_qty(round(float(r['qty']), 3))} {r['unit'] or ''})".rstrip()
                 for n, r in enumerate(rows, 1)]
        return Answer(P.wrap("found", f"Najlepiej sprzedające się produkty {label}:\n" + "\n".join(lines)),
                      actions=[("tab", "sprzedaz")], chips=["a na czym najwięcej zarabiam?"])

    def _sum(self, q: list[str], what: str, ent=None) -> Answer:
        P, f = self.persona, self._fmt
        if isinstance(ent, list):
            ent = None
        if what == "sales" and any(t.startswith(self.RANK_WORDS) for t in q):
            return self._top_products(q)
        s, e, label = self._period(q)
        table, col = ("sales_net", "total") if what == "sales" else ("purchases", "total")
        # filtr: towar ("ile sprzedalem kaucji") albo klient ("ile sprzedalem OLX")
        flt, args, who = "", (), ""
        if ent and ent[0] == "item":
            flt, args, who = (" AND product_id = ?" if what == "sales" else " AND item_id = ?"), (ent[1],), ent[2]
            self.ctx["item"] = (ent[1], ent[2])
        elif ent and ent[0] == "client" and what == "sales":
            flt, args, who = " AND client_id = ?", (ent[1],), ent[2]
            self.ctx["client"] = (ent[1], ent[2])

        def total(a: date, b: date) -> tuple[float, int, float]:
            with connect() as conn:
                r = conn.execute(f"SELECT COALESCE(SUM({col}),0) AS s, COUNT(*) AS n, COALESCE(SUM(quantity),0) AS q FROM {table} "
                                 f"WHERE date(created_at) BETWEEN ? AND ?{flt}", (a.isoformat(), b.isoformat(), *args)).fetchone()
            return float(r["s"]), int(r["n"]), float(r["q"])
        cur, n, qty = total(s, e)
        span = (e - s).days + 1
        ps, pe = s - timedelta(days=span), s - timedelta(days=1)
        prev, _, _ = total(ps, pe)
        noun = "Sprzedaż" if what == "sales" else "Zakupy"
        if who and ent[0] == "item":
            it = self._find_item(ent[1])
            unit = ((it["unit"] if it else "") or "szt.").rstrip(".")
            line = f"{noun} {who} {label}: {_qty(round(qty, 3))} {unit} za {f(cur)} ({n} poz.)."
        elif who:
            line = f"{noun} dla {who} {label}: {f(cur)} ({n} poz.)."
        else:
            line = f"{noun} {label}: {f(cur)} ({n} poz.)."
        if prev > EPS and "dzis" not in q:
            diff = (cur - prev) / prev * 100
            line += f" To {abs(diff):.0f}% {'więcej' if diff >= 0 else 'mniej'} niż w poprzednim takim okresie ({f(prev)})."
        up = cur >= prev
        return Answer(P.wrap("cheer" if (what == "sales" and up and cur > EPS) else "found", line),
                      "happy" if (what == "sales" and up and cur > EPS) else "talk",
                      actions=[("tab", "sprzedaz" if what == "sales" else "zakupy")], chips=["a w zeszłym miesiącu?"] if not any(t.startswith("zeszl") for t in q) else [])

    # ----- produkcja, receptury, koszty, rentownosc
    @staticmethod
    def _has_period(q: list[str]) -> bool:
        return _explicit_period(q)

    def _pick_item(self, ent):
        if ent and ent[0] == "item":
            return ent
        if ent is None and "item" in self.ctx and not self._unmatched:
            return ("item", *self.ctx["item"])
        return None

    def _recipe_rows(self, conn, pid: int):
        return conn.execute(
            "SELECT rl.id, rl.material_id, rl.quantity_per_unit AS q, COALESCE(rl.waste_percent,0) AS w, m.name, m.unit, m.stock_quantity "
            "FROM recipe_lines rl JOIN items m ON m.id = rl.material_id WHERE rl.product_id = ? ORDER BY m.name", (pid,)).fetchall()

    def _unit_cost(self, conn, item_id: int, avg: dict, seen: tuple = ()) -> tuple[float | None, str | None]:
        """Koszt jednostkowy: receptura (z odpadem), a gdy jej nie ma - srednia cena zakupu. Zwraca (koszt, nazwa brakujacego skladnika)."""
        rows = self._recipe_rows(conn, item_id) if item_id not in seen else []
        if rows:
            total = 0.0
            for r in rows:
                c, miss = self._unit_cost(conn, r["material_id"], avg, seen + (item_id,))
                if c is None:
                    return None, miss or r["name"]
                total += c * r["q"] * (1 + r["w"] / 100)
            return total, None
        if item_id in avg:
            return avg[item_id], None
        name = conn.execute("SELECT name FROM items WHERE id=?", (item_id,)).fetchone()
        return None, name["name"] if name else "?"

    @staticmethod
    def _avg_costs(conn) -> dict[int, float]:
        return {r["item_id"]: r["s"] / r["q"] for r in conn.execute(
            "SELECT item_id, SUM(total) AS s, SUM(quantity) AS q FROM purchases WHERE quantity > 0 GROUP BY item_id").fetchall() if r["q"]}

    def _recipe(self, ent) -> Answer:
        P = self.persona
        ent = self._pick_item(ent)
        if not ent:
            return Answer("Którego produktu receptura? Napisz np. „z czego składa się szafka”.", "talk")
        self.ctx["item"] = (ent[1], ent[2])
        with connect() as conn:
            rows = self._recipe_rows(conn, ent[1])
        if not rows:
            return Answer(f"{ent[2]} nie ma receptury — to pozycja kupowana albo jeszcze nie rozpisana.", "talk", actions=[("tab", "receptury")])
        lines = [f"• {r['name']} — {_qty(r['q'])} {r['unit'] or ''}".rstrip() + (f" (+{_qty(r['w'])}% odpadu)" if r["w"] else "") for r in rows]
        return Answer(P.wrap("found", f"{ent[2]} — na 1 szt. potrzeba:\n" + "\n".join(lines)), actions=[("tab", "receptury")],
                      chips=["ile kosztuje wyprodukowanie?", "ile mogę wyprodukować?"])

    def _cost(self, ent) -> Answer:
        P, f = self.persona, self._fmt
        ent = self._pick_item(ent)
        if not ent:
            return Answer("Którego produktu koszt policzyć? Napisz np. „koszt wytworzenia szafki”.", "talk")
        self.ctx["item"] = (ent[1], ent[2])
        with connect() as conn:
            avg = self._avg_costs(conn)
            cost, missing = self._unit_cost(conn, ent[1], avg)
            rows = self._recipe_rows(conn, ent[1])
            price = conn.execute("SELECT unit_price FROM prices WHERE product_id=? AND client_id IS NULL ORDER BY id DESC LIMIT 1", (ent[1],)).fetchone()
            parts = []
            for r in rows:
                c, _m = self._unit_cost(conn, r["material_id"], avg)
                if c is not None:
                    parts.append((c * r["q"] * (1 + r["w"] / 100), r["name"]))
        if cost is None and not rows:
            return Answer(f"{ent[2]} nie ma ani receptury, ani zakupów — nie ma z czego policzyć kosztu.", "talk",
                          actions=[("tab", "receptury"), ("tab", "zakupy")])
        if cost is None:
            return Answer(P.wrap("worry", f"Nie policzę kosztu {ent[2]} — brakuje ceny zakupu dla: {missing}. Dodaj zakup tego materiału."), "worry",
                          actions=[("tab", "zakupy"), ("tab", "wycena")])
        line = f"Koszt wytworzenia {ent[2]}: {f(cost)} za sztukę."
        if parts:
            parts.sort(reverse=True)
            line += "\nNajwięcej kosztują: " + ", ".join(f"{n} ({f(c)})" for c, n in parts[:3]) + "."
        if price and price["unit_price"]:
            m = (price["unit_price"] - cost) / price["unit_price"] * 100
            line += f"\nCena w cenniku {f(price['unit_price'])} → marża ok. {m:.0f}%."
        return Answer(P.wrap("found", line), actions=[("tab", "wycena"), ("tab", "receptury")])

    def _canmake_all(self) -> Answer:
        """'Co moge wyprodukowac?' - wszystkie produkty z receptura i ile sztuk pozwala zapas materialow."""
        out = []
        with connect() as conn:
            prods = conn.execute("SELECT DISTINCT i.id, i.name FROM recipe_lines rl JOIN items i ON i.id = rl.product_id ORDER BY i.name").fetchall()
            for p in prods:
                rows = self._recipe_rows(conn, p["id"])
                if rows:
                    n = min(float(r["stock_quantity"]) / (r["q"] * (1 + r["w"] / 100)) if r["q"] else 1e9 for r in rows)
                    out.append((int(max(0.0, n) + 1e-9), p["name"]))
        if not out:
            return Answer("Żaden produkt nie ma jeszcze receptury, więc nie policzę, co da się wyprodukować.", "talk", actions=[("tab", "receptury")])
        out.sort(reverse=True)
        lines = [f"• {name}: do {n} szt." if n > 0 else f"• {name}: brak materiałów" for n, name in out[:6]]
        return Answer(self.persona.wrap("found", "Z materiałów na stanie zrobisz:\n" + "\n".join(lines)), "talk",
                      actions=[("tab", "produkcja"), ("cmd", "new_production", None)])

    def _canmake(self, ent, q: list[str] | None = None) -> Answer:
        P = self.persona
        if ent is None and q is not None and _is_general(q):
            return self._canmake_all()
        ent = self._pick_item(ent)
        if not ent:
            return self._canmake_all()
        self.ctx["item"] = (ent[1], ent[2])
        with connect() as conn:
            rows = self._recipe_rows(conn, ent[1])
        if not rows:
            return Answer(f"{ent[2]} nie ma receptury, więc nie policzę, ile da się zrobić.", "talk", actions=[("tab", "receptury")])
        per = [(float(r["stock_quantity"]) / (r["q"] * (1 + r["w"] / 100)), r) for r in rows]
        n, lim = min(per, key=lambda t: t[0])
        n = int(max(0.0, n) + 1e-9)
        if n <= 0:
            return Answer(P.wrap("worry", f"Z obecnych materiałów nie zrobisz ani jednej sztuki {ent[2]}. Brakuje: {lim['name']} "
                                          f"(stan {_qty(float(lim['stock_quantity']))}, potrzeba {_qty(lim['q'])} na sztukę)."), "worry",
                          actions=[("tab", "prognoza"), ("tab", "zakupy")])
        return Answer(P.wrap("found", f"Z materiałów na stanie zrobisz do {n} szt. {ent[2]}.\nOgranicza: {lim['name']} "
                                      f"(stan {_qty(float(lim['stock_quantity']))}, potrzeba {_qty(round(lim['q'] * (1 + lim['w'] / 100), 3))} na sztukę).\n"
                                      "Liczę tylko zapas materiałów w magazynie."), actions=[("tab", "produkcja")])

    def _production(self, q: list[str]) -> Answer:
        P = self.persona
        s, e, label = self._period(q) if self._has_period(q) else (date.today().replace(day=1), date.today(), "w tym miesiącu")
        with connect() as conn:
            rows = conn.execute(
                "SELECT i.name, i.unit, SUM(o.quantity) AS qty, COUNT(*) AS n FROM production_orders o JOIN items i ON i.id = o.product_id "
                "WHERE date(o.created_at) BETWEEN ? AND ? GROUP BY o.product_id ORDER BY qty DESC", (s.isoformat(), e.isoformat())).fetchall()
        if not rows:
            return Answer(f"Nie ma żadnej produkcji {label}.", "talk", actions=[("tab", "produkcja")])
        lines = [f"• {r['name']}: {_qty(r['qty'])} {r['unit'] or ''}".rstrip() + f" ({r['n']} zlec.)" for r in rows[:5]]
        more = f"\n…i jeszcze {len(rows) - 5} pozycji." if len(rows) > 5 else ""
        return Answer(P.wrap("found", f"Produkcja {label}: {len(rows)} produktów, {sum(r['n'] for r in rows)} zleceń.\n" + "\n".join(lines) + more),
                      actions=[("tab", "produkcja")])

    def _profit(self, q: list[str], ent) -> Answer:
        from mini_erp.costing_service import CostingService
        P, f = self.persona, self._fmt
        if self._has_period(q):
            s, e, label = self._period(q)
        else:
            s, e, label = date(date.today().year, 1, 1), date.today(), "od początku roku"
        res = CostingService().compute()
        sales = CostingService.filter_period(res.sales, s, e)
        item = ent if ent and ent[0] == "item" else None
        if item:
            sales = [x for x in sales if x.product_id == item[1]]
            self.ctx["item"] = (item[1], item[2])
        if not sales:
            return Answer(f"Brak sprzedaży {label}" + (f" dla {item[2]}" if item else "") + ", więc nie policzę marży.", "talk", actions=[("tab", "rentownosc")])
        zero = [x for x in sales if x.zero_cost]
        rev, cost = sum(x.revenue for x in sales), sum(x.cost for x in sales)
        mar = rev - cost
        pct = mar / rev * 100 if rev else 0
        tilde = "~" if any(x.status == "est" for x in sales) else ""
        head = f"{item[2] + ': ' if item else ''}przychód {f(rev)}, koszt {tilde}{f(cost)}, marża {tilde}{f(mar)} ({pct:.0f}%) — {label}."
        by: dict[str, list[float]] = {}
        for x in sales:
            a = by.setdefault(x.product_name, [0.0, 0.0])
            a[0] += x.revenue; a[1] += x.revenue - x.cost
        lines = []
        if not item and len(by) > 1:
            ranked = sorted(by.items(), key=lambda kv: kv[1][1], reverse=True)
            lines.append("Najwięcej zarabiasz na: " + ", ".join(f"{n} ({f(m)})" for n, (_r, m) in ranked[:3]) + ".")
            neg = [(n, m) for n, (_r, m) in ranked if m < -0.005]
            if neg:
                lines.append("Na minusie: " + ", ".join(f"{n} ({f(m)})" for n, m in neg[:3]) + ".")
        if any(x.status == "est" for x in sales):
            lines.append("Część kosztów jest szacowana (z receptury albo średniej ceny zakupu).")
        if zero:
            lines.append(f"Koszt 0 (brak zakupu i receptury): " + ", ".join(sorted({x.product_name for x in zero})[:3])
                         + ("…" if len({x.product_name for x in zero}) > 3 else "") + ".")
        text = head + ("\n" + "\n".join(lines) if lines else "")
        bad = mar < 0 or any(m < -0.005 for _r, m in by.values())
        return Answer(P.wrap("worry" if bad else "cheer" if mar > 0 else "found", text), "worry" if bad else "happy" if mar > 0 else "talk",
                      actions=[("tab", "rentownosc")], chips=["dlaczego marża jest 100%?"] if pct >= 99 else [])

    def _topclients(self, q: list[str]) -> Answer:
        P, f = self.persona, self._fmt
        if self._has_period(q):
            s, e, label = self._period(q)
        else:
            s, e, label = date(date.today().year, 1, 1), date.today(), "od początku roku"
        with connect() as conn:
            rows = conn.execute(
                "SELECT c.name, SUM(s.total) AS t FROM sales_net s JOIN clients c ON c.id = s.client_id "
                "WHERE date(s.created_at) BETWEEN ? AND ? GROUP BY s.client_id HAVING t > 0 ORDER BY t DESC LIMIT 5",
                (s.isoformat(), e.isoformat())).fetchall()
            total = conn.execute("SELECT COALESCE(SUM(total),0) AS t FROM sales_net WHERE date(created_at) BETWEEN ? AND ?",
                                 (s.isoformat(), e.isoformat())).fetchone()["t"]
        if not rows:
            return Answer(f"Brak sprzedaży {label}.", "talk", actions=[("tab", "sprzedaz")])
        lines = [f"{n}. {r['name']} — {f(r['t'])}" + (f" ({r['t'] / total * 100:.0f}%)" if total else "") for n, r in enumerate(rows, 1)]
        return Answer(P.wrap("found", f"Najlepsi klienci ({label}):\n" + "\n".join(lines)), actions=[("tab", "klienci")])

    # ----- plan dnia
    def _todo_answer(self) -> Answer:
        items = self._todo()
        if not items:
            return Answer(self.persona.wrap("good", "Na dziś czysto! Nic nie pali się ani nie spóźnia. ✨"), "happy", actions=[("tab", "pulpit")])
        lines = [f"{ic} {t} — {d}" for ic, t, d in items[:6]]
        more = f"\n…i jeszcze {len(items) - 6}." if len(items) > 6 else ""
        return Answer(self.persona.wrap("worry", f"Na dziś ({len(items)}):\n" + "\n".join(lines) + more), "worry", actions=[("tab", "pulpit")])

    def _calendar(self, q: list[str]) -> Answer:
        from mini_erp.calendar_service import CalendarService
        today = date.today()
        if "jutro" in q:
            s = e = today + timedelta(days=1); label = "jutro"
        else:
            s, e, label = today, today + timedelta(days=7 - today.weekday() - 1 if today.weekday() < 6 else 0), "do końca tygodnia"
            if e < s:
                e = s
        evs = [x for x in CalendarService().events_between(s, e) if not x.done]
        if not evs:
            return Answer(self.persona.wrap("good", f"{label.capitalize()} nic nie ma w kalendarzu."), "happy", actions=[("tab", "kalendarz")])
        evs.sort(key=lambda x: x.date)
        lines = [f"• {x.date}: {x.title}" + (f" — {self._fmt(x.amount)}" if x.amount else "") for x in evs[:6]]
        more = f"\n…i jeszcze {len(evs) - 6}." if len(evs) > 6 else ""
        return Answer(self.persona.wrap("found", f"W kalendarzu ({label}): {len(evs)}\n" + "\n".join(lines) + more), actions=[("tab", "kalendarz")])

    def _offers(self) -> Answer:
        from mini_erp.offer_service import OfferService, SENT
        f = self._fmt
        svc = OfferService()
        sent = [o for o in svc.list_offers() if o.status == SENT]
        exp = svc.expiring(3)
        if not sent:
            return Answer("Żadna oferta nie czeka teraz na odpowiedź klienta.", "talk", actions=[("tab", "oferty")])
        line = f"Na odpowiedź czeka {len(sent)} ofert na łącznie {f(sum(o.total for o in sent))}."
        if exp:
            line += "\nWygasają lub już wygasły:\n" + "\n".join(f"• {o.number} — {o.client_name} (do {o.valid_until})" for o in exp[:4])
        return Answer(self.persona.wrap("worry" if exp else "found", line), "worry" if exp else "talk", actions=[("tab", "oferty")])

    def _orders(self) -> Answer:
        from mini_erp.customer_order_service import CustomerOrderService
        orders = CustomerOrderService().list_orders()
        late = [o for o in orders if o.is_overdue]
        if not late:
            return Answer(self.persona.wrap("good", f"Żadne zamówienie nie jest po terminie ({len(orders)} wszystkich)."), "happy",
                          actions=[("tab", "zamowienia")])
        o = min(late, key=lambda x: x.due_date)
        return Answer(self.persona.wrap("worry", f"Po terminie: {len(late)}. Najstarsze: {o.number} ({o.client_name}), termin był {o.due_date}."),
                      "worry", actions=[("tab", "zamowienia")])

    def _health(self) -> Answer:
        from mini_erp.health_service import ERROR, HealthService
        issues = HealthService().run(fast=True)
        errs = [i for i in issues if i.severity == ERROR]
        if not issues:
            return Answer(self.persona.wrap("good", "Dane wyglądają zdrowo — kontrole nic nie znalazły. 🩺"), "happy", actions=[("tab", "zdrowie")])
        lines = [f"• {i.title}: {i.count}" for i in issues[:5]]
        return Answer(self.persona.wrap("worry" if errs else "found", "Kontrola danych znalazła:\n" + "\n".join(lines)), "worry" if errs else "talk",
                      actions=[("tab", "zdrowie")])
