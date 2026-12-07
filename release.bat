@echo off
REM PIESEL ERP - wydanie PELNEJ wersji programu (PIESEL.exe + ZIP + instalator)
REM
REM Kiedy uzywac:
REM   - pierwszy raz, zeby miec PIESEL.exe,
REM   - gdy zmiana wymaga nowego .exe (nowa biblioteka w requirements.txt,
REM     zmiana PIESEL.spec) - wtedy: release.bat 2.0.0 --runtime
REM Zwykle zmiany w kodzie wydawaj przez aktualizacja.bat - PIESEL.exe
REM pobierze je sam z GitHuba, bez nowego .exe.
REM
REM Uzycie:
REM   release.bat                 (zbuduje biezaca wersje bez zmiany numeru)
REM   release.bat 1.1.0           (ustawi wersje 1.1.0 i zbuduje)
REM   release.bat 2.0.0 --runtime (j.w. + podbija __runtime__)
REM
REM Wynik: folder releases\ w projekcie (nie trafia do git).

setlocal enabledelayedexpansion
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo BLAD: Nie znaleziono .venv - patrz README.md
    pause & exit /b 1
)

if not "%~1"=="" (
    .venv\Scripts\python.exe tools\set_version.py %1 %2
    if errorlevel 1 ( pause & exit /b 1 )
)
for /f "usebackq delims=" %%v in (`.venv\Scripts\python.exe tools\set_version.py`) do set VER=%%v

echo.
echo ========================================
echo   PIESEL ERP - pelne wydanie wersji %VER%
echo ========================================
echo.

REM Pelna sciezka: przy NoDefaultCurrentDirectoryInExePath=1 cmd nie szuka plikow w biezacym folderze
call "%~dp0build.bat"

if not exist "PIESEL_portable.zip" (
    echo BLAD: build.bat nie wyprodukowal PIESEL_portable.zip - sprawdz bledy powyzej
    pause & exit /b 1
)

if not exist "releases" mkdir "releases"
copy /Y "PIESEL_portable.zip" "releases\PIESEL_v%VER%.zip" >nul
if exist "Output\PIESEL_Setup_%VER%.exe" copy /Y "Output\PIESEL_Setup_%VER%.exe" "releases\" >nul

echo.
echo ========================================
echo   Gotowe: releases\PIESEL_v%VER%.zip
echo ========================================
echo.
echo   Teraz wydaj te wersje w repo: aktualizacja.bat i Enter przy pytaniu
echo   o numer (zostaje %VER%). Powstanie tag v%VER% - starsze programy
echo   dowiedza sie z niego o nowej wersji i poprosza o nowy instalator.
echo.
pause
