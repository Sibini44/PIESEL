"""Kalkulator wyceny produktu: koszt (materialy z receptury z odpadem %, robocizna, dodatki, koszty stale)
-> cena minimalna ('zeby nie stracic') i docelowa przy zadanej marzy, z podzialem na serwisy z prowizja.
Ustawienia i czasy pracy trzymane w wlasnych tabelach (tworzone automatycznie, bez migracji).
Jedyny zapis poza nimi to opcjonalne 'Zapisz cene ogolna w cenniku'."""
from __future__ import annotations

import math
from dataclasses import dataclass, field

from mini_erp.database import connect

DEFAULTS = {"hourly_rate": 0.0, "overhead_pct": 0.0, "margin_pct": 30.0, "rounding": "1,00"}
ROUNDINGS = ("brak", "0,10", "1,00", "x,90")

SCHEMA = """
CREATE TABLE IF NOT EXISTS pricing_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS pricing_products (
    product_id    INTEGER PRIMARY KEY REFERENCES items(id) ON DELETE CASCADE,
    labor_minutes REAL NOT NULL DEFAULT 0,
    extra_cost    REAL NOT NULL DEFAULT 0,
    note          TEXT NOT NULL DEFAULT ''
);
"""


class PricingError(Exception):
    pass


@dataclass
class Settings:
    hourly_rate: float = 0.0     # zl za godzine pracy
    overhead_pct: float = 0.0    # koszty stale jako % kosztu bezposredniego (materialy + robocizna + dodatki)
    margin_pct: float = 30.0     # docelowa marza jako % ceny sprzedazy
    rounding: str = "1,00"


@dataclass
class MaterialCost:
    material_id: int
    name: str
    unit: str
    quantity: float          # na 1 szt. produktu, bez odpadu
    waste_pct: float
    unit_cost: float | None  # None = brak ceny zakupu
    @property
    def total(self) -> float:
        return 0.0 if self.unit_cost is None else self.quantity * (1 + self.waste_pct / 100) * self.unit_cost


@dataclass
class ChannelPrice:
    name: str
    fee_pct: float
    break_even: float | None     # cena, przy ktorej po prowizji koszt sie zwraca (zysk 0)
    target: float | None         # cena dajaca docelowa marze po prowizji
    profit_at_current: float | None = None
    margin_at_current: float | None = None


@dataclass
class Quote:
    product_id: int
    product_name: str
    materials: list[MaterialCost]
    labor_minutes: float
    extra_cost: float
    settings: Settings
    current_price: float | None
    channels: list[ChannelPrice] = field(default_factory=list)

    @property
    def materials_total(self) -> float:
        return round(sum(m.total for m in self.materials), 4)

    @property
    def labor_total(self) -> float:
        return round(self.labor_minutes / 60 * self.settings.hourly_rate, 4)

    @property
    def direct(self) -> float:
        return self.materials_total + self.labor_total + self.extra_cost

    @property
    def overhead(self) -> float:
        return round(self.direct * self.settings.overhead_pct / 100, 4)

    @property
    def cost(self) -> float:
        return round(self.direct + self.overhead, 2)

    @property
    def missing_costs(self) -> list[str]:
        return [m.name for m in self.materials if m.unit_cost is None]


def round_price(value: float, mode: str) -> float:
    """Zaokragla W GORE (zeby zaokraglenie nie zjadlo marzy)."""
    if value <= 0:
        return 0.0
    if mode == "0,10":
        return round(math.ceil(round(value * 10, 6)) / 10, 2)
    if mode == "1,00":
        return float(math.ceil(round(value, 6)))
    if mode == "x,90":
        return round(math.ceil(round(value + 0.10, 6)) - 0.10, 2)
    return round(value, 2)


