# -*- mode: python ; coding: utf-8 -*-
#
# PIESEL ERP - PyInstaller spec
#
# Uzycie:
#   pip install pyinstaller
#   pyinstaller PIESEL.spec
#
# Wynik: dist\PIESEL\PIESEL.exe  (folder gotowy do instalatora Inno Setup)

import sys
from pathlib import Path
from PyInstaller.utils.hooks import collect_data_files, collect_submodules

# --- Aktualizacje kodu z GitHuba (mini_erp/code_update.py) -----------------
# Kod programu moze byc pozniej podmieniony nowszym z repozytorium BEZ
# budowania nowego .exe. Taki kod moze zaimportowac modul biblioteki
# standardowej albo Qt, ktorego dzisiejszy kod nie uzywa - dlatego .exe
# zawiera cala biblioteke standardowa i typowe moduly PySide6 "na zapas".
# Gdy zmiana wymaga czegos spoza tej listy (nowa biblioteka z pip), podbij
# __runtime__ w mini_erp/_version.py i zbuduj nowy .exe.
_STDLIB_SKIP = {
    "tkinter", "turtle", "turtledemo", "idlelib", "test", "lib2to3", "ensurepip",
    "venv", "pydoc_data", "this", "antigravity", "curses", "readline", "pty", "tty",
}


def _stdlib_modules():
    import importlib.util
    mods = []
    for name in sorted(sys.stdlib_module_names):
        if name.startswith("_") or name in _STDLIB_SKIP:
            continue
        try:
            if importlib.util.find_spec(name) is None:
                continue
        except Exception:
            continue
        mods.append(name)
        try:
            mods += collect_submodules(name, filter=lambda n: ".test" not in n and ".idle" not in n
                                               and not n.endswith("__main__"))
        except Exception:
            pass
    return mods


QT_SPARE_MODULES = [
    "PySide6.QtCore", "PySide6.QtGui", "PySide6.QtWidgets", "PySide6.QtSvg",
    "PySide6.QtSvgWidgets", "PySide6.QtNetwork", "PySide6.QtSql", "PySide6.QtPdf",
    "PySide6.QtPdfWidgets", "PySide6.QtConcurrent", "PySide6.QtXml",
    "PySide6.QtQuickControls2",
]

APP_NAME    = "PIESEL"
ENTRY_POINT = "app_qt.py"
ICON_FILE   = "assets/icon.ico"   # opcjonalne - jesli nie masz ikony, usun parametr icon=

block_cipher = None

# Wtyczki QML (QtQuick, QtCharts-w-wersji-QML, QtQuick.Layouts itd.) -
# PyInstaller NIE kopiuje ich automatycznie tylko dlatego, ze widzi
# "import PySide6.QtQuick" w kodzie Pythona. To sa osobne pliki .qml/qmldir
# ladowane dynamicznie przez silnik QML w runtime, wiec trzeba je dolaczyc
# jawnie - inaczej widok Analityka w Portfelu bedzie bialym/pustym
# prostokatem w zbudowanym .exe, mimo ze w "python app_qt.py" dziala.
qml_plugin_datas = collect_data_files("PySide6", subdir="qml", include_py_files=False)

a = Analysis(
    [ENTRY_POINT],
    pathex=[],
    binaries=[],
    datas=[
        # Pliki ktorych PyInstaller nie wykrywa automatycznie
        ("mini_erp/*.py", "mini_erp"),
        ("ui_qt/*.py",    "ui_qt"),
        # Pliki .qml (widok Analityka w Portfelu osobistym) - to NIE jest
        # kod Pythona, wiec automatyczna analiza importow PyInstallera go
        # nie wykryje. Bez tego wpisu QQuickWidget.setSource() w zbudowanym
        # .exe dostanie "file not found" zamiast wyrenderowanego widoku.
        ("ui_qt/qml/*.qml", "ui_qt/qml"),
        # Ikona .exe (embedded przez icon=ICON_FILE ponizej) - dolaczamy ja
        # TAKZE jako zwykly plik w bundlu, zeby app_qt.py mogl ja wczytac w
        # runtime przez QIcon() i ustawic jako ikone okna/paska zadan
        # (icon=ICON_FILE embeduje ikone w zasobach .exe - to daje ikone
        # PLIKU w Eksploratorze, ale nie zawsze automatycznie staje sie
        # ikona OKNA podczas dzialania appki, wiec dublujemy jawnym setWindowIcon()).
        # UWAGA: to jest INNY folder "assets" niz get_app_dir()/assets/, gdzie
        # appka trzyma dzwiek powiadomien (achievement.wav) - ten ponizej to
        # zasob build-time, wbudowany w .exe, nie do edycji przez uzytkownika.
        ("assets/icon.ico", "assets"),
        # Grafiki i teksty asystentki (ui_qt/assistant.py szuka ich w assets/assistant)
        ("assets/assistant", "assets/assistant"),
        # Jesli masz assets (logo, ikony) - odkomentuj:
        # ("assets/*", "assets"),
        *qml_plugin_datas,
    ],
    hiddenimports=[
        # PySide6 modul QtCharts nie zawsze jest wykrywany automatycznie
        "PySide6.QtCharts",
        "PySide6.QtPrintSupport",
        # Dzwiek powiadomien (QSoundEffect) - import jest w try/except w
        # notification_center.py, wiec dopisujemy jawnie zeby PyInstaller
        # na pewno to zlapal (patrz tez usuniety wpis w excludes powyzej).
        "PySide6.QtMultimedia",
        # Widok Analityka w Portfelu osobistym (QQuickWidget + plik .qml,
        # ktory w srodku robi "import QtCharts" - to jest INNY, QML-owy
        # modul QtCharts niz Widgetowy powyzej, ladowany dynamicznie przez
        # silnik QML, wiec PyInstaller go sam nie znajdzie).
        "PySide6.QtQuick",
        "PySide6.QtQuickWidgets",
        "PySide6.QtQml",
        # sqlite3 jest w stdlib ale warto wymienic dla pewnosci
        "sqlite3",
        # Loader aktualizacji (zostaje w .exe na stale)
        "piesel_bootstrap",
        *QT_SPARE_MODULES,
        *_stdlib_modules(),
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[
        # Wyklucz niepotrzebne modul PySide6 zeby zmniejszyc rozmiar
        # UWAGA: NIE wykluczaj PySide6.QtMultimedia - appka uzywa go do
        # dzwieku powiadomien (QSoundEffect w achievement_toast.py /
        # notification_center.py). Wczesniej byl tu na liscie exclude - to
        # byl powod, dla ktorego dzwiek nigdy nie dzialal w zbudowanym .exe.
        "PySide6.QtWebEngineWidgets",
        "PySide6.QtWebEngineCore",
        "PySide6.Qt3DCore",
        "PySide6.Qt3DRender",
        "matplotlib",
        "numpy",
        "pandas",
    ],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,
    name=APP_NAME,
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,             # kompresja - wymaga UPX w PATH, opcjonalne
    console=False,        # bez czarnego okna konsoli
    disable_windowed_traceback=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
    icon=ICON_FILE,       # ikona .exe - plik assets/icon.ico w folderze projektu
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=True,
    upx_exclude=[],
    name=APP_NAME,
)
