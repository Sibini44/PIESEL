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

## Testy

```powershell
pip install -r requirements-dev.txt
python -m pytest -q
```

Testy używają osobnej, tymczasowej bazy — prawdziwe dane z `data/` nie są dotykane.
Na GitHubie testy uruchamiają się same przy każdym pushu (`.github/workflows/tests.yml`,
Python 3.14 — ten sam co w PIESEL.exe).

## Wydawanie wersji

Wersja programu jest w jednym miejscu: `mini_erp/_version.py` (`__version__`).

### Aktualizacja kodu (zwykle) — bez nowego .exe

PIESEL.exe instaluje tylko **wydania** — tagi `vX.Y.Z` w repozytorium. Zwykły
`git push` na `main` nie trafia do użytkowników, więc można spokojnie wysyłać
niedokończoną pracę; do ludzi idzie dopiero to, co oznaczysz jako wydanie.

1. Zmień kod i sprawdź go (`python app_qt.py`, testy).
2. Uruchom `aktualizacja.bat` — poda nową wersję, uruchomi testy, pokaże zmiany,
   zrobi commit, tag `vX.Y.Z` i wyśle oba na GitHuba (wymaga Git for Windows).
3. Każdy `PIESEL.exe` kilka sekund po starcie sprawdzi najnowsze wydanie na GitHubie i zapyta
   o instalację (*Zainstaluj i uruchom ponownie* / *Później* / *Pomiń tę wersję*).
   W prawym górnym rogu okna jest przycisk **Aktualizacje** — klik sprawdza ręcznie,
   a gdy jest nowa wersja, przycisk podświetla się jako *Aktualizacja X.Y.Z*.
   Pobierany jest tylko kod (`mini_erp/`, `ui_qt/`, `assets/`) do `data\code_updates\`.

Zabezpieczenia: pliki z błędem składni nie zostaną zainstalowane; jeśli program
z aktualizacją nie wystartuje, następne uruchomienie wraca do wersji wbudowanej
w .exe. Ręcznie: *Ustawienia → Przywróć wersję wbudowaną…* albo start
`PIESEL.exe --bez-aktualizacji`. Logi: `data\logs\piesel.log`.

**Prywatne repozytorium:** każdy PIESEL.exe potrzebuje tokenu (GitHub → Settings →
Developer settings → Fine-grained tokens → dostęp tylko do repo PIESEL, uprawnienie
*Contents: Read-only*), wpisanego w *Ustawienia → Ustawienia aktualizacji…*.

### Nowy .exe (rzadko)

Potrzebny, gdy zmiana wymaga czegoś, czego nie ma w .exe — nowej biblioteki
w `requirements.txt` albo zmiany `PIESEL.spec`. Wtedy:

```powershell
.\release.bat 2.0.0 --runtime
```

`--runtime` podbija `__runtime__` — starsze .exe nie zainstalują takiej wersji
z repo, tylko poproszą o nowy instalator. Wynik w folderze `releases\`.
Potem uruchom `aktualizacja.bat` i wciśnij Enter przy numerze wersji — powstanie
tag `v2.0.0`, z którego starsze programy dowiedzą się o nowej wersji.
Sam build bez zmiany wersji: `build.bat`.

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
| Ctrl+Shift+N | nowy zakup |
| Ctrl+P | nowa produkcja |
| Ctrl+Alt+P | produkcja zbiorcza |
| Ctrl+Shift+M | kalkulator odzysku miedzi |
| Ctrl+Z | cofnij ostatnie usunięcie |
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
