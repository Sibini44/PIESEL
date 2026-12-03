from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

from mini_erp.database import connect

SERVICE_TYPE = "usluga"
EPS = 1e-9

# Kolejnosc zdarzen z tym samym znacznikiem czasu: najpierw przychod towaru, potem produkcja, na koncu sprzedaz.
_KIND_ORDER = {"purchase": 0, "production": 1, "sale": 2, "return": 3, "issue": 4}


@dataclass
class SaleCost:
    """Jedna pozycja sprzedazy z kosztem wg FIFO (koszt z najstarszych partii)."""
    sale_id: int
    invoice_number: str
    client_id: int
    client_name: str
    product_id: int
    product_name: str
    unit: str
    date: str                # RRRR-MM-DD
    quantity: float
    revenue: float           # netto
    cost: float              # koszt wg FIFO
    estimated_qty: float = 0.0   # czesc ilosci bez partii (koszt z sredniej ceny zakupu albo 0)
    unknown_qty: float = 0.0     # czesc ilosci bez zadnej ceny zakupu (koszt policzony jako 0)

    @property
    def margin(self) -> float:
        return self.revenue - self.cost

    @property
    def margin_pct(self) -> float | None:
        return self.margin / self.revenue * 100 if self.revenue else None

    @property
    def is_estimated(self) -> bool:
        return self.estimated_qty - self.unknown_qty > EPS

    @property
    def zero_cost(self) -> bool:
        """Towar bez zakupu i bez receptury - koszt przyjety jako 0 (marza 100%)."""
        return self.unknown_qty > EPS

    @property
    def status(self) -> str:
        """ok = koszt znany (z partii) albo przyjety jako 0, gdy towar nie ma ani zakupu, ani receptury
        (decyzja uzytkownika: sa produkty z marza 100%); est = czesc kosztu oszacowana z receptury
        albo sredniej ceny zakupu. Statusu "unknown" juz nie ma - brak kosztu liczy sie jak 0."""
        return "est" if self.is_estimated else "ok"


@dataclass
class Layer:
    """Partia towaru: ile zostalo i po jakim koszcie jednostkowym."""
    quantity: float
    unit_cost: float
    estimated: bool = False


@dataclass
class CostingResult:
    sales: list[SaleCost] = field(default_factory=list)
    layers: dict[int, list[Layer]] = field(default_factory=dict)   # {item_id: pozostale partie}
    avg_cost: dict[int, float] = field(default_factory=dict)       # srednia wazona cena zakupu
    std_cost: dict[int, float] = field(default_factory=dict)       # koszt zastepczy: zakup albo receptura
    issues: dict[int, float] = field(default_factory=dict)         # {id pozycji RW: koszt FIFO rozchodu}

    def stock_value(self, item_id: int) -> float:
        return sum(l.quantity * l.unit_cost for l in self.layers.get(item_id, []))

    def total_stock_value(self) -> float:
        return sum(self.stock_value(i) for i in self.layers)

    def fifo_stock_value(self, item_id: int, stock: float) -> tuple[float, str]:
        """Wartosc biezacego stanu wg FIFO: stan to najnowsze partie (najstarsze juz sprzedano).
        Gdy stan jest wiekszy niz suma partii (stan poczatkowy, korekty), reszta idzie po sredniej
        cenie zakupu ('est') albo jest niewyceniona ('unknown'). Zwraca (wartosc, status)."""
        value, status, left = 0.0, "ok", stock
        for layer in reversed(self.layers.get(item_id, [])):
            if left <= EPS:
                break
            used = min(left, layer.quantity)
            value += used * layer.unit_cost
            if layer.estimated and status == "ok":
                status = "est"
            left -= used
        if left > EPS:
            fallback = self.std_cost.get(item_id, self.avg_cost.get(item_id))
            if fallback is not None:
                value += left * fallback
                status = "est" if status == "ok" else status
            else:
                status = "unknown"
        return value, status


