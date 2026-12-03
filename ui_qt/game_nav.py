from __future__ import annotations

from PySide6.QtCore import QEvent, QMimeData, QObject, QPoint, QSettings, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QDrag, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QMenu,
    QFrame,
    QGraphicsDropShadowEffect,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

DOCK_WIDTH = 152
RECENT_SLOTS = 4          # ile ostatnio uzywanych modulow pod przypietymi
HUB_COLUMNS = 5
DOCK_MIME = "application/x-piesel-dock"


def _fold(text: str) -> str:
    import unicodedata
    text = text.replace("ł", "l").replace("Ł", "L")
    return "".join(c for c in unicodedata.normalize("NFKD", text) if not unicodedata.combining(c)).lower()


class _Badge(QLabel):
    """Czerwona kropka z liczba w rogu przycisku (alert: zalegle faktury, niski stan...)."""

    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setObjectName("navBadge")
        self.setAlignment(Qt.AlignCenter)
        self.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.hide()

    def set_count(self, text: str, color: str) -> None:
        if not text:
            self.hide()
            return
        self.setText(text)
        self.setStyleSheet(
            f"background:{color};color:#fff;border-radius:9px;font-size:10px;font-weight:700;"
            "padding:0 5px;border:2px solid transparent;")
        self.adjustSize()
        self.setFixedSize(max(18, self.width()), 18)
        self.show()


class _DropHost(QWidget):
    """Kontener przyciskow doku - przyjmuje przeciagane przyciski (zmiana kolejnosci przypietych)."""

    def __init__(self, owner: "GameNav") -> None:
        super().__init__()
        self._owner = owner
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(DOCK_MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasFormat(DOCK_MIME):
            e.acceptProposedAction()
            self._owner._drag_over(int(e.position().y()))

    def dragLeaveEvent(self, e) -> None:
        self._owner._hide_line()

    def dropEvent(self, e) -> None:
        if e.mimeData().hasFormat(DOCK_MIME):
            self._owner._drop(int(bytes(e.mimeData().data(DOCK_MIME)).decode()), int(e.position().y()))
            e.acceptProposedAction()


class _DockButton(QPushButton):
    dragFinished = Signal()
    drag_index: int | None = None          # ustawiane dla przyciskow modulow - wtedy mozna je przeciagac

    def mousePressEvent(self, e) -> None:
        self._press = e.position().toPoint() if e.button() == Qt.LeftButton else None
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._press = None
        super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e) -> None:
        press = getattr(self, "_press", None)
        if self.drag_index is not None and press is not None and (e.buttons() & Qt.LeftButton) and \
                (e.position().toPoint() - press).manhattanLength() >= QApplication.startDragDistance():
            self._press = None
            mime = QMimeData()
            mime.setData(DOCK_MIME, str(self.drag_index).encode())
            drag = QDrag(self)
            drag.setMimeData(mime)
            drag.setPixmap(self.grab())
            drag.setHotSpot(e.position().toPoint())
            self.setDown(False)
            drag.exec(Qt.MoveAction)
            self.setDown(False)
            self.dragFinished.emit()
            return
        super().mouseMoveEvent(e)

    def __init__(self, icon: str, tooltip: str, label: str = "", parent=None) -> None:
        super().__init__("" if label else icon, parent)
        self.setObjectName("dockBtn")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.NoFocus)
        self.setToolTip(tooltip)
        if label:
            self.setFixedSize(DOCK_WIDTH - 16, 54)
            row = QHBoxLayout(self)
            row.setContentsMargins(8, 0, 6, 0)
            row.setSpacing(6)
            icon_label = QLabel(icon)
            icon_label.setObjectName("dockBtnIcon")
            icon_label.setFixedWidth(26)
            icon_label.setAlignment(Qt.AlignCenter)
            text_label = QLabel(label)
            text_label.setObjectName("dockBtnText")
            text_label.setWordWrap(True)
            for lab in (icon_label, text_label):
                lab.setAttribute(Qt.WA_TransparentForMouseEvents)
            row.addWidget(icon_label)
            row.addWidget(text_label, 1)
            self._labels_w = (icon_label, text_label)
            self.toggled.connect(self._sync_labels)
        else:
            self.setFixedSize(54, 54)
        self.badge = _Badge(self)

    def _sync_labels(self, checked: bool) -> None:
        # kolor podpisu zalezy od stanu przycisku (selektor :checked na przodku w QSS nie dziala)
        for lab in self._labels_w:
            lab.setProperty("on", "true" if checked else "false")
            lab.style().unpolish(lab)
            lab.style().polish(lab)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.badge.move(self.width() - self.badge.width() - 1, 1)

    def set_badge(self, text: str, color: str) -> None:
        self.badge.set_count(text, color)
        self.badge.move(self.width() - self.badge.width() - 1, 1)


