"""Generator ogloszen do serwisow sprzedazowych (Allegro, OLX, ...) dla pozycji z magazynu.

Serwis jest samodzielny: tabele tworzy sam (CREATE TABLE IF NOT EXISTS) przy pierwszym uzyciu,
wiec nie wymaga nowej migracji w database.py. Nic nie zmienia w stanach magazynowych ani w cenniku -
tylko czyta items / prices / recipe_lines / clients.
"""
from __future__ import annotations

import csv
import math
import zlib
from dataclasses import dataclass, field
from datetime import date

from mini_erp.database import connect


class ListingError(Exception):
    pass


STATUSES = ("aktywne", "wstrzymane", "zakończone")
CONDITIONS = ("nowy", "używany", "powystawowy", "uszkodzony opakowanie")
TITLE_MAX = 75                       # limit tytulu na wiekszosci serwisow (Allegro tnie przy 75 znakach)
DEFAULT_MARKUP_PCT = 30.0            # narzut od kosztu, gdy pozycja nie ma ceny w cenniku

DEFAULT_CHANNELS = ("Allegro", "Allegro Lokalnie", "OLX", "Facebook Marketplace", "Vinted")

# Gabaryty paczkomatu InPost (cm, najdluzszy bok x srodkowy x najkrotszy) i limit wagi (kg).
# Wartosci orientacyjne - zmien tutaj, gdy kurier zmieni cennik.
LOCKER_SIZES = (("Paczkomat A", 64, 38, 8), ("Paczkomat B", 64, 38, 19), ("Paczkomat C", 64, 38, 41))
LOCKER_MAX_KG = 25.0
COURIER_MAX_CM = (120, 80, 80)
COURIER_MAX_KG = 30.0

SCHEMA = """
CREATE TABLE IF NOT EXISTS listing_channels (
    id        INTEGER PRIMARY KEY AUTOINCREMENT,
    name      TEXT NOT NULL UNIQUE,
    url       TEXT NOT NULL DEFAULT '',
    client_id INTEGER REFERENCES clients(id) ON DELETE SET NULL,
    fee_pct   REAL NOT NULL DEFAULT 0,
    note      TEXT NOT NULL DEFAULT '',
    active    INTEGER NOT NULL DEFAULT 1
);
CREATE TABLE IF NOT EXISTS listing_drafts (
    item_id     INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    title       TEXT NOT NULL DEFAULT '',
    description TEXT NOT NULL DEFAULT '',
    price       REAL,
    condition   TEXT NOT NULL DEFAULT 'nowy',
    weight_kg   REAL,
    length_cm   REAL,
    width_cm    REAL,
    height_cm   REAL,
    package     TEXT NOT NULL DEFAULT '',
    updated_at  TEXT NOT NULL DEFAULT (datetime('now','localtime')),
    highlights  TEXT NOT NULL DEFAULT '',
    usage       TEXT NOT NULL DEFAULT '',
    in_box      TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS listings (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    item_id    INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
    channel_id INTEGER NOT NULL REFERENCES listing_channels(id) ON DELETE CASCADE,
    status     TEXT NOT NULL DEFAULT 'aktywne' CHECK (status IN ('aktywne','wstrzymane','zakończone')),
    listed_on  TEXT NOT NULL DEFAULT (date('now','localtime')),
    url        TEXT NOT NULL DEFAULT '',
    price      REAL,
    note       TEXT NOT NULL DEFAULT '',
    UNIQUE(item_id, channel_id)
);
"""


@dataclass
class Channel:
    id: int
    name: str
    url: str = ""
    client_id: int | None = None
    client_name: str = ""
    fee_pct: float = 0.0
    note: str = ""
    active: bool = True


@dataclass
class Draft:
    item_id: int
    title: str = ""
    description: str = ""
    price: float | None = None
    condition: str = "nowy"
    weight_kg: float | None = None
    length_cm: float | None = None
    width_cm: float | None = None
    height_cm: float | None = None
    package: str = ""
    highlights: str = ""      # najwazniejsze cechy - jedna w linii (wpisuje uzytkownik)
    usage: str = ""           # zastosowanie / dla kogo
    in_box: str = ""          # zawartosc zestawu - jedna pozycja w linii

    @property
    def has_content(self) -> bool:
        return bool(self.title.strip() and self.description.strip())