def standard_costs(avg_cost: dict[int, float],
                   recipes: dict[int, list[tuple[int, float, float]]]) -> dict[int, float]:
    """Koszt jednostkowy "zastepczy" kazdej pozycji: srednia cena zakupu, a dla pozycji nigdy
    niekupowanych - suma materialow z receptury (material * ilosc * (1 + odpad%)), rekurencyjnie.
    Skladnik bez ceny (ani zakupu, ani receptury) liczy sie jako 0 - tak jak sprzedaz takiego
    towaru (koszt 0 = marza 100%). Pozostale skladniki receptury i tak wchodza w koszt."""
    out: dict[int, float] = dict(avg_cost)

    def calc(item_id: int, seen: frozenset) -> float | None:
        if item_id in out:
            return out[item_id]
        lines = recipes.get(item_id)
        if not lines or item_id in seen:
            return None
        total = 0.0
        for material_id, qty, waste in lines:
            c = calc(material_id, seen | {item_id})
            total += (c or 0.0) * qty * (1 + waste / 100)
        out[item_id] = total
        return total

    for pid in recipes:
        calc(pid, frozenset())
    return out


class CostingService:
    """Wycena FIFO liczona na biezaco z historii (zakupy -> produkcja -> sprzedaz); nic nie
    jest zapisywane w bazie, wiec usuniecie dokumentu automatycznie koryguje wynik.

    Skad bierze sie koszt:
      * zakup tworzy partie po cenie zakupu,
      * produkcja zdejmuje partie materialow (FIFO) i tworzy partie wyrobu o koszcie materialow,
      * sprzedaz zdejmuje najstarsze partie.
    Gdy partii zabraknie (np. stan poczatkowy wpisany recznie, przyjecie zewnetrzne, korekta stanu),
    brakujaca ilosc dostaje koszt zastepczy (oznaczony jako szacunek):
      1. srednia wazona cena zakupu pozycji,
      2. a gdy pozycji nigdy nie kupowano (produkcja wlasna) - koszt materialow z receptury
         (rekurencyjnie dla polproduktow, z odpadem %).
    Bez zakupow i bez kompletnej receptury koszt to 0 (oznaczone jako brak ceny). Uslugi: koszt 0.
    """

    def compute(self) -> CostingResult:
        with connect() as connection:
            items = {r["id"]: r for r in connection.execute("SELECT id, name, unit, item_type FROM items")}
            events: list[tuple] = []   # (czas, rodzaj, id, dane)
            for r in connection.execute(
                    "SELECT id, item_id, quantity, unit_cost, created_at FROM purchases"):
                events.append((r["created_at"], "purchase", r["id"], r))
            consumptions: dict[int, list] = {}
            for r in connection.execute("SELECT order_id, material_id, quantity FROM production_consumptions"):
                consumptions.setdefault(r["order_id"], []).append(r)
            for r in connection.execute(
                    "SELECT id, product_id, quantity, created_at FROM production_orders WHERE status = 'zakonczone'"):
                events.append((r["created_at"], "production", r["id"], r))
            for r in connection.execute(
                    """
                    SELECT s.id, s.invoice_number, s.client_id, c.name AS client_name, s.product_id,
                           s.quantity, s.total, s.created_at
                    FROM sales s JOIN clients c ON c.id = s.client_id
                    """):
                events.append((r["created_at"], "sale", r["id"], r))
            for r in connection.execute(
                    """
                    SELECT l.id, l.sale_id, l.product_id, l.quantity, l.total, n.number, n.restock, n.client_id,
                           c.name AS client_name, n.created_at
                    FROM credit_note_lines l JOIN credit_notes n ON n.id = l.note_id
                    JOIN clients c ON c.id = n.client_id
                    """):
                events.append((r["created_at"], "return", r["id"], r))
            for r in connection.execute(
                    """
                    SELECT l.id, l.item_id, l.quantity, d.created_at
                    FROM stock_document_lines l JOIN stock_documents d ON d.id = l.document_id
                    WHERE d.doc_type = 'RW'
                    """):
                events.append((r["created_at"], "issue", r["id"], r))
            # srednia wazona cena zakupu (cala historia) - zapas dla brakujacych partii
            avg_cost: dict[int, float] = {}
            for r in connection.execute(
                    "SELECT item_id, SUM(total) AS cost, SUM(quantity) AS qty FROM purchases GROUP BY item_id"):
                if r["qty"] and r["qty"] > 0:
                    avg_cost[r["item_id"]] = float(r["cost"]) / float(r["qty"])
            recipes: dict[int, list[tuple[int, float, float]]] = {}
            for r in connection.execute(
                    "SELECT product_id, material_id, quantity_per_unit, COALESCE(waste_percent, 0) AS w FROM recipe_lines"):
                recipes.setdefault(r["product_id"], []).append(
                    (r["material_id"], float(r["quantity_per_unit"]), float(r["w"])))
        std_cost = standard_costs(avg_cost, recipes)

        events.sort(key=lambda e: (e[0] or "", _KIND_ORDER[e[1]], e[2]))
        layers: dict[int, list[Layer]] = {}
        result = CostingResult()
        unit_cost_of_sale: dict[int, float] = {}

        def take(item_id: int, qty: float) -> tuple[float, float, float]:
            """Zdejmuje qty z partii FIFO. Zwraca (koszt, ilosc_szacowana, ilosc_bez_ceny)."""
            pile = layers.setdefault(item_id, [])
            cost = est = unknown = 0.0
            need = qty
            while need > EPS and pile:
                layer = pile[0]
                used = min(layer.quantity, need)
                cost += used * layer.unit_cost
                if layer.estimated:
                    est += used
                layer.quantity -= used
                need -= used
                if layer.quantity <= EPS:
                    pile.pop(0)
            if need > EPS:                       # brak partii
                est += need
                if item_id in std_cost:
                    cost += need * std_cost[item_id]
                else:
                    unknown += need
            return cost, est, unknown

        for _when, kind, _id, row in events:
            if kind == "purchase":
                layers.setdefault(row["item_id"], []).append(Layer(row["quantity"], row["unit_cost"]))
            elif kind == "production":
                batch_cost = 0.0
                estimated = False
                for c in consumptions.get(row["id"], []):
                    cost, est, unknown = take(c["material_id"], c["quantity"])
                    batch_cost += cost
                    estimated = estimated or est > EPS or unknown > EPS
                if not consumptions.get(row["id"]):
                    estimated = True             # starsze zlecenie bez zapisanych zuzyc - koszt nieznany
                layers.setdefault(row["product_id"], []).append(
                    Layer(row["quantity"], batch_cost / row["quantity"], estimated))
            elif kind == "issue":
                result.issues[row["id"]] = take(row["item_id"], row["quantity"])[0]
            elif kind == "return":
                item = items.get(row["product_id"])
                if item is None:
                    continue
                back_cost = 0.0
                if row["restock"] and row["quantity"] > 0 and item["item_type"] != SERVICE_TYPE:
                    unit = unit_cost_of_sale.get(row["sale_id"], std_cost.get(row["product_id"], 0.0))
                    back_cost = row["quantity"] * unit
                    layers.setdefault(row["product_id"], []).append(Layer(row["quantity"], unit))
                # pozycja ujemna w dniu korekty: cofa przychod i (przy przyjeciu na magazyn) koszt
                result.sales.append(SaleCost(
                    -row["id"], row["number"], row["client_id"], row["client_name"], row["product_id"],
                    item["name"], item["unit"], (row["created_at"] or "")[:10], -float(row["quantity"]),
                    -float(row["total"]), -back_cost))
            else:
                item = items.get(row["product_id"])
                if item is None:
                    continue
                if item["item_type"] == SERVICE_TYPE:
                    cost = est = unknown = 0.0
                else:
                    cost, est, unknown = take(row["product_id"], row["quantity"])
                unit_cost_of_sale[row["id"]] = cost / row["quantity"] if row["quantity"] else 0.0
                result.sales.append(SaleCost(
                    row["id"], row["invoice_number"], row["client_id"], row["client_name"],
                    row["product_id"], item["name"], item["unit"], (row["created_at"] or "")[:10],
                    row["quantity"], float(row["total"]), cost, est, unknown))
        result.layers = {k: [l for l in v if l.quantity > EPS] for k, v in layers.items()}
        result.avg_cost = avg_cost
        result.std_cost = std_cost
        result.sales.sort(key=lambda s: (s.date, s.sale_id), reverse=True)
        return result

    # ------------------------------------------------------------------
    # Zestawienia
    # ------------------------------------------------------------------

    @staticmethod
    def filter_period(sales: list[SaleCost], start: date | None, end: date | None) -> list[SaleCost]:
        lo, hi = (start.isoformat() if start else ""), (end.isoformat() if end else "9999-12-31")
        return [s for s in sales if lo <= s.date <= hi]