class PricingService:
    def __init__(self) -> None:
        self._ready = False

    def _conn(self):
        conn = connect()
        if not self._ready:
            conn.executescript(SCHEMA)
            conn.commit()
            self._ready = True
        return conn

    # ----- ustawienia i dane produktu

    def get_settings(self) -> Settings:
        with self._conn() as conn:
            raw = {r["key"]: r["value"] for r in conn.execute("SELECT key, value FROM pricing_settings")}
        def f(k):
            try:
                return float(raw.get(k, DEFAULTS[k]))
            except ValueError:
                return float(DEFAULTS[k])
        rnd = raw.get("rounding", DEFAULTS["rounding"])
        return Settings(f("hourly_rate"), f("overhead_pct"), f("margin_pct"), rnd if rnd in ROUNDINGS else DEFAULTS["rounding"])

    def save_settings(self, s: Settings) -> None:
        if s.hourly_rate < 0 or s.overhead_pct < 0:
            raise PricingError("Stawka i narzut nie mogą być ujemne.")
        if not 0 <= s.margin_pct < 100:
            raise PricingError("Marża musi być w zakresie 0–99%.")
        with self._conn() as conn:
            for k, v in (("hourly_rate", s.hourly_rate), ("overhead_pct", s.overhead_pct),
                         ("margin_pct", s.margin_pct), ("rounding", s.rounding)):
                conn.execute("INSERT INTO pricing_settings (key, value) VALUES (?, ?) "
                             "ON CONFLICT(key) DO UPDATE SET value = excluded.value", (k, str(v)))

    def save_product(self, product_id: int, labor_minutes: float, extra_cost: float, note: str = "") -> None:
        if labor_minutes < 0 or extra_cost < 0:
            raise PricingError("Czas pracy i koszty dodatkowe nie mogą być ujemne.")
        with self._conn() as conn:
            conn.execute("INSERT INTO pricing_products (product_id, labor_minutes, extra_cost, note) VALUES (?,?,?,?) "
                         "ON CONFLICT(product_id) DO UPDATE SET labor_minutes=excluded.labor_minutes, "
                         "extra_cost=excluded.extra_cost, note=excluded.note", (product_id, labor_minutes, extra_cost, note.strip()))

    def list_products(self) -> list[tuple[int, str, str]]:
        with self._conn() as conn:
            return [(r["id"], r["name"], r["sku"]) for r in conn.execute(
                "SELECT id, name, sku FROM items WHERE item_type='produkt' ORDER BY name COLLATE NOCASE")]

    def product_inputs(self, product_id: int) -> tuple[float, float, str]:
        with self._conn() as conn:
            r = conn.execute("SELECT labor_minutes, extra_cost, note FROM pricing_products WHERE product_id=?", (product_id,)).fetchone()
        return (float(r["labor_minutes"]), float(r["extra_cost"]), r["note"]) if r else (0.0, 0.0, "")

    # ----- wycena

    def quote(self, product_id: int, cost_getter, settings: Settings | None = None, labor_minutes: float | None = None,
              extra_cost: float | None = None) -> Quote:
        """cost_getter(item_id) -> koszt jednostkowy skladnika albo None (np. MainWindow._component_cost)."""
        s = settings or self.get_settings()
        saved_min, saved_extra, _ = self.product_inputs(product_id)
        with self._conn() as conn:
            prod = conn.execute("SELECT name FROM items WHERE id=?", (product_id,)).fetchone()
            if prod is None:
                raise PricingError("Nie znaleziono produktu.")
            mats = [MaterialCost(r["material_id"], r["name"], r["unit"], float(r["quantity_per_unit"]), float(r["waste_percent"] or 0),
                                 cost_getter(r["material_id"])) for r in conn.execute(
                "SELECT rl.material_id, rl.quantity_per_unit, rl.waste_percent, m.name, m.unit FROM recipe_lines rl "
                "JOIN items m ON m.id = rl.material_id WHERE rl.product_id=? ORDER BY m.name COLLATE NOCASE", (product_id,))]
            price = conn.execute("SELECT unit_price FROM prices WHERE product_id=? AND client_id IS NULL", (product_id,)).fetchone()
            try:
                chans = [(r["name"], float(r["fee_pct"])) for r in conn.execute(
                    "SELECT name, fee_pct FROM listing_channels WHERE active=1 AND fee_pct > 0 ORDER BY name COLLATE NOCASE")]
            except Exception:
                chans = []
        q = Quote(product_id, prod["name"], mats, saved_min if labor_minutes is None else labor_minutes,
                  saved_extra if extra_cost is None else extra_cost, s, float(price["unit_price"]) if price else None)
        for name, fee in [("Sprzedaż bezpośrednia (bez prowizji)", 0.0)] + chans:
            q.channels.append(self._channel(q, name, fee))
        return q

    @staticmethod
    def _channel(q: Quote, name: str, fee: float) -> ChannelPrice:
        keep = 1 - fee / 100                      # ile ceny zostaje po prowizji
        cost = q.cost
        be = None if keep <= 0 else round_price(cost / keep, q.settings.rounding)
        target_keep = keep - q.settings.margin_pct / 100       # marza liczona od ceny, po prowizji
        tg = None if target_keep <= 0 else round_price(cost / target_keep, q.settings.rounding)
        ch = ChannelPrice(name, fee, be, tg)
        if q.current_price:
            ch.profit_at_current = round(q.current_price * keep - cost, 2)
            ch.margin_at_current = ch.profit_at_current / q.current_price * 100
        return ch

    def save_general_price(self, product_id: int, price: float) -> None:
        if price < 0:
            raise PricingError("Cena nie może być ujemna.")
        with self._conn() as conn:
            row = conn.execute("SELECT id FROM prices WHERE product_id=? AND client_id IS NULL", (product_id,)).fetchone()
            if row:
                conn.execute("UPDATE prices SET unit_price=?, valid_from=date('now','localtime') WHERE id=?", (price, row["id"]))
            else:
                conn.execute("INSERT INTO prices (product_id, client_id, unit_price) VALUES (?, NULL, ?)", (product_id, price))
