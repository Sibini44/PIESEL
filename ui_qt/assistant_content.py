"""Treści asystentki: teksty, wskazówki i przypisane do nich pliki dźwiękowe.

Wszystko trzyma się w jednym pliku `assets/assistant/messages.json` (obok aplikacji, więc działa
w wersji przenośnej) i można to edytować w programie: Asystentka → „Edytuj teksty i głosy…”,
albo ręcznie w pliku. Wgrane nagrania lądują w `assets/assistant/voice/`.

Rodzaje wpisów (`kind`):
  tip            - wskazówka pokazywana cyklicznie
  fun            - ciekawostka / miły tekst pokazywany cyklicznie
  event:<klucz>  - reakcja na zdarzenie (greeting_morning/day/evening, sale, production, backup)
  tab:<zakładka> - wskazówka pokazywana raz przy pierwszym wejściu na zakładkę

Opcjonalne pole `persona`: "piesel" albo "asystentka" - wpis pokazuje się tylko przy tej postaci
(np. psie żarty tylko u Piesełka, a „tęskniłam” tylko u asystentki). Bez pola - u obu."""
from __future__ import annotations

import json
import random
import shutil
import uuid
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent / "assets" / "assistant"
MESSAGES_FILE = BASE_DIR / "messages.json"
VOICE_DIR = BASE_DIR / "voice"
AUDIO_EXT = (".wav", ".mp3", ".ogg", ".m4a", ".flac")

KIND_LABELS = {"tip": "Wskazówka (cykliczna)", "fun": "Ciekawostka / miły tekst"}
EVENT_LABELS = {
    "event:greeting_morning": "Zdarzenie: powitanie rano",
    "event:greeting_day": "Zdarzenie: powitanie w ciągu dnia",
    "event:greeting_evening": "Zdarzenie: powitanie wieczorem",
    "event:sale": "Zdarzenie: zapisana sprzedaż",
    "event:production": "Zdarzenie: zakończona produkcja",
    "event:backup": "Zdarzenie: przypomnienie o kopii zapasowej",
    "event:welcome_back": "Zdarzenie: powrót po dłuższej przerwie",
    "event:summary": "Zdarzenie: podsumowanie dnia ({sales}, {production}, {todo})",
    "event:milestone": "Zdarzenie: okrągła liczba dziś ({n}, {what})",
}

DEFAULT_ENTRIES: list[dict] = [
    # --- cykliczne wskazówki ---
    {"kind": "tip", "text": "Ctrl+Shift+P otwiera paletę poleceń — wpisz kilka liter i przejdziesz gdziekolwiek w programie."},
    {"kind": "tip", "text": "Usunąłeś coś przez pomyłkę? Ctrl+Z cofa ostatnie usunięcie."},
    {"kind": "tip", "text": "Ctrl+Enter zatwierdza każde okno — nie musisz sięgać po mysz."},
    {"kind": "tip", "text": "Prawy przycisk myszy na fakturze pozwala od razu przejść do klienta albo do należności."},
    {"kind": "tip", "text": "Ctrl+Shift+E zapisuje widok, który właśnie oglądasz, do pliku CSV."},
    {"kind": "tip", "text": "Szerokości kolumn i sortowanie tabel zapamiętują się same — ustaw raz i masz spokój."},
    {"kind": "tip", "text": "Produkcja zbiorcza (Ctrl+Alt+P) pozwala zrobić kilka produktów z kilku materiałów w jednym zleceniu."},
    {"kind": "tip", "text": "Kalkulator odzysku miedzi znajdziesz pod Ctrl+Shift+M."},
    {"kind": "tip", "text": "Przed zatwierdzeniem spisu z natury zobaczysz podsumowanie różnic — nic nie zmieni się bez Twojej zgody."},
    # --- ciekawostki / miłe teksty ---
    {"kind": "fun", "text": "Porządek w magazynie to połowa zysku. Druga połowa to faktury zapłacone w terminie. 😉"},
    {"kind": "fun", "text": "Jak idzie dzień? Pamiętaj, żeby co jakiś czas wstać od biurka i się przeciągnąć. 🧘"},
    {"kind": "fun", "text": "Dobra kawa poprawia każdy raport. ☕"},
    {"kind": "fun", "text": "Jestem tu, gdybyś potrzebował podpowiedzi — wystarczy kliknąć mnie myszką."},
    {"kind": "fun", "text": "Mały krok dziś, mniej bałaganu jutro. Dasz radę! 💪"},
    # --- zdarzenia ---
    {"kind": "event:greeting_morning", "text": "Dzień dobry! Miłego dnia w PIESEŁ 🌞"},
    {"kind": "event:greeting_day", "text": "Cześć! Gdybyś czegoś szukał, kliknij mnie."},
    {"kind": "event:greeting_evening", "text": "Dobry wieczór! Pamiętaj o kopii zapasowej 💾"},
    {"kind": "event:sale", "text": "Sprzedaż zapisana! 🎉\nSprawdź później, czy klient zapłacił w terminie."},
    {"kind": "event:production", "text": "Produkcja zakończona — stany w magazynie uzupełnione. ✔"},
    {"kind": "event:backup", "text": "Dawno nie robiłeś kopii zapasowej danych. 💾\nZrobić ją teraz?"},
]

