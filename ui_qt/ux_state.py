from __future__ import annotations

import json

from PySide6.QtCore import QSettings

_SETTINGS = ("PIESEL", "ux_state")
MAX_RECENTS = 8


def _settings() -> QSettings:
    return QSettings(*_SETTINGS)


def load_recents() -> list[str]:
    try:
        data = json.loads(str(_settings().value("recents", "[]")))
        return [str(x) for x in data][:MAX_RECENTS]
    except (ValueError, TypeError):
        return []


def push_recent(key: str) -> None:
    """key: 'tab:Nazwa' albo 'act:Nazwa akcji' - najnowsze na poczatku, bez duplikatow."""
    items = [k for k in load_recents() if k != key]
    items.insert(0, key)
    _settings().setValue("recents", json.dumps(items[:MAX_RECENTS]))


def remember(key: str, value) -> None:
    """Zapamietuje ostatni wybor uzytkownika (np. magazyn zrodlowy, powod RW)."""
    _settings().setValue(f"last/{key}", json.dumps(value))


def recall(key: str, default=None):
    raw = _settings().value(f"last/{key}", None)
    if raw is None:
        return default
    try:
        return json.loads(str(raw))
    except (ValueError, TypeError):
        return default
