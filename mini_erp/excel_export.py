from __future__ import annotations

from pathlib import Path
from xml.sax.saxutils import escape
from zipfile import ZIP_DEFLATED, ZipFile

from mini_erp.production_service import ProductionService
from mini_erp.purchase_service import PurchaseService
from mini_erp.sales_service import SalesService

# Kolejnosc i nazwy arkuszy w eksportowanym pliku Excel.
SHEET_NAMES: tuple[str, ...] = (
    "Magazyn",
    "Receptury",
    "Produkcja",
    "Zakupy",
    "Klienci",
    "Sprzedaz",
)


def _build_sheets() -> dict[str, tuple[list[str], list[list[object]]]]:
    """Pobiera aktualne dane ze wszystkich serwisow i przygotowuje wiersze dla kazdego arkusza."""
    production = ProductionService()
    purchases = PurchaseService()
    sales = SalesService()
    return {
        "Magazyn": (
            ["Kod", "Nazwa", "Typ", "Stan", "Jednostka"],
            [[item.sku, item.name, item.item_type, item.stock_quantity, item.unit] for item in production.list_items()],
        ),
        "Receptury": (
            ["Produkt", "Material", "Ilosc na 1 produkt"],
            [[line.product_name, line.material_name, line.quantity_per_unit] for line in production.list_recipes()],
        ),
        "Produkcja": (
            ["Data", "Produkt", "Ilosc", "Status", "Notatka"],
            [[order.created_at, order.product_name, order.quantity, order.status, order.note] for order in production.list_orders()],
        ),
        "Zakupy": (
            ["Data", "Dostawca", "Pozycja", "Ilosc", "Koszt", "Razem", "Notatka"],
            [
                [
                    purchase.created_at,
                    purchase.supplier,
                    purchase.item_name,
                    purchase.quantity,
                    purchase.unit_cost,
                    purchase.total,
                    purchase.note,
                ]
                for purchase in purchases.list_purchases()
            ],
        ),
        "Klienci": (
            ["Nazwa", "NIP", "Email", "Telefon", "Adres", "Przychod", "Koszty", "Wynik"],
            [
                [
                    client.name,
                    client.tax_id,
                    client.email,
                    client.phone,
                    client.address,
                    client.revenue,
                    client.costs,
                    client.revenue - client.costs,
                ]
                for client in sales.list_clients()
            ],
        ),
        "Sprzedaz": (
            ["Data", "Faktura", "Klient", "Produkt", "Ilosc", "Cena", "Razem", "Notatka"],
            [
                [
                    sale.created_at,
                    sale.invoice_number,
                    sale.client_name,
                    sale.product_name,
                    sale.quantity,
                    sale.unit_price,
                    sale.total,
                    sale.note,
                ]
                for sale in sales.list_sales()
            ],
        ),
    }


def export_treasury_transactions(path: Path, transactions: list) -> None:
    """Eksportuje liste transakcji Treasury (TreasuryTransaction) do jednego
    arkusza .xlsx. W odroznieniu od export_production_workbook, przyjmuje
    juz gotowa liste (przekazana z UI, ktore i tak ja ma po odswiezeniu
    widoku) zamiast samo odpytywac TreasuryService - unika zbednego
    powtornego zapytania do bazy dla dokladnie tych samych danych, ktore
    uzytkownik wlasnie widzi na ekranie."""
    headers = ["Data", "Konto", "Kierunek", "Kwota", "Kategoria", "KUP", "Notatka"]
    rows = [
        [
            t.date,
            t.account_name,
            "Przychód" if t.direction == "przychod" else "Koszt",
            t.amount,
            t.category,
            "Tak" if t.is_tax_deductible else "Nie",
            t.note,
        ]
        for t in transactions
    ]
    write_xlsx(path, [("Operacje", headers, rows)])


def export_production_workbook(path: Path, sheet_names: list[str] | None = None) -> None:
    """Eksportuje wybrane arkusze do pliku .xlsx.

    Jesli sheet_names jest None, eksportowane sa wszystkie arkusze (zachowanie
    domyslne, zgodne z poprzednia wersja funkcji). W przeciwnym razie eksportowane
    sa tylko arkusze, ktorych nazwy znajda sie w sheet_names, w kolejnosci SHEET_NAMES.
    """
    available = _build_sheets()

    if sheet_names is None:
        selected_names = list(SHEET_NAMES)
    else:
        requested = set(sheet_names)
        unknown = requested - set(SHEET_NAMES)
        if unknown:
            raise ValueError(f"Nieznane arkusze do eksportu: {', '.join(sorted(unknown))}")
        selected_names = [name for name in SHEET_NAMES if name in requested]
        if not selected_names:
            raise ValueError("Nie wybrano zadnej zakladki do eksportu.")

    sheets = [(name, *available[name]) for name in selected_names]
    write_xlsx(path, sheets)


def write_xlsx(path: Path, sheets: list[tuple[str, list[str], list[list[object]]]]) -> None:
    with ZipFile(path, "w", ZIP_DEFLATED) as archive:
        archive.writestr("[Content_Types].xml", _content_types(len(sheets)))
        archive.writestr("_rels/.rels", _root_rels())
        archive.writestr("xl/workbook.xml", _workbook(sheets))
        archive.writestr("xl/_rels/workbook.xml.rels", _workbook_rels(len(sheets)))
        for index, (_, headers, rows) in enumerate(sheets, start=1):
            archive.writestr(f"xl/worksheets/sheet{index}.xml", _worksheet([headers, *rows]))


def _content_types(sheet_count: int) -> str:
    overrides = "".join(
        f'<Override PartName="/xl/worksheets/sheet{i}.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>'
        for i in range(1, sheet_count + 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        '<Default Extension="xml" ContentType="application/xml"/>'
        '<Override PartName="/xl/workbook.xml" '
        'ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
        f"{overrides}</Types>"
    )


def _root_rels() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        '<Relationship Id="rId1" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" '
        'Target="xl/workbook.xml"/>'
        "</Relationships>"
    )


def _workbook(sheets: list[tuple[str, list[str], list[list[object]]]]) -> str:
    sheet_xml = "".join(
        f'<sheet name="{escape(name)}" sheetId="{index}" r:id="rId{index}"/>'
        for index, (name, _, _) in enumerate(sheets, start=1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<workbook xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main" '
        'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships">'
        f"<sheets>{sheet_xml}</sheets></workbook>"
    )


def _workbook_rels(sheet_count: int) -> str:
    rels = "".join(
        f'<Relationship Id="rId{i}" '
        'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/worksheet" '
        f'Target="worksheets/sheet{i}.xml"/>'
        for i in range(1, sheet_count + 1)
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        f"{rels}</Relationships>"
    )


def _worksheet(rows: list[list[object]]) -> str:
    row_xml = []
    for row_number, row in enumerate(rows, start=1):
        cells = []
        for column_number, value in enumerate(row, start=1):
            reference = f"{_column_name(column_number)}{row_number}"
            if isinstance(value, (int, float)):
                cells.append(f'<c r="{reference}"><v>{value}</v></c>')
            else:
                cells.append(f'<c r="{reference}" t="inlineStr"><is><t>{escape(str(value))}</t></is></c>')
        row_xml.append(f'<row r="{row_number}">{"".join(cells)}</row>')
    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
        f'<sheetData>{"".join(row_xml)}</sheetData></worksheet>'
    )


def _column_name(number: int) -> str:
    name = ""
    while number:
        number, remainder = divmod(number - 1, 26)
        name = chr(65 + remainder) + name
    return name
