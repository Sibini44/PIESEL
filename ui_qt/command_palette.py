from __future__ import annotations

import unicodedata
from dataclasses import dataclass
from typing import Callable, Sequence

from PySide6.QtCore import QEvent, QTimer, Qt
from PySide6.QtWidgets import QDialog, QLabel, QLineEdit, QListWidget, QListWidgetItem, QVBoxLayout


def _fold(text: str) -> str:
    """Male litery bez polskich znakow - 'sprzedaz' znajduje 'Sprzedaż'."""
    text = text.lower().replace("ł", "l")
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in decomposed if not unicodedata.combining(ch))


@dataclass(frozen=True)
class PaletteCommand:
    title: str
    callback: Callable[[], None]
    group: str = ""        # np. "Przejdź" / "Akcja" - pokazywane obok tytulu
    shortcut: str = ""     # tylko informacyjnie, np. "Ctrl+N"
    keywords: str = ""     # dodatkowe slowa do wyszukiwania
    key: str = ""          # stabilny identyfikator do listy „ostatnio używane” (np. "tab:Magazyn")


class CommandPalette(QDialog):
    """Szybkie wyszukiwanie modulow i akcji (Ctrl+Shift+P).

    Strzalki gora/dol - wybor, Enter - uruchom, Esc lub klik poza oknem - zamknij.
    Callback jest wolany dopiero po zamknieciu popupu (QTimer), zeby dialogi
    otwierane przez akcje (np. 'Nowa sprzedaz') nie walczyly o fokus z paleta.
    """

    WIDTH = 560

    def __init__(self, commands: Sequence[PaletteCommand], parent=None,
                 provider: Callable[[str], Sequence[PaletteCommand]] | None = None,
                 recents: Sequence[str] = ()) -> None:
        super().__init__(parent, Qt.Popup | Qt.FramelessWindowHint)
        self.setObjectName("palette")
        self._commands = list(commands)
        self._provider = provider            # wyszukiwanie rekordow (klienci, pozycje, faktury...) po wpisaniu 2+ znakow
        self._recents = list(recents)
        self._shown: list[PaletteCommand] = []
        self._haystacks = [_fold(f"{c.title} {c.group} {c.keywords}") for c in self._commands]

        lay = QVBoxLayout(self)
        lay.setContentsMargins(12, 12, 12, 12)
        lay.setSpacing(8)

        self._edit = QLineEdit()
        self._edit.setPlaceholderText("Wpisz nazwę modułu lub akcji…")
        self._edit.setClearButtonEnabled(True)
        self._edit.textChanged.connect(self._refilter)
        self._edit.installEventFilter(self)
        lay.addWidget(self._edit)

        self._list = QListWidget()
        self._list.setObjectName("paletteList")
        self._list.setFocusPolicy(Qt.NoFocus)
        self._list.setMinimumHeight(300)
        self._list.itemClicked.connect(lambda _item: self._run_current())
        lay.addWidget(self._list)

        self._empty = QLabel("Brak wyników")
        self._empty.setObjectName("subtitle")
        self._empty.setAlignment(Qt.AlignCenter)
        self._empty.hide()
        lay.addWidget(self._empty)

        self.setFixedWidth(self.WIDTH)
        self._refilter("")

    # ------------------------------------------------------------------

    def show_centered(self) -> None:
        parent = self.parentWidget()
        if parent is not None:
            geo = parent.frameGeometry()
            self.move(geo.center().x() - self.WIDTH // 2, geo.top() + 90)
        self.show()
        self._edit.setFocus()

    def eventFilter(self, obj, event) -> bool:
        if obj is self._edit and event.type() == QEvent.KeyPress:
            key = event.key()
            if key in (Qt.Key_Down, Qt.Key_Up):
                self._move(1 if key == Qt.Key_Down else -1)
                return True
            if key in (Qt.Key_Return, Qt.Key_Enter):
                self._run_current()
                return True
            if key == Qt.Key_Escape:
                self.close()
                return True
        return super().eventFilter(obj, event)

    # ------------------------------------------------------------------

    def _refilter(self, text: str) -> None:
        tokens = _fold(text).split()
        matches = [
            i for i, hay in enumerate(self._haystacks)
            if all(tok in hay for tok in tokens)
        ]
        if tokens:
            # Tytuly zaczynajace sie od wpisanej frazy ida wyzej (sort jest stabilny).
            matches.sort(key=lambda i: 0 if _fold(self._commands[i].title).startswith(tokens[0]) else 1)
        shown: list[tuple[PaletteCommand, str]] = [(self._commands[i], "") for i in matches]
        if not tokens and self._recents:
            by_key = {c.key: c for c in self._commands if c.key}
            recent_cmds = [by_key[k] for k in self._recents if k in by_key]
            rest = [(c, "") for c in self._commands if c not in recent_cmds]
            shown = [(c, "ostatnio") for c in recent_cmds] + rest
        if self._provider is not None and len(text.strip()) >= 2:
            try:
                shown += [(c, "") for c in list(self._provider(text.strip()))[:15]]
            except Exception:       # wyszukiwanie rekordow nie moze zepsuc palety
                pass

        self._shown = [c for c, _ in shown]
        self._list.clear()
        for i, (cmd, tag) in enumerate(shown):
            label = cmd.title
            group = "★ ostatnio" if tag else cmd.group
            if group:
                label += f"      ·  {group}"
            if cmd.shortcut:
                label += f"      [{cmd.shortcut}]"
            item = QListWidgetItem(label)
            item.setData(Qt.UserRole, i)
            self._list.addItem(item)
        if self._list.count():
            self._list.setCurrentRow(0)
        self._list.setVisible(bool(shown))
        self._empty.setVisible(not shown)

    def _move(self, step: int) -> None:
        count = self._list.count()
        if not count:
            return
        row = (self._list.currentRow() + step) % count
        self._list.setCurrentRow(row)

    def _run_current(self) -> None:
        item = self._list.currentItem()
        if item is None:
            return
        cmd = self._shown[item.data(Qt.UserRole)]
        self.close()
        QTimer.singleShot(0, cmd.callback)
