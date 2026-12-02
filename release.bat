@echo off
REM PIESEL ERP - Wydanie nowej wersji (lokalny auto-update, bez hostingu www)
REM
REM Automatyzuje CALA petle: podbicie numeru w mini_erp\_version.py,
REM build przez istniejacy build.bat, spakowanie ZIP-a z numerem wersji,
REM skopiowanie go do lokalnego folderu "releases" i napisanie tam
REM version.json z poprawnym URL-em (file:// - dziala na lokalnym dysku
REM I na dysku sieciowym \\serwer\udzial, bez zadnego serwera www).
REM
REM Uzycie:
REM   release.bat 1.0.1
REM   release.bat 1.0.1 \\SERWER\udzial\PIESEL_releases   (folder sieciowy)
REM
REM Domyslny folder releasow (jesli nie podasz drugiego argumentu) -
REM edytuj RELEASES_DIR ponizej raz, potem juz nie musisz podawac go
REM za kazdym razem.

setlocal enabledelayedexpansion

set RELEASES_DIR=C:\PIESEL_releases

if "%~1"=="" (
    echo Nie podano numeru wersji jako argument - mozesz go wpisac teraz.
    echo ^(Jesli wolisz podawac argumentem: release.bat NOWA_WERSJA [folder_releasow]^)
    echo.
    set /p NEWVER=Podaj numer nowej wersji ^(np. 1.0.1^): 
    if "!NEWVER!"=="" (
        echo Nie podano wersji - przerywam.
        pause
        exit /b 1
    )
) else (
    set NEWVER=%~1
)
if not "%~2"=="" set RELEASES_DIR=%~2

echo.
echo ========================================
echo   PIESEL ERP - Wydanie wersji %NEWVER%
echo   Folder releasow: %RELEASES_DIR%
echo ========================================
echo.

if not exist "mini_erp\_version.py" (
    echo BLAD: nie znaleziono mini_erp\_version.py
    pause & exit /b 1
)

echo [1/4] Zapisuje wersje %NEWVER% do mini_erp\_version.py...
> "mini_erp\_version.py" echo __version__ = "%NEWVER%"

echo [2/4] Buduje przez build.bat (wcisnij klawisz, gdy build.bat poprosi)...
call build.bat

if not exist "PIESEL_portable.zip" (
    echo BLAD: build.bat nie wyprodukowal PIESEL_portable.zip - sprawdz bledy powyzej
    pause & exit /b 1
)

echo [3/4] Kopiuje ZIP do folderu releasow...
if not exist "%RELEASES_DIR%" mkdir "%RELEASES_DIR%"
set RELEASE_ZIP=PIESEL_v%NEWVER%.zip
copy /Y "PIESEL_portable.zip" "%RELEASES_DIR%\%RELEASE_ZIP%" >nul

echo [4/4] Pisze version.json (poprawny URL przez pathlib.as_uri, dziala tez dla \\serwer\udzial)...
call .venv\Scripts\activate.bat 2>nul
python -c "import json, sys; from pathlib import Path; releases_dir = Path(r'%RELEASES_DIR%'); zip_uri = (releases_dir / r'%RELEASE_ZIP%').resolve().as_uri(); data = {'version': '%NEWVER%', 'download_url': zip_uri, 'changelog': ''}; (releases_dir / 'version.json').write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding='utf-8'); print('version.json URI:', (releases_dir / 'version.json').resolve().as_uri())"

echo.
echo ========================================
echo   Gotowe!
echo ========================================
echo.
echo   ZIP:          %RELEASES_DIR%\%RELEASE_ZIP%
echo   version.json: %RELEASES_DIR%\version.json
echo.
echo   Skopiuj adres "version.json URI" wypisany powyzej do
echo   VERSION_CHECK_URL w ui_qt\main_window.py - to wszystko,
echo   zero hostingu, zero uploadu.
echo.
pause
