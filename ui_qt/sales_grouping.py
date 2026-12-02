from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Sequence


@dataclass(frozen=True)
class InvoiceRow:
    """Jedna faktura = grupa wierszy z tabeli sales o tym samym invoice_number.
    Ma pola uzywane przez delete_selected/_delete_detail w MainWindow:
    invoice_number, client_name, total."""

    invoice_number: str
    client_name: str
    created_at: Any
    note: str
    lines: tuple[Any, ...]  # krotka obiektow Sale

    @property
    def total(self) -> float:
        return sum(l.total for l in self.lines)

    @property
    def summary(self) -> str:
        if len(self.lines) == 1:
            return self.lines[0].product_name
        return f"{len(self.lines)} poz."


def group_invoices(sales: Sequence[Any]) -> list[InvoiceRow]:
    """Grupuje wynik SalesService.list_sales() po numerze faktury,
    zachowujac kolejnosc (najnowsze na gorze)."""
    grouped: dict[str, list[Any]] = {}
    for sale in sales:
        grouped.setdefault(sale.invoice_number, []).append(sale)
    return [
        InvoiceRow(
            invoice_number=number,
            client_name=lines[0].client_name,
            created_at=lines[0].created_at,
            note=lines[0].note or "",
            lines=tuple(lines),
        )
        for number, lines in grouped.items()
    ]
