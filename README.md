# Mini ERP

Pierwszy etap mini ERP: produkcja, zakupy, klienci, sprzedaz i magazyn w jednej lokalnej aplikacji.

## Uruchomienie

```powershell
py app.py
```

Ten etap nie wymaga instalowania dodatkowych bibliotek.

## Co zawiera ten etap

- lokalna baza SQLite bez serwera,
- kartoteka materialow i produktow,
- receptury produkcyjne,
- zlecenia produkcyjne,
- automatyczne zuzycie materialow,
- automatyczne zwiekszenie stanu wyrobu gotowego,
- kartoteka klientow z przychodami i kosztami,
- zakupy powiazane z materialami i produktami,
- automatyczne zwiekszenie stanu po zakupie,
- sprzedaz powiazana z klientem i produktem,
- automatyczne zmniejszenie stanu produktu po sprzedazy,
- automatyczna numeracja sprzedazy/faktur,
- usuwanie rekordow z cofnieciem ruchow magazynowych tam, gdzie ma to znaczenie,
- eksport tabel produkcyjnych i magazynowych do pliku Excel `.xlsx`.

Skróty klawiszowe:

Skróty klawiszowe 
- Ctrl+N nowa sprzedaż, 
- +K nowy klient, 
- Ctrl+M nowy materiał
- Ctrl+Z nowy zakup
- Ctrl+P nowa produkcja
- F5 odśwież,
- Ctrl+B backup
- Ctrl+R raporty.