@dataclass
class Listing:
    id: int
    item_id: int
    channel_id: int
    channel_name: str
    status: str
    listed_on: str
    url: str
    price: float | None
    note: str


@dataclass
class ItemRow:
    """Wiersz zakladki: pozycja magazynowa + jej szkic + gdzie wystawiona."""
    item_id: int
    sku: str
    name: str
    item_type: str
    unit: str
    stock: float
    list_price: float | None            # cena ogolna z cennika
    cost: float | None
    draft: Draft | None = None
    listings: list[Listing] = field(default_factory=list)

    @property
    def active_channels(self) -> list[str]:
        return [l.channel_name for l in self.listings if l.status == "aktywne"]


# --------------------------------------------------------------------------- pomocnicze

def _round_price(value: float) -> float:
    """Cena 'handlowa': zaokraglenie w gore do pelnych zlotych minus 10 groszy (np. 47,3 -> 47,90)."""
    if value <= 0:
        return 0.0
    if value < 10:
        return round(value + 1e-9, 2)
    return math.ceil(value) - 0.10


def suggest_package(weight_kg, length_cm, width_cm, height_cm) -> str:
    """Sugerowany sposob wysylki na podstawie wymiarow i wagi. Pusty argument = brak danych."""
    dims = [d for d in (length_cm, width_cm, height_cm) if d]
    if len(dims) < 3 and not weight_kg:
        return "uzupełnij wymiary i wagę"
    if len(dims) == 3:
        a, b, c = sorted((float(d) for d in dims), reverse=True)
        w = float(weight_kg or 0)
        if w <= LOCKER_MAX_KG:
            for name, la, lb, lc in LOCKER_SIZES:
                if a <= la and b <= lb and c <= lc:
                    return name
        ca, cb, cc = COURIER_MAX_CM
        if a <= ca and b <= cb and c <= cc and w <= COURIER_MAX_KG:
            return "Kurier — paczka"
        return "Kurier — przesyłka gabarytowa / paleta"
    # sama waga
    w = float(weight_kg or 0)
    return "uzupełnij wymiary" if w <= LOCKER_MAX_KG else "Kurier — przesyłka gabarytowa / paleta"


def _fmt_qty(value: float) -> str:
    return str(int(value)) if abs(value - round(value)) < 1e-9 else f"{value:g}".replace(".", ",")


def _fmt_money(value: float) -> str:
    return f"{value:.2f}".replace(".", ",") + " zł"


def build_title(name: str, condition: str = "nowy") -> str:
    """Tytul = nazwa. Dopisek tylko, gdy towar NIE jest nowy (kupujacy musi to wiedziec);
    "— nowy" nic nie wnosi i zjada limit znakow."""
    name = " ".join(name.split())
    suffix = {"powystawowy": " — powystawowy", "używany": " — używany"}.get(condition, "")
    title = name + suffix
    if len(title) > TITLE_MAX:
        title = name
    return title[:TITLE_MAX].rstrip()


# Zdania z kilkoma wariantami: ogloszenia kilku podobnych produktow nie wygladaja jak kopia
# (serwisy obnizaja pozycje duplikatow). Wariant zalezy od SKU, wiec ten sam produkt dostaje
# zawsze ten sam tekst - ponowne generowanie nie "skacze".
_INTRO_WITH_MATERIALS = (
    "{name} — wykonanie: {mats}.",
    "{name}. Do wykonania użyliśmy: {mats}.",
    "{name}. Materiały: {mats}.",
)
_CLOSINGS = (
    "Masz pytanie? Napisz wiadomość — odpowiadamy szybko.",
    "Chętnie odpowiemy na pytania — napisz wiadomość.",
    "W razie pytań napisz — chętnie pomożemy.",
)
# Dla wyrobow z receptura (wlasna produkcja) - mozna zamowic wiecej albo na wymiar.
_CLOSINGS_MADE = (
    "Masz pytanie o wymiary albo wykonanie? Napisz wiadomość — odpowiadamy szybko.",
    "Potrzebujesz kilku sztuk albo innego wymiaru? Napisz — przygotujemy ofertę.",
    "Chętnie odpowiemy na pytania o wykonanie — napisz wiadomość.",
)
_CONDITION_LINES = {
    "używany": "Produkt używany — szczegóły widać na zdjęciach.",
    "powystawowy": "Egzemplarz powystawowy — nie był używany poza ekspozycją.",
    "uszkodzony opakowanie": "Produkt nowy, opakowanie uszkodzone w transporcie.",
}
BULLET = "• "


