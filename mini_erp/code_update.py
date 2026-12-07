"""Aktualizacja KODU programu prosto z repozytorium GitHub (bez nowego .exe).

Zrodlem aktualizacji sa WYDANIA, czyli tagi vX.Y.Z w repozytorium - a nie biezacy
stan galezi main. Zwykly commit/push nic nie zmienia u uzytkownikow; dopiero tag.

Przeplyw:
1. check_for_update() szuka najwyzszego tagu vX.Y.Z i czyta mini_erp/_version.py
   z tego tagu (numer w pliku musi sie zgadzac z tagiem). Aktualizacja jest
   dostepna, gdy ta wersja jest wyzsza niz uruchomiona.
2. install_update() pobiera archiwum tagu (zipball), wypakowuje z niego
   tylko mini_erp/, ui_qt/ i assets/ do data/code_updates/<wersja>/,
   sprawdza skladnie wszystkich plikow .py i zapisuje current.json.
3. Po restarcie piesel_bootstrap laduje kod z tego folderu.

Jak wydac aktualizacje: aktualizacja.bat (testy, numer wersji, commit, tag vX.Y.Z,
push). Jesli zmiana wymaga nowych bibliotek lub zmian w PIESEL.spec - podbij tez
__runtime__ i zbuduj nowy .exe (release.bat); stare .exe nie zainstaluja takiej
aktualizacji.

Repo prywatne wymaga tokenu GitHub (fine-grained, uprawnienie Contents: Read)
wpisanego w Ustawienia -> Ustawienia aktualizacji. Token jest zapisywany
lokalnie w data/update.json (nie trafia do repo), zaszyfrowany Windows DPAPI.
"""
from __future__ import annotations

import json
import logging
import re
import shutil
import sys
import tempfile
import urllib.error
import urllib.request
import zipfile
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Callable

from mini_erp._version import __runtime__, __version__
from mini_erp.paths import get_app_dir

log = logging.getLogger(__name__)

DEFAULT_REPO = "Sibini44/PIESEL"
TAG_PREFIX = "v"              # wydania: v1.0.2, v1.1.0 ...
CODE_DIRS = ("mini_erp", "ui_qt", "assets")
KEEP_OLD_UPDATES = 1          # ile poprzednich wersji kodu zostawic na dysku


class UpdateError(Exception):
    pass


# ---------------------------------------------------------------------------
# Ustawienia
# ---------------------------------------------------------------------------

@dataclass
class UpdateSettings:
    repo: str = DEFAULT_REPO
    token: str = ""
    auto_check: bool = True
    skipped_version: str = ""     # "Pomiń tę wersję" - przy starcie nie pytamy o nia ponownie

    @staticmethod
    def path() -> Path:
        return get_app_dir() / "update.json"

    @classmethod
    def load(cls) -> "UpdateSettings":
        try:
            raw = json.loads(cls.path().read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return cls()
        known = {k: raw[k] for k in asdict(cls()) if k in raw}
        known["token"] = _unprotect(str(known.get("token", "")))
        return cls(**known)

    def save(self) -> None:
        data = asdict(self)
        data["token"] = _protect(self.token.strip())
        self.path().write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


# ---------------------------------------------------------------------------
# Token na dysku - szyfrowany Windows DPAPI (tylko ten uzytkownik Windows na tym
# komputerze moze go odczytac; skopiowany update.json na innym komputerze nic nie da).
# Stare pliki z tokenem jawnym tekstem dzialaja dalej i przy zapisie sa szyfrowane.
# ---------------------------------------------------------------------------

_DPAPI_PREFIX = "dpapi:"


def _dpapi(data: bytes, protect: bool) -> bytes:
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    crypt32, kernel32 = ctypes.windll.crypt32, ctypes.windll.kernel32
    buf = ctypes.create_string_buffer(data, len(data))
    src, out = _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), _Blob()
    fn = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    # flaga 0x1 = CRYPTPROTECT_UI_FORBIDDEN (nigdy nie pokazuj okien)
    if not fn(ctypes.byref(src), None, None, None, None, 0x1, ctypes.byref(out)):
        raise OSError("DPAPI: operacja nieudana")
    try:
        return ctypes.string_at(out.pbData, out.cbData)
    finally:
        kernel32.LocalFree(out.pbData)


