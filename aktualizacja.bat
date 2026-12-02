@echo off
REM PIESEL ERP - wydanie AKTUALIZACJI KODU (bez budowania .exe)
REM
REM 1. podbija numer wersji w mini_erp\_version.py,
REM 2. uruchamia testy (jesli zainstalowany jest pytest),
REM 3. robi commit i wysyla go na GitHub (git push).
REM Kazdy PIESEL.exe sprawdzi przy starcie repo, zobaczy nowa wersje
REM i zaproponuje instalacje (Ustawienia -> Sprawdz aktualizacje).

setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo BLAD: Nie znaleziono .venv - patrz README.md
    pause & exit /b 1
)
set PY=.venv\Scripts\python.exe

for /f "usebackq delims=" %%v in (`%PY% tools\set_version.py`) do set OLDVER=%%v
echo.
echo Obecna wersja: %OLDVER%
set /p NEWVER=Nowa wersja (np. 1.0.2):
if "!NEWVER!"=="" ( echo Przerwano. & pause & exit /b 1 )
set /p OPIS=Krotki opis zmian:

%PY% -c "import pytest" >nul 2>&1
if not errorlevel 1 (
    echo.
    echo Uruchamiam testy...
    %PY% -m pytest -q
    if errorlevel 1 (
        echo BLAD: testy nie przeszly - aktualizacja NIE zostala wydana.
        pause & exit /b 1
    )
)

%PY% tools\set_version.py !NEWVER!
if errorlevel 1 ( pause & exit /b 1 )

git add -A
git commit -m "Wersja !NEWVER!: !OPIS!"
if errorlevel 1 ( echo BLAD: commit nieudany. & pause & exit /b 1 )
git push
if errorlevel 1 ( echo BLAD: push nieudany - sprawdz polaczenie/logowanie. & pause & exit /b 1 )

echo.
echo ========================================
echo   Wydano wersje !NEWVER! - programy pobiora ja z GitHuba.
echo ========================================
pause
