"""Loader programu PIESEL - jedyny kod, ktory NIGDY nie jest aktualizowany z repo.

Jak dzialaja aktualizacje bez budowania nowego .exe:

- .exe (PyInstaller) zawiera Pythona, PySide6 i "wbudowana" kopie kodu
  (mini_erp/, ui_qt/, assets/) z chwili budowania.
- Program pobiera nowszy kod z GitHuba do data/code_updates/<wersja>/
  (patrz mini_erp/code_update.py) i zapisuje wybor w current.json.
- Przy starcie ten modul dopisuje ten folder na poczatek sys.path, wiec
  Python laduje mini_erp/ui_qt z aktualizacji zamiast z wnetrza .exe.

Zabezpieczenia:
- aktualizacja starsza/rowna wersji wbudowanej jest ignorowana (np. po
  zainstalowaniu nowszego .exe),
- aktualizacja wymagajaca nowszego "srodowiska" (__runtime__) jest ignorowana,
- jesli program z aktualizacja nie wystartuje (blad importu albo crash przed
  pokazaniem okna), przy nastepnym starcie wracamy do wersji wbudowanej,
- uruchomienie z flaga --bez-aktualizacji zawsze startuje wersje wbudowana.

Tryb deweloperski (python app_qt.py) nie uzywa aktualizacji - tam jest git.
"""
from __future__ import annotations

import json
import logging
import logging.handlers
import re
import sys
from pathlib import Path

NO_UPDATES_FLAG = "--bez-aktualizacji"
log = logging.getLogger("piesel.bootstrap")

# Wersja kodu faktycznie uruchomionego z aktualizacji (None = wbudowany).
ACTIVE_UPDATE: str | None = None


def is_frozen() -> bool:
    return bool(getattr(sys, "frozen", False))


def app_base_dir() -> Path:
    """Folder z PIESEL.exe albo z app_qt.py (dane leza w jego podfolderze data/)."""
    if is_frozen():
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def data_dir() -> Path:
    import os
    override = os.environ.get("PIESEL_DATA_DIR")
    d = Path(override) if override else app_base_dir() / "data"
    d.mkdir(parents=True, exist_ok=True)
    return d


def updates_dir() -> Path:
    return data_dir() / "code_updates"


def bundled_code_dir() -> Path:
    """Gdzie lezy wbudowany kod (w .exe: folder _internal)."""
    if is_frozen():
        return Path(getattr(sys, "_MEIPASS", app_base_dir()))
    return Path(__file__).resolve().parent


def parse_version_file(text: str) -> tuple[str, int]:
    """Z tresci _version.py wyciaga (__version__, __runtime__)."""
    m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", text)
    r = re.search(r"__runtime__\s*=\s*(\d+)", text)
    return (m.group(1) if m else "0"), (int(r.group(1)) if r else 1)


def version_tuple(v: str) -> tuple[int, ...]:
    out = []
    for part in v.strip().split("."):
        digits = re.match(r"\d+", part)
        out.append(int(digits.group(0)) if digits else 0)
    return tuple(out)


def _read_bundled() -> tuple[str, int]:
    try:
        return parse_version_file((bundled_code_dir() / "mini_erp" / "_version.py").read_text(encoding="utf-8"))
    except OSError:
        return "0", 1


BUNDLED_VERSION, BUNDLED_RUNTIME = _read_bundled()


# ---------------------------------------------------------------------------
# Logi - w .exe nie ma konsoli, wiec wszystko idzie do data/logs/piesel.log
# ---------------------------------------------------------------------------