class _HubTile(QPushButton):
    """Duzy kafelek modulu w menu glownym (Start)."""

    rightClicked = Signal()

    def __init__(self, index: int, label: str, icon: str, parent=None) -> None:
        super().__init__(parent)
        self.index = index
        self.label = label
        self.setObjectName("hubTile")
        self.setCheckable(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMinimumSize(150, 44)
        self.setMaximumHeight(46)
        # Uklad poziomy: ikona z lewej, nazwa + informacja z prawej - kompaktowo,
        # zeby wszystkie moduly miescily sie bez przewijania.
        lay = QHBoxLayout(self)
        lay.setContentsMargins(10, 2, 8, 2)
        lay.setSpacing(10)
        self._icon = QLabel(icon or label[:1])
        self._icon.setObjectName("hubTileIcon")
        self._icon.setFixedWidth(32)
        self._icon.setAlignment(Qt.AlignCenter)
        self._pin = QLabel("")
        self._pin.setObjectName("hubTilePin")
        self._badge = _Badge(self)
        text_col = QVBoxLayout()
        text_col.setSpacing(0)
        text_col.addStretch(1)
        self._title = QLabel(label)
        self._title.setObjectName("hubTileTitle")
        self._title.setWordWrap(True)
        self._info = QLabel("")
        self._info.setObjectName("hubTileInfo")
        self._info.hide()
        text_col.addWidget(self._title)
        text_col.addWidget(self._info)
        text_col.addStretch(1)
        lay.addWidget(self._icon)
        lay.addLayout(text_col, 1)
        lay.addWidget(self._pin, 0, Qt.AlignTop)
        for child in (self._icon, self._pin, self._title, self._info):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)

    def set_info(self, text: str, color: str) -> None:
        self._info.setText(text)
        self._info.setVisible(bool(text))
        self._info.setStyleSheet(f"color:{color};font-weight:600;" if text else "")

    def set_pinned(self, pinned: bool) -> None:
        self._pin.setText("📌" if pinned else "")

    def set_hidden_look(self, hidden: bool) -> None:
        """Ukryty modul pokazany na zyczenie („Pokaz ukryte”) - przygaszony."""
        eff = None
        if hidden:
            from PySide6.QtWidgets import QGraphicsOpacityEffect
            eff = QGraphicsOpacityEffect(self)
            eff.setOpacity(0.45)
        self.setGraphicsEffect(eff)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.RightButton:
            self.rightClicked.emit()
            return
        super().mousePressEvent(event)


