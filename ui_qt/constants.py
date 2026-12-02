from __future__ import annotations

TAB_MAGAZYN = "Magazyn"
TAB_KLIENCI = "Klienci"
TAB_SPRZEDAZ = "Sprzedaz"
TAB_ZAKUPY = "Zakupy"
TAB_RECEPTURY = "Receptury"
TAB_HISTORIA_PRODUKCJI = "Historia produkcji"
TAB_KSIAZKA = "Ksiazka adresowa"
TAB_FLOTA   = "Flota"
TAB_CENNIK     = "Cennik"
TAB_LOGISTYKA  = "Logistyka"
TAB_PRZYJECIA  = "Przyjecia zewnetrzne"
TAB_DASHBOARD = "Dashboard"
TAB_QUESTY = "Questy"
TAB_TREASURY = "Treasury"
TAB_PORTFEL = "Portfel osobisty"

ALL_TABS = (
    TAB_MAGAZYN,
    TAB_KLIENCI,
    TAB_SPRZEDAZ,
    TAB_ZAKUPY,
    TAB_RECEPTURY,
    TAB_HISTORIA_PRODUKCJI,
)

# Ksiazka adresowa jest celowo poza ALL_TABS - nie eksportujemy jej do Excela
# razem z danymi ERP (to oddzielny modul), ale mozna dodac pozniej.
# Questy tak samo - to osobna warstwa (mechanika/gamifikacja), nie dane ERP.
# Treasury i Portfel osobisty rowniez poza ALL_TABS - osobna warstwa
# finansowa, nie dane operacyjne ERP.

EXPORT_TAB_TO_SHEET: dict[str, str] = {
    TAB_MAGAZYN: "Magazyn",
    TAB_RECEPTURY: "Receptury",
    TAB_HISTORIA_PRODUKCJI: "Produkcja",
    TAB_ZAKUPY: "Zakupy",
    TAB_KLIENCI: "Klienci",
    TAB_SPRZEDAZ: "Sprzedaz",
}