# Dopisywane raz do istniejących plików messages.json (settings["defaults_version"] < 2),
# żeby aktualizacja nie nadpisywała ani nie dublowała tego, co użytkownik już zmienił.
DEFAULTS_VERSION = 4
DEFAULT_ENTRIES_V3: list[dict] = [
    {"kind": "event:welcome_back", "text": "Witaj z powrotem! 🐶 Tęskniłem. Gdybyś potrzebował listy spraw, kliknij tutaj.",
     "persona": "piesel"},
    {"kind": "event:summary", "text": "Podsumowanie dnia: sprzedaży {sales}, produkcji {production}.\nNa liście do zrobienia: {todo}. Pamiętaj o kopii zapasowej 💾"},
    {"kind": "event:milestone", "text": "To już {n}. {what} dzisiaj! 🔥 Tak trzymać!"},
    {"kind": "tip", "text": "Ctrl+Alt+F włącza tryb skupienia — wtedy milczę, aż go wyłączysz."},
    {"kind": "tip", "text": "Gdy długo nic nie robisz, zasypiam. Ruch myszką mnie budzi. 💤"},
]
DEFAULT_ENTRIES_V2: list[dict] = [
    # --- wskazówki o programie ---
    {"kind": "tip", "text": "Kliknij mnie i wybierz „Zapytaj…” — to szybkie wyszukiwanie klientów, faktur i pozycji."},
    {"kind": "tip", "text": "W menu pod moim kliknięciem jest „Wygląd”: możesz wgrać własne postacie jako presety."},
    {"kind": "tip", "text": "Chcesz, żebym milczał? Kliknij mnie i wybierz „Wycisz na godzinę” albo do końca dnia.", "persona": "piesel"},
    {"kind": "tip", "text": "Moje teksty i głosy możesz zmienić w „Edytuj teksty i głosy…” — dopisz własne wskazówki dla zespołu."},
    {"kind": "tip", "text": "W „Co dziś do zrobienia” kliknięcie pozycji otwiera od razu listę z właściwym filtrem."},
    {"kind": "tip", "text": "W sprzedaży i magazynie sortujesz tabelę kliknięciem w nagłówek kolumny, a program to zapamięta."},
    {"kind": "tip", "text": "Ctrl+Shift+E zapisuje to, co masz na ekranie, do CSV — razem z aktualnym filtrem."},
    {"kind": "tip", "text": "Nowy zakup dodasz skrótem Ctrl+Shift+N, a Ctrl+Z cofa ostatnie usunięcie."},
    # --- ciekawostki ---
    {"kind": "fun", "text": "Księgowość podwójną opisał w 1494 r. włoski mnich Luca Pacioli. Jego zasady działają do dziś. 📚"},
    {"kind": "fun", "text": "FIFO — „pierwsze weszło, pierwsze wyszło”. Tak właśnie wyceniam zużycie materiałów z najstarszych partii."},
    {"kind": "fun", "text": "Miedź można przetapiać wielokrotnie bez utraty właściwości. Odzysk to czysty zysk. ♻"},
    {"kind": "fun", "text": "Marża 20% od ceny sprzedaży to narzut 25% od kosztu — warto nie mylić tych dwóch liczb."},
    {"kind": "fun", "text": "Zasada 80/20: zwykle około 20% produktów daje 80% zysku. Sprawdź w Rentowności, które to u Ciebie. 📈"},
    {"kind": "fun", "text": "Ostatnia cyfra NIP-u to cyfra kontrolna — dlatego program wychwytuje literówki w numerach."},
    {"kind": "fun", "text": "Ostatnia cyfra kodu EAN-13 też jest kontrolna. Czytnik od razu widzi, że kod jest błędny."},
    {"kind": "fun", "text": "W Polsce VAT działa od 1993 roku. Wcześniej był podatek obrotowy."},
    {"kind": "fun", "text": "Słowo „bank” pochodzi od włoskiego „banco” — ławy, przy której dawni bankierzy liczyli pieniądze. 🏦"},
    {"kind": "fun", "text": "Reguła 20-20-20: co 20 minut spójrz na coś oddalonego o 6 m przez 20 sekund. Oczy będą wdzięczne. 👀"},
    {"kind": "fun", "text": "W 1947 roku w komputerze Harvard Mark II znaleziono ćmę — to stąd popularna anegdota o pierwszym „bugu”. 🐛"},
    {"kind": "fun", "text": "Psi nos ma nawet do 300 milionów receptorów węchowych, a ludzki około 6 milionów. Ja i tak wolę liczby. 🐶",
     "persona": "piesel"},
    {"kind": "fun", "text": "Pieseł nie prosi o podwyżkę. Pieseł prosi o chrupka. 🦴", "persona": "piesel"},
    {"kind": "fun", "text": "Wuf! Zapasy bezpieczeństwa są jak chrupki: lepiej mieć o jedno pudełko za dużo niż za mało.",
     "persona": "piesel"},
    {"kind": "fun", "text": "Spis z natury najlepiej robić wtedy, gdy nic się nie rusza — mniej korekt, więcej spokoju."},
]

