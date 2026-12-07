from __future__ import annotations

import json
import sqlite3
from datetime import datetime
from pathlib import Path

from mini_erp.database import DATABASE_PATH
from mini_erp.paths import get_app_dir

# Ustawienia i domyslny folder kopii zapasowych — rowniez w trybie przenosnym
# (obok pliku .exe), zeby caly folder z aplikacja byl samowystarczalny.
SETTINGS_PATH = get_app_dir() / "settings.json"
DEFAULT_BACKUP_DIR = get_app_dir() / "backups"


class BackupService:
    """Tworzy kopie zapasowe bazy SQLite i przechowuje ustawienia
    (sciezka zapisu, auto-kopia, logo) w data/settings.json obok programu."""

    def __init__(self) -> None:
        self._settings: dict = self._load_settings()

    # ------------------------------------------------------------------
    # Ustawienia
    # ------------------------------------------------------------------

    def get_backup_dir(self) -> Path:
        raw = self._settings.get("backup_dir", "")
        return Path(raw) if raw else DEFAULT_BACKUP_DIR

    def set_backup_dir(self, path: Path) -> None:
        self._settings["backup_dir"] = str(path)
        self._save_settings()

    def get_auto_backup(self) -> bool:
        return bool(self._settings.get("auto_backup", False))

    def set_auto_backup(self, enabled: bool) -> None:
        self._settings["auto_backup"] = enabled
        self._save_settings()

    # ------------------------------------------------------------------
    # Tworzenie kopii
    # ------------------------------------------------------------------

    def create_backup(self, target_dir: Path | None = None) -> Path:
        """Tworzy kopie zapasowa bazy do wskazanego katalogu (lub domyslnego).
        Nazwa pliku zawiera date i czas: mini_erp_backup_2026-06-25_14-30-00.sqlite3
        Zwraca sciezke do utworzonego pliku."""
        backup_dir = target_dir or self.get_backup_dir()
        backup_dir.mkdir(parents=True, exist_ok=True)

        timestamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
        backup_path = backup_dir / f"mini_erp_backup_{timestamp}.sqlite3"

        # SQLite connection.backup() to atomowa kopia — bezpieczna nawet
        # gdy aplikacja jest uruchomiona i aktywnie zapisuje dane.
        src = sqlite3.connect(DATABASE_PATH)
        dst = sqlite3.connect(backup_path)
        try:
            src.backup(dst)
        finally:
            dst.close()
            src.close()

        return backup_path

    def list_backups(self) -> list[Path]:
        """Zwraca liste istniejacych kopii zapasowych posortowana od najnowszej."""
        backup_dir = self.get_backup_dir()
        if not backup_dir.exists():
            return []
        files = sorted(
            backup_dir.glob("mini_erp_backup_*.sqlite3"),
            reverse=True,
        )
        return files

    def delete_backup(self, backup_path: Path) -> None:
        if backup_path.exists():
            backup_path.unlink()

    # ------------------------------------------------------------------
    # Zapis/odczyt ustawien
    # ------------------------------------------------------------------

    def get_logo_path(self) -> str:
        return self._settings.get("logo_path", "")

    def set_logo_path(self, path: str) -> None:
        self._settings["logo_path"] = path
        self._save_settings()

    def _load_settings(self) -> dict:
        if not SETTINGS_PATH.exists():
            return {}
        try:
            return json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return {}

    def _save_settings(self) -> None:
        SETTINGS_PATH.parent.mkdir(parents=True, exist_ok=True)
        SETTINGS_PATH.write_text(
            json.dumps(self._settings, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
