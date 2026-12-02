# PIESEL ERP

Lokalna aplikacja ERP (PySide6 + SQLite): produkcja, receptury, zakupy, sprzedaż,
magazyn, klienci, należności, flota, raporty i asystent „Piesel”.

## Uruchomienie ze źródeł

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
python app_qt.py
```

Dane aplikacji (baza `mini_erp.sqlite3`, ustawienia, logo, kopie przed migracjami)
trzymane są w folderze `data/` obok programu — nie trafiają do repozytorium git.

## Budowanie wersji .exe / instalatora

- `build.bat` — buduje `dist\PIESEL` (PyInstaller, plik `PIESEL.spec`) i opcjonalnie instalator Inno Setup (`installer.iss`).
- `release.bat` — przygotowuje paczkę wydania.

Wersja programu: `mini_erp/_version.py`.

## Struktura

- `app_qt.py` — punkt startowy,
- `mini_erp/` — logika i baza danych (serwisy `*_service.py`, `database.py` z migracjami),
- `ui_qt/` — interfejs Qt (okno główne, zakładki, okna dialogowe),
- `assets/` — ikony i grafiki asystenta.

## Skróty klawiszowe

| Skrót | Działanie |
|---|---|
| Ctrl+N | nowa sprzedaż |
| Ctrl+K | nowy klient |
| Ctrl+M | nowy materiał/produkt |
| Ctrl+Z | nowy zakup |
| Ctrl+P | nowa produkcja |
| Ctrl+Alt+P | produkcja zbiorcza |
| Ctrl+Shift+M | kalkulator odzysku miedzi |
| Ctrl+Alt+Z | cofnij ostatnie usunięcie |
| Ctrl+B | kopia zapasowa |
| Ctrl+R | raporty |
| Ctrl+Shift+E | eksport bieżącego widoku do CSV |
| Ctrl+Shift+P | paleta poleceń |
| Ctrl+Alt+A | rozmowa z Pieselem |
| Ctrl+Space | menu główne (wszystkie moduły) |
| Ctrl+Shift+B | przełącz układ nawigacji |
| Ctrl+1…9 | przypięte moduły |
| Alt+← / Alt+→ | wstecz / dalej |
| Ctrl+F | szukaj w tabeli |
| F5 | odśwież |