def setup_logging() -> None:
    logs = data_dir() / "logs"
    logs.mkdir(parents=True, exist_ok=True)
    handler = logging.handlers.RotatingFileHandler(logs / "piesel.log", maxBytes=1_000_000,
                                                   backupCount=3, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    root.addHandler(handler)
    if not is_frozen():
        root.addHandler(logging.StreamHandler())

    def _excepthook(exc_type, exc, tb):
        logging.getLogger("piesel").critical("Nieobsluzony wyjatek", exc_info=(exc_type, exc, tb))
        sys.__excepthook__(exc_type, exc, tb)

    sys.excepthook = _excepthook


# ---------------------------------------------------------------------------
# Wybor kodu do uruchomienia
# ---------------------------------------------------------------------------

def _current_file() -> Path:
    return updates_dir() / "current.json"


def _marker_file() -> Path:
    return updates_dir() / "starting.flag"


def _failed_file() -> Path:
    return updates_dir() / "failed.json"


def failed_versions() -> list[str]:
    try:
        return list(json.loads(_failed_file().read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return []


def _mark_failed(version: str) -> None:
    failed = failed_versions()
    if version not in failed:
        failed.append(version)
    updates_dir().mkdir(parents=True, exist_ok=True)
    _failed_file().write_text(json.dumps(failed), encoding="utf-8")


def disable_update(reason: str) -> None:
    """Wylacza biezaca aktualizacje - nastepny start uzyje kodu wbudowanego."""
    cur = _current_file()
    try:
        info = json.loads(cur.read_text(encoding="utf-8"))
        _mark_failed(str(info.get("version", "")))
    except (OSError, ValueError):
        pass
    cur.unlink(missing_ok=True)
    _marker_file().unlink(missing_ok=True)
    log.warning("Aktualizacja kodu wylaczona: %s", reason)


def activate_update(argv: list[str] | None = None) -> str | None:
    """Wolane w app_qt.py ZANIM cokolwiek zaimportuje mini_erp/ui_qt."""
    global ACTIVE_UPDATE
    argv = sys.argv if argv is None else argv
    if not is_frozen() or NO_UPDATES_FLAG in argv:
        return None
    cur = _current_file()
    if not cur.exists():
        return None
    if _marker_file().exists():
        disable_update("poprzednie uruchomienie z ta aktualizacja nie doszlo do pokazania okna")
        return None
    try:
        info = json.loads(cur.read_text(encoding="utf-8"))
        version = str(info["version"])
        runtime = int(info.get("runtime", 1))
        code = updates_dir() / str(info["dir"])
    except (OSError, ValueError, KeyError) as exc:
        disable_update(f"uszkodzony current.json ({exc})")
        return None
    if version_tuple(version) <= version_tuple(BUNDLED_VERSION):
        cur.unlink(missing_ok=True)      # .exe jest juz nowszy - aktualizacja niepotrzebna
        log.info("Pomijam aktualizacje %s - wbudowana wersja %s jest nowsza", version, BUNDLED_VERSION)
        return None
    if runtime > BUNDLED_RUNTIME or not (code / "mini_erp" / "__init__.py").exists():
        disable_update(f"aktualizacja {version} niekompatybilna lub niekompletna")
        return None
    sys.path.insert(0, str(code))
    _marker_file().write_text(version, encoding="utf-8")
    ACTIVE_UPDATE = version
    log.info("Uruchamiam kod z aktualizacji %s (wbudowany: %s)", version, BUNDLED_VERSION)
    return version


def fallback_to_bundled(reason: str) -> None:
    """Start z aktualizacja sie nie udal - usun ja z sys.path i zapomnij
    zaladowane moduly, zeby ponowny import wzial kod wbudowany."""
    global ACTIVE_UPDATE
    if ACTIVE_UPDATE is None:
        return
    code_root = str(updates_dir())
    sys.path[:] = [p for p in sys.path if not str(p).startswith(code_root)]
    for name in list(sys.modules):
        if name in ("mini_erp", "ui_qt") or name.startswith(("mini_erp.", "ui_qt.")):
            del sys.modules[name]
    disable_update(reason)
    ACTIVE_UPDATE = None


def mark_started_ok() -> None:
    """Okno programu sie pokazalo - aktualizacja dziala, zdejmij znacznik startu."""
    _marker_file().unlink(missing_ok=True)
