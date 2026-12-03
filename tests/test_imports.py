"""Kazdy modul programu musi sie zaimportowac - lapie bledy skladni i literowki w importach
takze w plikach interfejsu, ktorych pozostale testy nie dotykaja (np. receivables_tab.py).
Wazne przed wyslaniem aktualizacji: zepsuty plik w repo = program nie wstanie u uzytkownikow."""
from __future__ import annotations

import importlib
import pkgutil
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
MODULES = [f"{pkg}.{m.name}" for pkg in ("mini_erp", "ui_qt")
           for m in pkgutil.walk_packages([str(ROOT / pkg)]) if not m.name.startswith("_")]


@pytest.mark.parametrize("name", MODULES)
def test_modul_sie_importuje(name):
    importlib.import_module(name)
