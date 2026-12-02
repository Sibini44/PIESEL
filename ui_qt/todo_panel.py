"""Panel „Co dziś do zrobienia” na Dashboardzie: lista spraw wymagających uwagi,
każda klikalna i prowadząca od razu do odpowiednio przefiltrowanej listy."""
from __future__ import annotations

from typing import Callable, Sequence

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QVBoxLayout, QWidget

_QSS = """
QFrame#todoPanel { border:1px solid palette(mid); border-radius:10px; }
QPushButton#todoRow { text-align:left; border:none; border-radius:8px; padding:7px 10px; background:transparent; }
QPushButton#todoRow:hover { background: palette(midlight); }
"""


class TodoPanel(QFrame):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("todoPanel")
        self.setStyleSheet(_QSS)
        self._lay = QVBoxLayout(self)
        self._lay.setContentsMargins(12, 10, 12, 10)
        self._lay.setSpacing(2)
        title = QLabel("Co dziś do zrobienia")
        title.setStyleSheet("font-size:15px;font-weight:700;")
        self._lay.addWidget(title)
        self._rows = QWidget()
        self._rows_lay = QVBoxLayout(self._rows)
        self._rows_lay.setContentsMargins(0, 0, 0, 0)
        self._rows_lay.setSpacing(0)
        self._lay.addWidget(self._rows)

    def set_items(self, items: Sequence[tuple[str, str, str, Callable]]) -> None:
        """items: (ikona, tytuł, szczegół, akcja)."""
        while self._rows_lay.count():
            w = self._rows_lay.takeAt(0).widget()
            if w is not None:
                w.setParent(None)
                w.deleteLater()
        if not items:
            ok = QLabel("✅  Wszystko w porządku — nic nie wymaga dziś uwagi.")
            ok.setObjectName("subtitle")
            ok.setContentsMargins(4, 6, 4, 4)
            self._rows_lay.addWidget(ok)
            return
        for icon, title, detail, action in items:
            btn = QPushButton(f"{icon}  {title}" + (f"   —   {detail}" if detail else ""))
            btn.setObjectName("todoRow")
            btn.setCursor(Qt.PointingHandCursor)
            btn.clicked.connect(lambda _=False, a=action: a())
            self._rows_lay.addWidget(btn)
