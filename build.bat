@echo off
REM PIESEL ERP - Skrypt budowania wersji przenosnej (bez UAC)
REM
REM Domyslnie tworzy PRZENOSNY FOLDER + ZIP — nie wymaga instalacji,
REM nie wymaga uprawnien administratora, nie dotyka rejestru ani
REM Program Files. Wystarczy rozpakowac ZIP gdziekolwiek i uruchomic
REM PIESEL.exe — wszystkie dane (baza, ustawienia, kopie zapasowe)
REM trzymane sa w podfolderze "data" obok pliku .exe.
REM
REM Opcjonalnie (jesli masz zainstalowany Inno Setup) tworzy rowniez
REM klasyczny instalator Setup.exe — rowniez bez UAC (patrz installer.iss).
REM
REM Uzycie: build.bat

setlocal enabledelayedexpansion

echo.
echo ========================================
echo   PIESEL ERP - Budowanie wersji przenosnej
echo ========================================
echo.

REM --- Sprawdz czy .venv istnieje ---
if not exist ".venv\Scripts\python.exe" (
    echo BLAD: Nie znaleziono .venv
    echo Uruchom najpierw: python -m venv .venv
    echo Nastepnie:        .venv\Scripts\pip install -r requirements-dev.txt
    pause & exit /b 1
)

call .venv\Scripts\activate.bat

REM Wywolujemy PyInstaller przez python -m (launcher pyinstaller.exe w .venv
REM bywa uszkodzony po przeniesieniu lub odtworzeniu srodowiska).
set PYI=.venv\Scripts\python.exe -m PyInstaller

%PYI% --version >nul 2>&1
if errorlevel 1 (
    echo BLAD: PyInstaller nie znaleziony w .venv
    echo Uruchom: .venv\Scripts\python.exe -m pip install -r requirements-dev.txt
    pause & exit /b 1
)

echo [1/4] Czyszczenie poprzedniego buildu...
if exist "dist\PIESEL" rmdir /s /q "dist\PIESEL"
if exist "build"       rmdir /s /q "build"
if exist "PIESEL_portable.zip" del "PIESEL_portable.zip"

echo [2/4] Budowanie aplikacji (PyInstaller, tryb onedir)...
%PYI% PIESEL.spec --noconfirm
if errorlevel 1 (
    echo BLAD: PyInstaller nie powiodl sie
    pause & exit /b 1
)

if not exist "dist\PIESEL\PIESEL.exe" (
    echo BLAD: PIESEL.exe nie zostal utworzony
    pause & exit /b 1
)

echo [3/4] Tworzenie folderu data\ wewnatrz paczki...
REM Tworzymy pusty folder data\ od razu w paczce, zeby uzytkownik
REM widzial gdzie beda jego dane od pierwszego uruchomienia.
if not exist "dist\PIESEL\data" mkdir "dist\PIESEL\data"

echo [4/4] Pakowanie do ZIP (przenosna wersja, bez UAC)...
REM PowerShell Compress-Archive jest wbudowany w kazdy Windows 10/11 -
REM nie wymaga dodatkowych narzedzi.
powershell -NoProfile -Command ^
  "Compress-Archive -Path 'dist\PIESEL\*' -DestinationPath 'PIESEL_portable.zip' -Force"

if errorlevel 1 (
    echo UWAGA: Pakowanie ZIP nie powiodlo sie - sprawdz uprawnienia PowerShell
) else (
    echo.
    echo ========================================
    echo   Wersja przenosna gotowa!
    echo ========================================
    echo.
    echo   PIESEL_portable.zip
    echo.
    echo   Rozpakuj gdziekolwiek ^(pendrive, folder na dysku, sieciowy
    echo   dysk firmowy^) i uruchom PIESEL.exe - zero instalacji,
    echo   zero UAC, dane trzymane w podfolderze data\.
    echo.
)

REM --- Opcjonalnie: klasyczny instalator Inno Setup (rowniez bez UAC) ---
REM Wersja dla instalatora - liczona POZA blokiem if, bo nawiasy w komendzie psuja blok ( ... )
for /f "usebackq delims=" %%v in (`.venv\Scripts\python.exe tools\set_version.py`) do set APPVER=%%v
set ISCC=""
if exist "C:\Program Files (x86)\Inno Setup 6\iscc.exe" set ISCC="C:\Program Files (x86)\Inno Setup 6\iscc.exe"
if exist "C:\Program Files\Inno Setup 6\iscc.exe"       set ISCC="C:\Program Files\Inno Setup 6\iscc.exe"

if not %ISCC%=="" (
    echo.
    echo Inno Setup wykryty - tworze rowniez opcjonalny instalator...
    if not exist "Output" mkdir Output
    %ISCC% /DAppVersion=!APPVER! installer.iss
    if not errorlevel 1 (
        echo Instalator (opcjonalny, rowniez bez UAC^): Output\PIESEL_Setup_*.exe
    )
)

echo.
pause