# Wersja 4: postać zależy od wyglądu (asystentka / Pieseł) - wersje tekstów dla asystentki.
DEFAULT_ENTRIES_V4: list[dict] = [
    {"kind": "event:welcome_back", "text": "Witaj z powrotem! 😊 Tęskniłam. Gdybyś potrzebował listy spraw, kliknij tutaj.",
     "persona": "asystentka"},
    {"kind": "tip", "text": "Chcesz, żebym milczała? Kliknij mnie i wybierz „Wycisz na godzinę” albo do końca dnia.",
     "persona": "asystentka"},
    {"kind": "fun", "text": "Nie proszę o podwyżkę. Wystarczy mi porządek w fakturach. ✨", "persona": "asystentka"},
    {"kind": "fun", "text": "Zapasy bezpieczeństwa są jak parasolka: lepiej mieć ją przy sobie, zanim zacznie padać. ☂️",
     "persona": "asystentka"},
]
# Teksty typowo psie z wcześniejszych wersji - przy migracji dostają persona="piesel".
_DOG_TEXTS = {e["text"].strip() for e in DEFAULT_ENTRIES_V2 + DEFAULT_ENTRIES_V3 if e.get("persona") == "piesel"}
_RENAMED = {"Kliknij mnie i wybierz „Zapytaj pieseła…” — to szybkie wyszukiwanie klientów, faktur i pozycji.":
            "Kliknij mnie i wybierz „Zapytaj…” — to szybkie wyszukiwanie klientów, faktur i pozycji."}

DEFAULT_TAB_TIPS = {
    "💰 Sprzedaż": "Chipy nad listą filtrują jednym kliknięciem, a prawy przycisk na fakturze pozwala „przejść do klienta”.",
    "📦 Magazyn": "Filtr „Do uzupełnienia” pokazuje braki. Ctrl+Shift+E zapisuje bieżący widok do CSV.",
}

DEFAULT_SETTINGS = {"interval_minutes": 25, "voice_enabled": True, "volume": 70,
                    "idle_minutes": 10,            # po tylu minutach bez ruchu zasypia (0 = nigdy)
                    "summary_hour": 16,            # od tej godziny raz dziennie podsumowuje dzień (24 = wyłączone)
                    "min_gap_minutes": 30,         # minimalny odstęp między samodzielnymi podpowiedziami
                    "context_cooldown_minutes": 15}  # jak często ta sama podpowiedź zakładki


