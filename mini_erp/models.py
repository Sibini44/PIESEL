from dataclasses import dataclass

MATERIAL = "material"
PRODUCT = "produkt"

@dataclass
class Item:
    id: int
    sku: str
    name: str
    item_type: str
    stock_quantity: float
    unit: str
    image_path: str | None = None
    min_quantity: float = 0

@dataclass
class RecipeLine:
    id: int
    product_id: int
    material_id: int
    product_name: str
    material_name: str
    quantity_per_unit: float

@dataclass
class Order:
    id: int
    product_id: int
    product_name: str
    quantity: float
    status: str
    note: str
    created_at: str

@dataclass
class Client:
    id: int
    name: str
    tax_id: str
    email: str
    phone: str
    address: str
    revenue: float
    costs: float

@dataclass
class Sale:
    id: int
    client_id: int
    product_id: int
    client_name: str
    product_name: str
    quantity: float
    unit_price: float
    total: float
    note: str
    invoice_number: str
    created_at: str

@dataclass
class Purchase:
    id: int
    item_id: int
    supplier: str
    item_name: str
    quantity: float
    unit_cost: float
    total: float
    note: str
    created_at: str
    client_id: int | None = None


@dataclass
class Contact:
    id: int
    first_name: str
    last_name: str
    company: str
    phone: str
    email: str
    address: str
    note: str

    @property
    def full_name(self) -> str:
        return f"{self.first_name} {self.last_name}".strip() or self.company or "—"

# Alias dla wstecznej kompatybilnosci z production_service.py
ProductionOrder = Order


@dataclass
class Vehicle:
    id: int
    name: str          # np. "Iveco Daily 1"
    brand: str
    model: str
    plate: str
    year: int
    note: str

    @property
    def display(self) -> str:
        return f"{self.plate} – {self.name}"


@dataclass
class FuelLog:
    id: int
    vehicle_id: int
    vehicle_name: str
    date: str
    liters: float
    cost_per_liter: float
    total_cost: float
    km_total: float
    km_since_last: float
    note: str


@dataclass
class MaintenanceLog:
    id: int
    vehicle_id: int
    vehicle_name: str
    date: str
    description: str
    cost: float
    next_service_km: float
    note: str


@dataclass
class Price:
    id: int
    product_id: int
    product_name: str
    client_id: int | None
    client_name: str        # "— ogólny —" jeśli brak klienta
    unit_price: float
    valid_from: str


# ---------------------------------------------------------------------------
# Logistyka (materiały pomocnicze: stretch, rękawice, taśma itp.)
# ---------------------------------------------------------------------------

@dataclass
class LogisticsItem:
    id: int
    name: str
    unit: str
    category: str   # np. "Opakowania", "BHP", "Biuro"
    note: str
    cost_per_unit: float = 0.0

    @property
    def display(self) -> str:
        return f"{self.name} [{self.unit}]"


@dataclass
class LogisticsNorm:
    id: int
    item_id: int
    item_name: str
    item_unit: str
    norm_qty: float      # ile zużyć na jedną jednostkę
    norm_per: str        # "zmiana" | "dzień" | "tydzień" | "szt_produkcji"
    active: int          # 1 = aktywna, 0 = archiwalna


@dataclass
class LogisticsUsage:
    id: int
    item_id: int
    item_name: str
    item_unit: str
    date: str
    quantity: float
    note: str
    cost: float = 0.0


# ---------------------------------------------------------------------------
# Przyjęcia zewnętrzne (dokumenty PZ — przyjęcie materiałów do produkcji)
# ---------------------------------------------------------------------------

@dataclass
class ExternalReceipt:
    id: int
    doc_number: str
    supplier: str
    date: str
    status: str   # "robocze" | "zatwierdzone"
    note: str

    @property
    def status_label(self) -> str:
        return "✅ Zatwierdzone" if self.status == "zatwierdzone" else "📝 Robocze"


@dataclass
class ExternalReceiptLine:
    id: int
    receipt_id: int
    doc_number: str       # denormalizacja dla łatwego listowania
    item_id: int
    item_name: str
    item_unit: str
    quantity: float
    note: str


# ---------------------------------------------------------------------------
# Treasury (konta i transakcje firmowe)
# ---------------------------------------------------------------------------

@dataclass
class TreasuryAccount:
    id: int
    name: str
    account_type: str      # "bank" | "gotowka"
    opening_balance: float
    note: str
    balance: float = 0.0   # liczone w serwisie (opening_balance + przychody - koszty), nie z bazy wprost


@dataclass
class TreasuryTransaction:
    id: int
    account_id: int
    account_name: str
    date: str
    direction: str          # "przychod" | "koszt"
    amount: float
    category: str
    is_tax_deductible: int
    note: str
    created_at: str


# ---------------------------------------------------------------------------
# Portfel osobisty (klasy aktywow, wycena)
# ---------------------------------------------------------------------------

@dataclass
class AssetClass:
    id: int
    name: str


@dataclass
class PortfolioAsset:
    id: int
    name: str
    asset_class_id: int
    asset_class_name: str
    quantity: float
    purchase_price: float
    purchase_date: str
    current_price: float
    updated_at: str
    note: str

    @property
    def cost_basis(self) -> float:
        return self.quantity * self.purchase_price

    @property
    def current_value(self) -> float:
        return self.quantity * self.current_price

    @property
    def profit(self) -> float:
        return self.current_value - self.cost_basis

    @property
    def profit_pct(self) -> float:
        return (self.profit / self.cost_basis * 100) if self.cost_basis else 0.0


@dataclass
class PortfolioLot:
    """Jeden zakup (transza) aktywa: ile, po ile i kiedy. Wycena biezaca jest wspolna dla aktywa."""
    id: int
    asset_id: int
    quantity: float
    unit_price: float
    bought_on: str
    note: str

    @property
    def cost(self) -> float:
        return self.quantity * self.unit_price

    def value(self, current_price: float) -> float:
        return self.quantity * current_price

    def profit(self, current_price: float) -> float:
        return self.value(current_price) - self.cost


@dataclass
class PortfolioSale:
    """Sprzedaz (czesci) aktywa. Koszt nabycia liczony FIFO z najstarszych zakupow."""
    id: int
    asset_id: int | None        # None, gdy aktywo sprzedano w calosci (pozycja znika z portfela)
    asset_name: str
    asset_class_id: int | None
    asset_class_name: str
    quantity: float
    unit_price: float
    fee: float
    cost_basis: float
    sold_on: str
    note: str

    @property
    def proceeds(self) -> float:
        """Przychod netto: kwota sprzedazy minus prowizja."""
        return self.quantity * self.unit_price - self.fee

    @property
    def profit(self) -> float:
        return self.proceeds - self.cost_basis

    @property
    def profit_pct(self) -> float:
        return self.profit / self.cost_basis * 100 if self.cost_basis else 0.0


@dataclass
class PortfolioIncome:
    """Dochod z aktywa bez jego sprzedazy: odsetki (konto, lokata, obligacje) albo dywidenda."""
    id: int
    asset_id: int | None
    asset_name: str
    kind: str                   # "odsetki" | "dywidenda"
    amount: float               # kwota, ktora faktycznie wplynela (po podatku)
    received_on: str
    lot_id: int | None          # zakup dopisany przy kapitalizacji (odsetki dopisane do salda)
    note: str
    tax: float = 0.0            # podatek pobrany u zrodla (dywidendy); brutto = amount + tax

    @property
    def capitalized(self) -> bool:
        return self.lot_id is not None

    @property
    def gross(self) -> float:
        return self.amount + self.tax
