from __future__ import annotations

"""Jeden modul formatowania liczb uzywany wsedzie w aplikacji.

Zamiast rozsypanych f"{value:.2f} zl" / f"{value:.3f}" / "500,00 zl"
uzywamy zawsze tych samych funkcji.
"""


def item_label(item) -> str:
    """Nazwa pozycji na listach wyboru (sprzedaz, produkcja): material oznaczony dopiskiem, zeby nie mylil
    sie z produktem o podobnej nazwie."""
    return item.name + (" (materiał)" if getattr(item, "item_type", "") == "material" else "")


def fmt_date(value: str | None) -> str:
    """Data z bazy (RRRR-MM-DD...) po polsku: 'DD.MM.RRRR'."""
    try:
        year, month, day = (value or "")[:10].split("-")
        return f"{int(day):02d}.{int(month):02d}.{year}"
    except ValueError:
        return value or "—"


def fmt_currency(value: float) -> str:
    """Kwota pieniezna: '1 234,56 zł' (spacja jako sep. tysiecy, przecinek dziesiętny)."""
    return f"{value:,.2f} zł".replace(",", " ").replace(".", ",").replace(" ", "\u202f")


def fmt_qty(value: float, decimals: int = 3, trim: bool = True) -> str:
    """Ilosc magazynowa: '1 234,5' (bez jednostki). trim=True obcina zbedne zera po przecinku
    ('1 102,000' -> '1 102'); trim=False zostawia stala liczbe miejsc."""
    s = f"{value:,.{decimals}f}".replace(",", "\u202f").replace(".", ",")
    if trim and "," in s:
        s = s.rstrip("0").rstrip(",")
    return "0" if s in ("", "-0") else s


def fmt_qty_short(value: float, decimals: int = 3) -> str:
    """Ilosc bez zbednych zer: 496,5 / 1 102 / 0,25 (kafelki, krotkie etykiety)."""
    return fmt_qty(value, decimals, trim=True)


def fmt_pct(value: float) -> str:
    """Procent: '12,3%'."""
    return f"{value:.1f}%".replace(".", ",")


def trend_text(current: float, previous: float) -> tuple[str, str]:
    """Zwraca (tekst_trendu, kolor_hex).
    Przyklad: ('▲ 12,3%', '#16a34a') lub ('▼ 5,1%', '#dc2626')."""
    if previous == 0:
        return "", ""
    pct = (current - previous) / abs(previous) * 100
    if pct > 0.5:
        return f"\u25b2 {fmt_pct(pct)}", "#16a34a"
    if pct < -0.5:
        return f"\u25bc {fmt_pct(abs(pct))}", "#ef4444"
    return "\u2192 0%", "#6b7280"


def fmt_currency_signed(value: float) -> str:
    """Kwota ze znakiem: '+1 234,56 zł' / '\u22121 234,56 zł' / '0,00 zł'."""
    text = fmt_currency(abs(value))
    if value > 0:
        return "+" + text
    if value < 0:
        return "\u2212" + text
    return text


def fmt_pct_signed(value: float) -> str:
    """Procent ze znakiem: '+12,3%' / '\u22125,1%'."""
    text = fmt_pct(abs(value))
    if value > 0:
        return "+" + text
    if value < 0:
        return "\u2212" + text
    return text
