from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)


class TopNav(QFrame):
    """Nawigacja w poziomie: u gory marka + przyciski grup (Handel, Magazyn, Finanse...), pod nimi
    zakladki modulow wybranej grupy. Ma to samo API co SidebarNav (set_groups / set_current /
    set_brand / navigate / brandClicked / logo_label), wiec MainWindow moze przelaczac oba uklady.

    Klik w grupe otwiera ostatnio uzywany modul tej grupy (albo pierwszy). Grupa z jednym modulem
    nie pokazuje drugiego wiersza."""

    navigate = Signal(int)
    brandClicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("topNav")
        self._groups: list[list[int]] = []              # indeksy modulow w kazdej grupie
        self._group_buttons: list[QPushButton] = []
        self._tab_buttons: dict[int, QPushButton] = {}
        self._last: dict[int, int] = {}                 # grupa -> ostatni modul
        self._group_of: dict[int, int] = {}
        self._group_btns = QButtonGroup(self)
        self._group_btns.setExclusive(True)
        self._tab_btns = QButtonGroup(self)
        self._tab_btns.setExclusive(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(14, 8, 14, 0)
        root.setSpacing(4)

        head = QHBoxLayout()
        head.setSpacing(10)
        self.logo_label = QLabel()
        self.logo_label.setFixedSize(34, 34)
        self.logo_label.setAlignment(Qt.AlignCenter)
        self.logo_label.hide()
        self._brand_label = QLabel("PIESEL")
        self._brand_label.setObjectName("brand")
        self._brand_label.setCursor(Qt.PointingHandCursor)
        self._brand_label.mousePressEvent = lambda _e: self.brandClicked.emit()
        head.addWidget(self.logo_label)
        head.addWidget(self._brand_label)
        head.addSpacing(14)
        self._group_row = QHBoxLayout()
        self._group_row.setSpacing(6)
        head.addLayout(self._group_row)
        head.addStretch(1)
        root.addLayout(head)

        self._stack = QStackedWidget()
        self._scroll_hosts: list[QScrollArea] = []
        root.addWidget(self._stack)

    # ------------------------------------------------------------------
    def set_groups(self, groups: list[tuple[str, list[tuple[int, str, str]]]]) -> None:
        for btn in self._group_buttons:
            self._group_btns.removeButton(btn)
            btn.deleteLater()
        for btn in self._tab_buttons.values():
            self._tab_btns.removeButton(btn)
        while self._stack.count():
            page = self._stack.widget(0)
            self._stack.removeWidget(page)
            page.deleteLater()
        self._groups, self._group_buttons = [], []
        self._tab_buttons.clear()
        self._group_of.clear()
        self._last.clear()

        for title, items in groups:
            if not items:
                continue
            gi = len(self._groups)
            self._groups.append([i for i, _l, _ic in items])
            btn = QPushButton(title)
            btn.setObjectName("navGroupBtn")
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFocusPolicy(Qt.NoFocus)
            btn.clicked.connect(lambda _=False, g=gi: self._on_group_clicked(g))
            self._group_btns.addButton(btn)
            self._group_row.addWidget(btn)
            self._group_buttons.append(btn)

            page = QWidget()
            lay = QHBoxLayout(page)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setSpacing(2)
            for index, label, icon in items:
                tab = QPushButton(f"{icon}  {label}" if icon else label)
                tab.setObjectName("navTab")
                tab.setCheckable(True)
                tab.setCursor(Qt.PointingHandCursor)
                tab.setFocusPolicy(Qt.NoFocus)
                tab.clicked.connect(lambda _=False, i=index: self.navigate.emit(i))
                self._tab_btns.addButton(tab)
                self._tab_buttons[index] = tab
                self._group_of[index] = gi
                lay.addWidget(tab)
            lay.addStretch(1)
            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
            scroll.viewport().setStyleSheet("background:transparent;")
            page.setStyleSheet("background:transparent;")
            scroll.setWidget(page)
            scroll.setFixedHeight(42)
            self._stack.addWidget(scroll)
        self._stack.setVisible(False)

    def set_brand(self, text: str, tooltip: str = "") -> None:
        text = text or "PIESEL"
        self._brand_label.setText(self._brand_label.fontMetrics().elidedText(text, Qt.ElideRight, 180))
        self._brand_label.setToolTip(tooltip or text)

    def set_current(self, index: int) -> None:
        gi = self._group_of.get(index)
        if gi is None:
            return
        self._last[gi] = index
        self._group_buttons[gi].setChecked(True)
        self._tab_buttons[index].setChecked(True)
        self._stack.setCurrentIndex(gi)
        self._stack.setVisible(len(self._groups[gi]) > 1)

    # ------------------------------------------------------------------
    def _on_group_clicked(self, gi: int) -> None:
        target = self._last.get(gi, self._groups[gi][0])
        self.navigate.emit(target)