def _variant(options: tuple[str, ...], seed: str) -> str:
    return options[zlib.crc32(seed.encode("utf-8")) % len(options)]


def _join_pl(parts: list[str]) -> str:
    """["a", "b", "c"] -> "a, b i c" (po polsku, bez przecinka przed "i")."""
    parts = [p for p in parts if p]
    if len(parts) <= 1:
        return "".join(parts)
    return ", ".join(parts[:-1]) + " i " + parts[-1]


def _lines(text: str) -> list[str]:
    """Pole wielowierszowe -> lista punktow (bez pustych linii i recznie dopisanych punktorow)."""
    out = []
    for line in (text or "").splitlines():
        line = line.strip().lstrip("•-*–—").strip()
        if line:
            out.append(line.rstrip(".;,"))
    return out


def _shipping_sentence(package: str) -> str:
    p = (package or "").strip()
    if not p or p.startswith("uzupełnij"):
        return "Sposób wysyłki dopasujemy do zamówienia — napisz, jeśli wolisz odbiór osobisty."
    if p.startswith("Paczkomat"):
        size = p.split()[-1]
        return f"Wysyłamy Paczkomatem InPost (gabaryt {size}) albo kurierem. Starannie pakujemy."
    if p == "Kurier — paczka":
        return "Wysyłamy kurierem, starannie zapakowane."
    if "gabaryt" in p or "paleta" in p:
        return "Ze względu na rozmiar wysyłamy przesyłką gabarytową — koszt ustalimy indywidualnie. Możliwy odbiór osobisty."
    if p == "Odbiór osobisty":
        return "Odbiór osobisty — szczegóły ustalimy w wiadomości."
    return f"Wysyłka: {p}."


def seller_info() -> dict:
    """Dane firmy z data/company.json (ten sam plik co w Ustawienia → Dane firmy)."""
    try:
        import json
        from mini_erp.paths import get_app_dir
        raw = json.loads((get_app_dir() / "company.json").read_text(encoding="utf-8"))
        return raw if isinstance(raw, dict) else {}
    except (OSError, ValueError):
        return {}


def build_description(*, name: str, condition: str = "nowy", components: list[str] | None = None,
                      package: str = "", weight_kg=None, length_cm=None, width_cm=None, height_cm=None,
                      highlights: str = "", usage: str = "", in_box: str = "", seed: str = "",
                      seller: dict | None = None, **_ignored) -> str:
    """Opis ogloszenia jako zwykly tekst - gotowy do wklejenia w Allegro/OLX/Vinted.

    Bez stanow magazynowych i wewnetrznych kodow (SKU): to informacje dla nas, nie dla kupujacego.
    Im wiecej pol wypelni uzytkownik (cechy, zastosowanie, zestaw), tym mniej generyczny tekst."""
    name = " ".join(name.split())
    seed = seed or name
    mats = []
    for c in components or []:
        c = " ".join(str(c).split())
        if c and c.lower() not in (m.lower() for m in mats):
            mats.append(c)
    mats = mats[:5]

    paras: list[str] = []
    intro = _variant(_INTRO_WITH_MATERIALS, seed).format(name=name, mats=_join_pl(mats)) if mats else f"{name}."
    paras.append(intro)

    feats = _lines(highlights)
    if feats:
        paras.append("Najważniejsze cechy:\n" + "\n".join(BULLET + f for f in feats))

    if usage.strip():
        u = " ".join(usage.split()).rstrip(".")
        paras.append(f"Zastosowanie: {u}.")

    spec = []
    dims = [d for d in (length_cm, width_cm, height_cm) if d]
    if len(dims) == 3:
        spec.append("Wymiary: " + " × ".join(_fmt_qty(float(d)) for d in dims) + " cm")
    if weight_kg:
        spec.append(f"Waga: {_fmt_qty(float(weight_kg))} kg")
    cond_line = _CONDITION_LINES.get(condition)
    if cond_line:
        spec.append(cond_line.rstrip("."))
    if spec:
        paras.append("Specyfikacja:\n" + "\n".join(BULLET + s for s in spec))

    box = _lines(in_box)
    if box:
        paras.append("W zestawie:\n" + "\n".join(BULLET + b for b in box))

    paras.append(_shipping_sentence(package))

    seller = seller if seller is not None else {}
    if str(seller.get("tax_id", "")).strip():
        paras.append("Wystawiamy fakturę VAT.")

    paras.append(_variant(_CLOSINGS_MADE if mats else _CLOSINGS, seed + "/end"))
    return "\n\n".join(paras)


