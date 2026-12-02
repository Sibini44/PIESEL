"""Aktualizacja kodu z repo: instalacja z archiwum i wybor kodu przy starcie."""
from __future__ import annotations

import json
import sys
import zipfile

import pytest

import piesel_bootstrap as boot
from mini_erp import code_update as cu


def _zipball(path, version="9.9.9", runtime=1, extra=None):
    """Archiwum w formacie GitHub zipball (jeden folder glowny)."""
    top = "Sibini44-PIESEL-abc123/"
    files = {
        "mini_erp/__init__.py": "",
        "mini_erp/_version.py": f'__version__ = "{version}"\n__runtime__ = {runtime}\n',
        "ui_qt/__init__.py": "",
        "assets/assistant/README.txt": "x",
        "README.md": "nie powinno sie wypakowac",
        "data/mini_erp.sqlite3": "nie powinno sie wypakowac",
    }
    files.update(extra or {})
    with zipfile.ZipFile(path, "w") as zf:
        for name, body in files.items():
            zf.writestr(top + name, body)
    return path


@pytest.fixture()
def data(tmp_path, monkeypatch):
    monkeypatch.setenv("PIESEL_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setattr(boot, "BUNDLED_RUNTIME", 1)
    monkeypatch.setattr(boot, "BUNDLED_VERSION", "1.0.0")
    monkeypatch.setattr(boot, "ACTIVE_UPDATE", None)
    return tmp_path / "data"


def test_instalacja_wypakowuje_tylko_kod(data, tmp_path):
    final = cu.install_from_zip(_zipball(tmp_path / "z.zip"), expected_version="9.9.9")
    assert final == data / "code_updates" / "9.9.9"
    assert (final / "mini_erp" / "_version.py").exists()
    assert (final / "assets" / "assistant" / "README.txt").exists()
    assert not (final / "README.md").exists()
    assert not (final / "data").exists()
    current = json.loads((data / "code_updates" / "current.json").read_text())
    assert current == {"version": "9.9.9", "runtime": 1, "dir": "9.9.9"}


def test_blad_skladni_blokuje_instalacje(data, tmp_path):
    z = _zipball(tmp_path / "z.zip", extra={"ui_qt/zepsuty.py": "def x(:\n"})
    with pytest.raises(cu.UpdateError, match="zepsuty.py"):
        cu.install_from_zip(z)
    assert not (data / "code_updates" / "current.json").exists()
    assert not (data / "code_updates" / "9.9.9").exists()


def test_nowszy_runtime_wymaga_nowego_exe(data, tmp_path):
    with pytest.raises(cu.UpdateError, match="exe"):
        cu.install_from_zip(_zipball(tmp_path / "z.zip", runtime=2))


def test_inna_wersja_niz_oczekiwana(data, tmp_path):
    with pytest.raises(cu.UpdateError):
        cu.install_from_zip(_zipball(tmp_path / "z.zip", version="9.9.8"), expected_version="9.9.9")


def test_check_for_update(monkeypatch, data):
    monkeypatch.setattr(cu, "running_version", lambda: "1.0.1")
    monkeypatch.setattr(cu, "fetch_remote_version", lambda s: ("1.0.1", 1))
    assert cu.check_for_update(cu.UpdateSettings()) is None
    monkeypatch.setattr(cu, "fetch_remote_version", lambda s: ("1.0.10", 1))
    info = cu.check_for_update(cu.UpdateSettings())
    assert info.version == "1.0.10" and info.compatible
    monkeypatch.setattr(cu, "fetch_remote_version", lambda s: ("1.1.0", 2))
    assert cu.check_for_update(cu.UpdateSettings()).compatible is False


def test_ustawienia_zapis_odczyt(data):
    cu.UpdateSettings(repo="a/b", branch="dev", token="t", auto_check=False).save()
    s = cu.UpdateSettings.load()
    assert (s.repo, s.branch, s.token, s.auto_check) == ("a/b", "dev", "t", False)


# --- piesel_bootstrap: wybor kodu przy starcie ------------------------------

@pytest.fixture()
def frozen(monkeypatch, data):
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "path", list(sys.path))
    return data


def test_start_z_aktualizacja(frozen, tmp_path):
    cu.install_from_zip(_zipball(tmp_path / "z.zip"))
    assert boot.activate_update([]) == "9.9.9"
    assert sys.path[0].endswith("9.9.9")
    assert (frozen / "code_updates" / "starting.flag").exists()
    boot.mark_started_ok()
    assert not (frozen / "code_updates" / "starting.flag").exists()


def test_flaga_bez_aktualizacji(frozen, tmp_path):
    cu.install_from_zip(_zipball(tmp_path / "z.zip"))
    assert boot.activate_update([boot.NO_UPDATES_FLAG]) is None


def test_crash_przy_starcie_wraca_do_wbudowanej(frozen, tmp_path):
    cu.install_from_zip(_zipball(tmp_path / "z.zip"))
    assert boot.activate_update([]) == "9.9.9"
    # program nie doszedl do mark_started_ok() - nastepny start:
    boot.ACTIVE_UPDATE = None
    assert boot.activate_update([]) is None
    assert "9.9.9" in boot.failed_versions()
    assert not (frozen / "code_updates" / "current.json").exists()


def test_nowszy_exe_ignoruje_stara_aktualizacje(frozen, tmp_path, monkeypatch):
    cu.install_from_zip(_zipball(tmp_path / "z.zip", version="1.0.5"))
    monkeypatch.setattr(boot, "BUNDLED_VERSION", "1.1.0")
    assert boot.activate_update([]) is None


def test_fallback_czysci_moduly(frozen, tmp_path, monkeypatch):
    cu.install_from_zip(_zipball(tmp_path / "z.zip"))
    boot.activate_update([])
    monkeypatch.setitem(sys.modules, "mini_erp.fake_test_mod", object())
    boot.fallback_to_bundled("test")
    assert "mini_erp.fake_test_mod" not in sys.modules
    assert not any("code_updates" in p for p in sys.path)
    assert boot.ACTIVE_UPDATE is None


def test_version_tuple():
    assert boot.version_tuple("1.0.10") > boot.version_tuple("1.0.9")
    assert boot.version_tuple("2.0") > boot.version_tuple("1.9.9")