def _protect(token: str) -> str:
    if not token or sys.platform != "win32":
        return token
    import base64
    try:
        return _DPAPI_PREFIX + base64.b64encode(_dpapi(token.encode("utf-8"), True)).decode("ascii")
    except OSError:
        log.warning("Nie udalo sie zaszyfrowac tokenu - zapisuje bez szyfrowania")
        return token


def _unprotect(stored: str) -> str:
    if not stored.startswith(_DPAPI_PREFIX):
        return stored                       # pusty albo stary zapis jawnym tekstem
    import base64
    try:
        return _dpapi(base64.b64decode(stored[len(_DPAPI_PREFIX):]), False).decode("utf-8")
    except (OSError, ValueError, AttributeError):
        log.warning("Nie udalo sie odszyfrowac tokenu (inny komputer/uzytkownik?) - wpisz go ponownie")
        return ""


# ---------------------------------------------------------------------------
# Stan biezacego uruchomienia
# ---------------------------------------------------------------------------

def _bootstrap():
    try:
        import piesel_bootstrap
        return piesel_bootstrap
    except ImportError:          # np. testy uruchamiane bez katalogu glownego w sys.path
        return None


def updates_supported() -> bool:
    """Aktualizacje z repo dzialaja tylko w zbudowanym .exe."""
    return bool(getattr(sys, "frozen", False)) and _bootstrap() is not None


def running_version() -> str:
    return __version__


def bundled_runtime() -> int:
    boot = _bootstrap()
    return boot.BUNDLED_RUNTIME if boot else __runtime__


def active_update() -> str | None:
    boot = _bootstrap()
    return boot.ACTIVE_UPDATE if boot else None


def updates_dir() -> Path:
    return get_app_dir() / "code_updates"


def _version_tuple(v: str) -> tuple[int, ...]:
    boot = _bootstrap()
    if boot:
        return boot.version_tuple(v)
    return tuple(int(p) if p.isdigit() else 0 for p in v.split("."))


def _parse_version_file(text: str) -> tuple[str, int]:
    import re
    m = re.search(r"__version__\s*=\s*['\"]([^'\"]+)['\"]", text)
    r = re.search(r"__runtime__\s*=\s*(\d+)", text)
    return (m.group(1) if m else "0"), (int(r.group(1)) if r else 1)


# ---------------------------------------------------------------------------
# GitHub
# ---------------------------------------------------------------------------

def _request(url: str, settings: UpdateSettings, accept: str) -> urllib.request.Request:
    headers = {"Accept": accept, "User-Agent": "PIESEL-ERP-updater", "X-GitHub-Api-Version": "2022-11-28"}
    if settings.token.strip():
        headers["Authorization"] = f"Bearer {settings.token.strip()}"
    return urllib.request.Request(url, headers=headers)


def _http_error_message(exc: urllib.error.HTTPError, settings: UpdateSettings) -> str:
    if exc.code in (401, 403) and settings.token:
        return "GitHub odrzucił token - sprawdź, czy jest ważny i ma dostęp do repozytorium."
    if exc.code in (403, 429):
        return "GitHub chwilowo ogranicza liczbę zapytań - spróbuj za godzinę."
    if exc.code == 404:
        if not settings.token:
            return (f"Nie znaleziono repozytorium {settings.repo}. Jeśli jest prywatne, "
                    "wpisz token w Ustawienia → Ustawienia aktualizacji.")
        return f"Nie znaleziono repozytorium {settings.repo}."
    return f"Błąd GitHub ({exc.code})."


