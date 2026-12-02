from __future__ import annotations

import sys
from pathlib import Path


def get_app_dir() -> Path:
    """Zwraca katalog, w ktorym powinny zyc dane aplikacji (baza, ustawienia,
    kopie zapasowe, logo) — zawsze OBOK pliku wykonywalnego/skryptu, nigdy
    w %USERPROFILE% ani Program Files.

    Dzieki temu cala aplikacja jest w pelni przenosna: skopiowanie folderu
    na pendrive/inny komputer przenosi rowniez wszystkie dane. Nie wymaga
    uprawnien administratora (UAC), bo nigdy nie pisze do C:\\Program Files
    ani do rejestru.

    Dziala identycznie w dwoch trybach:
    - Zbudowany .exe (PyInstaller onedir): folder obok PIESEL.exe
    - Uruchomiony ze zrodel (python app_qt.py): folder obok app_qt.py
    """
    if getattr(sys, "frozen", False):
        # PyInstaller ustawia sys.executable na pelna sciezke do .exe
        base = Path(sys.executable).resolve().parent
    else:
        # Uruchomione jako skrypt - katalog glowny projektu to dwa poziomy
        # wyzej od tego pliku (mini_erp/paths.py -> [projekt]/)
        base = Path(__file__).resolve().parent.parent

    app_dir = base / "data"
    app_dir.mkdir(parents=True, exist_ok=True)
    return app_dir
