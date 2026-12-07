"""Przycisk aktualizacji i pytanie o aktualizacje przy starcie (tylko w PIESEL.exe)."""
from __future__ import annotations

import os
import time

import pytest

cu = None   # ustawiane w fixture ui

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

from PySide6.QtWidgets import QApplication, QMainWindow  # noqa: E402


class _Notes:
    def __init__(self):
        self.calls = []

    def notify(self, **kw):
        self.calls.append(kw)


@pytest.fixture()
def ui(tmp_path, monkeypatch):
    app = QApplication.instance() or QApplication([])
    from ui_qt import update_ui
    global cu
    cu = update_ui.cu      # test_code_update czysci sys.modules - bierzemy ten sam modul co update_ui
    monkeypatch.setattr(cu, "get_app_dir", lambda: tmp_path)
    monkeypatch.setattr(cu, "updates_supported", lambda: True)
    shown = []
    monkeypatch.setattr(update_ui.UpdateDialog, "exec",
                        lambda self: shown.append(self) or 0)
    monkeypatch.setattr(update_ui, "AUTO_CHECK_DELAY_MS", 10 ** 9)   # bez automatycznego startu w tescie
    window = QMainWindow()
    notes = _Notes()
    manager = update_ui.UpdateManager(window, notes)
    yield app, manager, notes, shown
    window.deleteLater()


def _wait(app, cond, timeout=5.0):
    end = time.time() + timeout
    while not cond() and time.time() < end:
        app.processEvents()
        time.sleep(0.01)
    assert cond()


def test_przycisk_pokazuje_dostepna_wersje(ui):
    app, manager, _notes, _shown = ui
    btn = manager.button()
    assert "Aktualizacje" in btn.text()
    manager._on_checked(cu.UpdateInfo("9.9.9", 1, True), False)
    assert "9.9.9" in btn.text()
    assert btn.objectName() == "primary"


def test_przy_starcie_pyta_o_aktualizacje(ui, monkeypatch):
    app, manager, _notes, shown = ui
    monkeypatch.setattr(cu, "check_for_update", lambda *a, **k: cu.UpdateInfo("9.9.9", 1, True))
    manager.check(manual=False)
    _wait(app, lambda: shown)
    assert shown[0]._info.version == "9.9.9"


def test_pominieta_wersja_nie_pyta_przy_starcie(ui):
    _app, manager, _notes, shown = ui
    s = cu.UpdateSettings.load()
    s.skipped_version = "9.9.9"
    s.save()
    manager._on_checked(cu.UpdateInfo("9.9.9", 1, True), False)
    assert shown == []
    assert "9.9.9" in manager.button().text()      # przycisk nadal pozwala zainstalowac


def test_klik_przycisku_bez_aktualizacji_sprawdza(ui, monkeypatch):
    app, manager, notes, shown = ui
    monkeypatch.setattr(cu, "check_for_update", lambda *a, **k: None)
    manager.button().click()
    _wait(app, lambda: notes.calls)
    assert notes.calls[0]["title"] == "Masz najnowszą wersję"
    assert shown == []


def test_zapis_ustawien_zachowuje_pominieta_wersje(ui):
    from ui_qt.update_ui import UpdateSettingsDialog
    s = cu.UpdateSettings.load()
    s.skipped_version = "1.2.3"
    s.save()
    dlg = UpdateSettingsDialog()
    dlg._save()
    assert cu.UpdateSettings.load().skipped_version == "1.2.3"
