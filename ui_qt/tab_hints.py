"""Jednorazowe wskazowki przy pierwszym wejsciu do zakladki: zamykana ramka z 2-3 zdaniami.
Zapamietuje, ktore wskazowki zamknieto (ux_state); 'Wylacz wszystkie' gasi je na stale."""
from __future__ import annotations

from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout

from . import ux_state

# klucz zakladki (jak TAB_* w main_window.py) -> (tytul, tresc)
HINTS: dict[str, tuple[str, str]] = {
    "Dashboard": ("Pulpit", "Na górze zobaczysz, co wymaga uwagi. Przyciskiem „Dostosuj Pulpit” ukryjesz sekcje albo zmienisz ich kolejność."),
    "Oferty": ("Oferty", "Wybierz klienta i produkty — ceny podpowiadają się z cennika. Wysłaną ofertę zamienisz na zamówienie jednym kliknięciem, a wersję PDF wydrukujesz z przycisku „Drukuj / PDF…”."),
    "Ogloszenia": ("Ogłoszenia", "Zaznacz towary i wygeneruj opisy, ceny oraz sugerowane paczki. Serwisy sprzedażowe dodasz z listy klientów („Serwisy…”), a tu oznaczasz, gdzie ogłoszenie już wisi."),
    "Kalendarz": ("Kalendarz", "Zbiera terminy płatności, zamówień i ofert oraz Twoje własne wydarzenia (także powtarzalne). Zaznacz dzień, żeby zobaczyć szczegóły."),
    "Prognoza": ("Prognoza zapasu", "Program liczy, na ile dni wystarczy towaru, na podstawie ostatniej sprzedaży i zużycia. Zaznacz pozycje i utwórz z nich zamówienia do dostawców."),
    "Wycena": ("Wycena produktu", "Koszt liczy się z receptury (z uwzględnieniem strat), a Ty ustawiasz marżę. Gotową cenę zapiszesz od razu w cenniku ogólnym."),
    "Etykiety": ("Etykiety i kody", "Wybierz pozycje i układ arkusza, obejrzyj podgląd i drukuj etykiety z kodem kreskowym Code 128. Wymiary arkuszy bywają różne u producentów — zrób próbny wydruk."),
    "Zdrowie": ("Zdrowie bazy", "Kontrole tylko czytają dane: szukają ujemnych stanów, nadpłat, duplikatów i braków cen. Dwukrotne kliknięcie otwiera moduł, w którym to poprawisz."),
}
_SEEN, _OFF = "hints/seen", "hints/off"


class HintBanner(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("hintBanner")
        self.setStyleSheet("QFrame#hintBanner{background:rgba(79,70,229,0.10);border:1px solid rgba(79,70,229,0.35);border-radius:8px;}"
                           "QFrame#hintBanner QLabel{background:transparent;}")
        self._key = ""
        self.alias: dict[str, str] = {}         # klucz zakladki w programie -> klucz w HINTS
        self._title = QLabel(); self._title.setStyleSheet("font-weight:700;")
        self._text = QLabel(); self._text.setWordWrap(True)
        ok = QPushButton("Rozumiem"); ok.setObjectName("primary"); ok.clicked.connect(self._dismiss)
        off = QPushButton("Wyłącz podpowiedzi"); off.clicked.connect(self._disable)
        col = QVBoxLayout(); col.setSpacing(2); col.addWidget(self._title); col.addWidget(self._text)
        lay = QHBoxLayout(self); lay.setContentsMargins(14, 8, 10, 8); lay.setSpacing(12)
        lay.addLayout(col, 1); lay.addWidget(off); lay.addWidget(ok)
        self.hide()

    @staticmethod
    def _seen() -> list[str]:
        return list(ux_state.recall(_SEEN, []) or [])

    def show_for(self, key: str) -> None:
        key = self.alias.get(key, key)
        if key not in HINTS or ux_state.recall(_OFF, False) or key in self._seen():
            self.hide(); self._key = ""; return
        self._key = key
        title, text = HINTS[key]
        self._title.setText("💡  " + title); self._text.setText(text); self.show()

    def _dismiss(self) -> None:
        if self._key:
            ux_state.remember(_SEEN, self._seen() + [self._key])
        self.hide()

    def _disable(self) -> None:
        ux_state.remember(_OFF, True); self.hide()

    def reset(self) -> None:
        """Pokazuje wskazowki od nowa (menu Pomoc)."""
        ux_state.remember(_SEEN, []); ux_state.remember(_OFF, False)