def _get(url: str, settings: UpdateSettings, accept: str, timeout: float) -> bytes:
    try:
        with urllib.request.urlopen(_request(url, settings, accept), timeout=timeout) as r:
            return r.read()
    except urllib.error.HTTPError as exc:
        raise UpdateError(_http_error_message(exc, settings)) from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise UpdateError("Brak połączenia z GitHubem.") from exc


_TAG_RE = re.compile(rf"^{re.escape(TAG_PREFIX)}(\d+(?:\.\d+)*)$")


def pick_latest_tag(tag_names: list[str]) -> tuple[str, str] | None:
    """Z nazw tagow wybiera najwyzsze wydanie vX.Y.Z -> (tag, wersja). Inne tagi pomija."""
    found = [(m.group(1), name) for name in tag_names if (m := _TAG_RE.match(name.strip()))]
    if not found:
        return None
    version, tag = max(found, key=lambda vt: _version_tuple(vt[0]))
    return tag, version


def fetch_latest_release(settings: UpdateSettings, timeout: float = 10.0) -> tuple[str, str, int]:
    """Najnowsze wydanie w repo: (tag, wersja, runtime). Wersja jest czytana z
    mini_erp/_version.py W TYM TAGU i musi sie zgadzac z nazwa tagu."""
    raw = _get(f"https://api.github.com/repos/{settings.repo}/git/matching-refs/tags/{TAG_PREFIX}",
               settings, "application/vnd.github+json", timeout)
    try:
        refs = json.loads(raw.decode("utf-8"))
        names = [str(r["ref"]).removeprefix("refs/tags/") for r in refs]
    except (ValueError, TypeError, KeyError) as exc:
        raise UpdateError("Nieoczekiwana odpowiedź GitHuba (lista wydań).") from exc
    latest = pick_latest_tag(names)
    if latest is None:
        raise UpdateError(f"W repozytorium nie ma jeszcze żadnego wydania (tagu {TAG_PREFIX}X.Y.Z). "
                          "Wersję wydaje się przez aktualizacja.bat.")
    tag, tag_version = latest
    text = _get(f"https://api.github.com/repos/{settings.repo}/contents/mini_erp/_version.py"
                f"?ref={urllib.request.quote(tag)}", settings, "application/vnd.github.raw", timeout)
    version, runtime = _parse_version_file(text.decode("utf-8"))
    if version != tag_version:
        raise UpdateError(f"Wydanie {tag} jest niespójne: w kodzie jest wersja {version}. "
                          "Popraw tag w repozytorium.")
    return tag, version, runtime


@dataclass
class UpdateInfo:
    version: str
    runtime: int
    compatible: bool       # False = potrzebny nowy .exe (zmienil sie __runtime__)
    tag: str = ""          # tag wydania, z ktorego pobieramy kod (domyslnie v<wersja>)

    @property
    def ref(self) -> str:
        return self.tag or f"{TAG_PREFIX}{self.version}"


def check_for_update(settings: UpdateSettings | None = None, *, include_failed: bool = False) -> UpdateInfo | None:
    """Zwraca informacje o nowszym wydaniu albo None. Rzuca UpdateError przy bledzie."""
    settings = settings or UpdateSettings.load()
    tag, version, runtime = fetch_latest_release(settings)
    if _version_tuple(version) <= _version_tuple(running_version()):
        return None
    boot = _bootstrap()
    if not include_failed and boot and version in boot.failed_versions():
        log.info("Pomijam wersje %s - wczesniej nie wystartowala", version)
        return None
    return UpdateInfo(version, runtime, runtime <= bundled_runtime(), tag)


