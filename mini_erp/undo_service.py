from __future__ import annotations

import atexit
import os
import shutil
import sqlite3
import tempfile
from dataclasses import dataclass

from . import database


def _signature() -> tuple:
    """Odcisk stanu bazy: licznik zmian z naglowka pliku SQLite + czas modyfikacji.
    Zmienia sie przy kazdym zapisie, wiec pozwala wykryc, czy po usunieciu zrobiono cokolwiek innego."""
    path = database.DATABASE_PATH
    try:
        with open(path, "rb") as fh:
            header = fh.read(100)
        counter = int.from_bytes(header[24:28], "big")
        return (counter, os.stat(path).st_mtime_ns)
    except OSError:
        return (0, 0)


@dataclass
class Snapshot:
    path: str
    label: str
    signature_after: tuple | None = None


class UndoService:
    """Cofanie ostatniej operacji usuwania przez migawke calej bazy (API backup SQLite).

    take() robi kopie przed operacja; commit() zapamietuje odcisk bazy PO operacji. restore() przywraca
    kopie tylko wtedy, gdy od tamtej chwili nic innego nie zmieniło bazy - dzieki temu cofniecie nigdy
    nie nadpisze pozniejszych zmian."""

    def __init__(self) -> None:
        self._dir = tempfile.mkdtemp(prefix="piesel_undo_")
        self._last: Snapshot | None = None
        self._counter = 0
        atexit.register(self.cleanup)

    def take(self, label: str = "") -> Snapshot:
        """Kopia bazy sprzed operacji. Poprzednia migawka zostaje, dopoki nowa nie zostanie zatwierdzona (commit)."""
        self._counter += 1
        path = os.path.join(self._dir, f"undo_{self._counter}.sqlite3")
        src = database.connect()
        try:
            dst = sqlite3.connect(path)
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        return Snapshot(path, label)

    def changed_since(self, snapshot: Snapshot, before: tuple) -> bool:
        return _signature() != before

    def commit(self, snapshot: Snapshot) -> None:
        """Operacja sie powiodla: ta migawka zastepuje poprzednia."""
        old = self._last
        snapshot.signature_after = _signature()
        self._last = snapshot
        if old is not None and old.path != snapshot.path:
            self._remove(old.path)

    def abandon(self, snapshot: Snapshot) -> None:
        """Nic sie nie zmienilo (np. anulowano okno potwierdzenia) - migawka niepotrzebna."""
        self._remove(snapshot.path)

    @staticmethod
    def _remove(path: str) -> None:
        try:
            os.remove(path)
        except OSError:
            pass

    @property
    def last(self) -> Snapshot | None:
        return self._last

    def can_restore(self) -> bool:
        return (self._last is not None and self._last.signature_after == _signature()
                and os.path.exists(self._last.path))

    def restore(self) -> bool:
        if not self.can_restore():
            return False
        snap = self._last
        src = sqlite3.connect(snap.path)
        try:
            dst = database.connect()
            try:
                src.backup(dst)
            finally:
                dst.close()
        finally:
            src.close()
        self.discard()
        return True

    def discard(self) -> None:
        if self._last is not None:
            self._remove(self._last.path)
        self._last = None

    def cleanup(self) -> None:
        shutil.rmtree(self._dir, ignore_errors=True)


def current_signature() -> tuple:
    return _signature()
