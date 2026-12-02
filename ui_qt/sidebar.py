from __future__ import annotations

from PySide6.QtCore import QMimeData, QPoint, Qt, QTimer, Signal
from PySide6.QtGui import QDrag
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMenu,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)

MIME = "application/x-piesel-nav"


class _NavButton(QPushButton):
    """Kafelek menu: klik = przejscie, przeciagniecie = zmiana kolejnosci."""

    dragFinished = Signal()

    def __init__(self, label: str) -> None:
        super().__init__()
        self.nav_label = label
        self._press: QPoint | None = None

    def mousePressEvent(self, e) -> None:
        if e.button() == Qt.LeftButton:
            self._press = e.position().toPoint()
        super().mousePressEvent(e)

    def mouseReleaseEvent(self, e) -> None:
        self._press = None
        super().mouseReleaseEvent(e)

    def mouseMoveEvent(self, e) -> None:
        if self._press is not None and (e.buttons() & Qt.LeftButton) and \
                (e.position().toPoint() - self._press).manhattanLength() >= QApplication.startDragDistance():
            self._press = None
            mime = QMimeData()
            mime.setData(MIME, self.nav_label.encode("utf-8"))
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


class _NavHost(QWidget):
    """Kontener kafelkow - przyjmuje upuszczane kafelki."""

    def __init__(self, owner: "SidebarNav") -> None:
        super().__init__()
        self._owner = owner
        self.setAcceptDrops(True)

    def dragEnterEvent(self, e) -> None:
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()

    def dragMoveEvent(self, e) -> None:
        if e.mimeData().hasFormat(MIME):
            e.acceptProposedAction()
            self._owner._drag_over(int(e.position().y()))

    def dragLeaveEvent(self, e) -> None:
        self._owner._hide_line()

    def dropEvent(self, e) -> None:
        if e.mimeData().hasFormat(MIME):
            label = bytes(e.mimeData().data(MIME)).decode("utf-8")
            self._owner._drop(label, int(e.position().y()))
            e.acceptProposedAction()

EXPANDED_WIDTH = 232
COLLAPSED_WIDTH = 64