def listing_plain_text(title: str, description: str, price: float | None = None) -> str:
    """Jedno ogloszenie jako tekst do schowka / pliku .txt."""
    head = title.strip()
    if price is not None:
        head += f"\nCena: {_fmt_money(price)}"
    return f"{head}\n\n{description.strip()}"


# --------------------------------------------------------------------------- serwis

class ListingService:
    def __init__(self) -> None:
        self._ready = False

    def _conn(self):
        conn = connect()
        if not self._ready:
            conn.executescript(SCHEMA)
            # Kolumny dodane pozniej - starsze bazy maja juz tabele bez nich.
            have = {r[1] for r in conn.execute("PRAGMA table_info(listing_drafts)")}
            for col in ("highlights", "usage", "in_box"):
                if col not in have:
                    conn.execute(f"ALTER TABLE listing_drafts ADD COLUMN {col} TEXT NOT NULL DEFAULT ''")
            for n in DEFAULT_CHANNELS:
                conn.execute("INSERT OR IGNORE INTO listing_channels (name) VALUES (?)", (n,))
            conn.commit()
            self._ready = True
        return conn

    # ----- serwisy (kanaly)

    def list_channels(self, only_active: bool = False) -> list[Channel]:
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT ch.*, COALESCE(c.name,'') AS client_name FROM listing_channels ch "
                "LEFT JOIN clients c ON c.id = ch.client_id "
                + ("WHERE ch.active = 1 " if only_active else "") + "ORDER BY ch.name COLLATE NOCASE").fetchall()
        return [Channel(r["id"], r["name"], r["url"], r["client_id"], r["client_name"], float(r["fee_pct"]),
                        r["note"], bool(r["active"])) for r in rows]

    def save_channel(self, channel_id: int | None, *, name: str, url: str = "", fee_pct: float = 0.0,
                     note: str = "", active: bool = True, client_id: int | None = None) -> int:
        name = name.strip()
        if not name:
            raise ListingError("Nazwa serwisu jest wymagana.")
        if not 0 <= fee_pct < 100:
            raise ListingError("Prowizja musi być w zakresie 0–99%.")
        with self._conn() as conn:
            try:
                if channel_id is None:
                    cur = conn.execute("INSERT INTO listing_channels (name,url,client_id,fee_pct,note,active) "
                                       "VALUES (?,?,?,?,?,?)", (name, url.strip(), client_id, fee_pct, note.strip(), int(active)))
                    return int(cur.lastrowid)
                conn.execute("UPDATE listing_channels SET name=?,url=?,client_id=?,fee_pct=?,note=?,active=? WHERE id=?",
                             (name, url.strip(), client_id, fee_pct, note.strip(), int(active), channel_id))
                return channel_id
            except Exception as exc:
                if "UNIQUE" in str(exc):
                    raise ListingError(f"Serwis „{name}” już istnieje.") from exc
                raise

    def delete_channel_undoable(self, channel_id: int):
        """Usuwa serwis (wraz z wpisami ogloszen) i zwraca migawke do cofniecia."""
        from mini_erp.undo_helper import Snapshot
        snap = Snapshot.take(self._conn, [("listing_channels", "id=?", (channel_id,)), ("listings", "channel_id=?", (channel_id,))])
        self.delete_channel(channel_id)
        return snap

    def delete_channel(self, channel_id: int) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM listing_channels WHERE id = ?", (channel_id,))

    def import_channels_from_clients(self, client_ids: list[int]) -> int:
        """Dodaje wybranych klientow jako serwisy (powiazane przez client_id). Zwraca liczbe nowych."""
        added = 0
        with self._conn() as conn:
            for cid in client_ids:
                row = conn.execute("SELECT name FROM clients WHERE id = ?", (cid,)).fetchone()
                if not row:
                    continue
                if conn.execute("SELECT 1 FROM listing_channels WHERE client_id = ? OR name = ? COLLATE NOCASE",
                                (cid, row["name"])).fetchone():
                    continue
                conn.execute("INSERT INTO listing_channels (name, client_id) VALUES (?, ?)", (row["name"], cid))
                added += 1
        return added

    def list_clients(self) -> list[tuple[int, str]]:
        with self._conn() as conn:
            return [(r["id"], r["name"]) for r in conn.execute("SELECT id, name FROM clients ORDER BY name COLLATE NOCASE")]

    # ----- wiersze zakladki

    def list_rows(self, include_materials: bool = False,
                  cost_getter=None) -> list[ItemRow]:
        types = "('produkt','material')" if include_materials else "('produkt')"
        with self._conn() as conn:
            items = conn.execute(f"SELECT id, sku, name, item_type, unit, stock_quantity FROM items "
                                 f"WHERE item_type IN {types} ORDER BY name COLLATE NOCASE").fetchall()
            base = {r["product_id"]: float(r["unit_price"]) for r in
                    conn.execute("SELECT product_id, unit_price FROM prices WHERE client_id IS NULL")}
            drafts = {r["item_id"]: Draft(r["item_id"], r["title"], r["description"], r["price"], r["condition"],
                                          r["weight_kg"], r["length_cm"], r["width_cm"], r["height_cm"], r["package"],
                                          r["highlights"], r["usage"], r["in_box"])
                      for r in conn.execute("SELECT * FROM listing_drafts")}
            lst: dict[int, list[Listing]] = {}
            for r in conn.execute("SELECT l.*, ch.name AS channel_name FROM listings l "
                                  "JOIN listing_channels ch ON ch.id = l.channel_id ORDER BY ch.name COLLATE NOCASE"):
                lst.setdefault(r["item_id"], []).append(Listing(r["id"], r["item_id"], r["channel_id"], r["channel_name"],
                                                                r["status"], r["listed_on"], r["url"], r["price"], r["note"]))
        rows = []
        for it in items:
            cost = cost_getter(it["id"]) if cost_getter else None
            rows.append(ItemRow(it["id"], it["sku"], it["name"], it["item_type"], it["unit"],
                                float(it["stock_quantity"]), base.get(it["id"]), cost,
                                drafts.get(it["id"]), lst.get(it["id"], [])))
        return rows

    # ----- generowanie

    def suggest_price(self, row: ItemRow, markup_pct: float = DEFAULT_MARKUP_PCT) -> tuple[float | None, str]:
        if row.list_price:
            return float(row.list_price), "z cennika"
        if row.cost:
            return _round_price(row.cost * (1 + markup_pct / 100)), f"koszt + {markup_pct:g}%"
        return None, "brak ceny — uzupełnij"

    def _components(self, item_id: int) -> list[str]:
        with self._conn() as conn:
            return [r["name"] for r in conn.execute(
                "SELECT m.name FROM recipe_lines rl JOIN items m ON m.id = rl.material_id "
                "WHERE rl.product_id = ? ORDER BY rl.quantity_per_unit DESC", (item_id,))]

    def describe(self, row: ItemRow, d: Draft, seller: dict | None = None) -> str:
        """Opis dla pozycji z biezacymi polami szkicu (tez dla podgladu w oknie edycji)."""
        return build_description(
            name=row.name, condition=d.condition,
            components=self._components(row.item_id) if row.item_type == "produkt" else [],
            package=d.package, weight_kg=d.weight_kg, length_cm=d.length_cm, width_cm=d.width_cm,
            height_cm=d.height_cm, highlights=d.highlights, usage=d.usage, in_box=d.in_box,
            seed=row.sku or row.name, seller=seller_info() if seller is None else seller)

    def generate(self, rows: list[ItemRow], overwrite: bool = False,
                 markup_pct: float = DEFAULT_MARKUP_PCT) -> tuple[int, int]:
        """Tworzy/uzupelnia szkice. Domyslnie dotyka tylko pustych pol (nie nadpisuje recznych zmian).
        Zwraca (liczba zmienionych pozycji, liczba pominietych)."""
        changed = skipped = 0
        seller = seller_info()
        for row in rows:
            d = row.draft or Draft(row.item_id)
            before = (d.title, d.description, d.price, d.package)
            if overwrite or not d.title.strip():
                d.title = build_title(row.name, d.condition)
            if overwrite or d.price is None:
                price, _ = self.suggest_price(row, markup_pct)
                if price is not None:
                    d.price = price
            if overwrite or not d.package.strip():
                d.package = suggest_package(d.weight_kg, d.length_cm, d.width_cm, d.height_cm)
            if overwrite or not d.description.strip():
                d.description = self.describe(row, d, seller=seller)
            if (d.title, d.description, d.price, d.package) == before and row.draft:
                skipped += 1
                continue
            self.save_draft(d)
            row.draft = d
            changed += 1
        return changed, skipped

    def save_draft(self, d: Draft) -> None:
        for name, v in (("waga", d.weight_kg), ("długość", d.length_cm), ("szerokość", d.width_cm),
                        ("wysokość", d.height_cm), ("cena", d.price)):
            if v is not None and v < 0:
                raise ListingError(f"Pole „{name}” nie może być ujemne.")
        if d.title and len(d.title) > TITLE_MAX:
            raise ListingError(f"Tytuł może mieć maksymalnie {TITLE_MAX} znaków (jest {len(d.title)}).")
        with self._conn() as conn:
            conn.execute(
                "INSERT INTO listing_drafts (item_id,title,description,price,condition,weight_kg,length_cm,width_cm,"
                "height_cm,package,highlights,usage,in_box,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,datetime('now','localtime')) "
                "ON CONFLICT(item_id) DO UPDATE SET title=excluded.title, description=excluded.description, "
                "price=excluded.price, condition=excluded.condition, weight_kg=excluded.weight_kg, "
                "length_cm=excluded.length_cm, width_cm=excluded.width_cm, height_cm=excluded.height_cm, "
                "package=excluded.package, highlights=excluded.highlights, usage=excluded.usage, "
                "in_box=excluded.in_box, updated_at=excluded.updated_at",
                (d.item_id, d.title, d.description, d.price, d.condition, d.weight_kg, d.length_cm, d.width_cm,
                 d.height_cm, d.package, d.highlights.strip(), d.usage.strip(), d.in_box.strip()))

    # ----- gdzie wystawione

    def set_listings(self, item_ids: list[int], channel_ids: list[int], status: str = "aktywne",
                     listed_on: str | None = None, price: float | None = None) -> int:
        if status not in STATUSES:
            raise ListingError("Nieznany status ogłoszenia.")
        n = 0
        listed_on = listed_on or date.today().isoformat()
        with self._conn() as conn:
            for iid in item_ids:
                for cid in channel_ids:
                    conn.execute(
                        "INSERT INTO listings (item_id, channel_id, status, listed_on, price) VALUES (?,?,?,?,?) "
                        "ON CONFLICT(item_id, channel_id) DO UPDATE SET status=excluded.status, "
                        "listed_on=CASE WHEN listings.status='aktywne' AND excluded.status='aktywne' "
                        "THEN listings.listed_on ELSE excluded.listed_on END",
                        (iid, cid, status, listed_on, price))
                    n += 1
        return n

    def update_listing(self, listing_id: int, *, status: str | None = None, url: str | None = None,
                       price: float | None = None, note: str | None = None) -> None:
        sets, vals = [], []
        if status is not None:
            if status not in STATUSES:
                raise ListingError("Nieznany status ogłoszenia.")
            sets.append("status=?"); vals.append(status)
        if url is not None:
            sets.append("url=?"); vals.append(url.strip())
        if price is not None:
            sets.append("price=?"); vals.append(price)
        if note is not None:
            sets.append("note=?"); vals.append(note.strip())
        if not sets:
            return
        with self._conn() as conn:
            conn.execute(f"UPDATE listings SET {', '.join(sets)} WHERE id=?", (*vals, listing_id))

    def remove_listing(self, listing_id: int) -> None:
        with self._conn() as conn:
            conn.execute("DELETE FROM listings WHERE id = ?", (listing_id,))

    def end_listings_for(self, item_ids: list[int]) -> int:
        """Oznacza wszystkie aktywne ogloszenia tych pozycji jako zakonczone (np. po wyprzedaniu)."""
        if not item_ids:
            return 0
        with self._conn() as conn:
            q = ",".join("?" * len(item_ids))
            cur = conn.execute(f"UPDATE listings SET status='zakończone' WHERE status='aktywne' AND item_id IN ({q})", item_ids)
            return cur.rowcount

    # ----- alerty (Pulpit / asystentka)

    def stale_listings(self) -> list[tuple[str, list[str]]]:
        """Pozycje bez stanu, ktore nadal maja aktywne ogloszenia: [(nazwa, [serwisy])]."""
        with self._conn() as conn:
            rows = conn.execute(
                "SELECT i.name, ch.name AS channel FROM listings l JOIN items i ON i.id = l.item_id "
                "JOIN listing_channels ch ON ch.id = l.channel_id "
                "WHERE l.status = 'aktywne' AND i.stock_quantity <= 0 ORDER BY i.name COLLATE NOCASE, ch.name").fetchall()
        out: dict[str, list[str]] = {}
        for r in rows:
            out.setdefault(r["name"], []).append(r["channel"])
        return list(out.items())

    def unlisted_in_stock(self) -> list[str]:
        """Produkty ze stanem, ktore nie maja zadnego aktywnego ogloszenia. Puste, gdy modul nie jest jeszcze uzywany."""
        with self._conn() as conn:
            if not conn.execute("SELECT 1 FROM listings LIMIT 1").fetchone():
                return []
            return [r["name"] for r in conn.execute(
                "SELECT name FROM items WHERE item_type='produkt' AND stock_quantity > 0 AND id NOT IN "
                "(SELECT item_id FROM listings WHERE status='aktywne') ORDER BY name COLLATE NOCASE")]

    # ----- eksport

    def export_txt(self, path: str, rows: list[ItemRow], with_price: bool = True) -> int:
        """Ogloszenia jako zwykly tekst (UTF-8) - kazde: tytul, cena, opis; oddzielone linia."""
        ready = [r for r in rows if r.draft and r.draft.has_content]
        blocks = [listing_plain_text(r.draft.title, r.draft.description, r.draft.price if with_price else None)
                  for r in ready]
        with open(path, "w", encoding="utf-8", newline="\r\n") as f:
            f.write(("\n\n" + "─" * 40 + "\n\n").join(blocks) + "\n")
        return len(ready)

    def export_csv(self, path: str, rows: list[ItemRow]) -> int:
        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=";")
            w.writerow(["SKU", "Tytuł", "Opis", "Cena", "Stan magazynowy", "Stan towaru (nowy/używany)", "Paczka", "Waga kg",
                        "Długość cm", "Szerokość cm", "Wysokość cm", "Aktywne w serwisach"])
            n = 0
            for r in rows:
                d = r.draft
                if not d or not d.has_content:
                    continue
                num = lambda v: "" if v is None else str(v).replace(".", ",")
                w.writerow([r.sku, d.title, d.description.replace("\n", " | "), num(d.price), num(r.stock), d.condition,
                            d.package, num(d.weight_kg), num(d.length_cm), num(d.width_cm), num(d.height_cm),
                            ", ".join(r.active_channels)])
                n += 1
        return n