class AssistantContent:
    """Wczytuje/zapisuje treści; dobiera losowy tekst bez powtórek."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = Path(path) if path else MESSAGES_FILE
        self.entries: list[dict] = []
        self.settings: dict = dict(DEFAULT_SETTINGS)
        self.persona = ""                  # "asystentka" / "piesel" - ustawia widżet asystentki wg wyglądu
        self._recent: list[str] = []
        self.load()

    # ---------------------------------------------------------------- IO

    @staticmethod
    def _new(kind: str, text: str, audio: str = "", enabled: bool = True, persona: str = "") -> dict:
        e = {"id": uuid.uuid4().hex[:8], "kind": kind, "text": text, "audio": audio, "enabled": enabled}
        if persona:
            e["persona"] = persona
        return e

    def defaults(self, tab_tips: dict[str, str] | None = None) -> list[dict]:
        out = [self._new(e["kind"], e["text"], persona=e.get("persona", ""))
               for e in DEFAULT_ENTRIES + DEFAULT_ENTRIES_V2 + DEFAULT_ENTRIES_V3 + DEFAULT_ENTRIES_V4]
        for tab, text in (tab_tips or DEFAULT_TAB_TIPS).items():
            out.append(self._new(f"tab:{tab}", text))
        return out

    def load(self) -> None:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self.entries = [e for e in data.get("entries", []) if isinstance(e, dict) and e.get("text") is not None]
            self.settings = {**DEFAULT_SETTINGS, **data.get("settings", {})}
            for e in self.entries:
                e.setdefault("id", uuid.uuid4().hex[:8])
                e.setdefault("audio", "")
                e.setdefault("enabled", True)
            self._migrate()
        except (OSError, ValueError):
            self.entries = self.defaults()
            self.settings = {**DEFAULT_SETTINGS, "defaults_version": DEFAULTS_VERSION}

    def _migrate(self) -> None:
        """Jednorazowo dopisuje nowe teksty domyślne do istniejącego pliku (bez dublowania)."""
        current = int(self.settings.get("defaults_version", 1))
        if current >= DEFAULTS_VERSION:
            return
        have = {e["text"].strip() for e in self.entries}
        if current < 4:                     # postać zależna od wyglądu: oznacz psie teksty, popraw nazwy
            for e in self.entries:
                t = e["text"].strip()
                if t in _RENAMED:
                    e["text"] = _RENAMED[t]
                elif t in _DOG_TEXTS and not e.get("persona"):
                    e["persona"] = "piesel"
            have = {e["text"].strip() for e in self.entries}
        for ver, batch in ((2, DEFAULT_ENTRIES_V2), (3, DEFAULT_ENTRIES_V3), (4, DEFAULT_ENTRIES_V4)):
            if current >= ver:
                continue
            for e in batch:
                if e["text"].strip() not in have:
                    self.entries.append(self._new(e["kind"], e["text"], persona=e.get("persona", "")))
        self.settings["defaults_version"] = DEFAULTS_VERSION
        try:
            self.save()
        except OSError:
            pass

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        payload = {"settings": self.settings, "entries": self.entries}
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def merge_missing_defaults(self, tab_tips: dict[str, str]) -> None:
        """Dopisuje brakujące wpisy domyślne dla zakładek (np. po aktualizacji programu)."""
        have = {e["kind"] for e in self.entries if e["kind"].startswith("tab:")}
        added = False
        for tab, text in tab_tips.items():
            if f"tab:{tab}" not in have:
                self.entries.append(self._new(f"tab:{tab}", text))
                added = True
        if added:
            self.save()

    # ---------------------------------------------------------------- dostęp

    def _pool(self, kinds: tuple[str, ...]) -> list[dict]:
        who = getattr(self, "persona", "")
        return [e for e in self.entries if e.get("enabled", True) and e["text"].strip() and e["kind"] in kinds
                and (not e.get("persona") or not who or e["persona"] == who)]

    def pick(self, kinds: tuple[str, ...] = ("tip", "fun")) -> dict | None:
        """Losowy włączony wpis; unika ostatnio pokazanych (żeby się nie powtarzało)."""
        pool = self._pool(kinds)
        if not pool:
            return None
        fresh = [e for e in pool if e["id"] not in self._recent] or pool
        choice = random.choice(fresh)
        self._recent.append(choice["id"])
        del self._recent[:-max(1, min(6, len(pool) - 1))]
        return choice

    def for_kind(self, kind: str) -> dict | None:
        """Wpis dla zdarzenia/zakładki; gdy jest kilka — losowy."""
        pool = self._pool((kind,))
        return random.choice(pool) if pool else None

    # ---------------------------------------------------------------- dźwięk

    def audio_path(self, entry: dict | None) -> Path | None:
        if not entry or not entry.get("audio"):
            return None
        p = VOICE_DIR / entry["audio"]
        return p if p.exists() else None

    @staticmethod
    def import_audio(source: str | Path, entry_id: str) -> str:
        """Kopiuje wskazane nagranie do assets/assistant/voice/ i zwraca nazwę pliku."""
        src = Path(source)
        if src.suffix.lower() not in AUDIO_EXT:
            raise ValueError("Obsługiwane formaty: " + ", ".join(AUDIO_EXT))
        VOICE_DIR.mkdir(parents=True, exist_ok=True)
        name = f"{entry_id}{src.suffix.lower()}"
        shutil.copyfile(src, VOICE_DIR / name)
        return name

    @staticmethod
    def remove_audio(name: str) -> None:
        try:
            (VOICE_DIR / name).unlink()
        except OSError:
            pass
