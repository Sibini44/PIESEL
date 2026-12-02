from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Optional

from mini_erp._version import __version__


def _parse_version(v: str) -> tuple:
    """'1.4.2' -> (1, 4, 2). Rzuca ValueError jesli format jest inny niz
    liczby oddzielone kropkami - wtedy check_for_update spada na proste
    porownanie stringow (dziala dopoki numeracja jest konsekwentna)."""
    parts = v.strip().split(".")
    return tuple(int(p) for p in parts)


def check_for_update(version_url: str, timeout: float = 5.0) -> Optional[dict]:
    """Pobiera JSON spod version_url (patrz format ponizej) i zwraca jego
    zawartosc TYLKO jesli wersja tam jest nowsza niz __version__ z tego
    builda. W kazdym innym przypadku (brak neta, zly JSON, ta sama wersja)
    zwraca None - cicho, bez wyjatku, zeby brak polaczenia nie przeszkadzal
    w normalnym starcie appki.

    Oczekiwany format version.json:
        {
            "version": "1.4.2",
            "download_url": "https://.../PIESEL-1.4.2.zip",
            "changelog": "- naprawiono X\\n- dodano Y"
        }
    """
    try:
        with urllib.request.urlopen(version_url, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as exc:
        print(f"[auto-update] nie udalo sie sprawdzic aktualizacji: {exc}")
        return None

    remote_version = str(data.get("version", ""))
    if not remote_version:
        return None

    try:
        is_newer = _parse_version(remote_version) > _parse_version(__version__)
    except ValueError:
        is_newer = remote_version != __version__

    return data if is_newer else None


def download_update(url: str, on_progress: Optional[Callable[[int, int], None]] = None) -> Optional[Path]:
    """Pobiera archiwum .zip aktualizacji do pliku tymczasowego, zwraca jego
    sciezke (albo None przy bledzie). on_progress(downloaded, total) jest
    wolane w trakcie pobierania - total moze byc 0, jesli serwer nie poda
    Content-Length (np. GitHub Releases czasem tego nie robi)."""
    try:
        with urllib.request.urlopen(url, timeout=20) as resp:
            total = int(resp.headers.get("Content-Length", 0) or 0)
            downloaded = 0
            fd, tmp_path = tempfile.mkstemp(suffix=".zip", prefix="piesel_update_")
            with os.fdopen(fd, "wb") as f:
                while True:
                    chunk = resp.read(65536)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if on_progress:
                        on_progress(downloaded, total)
            return Path(tmp_path)
    except Exception as exc:
        print(f"[auto-update] blad pobierania: {exc}")
        return None


def extract_update(zip_path: Path, target_dir: Path) -> bool:
    """Rozpakowuje pobrane archiwum do target_dir/_update_staging - NIE
    nadpisuje bezposrednio uruchomionych plikow appki (Windows blokuje
    nadpisanie wlasnego dzialajacego .exe). Faktyczna podmiana plikow
    dzieje sie w restart_into_update(), po zamknieciu appki."""
    try:
        staging = target_dir / "_update_staging"
        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True)
        with zipfile.ZipFile(zip_path, "r") as zf:
            zf.extractall(staging)
        return True
    except Exception as exc:
        print(f"[auto-update] blad rozpakowywania: {exc}")
        return False
    finally:
        try:
            zip_path.unlink(missing_ok=True)
        except OSError:
            pass


def restart_into_update() -> None:
    """Zamyka biezaca appke i odpala SAMA SIEBIE ponownie w specjalnym
    trybie --apply-update (patrz maybe_run_as_updater() ponizej) - zero
    plikow .bat, zero dodatkowego binarium. Nowy proces (ten sam .exe,
    ale z inna flaga) czeka az stara wersja zwolni swoje pliki (Windows
    blokuje nadpisanie wlasnego uruchomionego .exe, wiec musi to zrobic
    ktos inny, po tym jak stary proces sie zakonczy), podmienia je i
    odpala wlasciwa nowa wersje appki."""
    target_dir = Path(sys.executable).parent
    staging = target_dir / "_update_staging"
    if not staging.exists():
        print("[auto-update] brak folderu _update_staging - nie ma czego podmieniac")
        return

    subprocess.Popen(
        [sys.executable, "--apply-update", str(staging), str(target_dir)],
        creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
        close_fds=True,
    )
    sys.exit(0)  # appka musi sie zamknac, zeby druga instancja mogla podmienic pliki


def maybe_run_as_updater() -> None:
    """Wolaj to jako PIERWSZA linia w app_qt.py, przed jakimkolwiek kodem
    PySide6/QApplication. Jesli appka zostala odpalona z flaga
    --apply-update (patrz restart_into_update() powyzej), to NIE jest
    normalne uruchomienie appki przez uzytkownika - to jest "tryb
    aktualizatora": czeka az stara wersja zwolni pliki, podmienia je,
    odpala nowa wersje i konczy sam siebie, bez pokazania jakiegokolwiek
    okna appki. Jesli flagi nie ma - funkcja natychmiast wraca i
    app_qt.py leci dalej normalnie, jak zawsze."""
    if "--apply-update" not in sys.argv:
        return

    idx = sys.argv.index("--apply-update")
    try:
        staging_dir = Path(sys.argv[idx + 1])
        target_dir = Path(sys.argv[idx + 2])
    except IndexError:
        sys.exit(1)

    _apply_staged_update(staging_dir, target_dir)
    sys.exit(0)


def _apply_staged_update(staging_dir: Path, target_dir: Path, timeout: float = 20.0) -> None:
    """Kopiuje pliki ze staging_dir do target_dir, nadpisujac stare wersje.
    Stara instancja appki moze jeszcze przez ulamek sekundy trzymac swoje
    pliki zablokowane tuz po sys.exit() - wiec probujemy w petli z krotkim
    oczekiwaniem, zamiast pilnowac konkretnego PID przez tasklist (jak
    robil to poprzedni .bat). Prostsze i rownie niezawodne."""
    import shutil
    import time

    deadline = time.monotonic() + timeout
    last_error: Exception | None = None
    while time.monotonic() < deadline:
        try:
            for item in staging_dir.iterdir():
                dest = target_dir / item.name
                if item.is_dir():
                    shutil.copytree(item, dest, dirs_exist_ok=True)
                else:
                    shutil.copy2(item, dest)
            break
        except (PermissionError, OSError) as exc:
            last_error = exc
            time.sleep(0.5)
    else:
        print(f"[auto-update] nie udalo sie podmienic plikow w {timeout}s: {last_error}")
        return

    shutil.rmtree(staging_dir, ignore_errors=True)

    # sys.executable to sciezka do TEGO .exe - plik pod ta sciezka wlasnie
    # zostal nadpisany nowa wersja powyzej, wiec odpalenie go teraz uruchomi
    # nowa wersje appki (mimo ze BIEZACY proces wciaz dziala na starym
    # kodzie zaladowanym do pamieci - to bez znaczenia, bo zaraz sam sie
    # konczy przez sys.exit() w maybe_run_as_updater()).
    try:
        subprocess.Popen([sys.executable], close_fds=True)
    except OSError as exc:
        print(f"[auto-update] nie udalo sie odpalic nowej wersji: {exc}")