class HubOverlay(QWidget):
    """Pelnoekranowe menu glowne w stylu gry: przyciemnione tlo + panel z kafelkami modulow
    pogrupowanymi tematycznie. Esc zamyka, pisanie filtruje, Enter otwiera pierwszy pasujacy."""

    navigate = Signal(int)
    pinToggled = Signal(int)
    hiddenToggled = Signal(int)

    def __init__(self, host: QWidget) -> None:
        super().__init__(host)
        self.setObjectName("hubOverlay")
        self._host = host
        self._tiles: list[_HubTile] = []
        self._section_labels: list[tuple[QLabel, list[_HubTile], QWidget]] = []
        self._groups: list[tuple[str, list[tuple[int, str, str]]]] = []
        self._pinned: set[int] = set()
        self._hidden: set[int] = set()
        self._show_hidden = False
        self._info: dict[int, tuple[str, str]] = {}
        self._current = -1

        outer = QVBoxLayout(self)
        outer.setAlignment(Qt.AlignCenter)
        self._panel = QFrame()
        self._panel.setObjectName("hubPanel")
        self._panel.setMaximumWidth(1080)
        outer.addWidget(self._panel)
        panel_lay = QVBoxLayout(self._panel)
        panel_lay.setContentsMargins(24, 14, 24, 12)
        panel_lay.setSpacing(8)

        head = QHBoxLayout()
        self._title = QLabel("PIESEL")
        self._title.setObjectName("hubTitle")
        head.addWidget(self._title)
        head.addSpacing(18)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Wpisz, aby szukać modułu…")
        self._search.setClearButtonEnabled(True)
        self._search.setMinimumWidth(240)
        self._search.setMaximumWidth(360)
        self._search.textChanged.connect(self._apply_filter)
        self._search.returnPressed.connect(self._open_first)
        head.addWidget(self._search)
        head.addStretch(1)
        hint = QLabel("Esc – zamknij   ·   prawy klik – przypnij lub ukryj")
        hint.setObjectName("subtitle")
        head.addWidget(hint)
        panel_lay.addLayout(head)

        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self._scroll.viewport().setStyleSheet("background:transparent;")
        self._body = QWidget()
        self._body.setStyleSheet("background:transparent;")
        self._body_lay = QVBoxLayout(self._body)
        self._body_lay.setContentsMargins(0, 0, 6, 0)
        self._body_lay.setSpacing(4)
        self._scroll.setWidget(self._body)
        panel_lay.addWidget(self._scroll, 1)

        self._hidden_btn = QPushButton("")
        self._hidden_btn.setFlat(True)
        self._hidden_btn.setCursor(Qt.PointingHandCursor)
        self._hidden_btn.setObjectName("hubHiddenToggle")
        self._hidden_btn.setStyleSheet("QPushButton#hubHiddenToggle{text-align:left;padding:2px 4px;}"
                                       "QPushButton#hubHiddenToggle:hover{text-decoration:underline;}")
        self._hidden_btn.clicked.connect(self._toggle_show_hidden)
        panel_lay.addWidget(self._hidden_btn, 0, Qt.AlignLeft)

        self.hide()
        host.installEventFilter(self)
        QShortcut(QKeySequence(Qt.Key_Escape), self, activated=self.close_hub)

    # ------------------------------------------------------------------
    def build(self, groups, pinned: set[int], current: int, hidden: set[int] | None = None) -> None:
        self._groups, self._pinned, self._current = groups, set(pinned), current
        self._hidden = set(hidden or ())
        while self._body_lay.count():
            item = self._body_lay.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._tiles.clear()
        self._section_labels.clear()
        for title, items in groups:
            if not items:
                continue
            label = QLabel(title.upper())
            label.setObjectName("hubGroup")
            self._body_lay.addWidget(label)
            grid_host = QWidget()
            grid = QGridLayout(grid_host)
            grid.setContentsMargins(0, 0, 0, 2)
            grid.setSpacing(6)
            tiles = []
            for n, (index, name, icon) in enumerate(items):
                tile = _HubTile(index, name, icon)
                tile.setChecked(index == current)
                tile.set_pinned(index in self._pinned)
                tile.clicked.connect(lambda _=False, i=index: self._choose(i))
                tile.rightClicked.connect(lambda i=index: self._tile_menu(i))
                grid.addWidget(tile, n // HUB_COLUMNS, n % HUB_COLUMNS)
                tiles.append(tile)
                self._tiles.append(tile)
            for col in range(HUB_COLUMNS):
                grid.setColumnStretch(col, 1)
            self._body_lay.addWidget(grid_host)
            self._section_labels.append((label, tiles, grid_host))
        self._body_lay.addStretch(1)
        self.refresh_info()

    def refresh_info(self) -> None:
        for tile in self._tiles:
            text, color = self._info.get(tile.index, ("", ""))
            tile.set_info(text, color)
            tile.set_pinned(tile.index in self._pinned)
            tile.setChecked(tile.index == self._current)

    def set_info(self, info: dict[int, tuple[str, str]]) -> None:
        self._info = info
        self.refresh_info()

    def set_pinned(self, pinned: set[int]) -> None:
        self._pinned = set(pinned)
        self.refresh_info()

    def set_hidden(self, hidden: set[int]) -> None:
        self._hidden = set(hidden)
        if not self._hidden:
            self._show_hidden = False
        self._apply_filter(self._search.text())

    def _tile_menu(self, index: int) -> None:
        menu = QMenu(self)
        menu.addAction("Odepnij od paska" if index in self._pinned else "Przypnij do paska",
                       lambda: self.pinToggled.emit(index))
        menu.addAction("Pokaż w menu" if index in self._hidden else "Ukryj w menu (nie używam)",
                       lambda: self.hiddenToggled.emit(index))
        from PySide6.QtGui import QCursor
        menu.exec(QCursor.pos())

    def _toggle_show_hidden(self) -> None:
        self._show_hidden = not self._show_hidden
        self._apply_filter(self._search.text())

    def set_current(self, index: int) -> None:
        self._current = index
        self.refresh_info()

    def set_title(self, text: str) -> None:
        self._title.setText(text or "PIESEL")

    # ------------------------------------------------------------------
    def open_hub(self) -> None:
        self.setGeometry(self._host.rect())
        self._show_hidden = False
        self._search.clear()
        self._apply_filter("")
        self.raise_()
        self.show()
        self._search.setFocus()

    def close_hub(self) -> None:
        self.hide()

    def _choose(self, index: int) -> None:
        self.navigate.emit(index)
        self.close_hub()

    def _apply_filter(self, text: str) -> None:
        needle = _fold(text.strip())
        for label, tiles, grid_host in self._section_labels:
            visible = 0
            for tile in tiles:
                hidden = tile.index in self._hidden
                # ukryte: widoczne przy szukaniu albo po kliknieciu „Pokaz ukryte”
                show = (needle in _fold(tile.label)) if needle else (not hidden or self._show_hidden)
                tile.setVisible(show)
                tile.set_hidden_look(hidden)
                visible += show
            label.setVisible(visible > 0)
            grid_host.setVisible(visible > 0)
            # widoczne kafelki ukladamy od nowa - bez dziur po ukrytych/odfiltrowanych
            grid = grid_host.layout()
            for tile in tiles:
                grid.removeWidget(tile)
            n_vis = 0
            for tile in tiles:
                if not tile.isHidden():
                    grid.addWidget(tile, n_vis // HUB_COLUMNS, n_vis % HUB_COLUMNS)
                    n_vis += 1
                else:
                    grid.addWidget(tile, 99, 0)    # poza widokiem (i tak niewidoczny)
        n = len(self._hidden)
        self._hidden_btn.setVisible(n > 0 and not needle)
        self._hidden_btn.setText(("▾ Schowaj ukryte moduły" if self._show_hidden
                                  else f"▸ Pokaż ukryte moduły ({n})") if n else "")

    def _open_first(self) -> None:
        for tile in self._tiles:
            if tile.isVisible():
                self._choose(tile.index)
                return

    # ------------------------------------------------------------------
    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.fillRect(self.rect(), QColor(8, 10, 20, 175))

    def mousePressEvent(self, event) -> None:
        if not self._panel.geometry().contains(event.position().toPoint()):
            self.close_hub()

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_Escape:
            self.close_hub()
            return
        super().keyPressEvent(event)

    def eventFilter(self, obj: QObject, event) -> bool:
        if obj is self._host and event.type() == QEvent.Resize and self.isVisible():
            self.setGeometry(self._host.rect())
        return False


class GameNav(QFrame):
    """Nawigacja w stylu gry: waski pasek („hotbar”) po lewej z przyciskiem Start i ostatnio
    uzywanymi / przypietymi modulami oraz pelnoekranowe menu glowne z kafelkami.

    Pasek jest stabilny: odwiedzony modul spoza paska zajmuje miejsce najdawniej uzywanego
    (nieprzypietego), reszta sie nie przesuwa. Ma to samo API co SidebarNav."""

    navigate = Signal(int)
    brandClicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("gameDock")
        self.setFixedWidth(DOCK_WIDTH)
        self._labels: dict[int, str] = {}
        self._icons: dict[int, str] = {}
        self._names: dict[int, str] = {}        # indeks -> klucz zapisu (nazwa zakladki)
        self._groups: list[tuple[str, list[tuple[int, str, str]]]] = []
        self._pinned: list[int] = []            # przypiete przez uzytkownika - stala kolejnosc, bez limitu
        self._hidden: set[int] = set()          # moduly ukryte w menu glownym (nadal dostepne przez szukanie)
        self._recent: list[int] = []            # ostatnio uzywane (nieprzypiete) - krotka, samoczyszczaca sie lista
        self._recency: dict[int, int] = {}
        self._tick = 0
        self._current = -1
        self._buttons: dict[int, _DockButton] = {}
        self._badges: dict[int, tuple[str, str]] = {}
        self._badge_info: dict[int, tuple[str, str]] = {}
        self._defaults: list[int] = []
        self._accent = QColor("#4f46e5")
        self._overlay: HubOverlay | None = None

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 12, 6, 10)
        root.setSpacing(8)
        root.setAlignment(Qt.AlignHCenter)

        self.logo_label = QLabel()
        self.logo_label.setFixedSize(40, 40)
        self.logo_label.setAlignment(Qt.AlignCenter)
        self.logo_label.hide()
        root.addWidget(self.logo_label, 0, Qt.AlignHCenter)

        self._start = _DockButton("◈", "Menu główne – wszystkie moduły (Ctrl+Spacja)", "Menu")
        self._start.setCheckable(False)
        self._start.setObjectName("dockStart")
        self._start.clicked.connect(self.open_hub)
        root.addWidget(self._start, 0, Qt.AlignHCenter)

        sep = QFrame()
        sep.setObjectName("dockSep")
        sep.setFixedHeight(1)
        root.addWidget(sep)

        self._pin_btns: list[_DockButton] = []
        self._line = None
        self._pending: tuple[int, int] | None = None
        self._slots_host = _DropHost(self)
        self._slots_host.setObjectName("dockSlotsHost")
        self._slots_host.setStyleSheet("QWidget#dockSlotsHost{background:transparent;}")
        self._slots_lay = QVBoxLayout(self._slots_host)
        self._slots_lay.setContentsMargins(0, 4, 0, 4)
        self._slots_lay.setSpacing(8)
        self._slots_lay.setAlignment(Qt.AlignTop | Qt.AlignHCenter)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setVerticalScrollBarPolicy(Qt.ScrollBarAlwaysOff)   # bez paska (nachodzil na ikony); przewijanie kolem myszy
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        scroll.viewport().setObjectName("dockViewport")
        scroll.viewport().setStyleSheet("QWidget#dockViewport{background:transparent;}")
        scroll.setWidget(self._slots_host)
        self._scroll = scroll
        root.addWidget(scroll, 1)

        self._brand_btn = QPushButton("")
        self._brand_btn.setObjectName("dockBrand")
        self._brand_btn.setFlat(True)
        self._brand_btn.setCursor(Qt.PointingHandCursor)
        self._brand_btn.setFocusPolicy(Qt.NoFocus)
        self._brand_btn.setToolTip("Dane firmy i logo")
        self._brand_btn.clicked.connect(self.brandClicked)
        self._brand_btn.setText("⚙")
        root.addWidget(self._brand_btn, 0, Qt.AlignHCenter)

    # ------------------------------------------------------------------
    def attach_overlay(self, host: QWidget) -> None:
        """Menu glowne rysowane nad podanym widgetem (zwykle centralWidget okna)."""
        self._overlay = HubOverlay(host)
        self._overlay.navigate.connect(self.navigate)
        self._overlay.pinToggled.connect(self._toggle_pin)
        self._overlay.hiddenToggled.connect(self._toggle_hidden)
        QShortcut(QKeySequence("Ctrl+Space"), host, activated=self.open_hub)

    def open_hub(self) -> None:
        if self._overlay is None:
            return
        self._overlay.build(self._groups, set(self._pinned), self._current, self._hidden)
        self._overlay.set_info(self._badge_info)
        self._overlay.open_hub()

    def set_accent(self, color: str) -> None:
        self._accent = QColor(color)
        self._restyle_glow()

    # ------------------------------------------------------------------
    def set_groups(self, groups: list[tuple[str, list[tuple[int, str, str]]]]) -> None:
        self._groups = groups
        self._labels.clear()
        self._icons.clear()
        for _title, items in groups:
            for index, label, icon in items:
                self._labels[index] = label
                self._icons[index] = icon or label[:1]
        self._load_state()
        self._rebuild_slots()

    def set_names(self, names: dict[int, str], defaults: list[int] | None = None) -> None:
        """names: indeks -> klucz (nazwa zakladki) do zapisu paska miedzy uruchomieniami.
        defaults: moduly na pasku przy pierwszym uruchomieniu."""
        self._names = dict(names)
        self._defaults = list(defaults or [])
        self._load_state()
        self._rebuild_slots()

    def set_brand(self, text: str, tooltip: str = "") -> None:
        self._brand_btn.setToolTip(tooltip or text or "PIESEL")
        if self._overlay is not None:
            self._overlay.set_title(text)

    def set_current(self, index: int) -> None:
        if index not in self._labels:
            return
        self._current = index
        if index not in self._pinned:
            self._touch_recent(index)
        for i, btn in self._buttons.items():
            btn.setChecked(i == index)
        self._restyle_glow()
        if self._overlay is not None:
            self._overlay.set_current(index)
        self._save_state()

    def set_badges(self, badges: dict[int, tuple[str, str, str]]) -> None:
        """badges: {indeks: (liczba_na_kropce, kolor, tekst_na_kafelku)}. Brak wpisu = brak alertu."""
        self._badges = {i: (b[0], b[1]) for i, b in badges.items()}
        self._badge_info = {i: (b[2], b[1]) for i, b in badges.items() if b[2]}
        for i, btn in self._buttons.items():
            text, color = self._badges.get(i, ("", ""))
            btn.set_badge(text, color)
        # kropka na Start = suma alertow
        total = sum(int(b[0]) for b in badges.values() if b[0].isdigit())
        self._start.set_badge(str(total) if total else "", "#dc2626")
        if self._overlay is not None:
            self._overlay.set_info(self._badge_info)

    # ------------------------------------------------------------------
    def _touch_recent(self, index: int) -> None:
        """Ostatnio uzywany modul (nieprzypiety) trafia na poczatek listy 'ostatnie'; najstarszy wypada."""
        if index in self._recent:
            if self._recent[0] == index:
                return
            self._recent.remove(index)
        self._recent.insert(0, index)
        del self._recent[RECENT_SLOTS:]
        self._rebuild_slots()

    def _toggle_pin(self, index: int) -> None:
        """Przypiecie dokleja ikone na koniec przypietych (nic nie nadpisuje); odpiecie usuwa tylko ja."""
        if index in self._pinned:
            self._pinned.remove(index)
            if index == self._current:
                self._recent.insert(0, index)
                del self._recent[RECENT_SLOTS:]
        else:
            self._pinned.append(index)
            if index in self._recent:
                self._recent.remove(index)
        if self._overlay is not None:
            self._overlay.set_pinned(set(self._pinned))
        self._rebuild_slots()
        self._save_state()

    def _toggle_hidden(self, index: int) -> None:
        self._hidden ^= {index}
        if self._overlay is not None:
            self._overlay.set_hidden(self._hidden)
        self._save_state()

    def _make_button(self, index: int, pinned: bool) -> _DockButton:
        btn = _DockButton(self._icons.get(index, "•"), self._labels[index] + ("  📌 (prawy klik: odepnij, przeciągnij: zmień kolejność)" if pinned else "  (prawy klik: przypnij, przeciągnij na przypięte: przypnij)"), self._labels[index])
        btn.clicked.connect(lambda _=False, i=index: self.navigate.emit(i))
        btn.setContextMenuPolicy(Qt.CustomContextMenu)
        btn.customContextMenuRequested.connect(lambda _pos, i=index: self._toggle_pin(i))
        btn.setChecked(index == self._current)
        text, color = self._badges.get(index, ("", ""))
        btn.set_badge(text, color)
        btn.drag_index = index
        btn.dragFinished.connect(self._finish_drag)
        return btn

    # --- przeciaganie: zmiana kolejnosci przypietych (kolejnosc = Ctrl+1..9) ---
    def _drop_pos(self, y: int) -> int:
        """Miejsce w liscie przypietych dla upuszczenia na wysokosci y."""
        pos = 0
        for b in self._pin_btns:
            if b.geometry().center().y() < y:
                pos += 1
        return pos

    def _line_y(self, pos: int) -> int:
        if not self._pin_btns:
            return 2
        if pos < len(self._pin_btns):
            return self._pin_btns[pos].geometry().top() - 5
        return self._pin_btns[-1].geometry().bottom() + 3

    def _drag_over(self, y: int) -> None:
        sb = self._scroll.verticalScrollBar()
        vy = y - sb.value()
        if vy < 28:
            sb.setValue(sb.value() - 14)
        elif vy > self._scroll.viewport().height() - 28:
            sb.setValue(sb.value() + 14)
        if self._line is None:
            self._line = QFrame(self._slots_host)
            self._line.setFixedSize(DOCK_WIDTH - 24, 3)
            self._line.setStyleSheet(f"background:{self._accent.name()};border-radius:1px;")
            self._line.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._line.move(4, self._line_y(self._drop_pos(y)))
        self._line.show()
        self._line.raise_()

    def _hide_line(self) -> None:
        if self._line is not None:
            self._line.hide()

    def _drop(self, index: int, y: int) -> None:
        self._hide_line()
        self._pending = (index, self._drop_pos(y))

    def _finish_drag(self) -> None:
        pend, self._pending = self._pending, None
        if pend is None:
            return
        index, pos = pend
        if index not in self._labels:
            return
        if index in self._pinned:
            old = self._pinned.index(index)
            self._pinned.remove(index)
            if old < pos:
                pos -= 1
        elif index in self._recent:                 # upuszczenie ostatnio uzywanego w strefie przypietych = przypiecie
            self._recent.remove(index)
        self._pinned.insert(max(0, min(pos, len(self._pinned))), index)
        QTimer.singleShot(0, self._after_move)

    def _after_move(self) -> None:
        if self._overlay is not None:
            self._overlay.set_pinned(set(self._pinned))
        self._rebuild_slots()
        self._save_state()

    def _rebuild_slots(self) -> None:
        for btn in self._buttons.values():
            btn.deleteLater()
        self._buttons.clear()
        while self._slots_lay.count():
            item = self._slots_lay.takeAt(0)
            if item.widget() and item.widget() not in self._buttons.values():
                item.widget().deleteLater()
        self._line = None
        self._pin_btns = []
        self._pinned = [i for i in self._pinned if i in self._labels]
        self._recent = [i for i in self._recent if i in self._labels and i not in self._pinned]
        for index in self._pinned:
            btn = self._make_button(index, True)
            self._slots_lay.addWidget(btn, 0, Qt.AlignHCenter)
            self._buttons[index] = btn
            self._pin_btns.append(btn)
        if self._recent:
            if self._pinned:
                sep = QFrame()
                sep.setObjectName("dockSep")
                sep.setFixedSize(DOCK_WIDTH - 40, 1)
                self._slots_lay.addWidget(sep, 0, Qt.AlignHCenter)
            for index in self._recent:
                btn = self._make_button(index, False)
                btn.setProperty("recent", True)
                self._slots_lay.addWidget(btn, 0, Qt.AlignHCenter)
                self._buttons[index] = btn
        self._restyle_glow()
        QTimer.singleShot(0, self._fit_slots)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit_slots()

    def _fit_slots(self) -> None:
        """Gdy przypietych modulow jest wiecej, niz miesci pasek, przyciski robia sie nizsze
        (do 34 px) zamiast chowac sie pod krawedzia okna."""
        buttons = [b for b in self._buttons.values()]
        if not buttons:
            return
        avail = self._scroll.viewport().height() - 8 - 9 * (1 if self._pinned and self._recent else 0)
        n = len(buttons)
        spacing = 8
        h = (avail - spacing * (n - 1)) // n
        if h < 54:
            spacing = 4
            h = (avail - spacing * (n - 1)) // n
        h = max(34, min(54, h))
        self._slots_lay.setSpacing(spacing)
        for b in buttons:
            b.setFixedHeight(h)

    def _restyle_glow(self) -> None:
        for index, btn in self._buttons.items():
            if index == self._current:
                glow = QGraphicsDropShadowEffect(btn)
                glow.setBlurRadius(22)
                glow.setOffset(0, 0)
                glow.setColor(self._accent)
                btn.setGraphicsEffect(glow)
            else:
                btn.setGraphicsEffect(None)

    # --- zapis stanu ---------------------------------------------------
    def _load_state(self) -> None:
        if not self._labels:
            return
        by_name = {n: i for i, n in self._names.items()}
        settings = QSettings("PIESEL", "MainWindow")

        def read(key: str):
            value = settings.value(key, None) if self._names else None
            return [value] if isinstance(value, str) else (list(value) if value else None)

        pinned, recent = read("nav_pinned"), read("nav_recent")
        hidden = read("nav_hidden")
        if hidden is not None:
            self._hidden = {by_name[n] for n in hidden if n in by_name}
        if pinned is not None:
            self._pinned = [by_name[n] for n in pinned if n in by_name]
        elif not self._pinned:
            self._pinned = [i for i in self._defaults if i in self._labels]
        if recent is not None:
            self._recent = [by_name[n] for n in recent if n in by_name][:RECENT_SLOTS]

    def _save_state(self) -> None:
        if not self._names:
            return
        settings = QSettings("PIESEL", "MainWindow")
        settings.setValue("nav_pinned", [self._names[i] for i in self._pinned if i in self._names] or [""])
        settings.setValue("nav_recent", [self._names[i] for i in self._recent if i in self._names] or [""])
        settings.setValue("nav_hidden", [self._names[i] for i in sorted(self._hidden) if i in self._names] or [""])