def install_update(info: UpdateInfo, settings: UpdateSettings | None = None,
                   on_progress: Callable[[int], None] | None = None) -> Path:
    """Pobiera i instaluje kod wersji info.version. Zwraca folder z kodem."""
    settings = settings or UpdateSettings.load()
    if not info.compatible:
        raise UpdateError("Ta aktualizacja wymaga nowej wersji programu (.exe) - pobierz instalator.")
    url = f"https://api.github.com/repos/{settings.repo}/zipball/{urllib.request.quote(info.ref)}"
    with tempfile.TemporaryDirectory(prefix="piesel_upd_") as tmp:
        zip_path = Path(tmp) / "code.zip"
        try:
            with urllib.request.urlopen(_request(url, settings, "application/vnd.github+json"), timeout=60) as resp, \
                    open(zip_path, "wb") as fh:
                total = int(resp.headers.get("Content-Length") or 0)
                done = 0
                while chunk := resp.read(65536):
                    fh.write(chunk)
                    done += len(chunk)
                    if on_progress and total:
                        on_progress(int(done * 100 / total))
        except urllib.error.HTTPError as exc:
            raise UpdateError(_http_error_message(exc, settings)) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise UpdateError("Nie udało się pobrać aktualizacji.") from exc
        return install_from_zip(zip_path, expected_version=info.version)


def install_from_zip(zip_path: Path, expected_version: str | None = None) -> Path:
    """Wypakowuje kod z archiwum repo (zipball: jeden folder glowny) i aktywuje go."""
    root = updates_dir()
    root.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix="staging_", dir=root))
    try:
        with zipfile.ZipFile(zip_path) as zf:
            for member in zf.infolist():
                parts = Path(member.filename).parts
                if len(parts) < 3 or parts[1] not in CODE_DIRS or member.is_dir():
                    continue
                if "__pycache__" in parts or ".." in parts:
                    continue
                dest = staging.joinpath(*parts[1:])
                dest.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out)

        version_file = staging / "mini_erp" / "_version.py"
        if not version_file.exists() or not (staging / "ui_qt").is_dir():
            raise UpdateError("Archiwum nie zawiera kodu programu (mini_erp/ui_qt).")
        version, runtime = _parse_version_file(version_file.read_text(encoding="utf-8"))
        if expected_version and version != expected_version:
            raise UpdateError(f"W repo pojawiła się w międzyczasie wersja {version} - spróbuj jeszcze raz.")
        if runtime > bundled_runtime():
            raise UpdateError("Ta aktualizacja wymaga nowej wersji programu (.exe) - pobierz instalator.")

        for py in staging.rglob("*.py"):           # literowka w repo nie moze zepsuc startu
            try:
                compile(py.read_text(encoding="utf-8"), str(py), "exec")
            except (SyntaxError, UnicodeDecodeError) as exc:
                raise UpdateError(f"Błąd w pliku {py.relative_to(staging)}: {exc}") from exc

        final = root / version
        if final.exists():
            shutil.rmtree(final)
        staging.rename(final)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise

    (root / "current.json").write_text(
        json.dumps({"version": version, "runtime": runtime, "dir": final.name}), encoding="utf-8")
    _forget_failed(version)
    _prune_old(keep={final.name, active_update() or ""})
    log.info("Zainstalowano kod w wersji %s", version)
    return final


def _forget_failed(version: str) -> None:
    f = updates_dir() / "failed.json"
    try:
        failed = [v for v in json.loads(f.read_text(encoding="utf-8")) if v != version]
        f.write_text(json.dumps(failed), encoding="utf-8")
    except (OSError, ValueError):
        pass


def _prune_old(keep: set[str]) -> None:
    dirs = sorted((d for d in updates_dir().iterdir() if d.is_dir() and d.name not in keep),
                  key=lambda d: d.stat().st_mtime, reverse=True)
    for old in dirs[KEEP_OLD_UPDATES:]:
        shutil.rmtree(old, ignore_errors=True)


def revert_to_bundled() -> None:
    """Rezygnacja z aktualizacji - od nastepnego startu kod wbudowany w .exe."""
    (updates_dir() / "current.json").unlink(missing_ok=True)


def restart_app() -> None:
    """Uruchamia program od nowa (nowy proces) - wywolujacy zamyka biezace okno."""
    import subprocess
    args = [sys.executable] if getattr(sys, "frozen", False) else [sys.executable, sys.argv[0]]
    subprocess.Popen(args, close_fds=True)
