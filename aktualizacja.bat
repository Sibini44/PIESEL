@echo off
REM PIESEL ERP - wydanie AKTUALIZACJI KODU (bez budowania .exe)
REM
REM 1. uruchamia testy (wymagany pytest: pip install -r requirements-dev.txt),
REM 2. podbija numer wersji w mini_erp\_version.py,
REM 3. pokazuje, co pojdzie do repo, i prosi o potwierdzenie,
REM 4. robi commit TYLKO kodu programu (mini_erp, ui_qt, assets, tests, ...),
REM 5. oznacza go tagiem vX.Y.Z (= WYDANIE) i wysyla commit + tag (git push).
REM PIESEL.exe instaluje tylko wydania (tagi) - zwykly push bez tagu nie trafia
REM do uzytkownikow. Przy starcie program zobaczy nowy tag i zapyta o instalacje.

setlocal
cd /d "%~dp0"

if not exist ".venv\Scripts\python.exe" (
    echo BLAD: Nie znaleziono .venv - patrz README.md
    pause & exit /b 1
)
set PY=.venv\Scripts\python.exe

where git >nul 2>&1
if errorlevel 1 (
    echo BLAD: Nie znaleziono programu git. Zainstaluj Git for Windows: https://git-scm.com/download/win
    pause & exit /b 1
)

%PY% -c "import pytest" >nul 2>&1
if errorlevel 1 (
    echo BLAD: brak pytest - testy sa obowiazkowe przed wydaniem.
    echo Uruchom: .venv\Scripts\pip install -r requirements-dev.txt
    pause & exit /b 1
)

for /f "usebackq delims=" %%v in (`%PY% tools\set_version.py`) do set OLDVER=%%v
echo.
echo Obecna wersja: %OLDVER%
set "NEWVER="
echo (Enter = wydaj obecna wersje %OLDVER% bez zmiany numeru, np. po release.bat)
set /p NEWVER=Nowa wersja (np. 1.0.2): 
if not defined NEWVER set "NEWVER=%OLDVER%"
git fetch --tags -q >nul 2>&1
git rev-parse -q --verify "refs/tags/v%NEWVER%" >nul 2>&1
if not errorlevel 1 (
    echo BLAD: wydanie v%NEWVER% juz istnieje - podaj wyzszy numer wersji.
    pause & exit /b 1
)
set "OPIS="
set /p OPIS=Krotki opis zmian: 

echo.
echo Uruchamiam testy...
%PY% -m pytest -q
if errorlevel 1 (
    echo BLAD: testy nie przeszly - aktualizacja NIE zostala wydana.
    pause & exit /b 1
)

if "%NEWVER%"=="%OLDVER%" goto :wersja_gotowa
%PY% tools\set_version.py %NEWVER%
if errorlevel 1 ( pause & exit /b 1 )
:wersja_gotowa

REM Tylko pliki programu - nigdy przypadkowe pliki z folderu (dane, paczki, notatki).
git add -- mini_erp ui_qt assets tests tools app_qt.py piesel_bootstrap.py README.md requirements.txt requirements-dev.txt PIESEL.spec installer.iss *.bat .gitignore .gitattributes .github
echo.
echo Do wyslania (git status):
git status --short
echo.
set "OK="
set /p OK=Wydac te zmiany jako wersje v%NEWVER%? [t/N]: 
if /i not "%OK%"=="t" (
    echo Przerwano - nic nie zostalo wyslane. Numer wersji zostal zmieniony lokalnie.
    pause & exit /b 1
)

REM Opis zmian przez plik - znaki typu ^& " %% w opisie nie psuja polecenia.
%PY% -c "import os; open('.git/PIESEL_COMMIT_MSG', 'w', encoding='utf-8').write('Wersja ' + os.environ['NEWVER'] + ': ' + os.environ.get('OPIS', ''))"
REM Bez zmian w plikach (np. wydanie wersji juz zapisanej przez release.bat) - tag na obecny commit.
git diff --cached --quiet
if not errorlevel 1 goto :bez_commita
git commit -F .git\PIESEL_COMMIT_MSG
if errorlevel 1 ( echo BLAD: commit nieudany. & pause & exit /b 1 )
:bez_commita
git tag -a "v%NEWVER%" -F .git\PIESEL_COMMIT_MSG
if errorlevel 1 ( echo BLAD: nie udalo sie utworzyc tagu v%NEWVER%. & pause & exit /b 1 )
del .git\PIESEL_COMMIT_MSG >nul 2>&1
git push
if errorlevel 1 ( echo BLAD: push nieudany - sprawdz polaczenie/logowanie. Tag v%NEWVER% jest tylko lokalnie. & pause & exit /b 1 )
REM Tag wysylany PO commicie - wydanie nigdy nie wskazuje na kod, ktorego nie ma na GitHubie.
git push origin "v%NEWVER%"
if errorlevel 1 ( echo BLAD: nie udalo sie wyslac tagu - uruchom: git push origin v%NEWVER% & pause & exit /b 1 )

echo.
echo ========================================
echo   Wydano wersje v%NEWVER% - programy pobiora ja z GitHuba.
echo ========================================
pause