class SidebarNav(QFrame):
    """Panel boczny z nawigacja po modulach.

    Widget nie wie nic o QTabWidget - tylko emituje `navigate(indeks)` i
    przyjmuje `set_current(indeks)`. Indeks to dowolna liczba calkowita
    nadana przez wywolujacego (w MainWindow: indeks zakladki).

        sidebar.set_groups([
            ("Handel", [(3, "Sprzedaż", "💰"), (4, "Klienci", "👥")]),
        ])
        sidebar.navigate.connect(tabs.setCurrentIndex)
    """

    navigate = Signal(int)
    orderChanged = Signal(object)        # [[tytul, [etykiety...]], ...] - po przeciagnieciu kafelka; [] = reset
    collapsedChanged = Signal(bool)
    brandClicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("sidebar")
        self._collapsed = False
        self._buttons: dict[int, QPushButton] = {}
        self._entries: list[tuple[QPushButton, str, str]] = []  # (przycisk, ikona, etykieta)
        self._group_labels: list[QLabel] = []
        self._groups: list[list] = []            # [[tytul, [(indeks, etykieta, ikona), ...]], ...] - aktualna kolejnosc
        self._default: list[list] = []           # kolejnosc domyslna (do resetu)
        self._view: list[tuple] = []             # (nr grupy, naglowek, [przyciski]) - to co widac
        self._current = -1
        self._pending: tuple | None = None
        self._line = None
        self._btn_group = QButtonGroup(self)
        self._btn_group.setExclusive(True)

        root = QVBoxLayout(self)
        root.setContentsMargins(10, 14, 10, 10)
        root.setSpacing(8)

        # Marka: logo (opcjonalne - ustawia je MainWindow) + nazwa
        brand_row = QHBoxLayout()
        brand_row.setSpacing(8)
        self.logo_label = QLabel()
        self.logo_label.setFixedSize(36, 36)
        self.logo_label.setAlignment(Qt.AlignCenter)   # logo skalowane z zachowaniem proporcji w MainWindow
        self.logo_label.hide()
        self._brand_text = "PIESEL"
        self._brand_label = QLabel(self._brand_text)
        self._brand_label.setObjectName("brand")
        self._brand_label.setCursor(Qt.PointingHandCursor)
        self._brand_label.mousePressEvent = lambda _e: self.brandClicked.emit()
        brand_row.addWidget(self.logo_label)
        brand_row.addWidget(self._brand_label, 1)
        root.addLayout(brand_row)

        # Lista modulow (przewijana, gdyby okno bylo niskie)
        self._scroll = QScrollArea()
        self._scroll.setWidgetResizable(True)
        self._scroll.setFrameShape(QFrame.NoFrame)
        self._scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self._scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        self._scroll.viewport().setObjectName("navViewport")
        self._scroll.viewport().setStyleSheet("#navViewport{background:transparent;}")
        host = _NavHost(self)
        host.setObjectName("navHost")
        self._host = host
        self._scroll.setContextMenuPolicy(Qt.CustomContextMenu)
        self._scroll.customContextMenuRequested.connect(self._menu)
        host.setStyleSheet("#navHost{background:transparent;}")
        self._nav_layout = QVBoxLayout(host)
        self._nav_layout.setContentsMargins(0, 0, 0, 0)
        self._nav_layout.setSpacing(2)
        self._nav_layout.addStretch(1)
        self._scroll.setWidget(host)
        root.addWidget(self._scroll, 1)

        self._toggle_btn = QPushButton()
        self._toggle_btn.setObjectName("navCollapse")
        self._toggle_btn.setCursor(Qt.PointingHandCursor)
        self._toggle_btn.setFocusPolicy(Qt.NoFocus)
        self._toggle_btn.clicked.connect(lambda: self.set_collapsed(not self._collapsed))
        root.addWidget(self._toggle_btn)

        self._apply_collapsed()

    # ------------------------------------------------------------------
    # API
    # ------------------------------------------------------------------

    def set_groups(self, groups: list[tuple[str, list[tuple[int, str, str]]]]) -> None:
        """groups: [(tytul_grupy, [(indeks, etykieta, ikona), ...]), ...] - kolejnosc domyslna."""
        self._default = [[t, list(items)] for t, items in groups]
        self._groups = [[t, list(items)] for t, items in self._default]
        self._render()

    def set_order(self, saved) -> None:
        """Nakłada zapisaną kolejność: [[tytul, [etykiety]], ...]. Nieznane pozycje pomija,
        nowe (których nie było w zapisie) dopisuje na koniec ich domyślnej grupy."""
        try:
            by_label = {it[1]: it for _t, items in self._default for it in items}
            titles = {t for t, _ in self._default}
            groups: list[list] = []
            used: set[str] = set()
            for t, labels in saved:
                if t not in titles:
                    continue
                items = []
                for lb in labels:
                    if lb in by_label and lb not in used:
                        items.append(by_label[lb]); used.add(lb)
                groups.append([t, items])
            for t, items in self._default:                      # grupy i pozycje spoza zapisu
                g = next((x for x in groups if x[0] == t), None)
                if g is None:
                    g = [t, []]; groups.append(g)
                g[1].extend(it for it in items if it[1] not in used)
                used.update(it[1] for it in items)
            self._groups = groups
        except Exception:
            self._groups = [[t, list(items)] for t, items in self._default]
        self._render()

    def reset_order(self) -> None:
        self._groups = [[t, list(items)] for t, items in self._default]
        self._render()
        self.orderChanged.emit([])

    def current_order(self) -> list:
        return [[t, [it[1] for it in items]] for t, items in self._groups]

    def _render(self) -> None:
        while self._nav_layout.count():
            item = self._nav_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        for btn in list(self._btn_group.buttons()):
            self._btn_group.removeButton(btn)
        self._buttons.clear()
        self._entries.clear()
        self._group_labels.clear()
        self._view = []
        self._line = None

        for gi, (title, items) in enumerate(self._groups):
            if not items:
                continue
            header = QLabel(title.upper())
            header.setObjectName("navGroup")
            self._group_labels.append(header)
            self._nav_layout.addWidget(header)
            btns = []
            for index, label, icon in items:
                btn = _NavButton(label)
                btn.setObjectName("navItem")
                btn.setCheckable(True)
                btn.setCursor(Qt.PointingHandCursor)
                btn.setFocusPolicy(Qt.NoFocus)
                btn.clicked.connect(lambda _=False, i=index: self.navigate.emit(i))
                btn.dragFinished.connect(self._finish_drag)
                self._btn_group.addButton(btn)
                self._buttons[index] = btn
                self._entries.append((btn, icon, label))
                self._nav_layout.addWidget(btn)
                btns.append(btn)
            self._view.append((gi, header, btns))
        self._nav_layout.addStretch(1)
        self._apply_collapsed()
        if self._current in self._buttons:
            self._buttons[self._current].setChecked(True)

    # ----- przeciaganie kafelkow
    def _target_at(self, y: int) -> tuple[int, int] | None:
        if not self._view:
            return None
        for k, (gi, hdr, btns) in enumerate(self._view):
            if hdr.isVisible() and hdr.geometry().center().y() > y:
                if k == 0:
                    return gi, 0
                pg, _h, pb = self._view[k - 1]
                return pg, len(pb)
            for pos, b in enumerate(btns):
                if b.geometry().center().y() > y:
                    return gi, pos
        gi, _h, btns = self._view[-1]
        return gi, len(btns)

    def _line_y(self, gi: int, pos: int) -> int:
        for g, _h, btns in self._view:
            if g == gi:
                if pos < len(btns):
                    return btns[pos].geometry().top() - 1
                return btns[-1].geometry().bottom() + 2
        return 0

    def _drag_over(self, y: int) -> None:
        sb = self._scroll.verticalScrollBar()                    # autoprzewijanie przy krawedzi
        vy = y - sb.value()
        if vy < 28:
            sb.setValue(sb.value() - 14)
        elif vy > self._scroll.viewport().height() - 28:
            sb.setValue(sb.value() + 14)
        t = self._target_at(y)
        if t is None:
            return
        if self._line is None:
            self._line = QFrame(self._host)
            self._line.setFixedHeight(3)
            self._line.setStyleSheet("background:%s;border-radius:1px;" % self.palette().highlight().color().name())
            self._line.setAttribute(Qt.WA_TransparentForMouseEvents)
        self._line.setFixedWidth(max(10, self._host.width() - 4))
        self._line.move(2, self._line_y(*t))
        self._line.show()
        self._line.raise_()

    def _hide_line(self) -> None:
        if self._line is not None:
            self._line.hide()

    def _drop(self, label: str, y: int) -> None:
        self._hide_line()
        t = self._target_at(y)
        if t is not None:
            self._pending = (label, t[0], t[1])

    def _finish_drag(self) -> None:
        pend, self._pending = self._pending, None
        if pend is None:
            return
        label, gi, pos = pend
        src = None
        for g, (_t, items) in enumerate(self._groups):
            for k, it in enumerate(items):
                if it[1] == label:
                    src = (g, k)
        if src is None:
            return
        item = self._groups[src[0]][1].pop(src[1])
        if src[0] == gi and src[1] < pos:
            pos -= 1
        self._groups[gi][1].insert(pos, item)
        QTimer.singleShot(0, self._after_move)

    def _after_move(self) -> None:
        self._render()
        self.orderChanged.emit(self.current_order())

    def _menu(self, pos) -> None:
        menu = QMenu(self)
        act = menu.addAction("Przywróć domyślną kolejność menu")
        if menu.exec(self._scroll.mapToGlobal(pos)) is act:
            self.reset_order()

    def set_brand(self, text: str, tooltip: str = "") -> None:
        """Nazwa nad menu (domyślnie „PIESEL”, po uzupełnieniu danych - nazwa firmy).
        Długie nazwy są skracane z „…”; pełna jest w podpowiedzi."""
        self._brand_text = text or "PIESEL"
        metrics = self._brand_label.fontMetrics()
        self._brand_label.setText(metrics.elidedText(self._brand_text, Qt.ElideRight, 150))
        self._brand_label.setToolTip(tooltip or self._brand_text)

    def set_current(self, index: int) -> None:
        self._current = index
        btn = self._buttons.get(index)
        if btn is not None:
            btn.setChecked(True)  # setChecked nie emituje clicked -> brak petli

    def is_collapsed(self) -> bool:
        return self._collapsed

    def set_collapsed(self, collapsed: bool) -> None:
        if collapsed == self._collapsed:
            return
        self._collapsed = collapsed
        self._apply_collapsed()
        self.collapsedChanged.emit(collapsed)

    # ------------------------------------------------------------------
    # Wewnetrzne
    # ------------------------------------------------------------------

    def _apply_collapsed(self) -> None:
        c = self._collapsed
        for btn, icon, label in self._entries:
            if c:
                btn.setText(icon or label[:1])
                btn.setToolTip(label)
            else:
                btn.setText(f"{icon}  {label}" if icon else label)
                btn.setToolTip("Przeciągnij, aby zmienić kolejność")
        for lbl in self._group_labels:
            lbl.setVisible(not c)
        self._brand_label.setVisible(not c)
        self._toggle_btn.setText("»" if c else "«   Zwiń panel")
        self._toggle_btn.setToolTip("Rozwiń panel" if c else "")
        self.setFixedWidth(COLLAPSED_WIDTH if c else EXPANDED_WIDTH)
