from __future__ import annotations

import re
from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QPainter
from PySide6.QtWidgets import (
    QFrame,
    QStyle,
    QStyledItemDelegate,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .date_filter import DateFilterBar, DateRangeProxyModel
from .formatters import fmt_currency, fmt_qty
from .models import Column, ListTableModel
from .table_view import PieselTableView

RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

# Kolumny tabeli zlecen (liczbowe wyrownane do prawej)
COL_KIND, COL_QTY, COL_MATERIALS, COL_COST, COL_UNIT_COST = 2, 3, 4, 5, 6
RIGHT_COLUMNS = {COL_QTY, COL_MATERIALS, COL_COST, COL_UNIT_COST}

LINE_HEADERS = ["Materiał", "Zużycie", "Jedn.", "Śr. cena zakupu", "Koszt", "Udział w koszcie"]
LINE_RIGHT_COLUMNS = {1, 3, 4}

# Rodzaje zlecen rozpoznawane po notatce nadawanej przez ProductionService
KIND_NORMAL, KIND_BATCH, KIND_SEMI = "Zwykła", "Zbiorcza", "Półprodukt"
KIND_COLORS = {KIND_NORMAL: "#6b7280", KIND_BATCH: "#7c3aed", KIND_SEMI: "#d97706"}
BATCH_RE = re.compile(r"Produkcja zbiorcza #(\d+)")


def order_kind(order) -> str:
    note = order.note or ""
    if BATCH_RE.search(note):
        return KIND_BATCH
    if note.startswith("Półprodukt do zlecenia"):
        return KIND_SEMI
    return KIND_NORMAL


class KindPillDelegate(QStyledItemDelegate):
    """Rodzaj zlecenia jako zaokraglona plakietka w kolorze rodzaju."""

    def sizeHint(self, option, index):
        size = super().sizeHint(option, index)
        font = QFont(option.font)
        font.setBold(True)
        from PySide6.QtGui import QFontMetrics
        size.setWidth(QFontMetrics(font).horizontalAdvance(str(index.data(Qt.DisplayRole))) + 40)
        return size

    def paint(self, painter: QPainter, option, index) -> None:
        kind = index.data(Qt.DisplayRole)
        color = QColor(KIND_COLORS.get(kind, "#6b7280"))
        selected = bool(option.state & QStyle.State_Selected)
        if selected:
            painter.fillRect(option.rect, option.palette.highlight())
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        font = QFont(option.font)
        font.setPointSizeF(max(font.pointSizeF() - 1, 7))
        font.setBold(True)
        painter.setFont(font)
        width = painter.fontMetrics().horizontalAdvance(kind) + 18
        pill = QRectF(option.rect.left() + 8, option.rect.center().y() - 10, width, 20)
        fg = QColor("#ffffff") if selected else color
        tint = QColor(255, 255, 255, 40) if selected else QColor(color.red(), color.green(), color.blue(), 30)
        painter.setBrush(tint)
        painter.setPen(fg)
        painter.drawRoundedRect(pill, 10, 10)
        painter.drawText(pill, int(Qt.AlignCenter), kind)
        painter.restore()


class AccentStripeDelegate(QStyledItemDelegate):
    """Zwykla komorka + pionowy pasek w kolorze rodzaju zlecenia przy lewej krawedzi wiersza."""

    def __init__(self, kind_of, parent=None) -> None:
        super().__init__(parent)
        self._kind_of = kind_of

    def paint(self, painter: QPainter, option, index) -> None:
        super().paint(painter, option, index)
        kind = self._kind_of(index)
        if kind and kind != KIND_NORMAL:
            painter.save()
            painter.fillRect(option.rect.left(), option.rect.top(), 4, option.rect.height(), QColor(KIND_COLORS[kind]))
            painter.restore()


class ShareBarDelegate(QStyledItemDelegate):
    """Pasek udzialu w koszcie (wartosc 0..1 w Qt.UserRole) z procentem obok."""

    def paint(self, painter: QPainter, option, index) -> None:
        share = index.data(Qt.UserRole)
        if share is None:
            super().paint(painter, option, index)
            return
        painter.save()
        if option.state & QStyle.State_Selected:
            painter.fillRect(option.rect, option.palette.highlight())
        rect = option.rect.adjusted(8, 8, -8, -8)
        text_w = 44
        bar = QRectF(rect.left(), rect.center().y() - 4, max(rect.width() - text_w, 10), 8)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(128, 128, 128, 60))
        painter.drawRoundedRect(bar, 4, 4)
        painter.setBrush(QColor("#2563eb"))
        painter.drawRoundedRect(QRectF(bar.left(), bar.top(), bar.width() * max(min(share, 1.0), 0.0), bar.height()), 4, 4)
        painter.setPen(option.palette.text().color())
        painter.drawText(QRectF(bar.right() + 4, rect.top(), text_w - 4, rect.height()),
                         int(Qt.AlignRight | Qt.AlignVCenter), f"{share * 100:.0f}%")
        painter.restore()


class OrdersModel(ListTableModel):
    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if index.isValid():
            if role == Qt.TextAlignmentRole and index.column() in RIGHT_COLUMNS:
                return RIGHT
            if index.column() == 1 and role == Qt.FontRole:
                font = QFont()
                font.setBold(True)
                return font
            if role == Qt.BackgroundRole:
                kind = order_kind(self.row_object(index.row()))
                if kind != KIND_NORMAL:
                    c = QColor(KIND_COLORS[kind])
                    return QColor(c.red(), c.green(), c.blue(), 22)
        return super().data(index, role)


class ConsumptionModel(ListTableModel):
    """Materialy zuzyte w zaznaczonym zleceniu + koszt wg sredniej ceny zakupu."""

    def __init__(self) -> None:
        super().__init__([Column(h, lambda r: "") for h in LINE_HEADERS])
        self.cost_getter: Callable[[int], float | None] = lambda _mid: None

    def unit_cost(self, row) -> float | None:
        return self.cost_getter(row.material_id)

    def line_cost(self, row) -> float | None:
        cost = self.unit_cost(row)
        return None if cost is None else cost * row.quantity

    def share(self, row) -> float | None:
        total = sum(c for c in (self.line_cost(r) for r in self._rows) if c is not None)
        cost = self.line_cost(row)
        return None if cost is None or total <= 0 else cost / total

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        if role == Qt.TextAlignmentRole:
            return RIGHT if index.column() in LINE_RIGHT_COLUMNS else None
        row = self._rows[index.row()]
        col = index.column()
        if col == 5:
            if role == Qt.UserRole:
                return self.share(row)
            return "—" if role == Qt.DisplayRole and self.share(row) is None else None
        if role == Qt.ForegroundRole and col == 1 and (getattr(row, "waste", 0.0) or 0.0) > 1e-9:
            return QColor("#d97706")
        if role != Qt.DisplayRole:
            return None
        if col == 0:
            return row.material_name
        if col == 1:
            waste = getattr(row, "waste", 0.0) or 0.0
            return fmt_qty(row.quantity) + (f"  (w tym odpad {fmt_qty(waste)})" if waste > 1e-9 else "")
        if col == 2:
            return row.unit
        if col == 3:
            cost = self.unit_cost(row)
            return "—" if cost is None else fmt_currency(cost)
        cost = self.line_cost(row)
        return "—" if cost is None else fmt_currency(cost)


class ProductionView(QWidget):
    """Zakładka Historia produkcji: filtr (szukaj + okres), lista zleceń i pod nią
    karta zaznaczonego zlecenia - zużyte materiały i koszt wg średniej ceny zakupu.

    cost_getter(material_id) -> średnia cena zakupu albo None (brak historii zakupów).
    Udostępnia: model, table, proxy (jak inne zakładki w MainWindow)."""

    def __init__(self, on_delete: Callable | None = None,
                 cost_getter: Callable[[int], float | None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._cost_getter = cost_getter or (lambda _mid: None)
        self._by_order: dict[int, list] = {}
        self._restore_id: int | None = None

        columns = [
            Column("Data",       lambda o: str(o.created_at)[:16]),
            Column("Produkt",    lambda o: o.product_name),
            Column("Rodzaj",     lambda o: order_kind(o)),
            Column("Ilość",      lambda o: fmt_qty(o.quantity)),
            Column("Materiały",  lambda o: self._materials_summary(o)),
            Column("Koszt mat.", lambda o: self._order_cost_text(o)),
            Column("Koszt / szt.", lambda o: self._unit_cost_text(o)),
            Column("Notatka",    lambda o: self._plain_note(o)),
        ]
        self.model = OrdersModel(columns)
        self.proxy = _OrdersProxy(self._order_cost, lambda o: len(self._by_order.get(o.id, [])), date_column=0)
        self.proxy.setSourceModel(self.model)

        self.table = PieselTableView(
            empty_text="Brak zleceń produkcyjnych w wybranym okresie — dodaj pierwsze przyciskiem „+ Utwórz produkcję”",
            on_delete_request=on_delete,
        )
        self.table.setModel(self.proxy)
        self.table.sortByColumn(0, Qt.DescendingOrder)
        self.table.setItemDelegateForColumn(COL_KIND, KindPillDelegate(self.table))
        self.table.setItemDelegateForColumn(0, AccentStripeDelegate(
            lambda idx: order_kind(self.model.row_object(self.proxy.mapToSource(idx).row())), self.table))
        head = self.table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeToContents)
        head.setSectionResizeMode(1, QHeaderView.Stretch)
        head.setSectionResizeMode(7, QHeaderView.Stretch)

        filter_bar = DateFilterBar(self.proxy, search_placeholder="Szukaj (produkt, notatka…)")
        self._kpis: dict[str, QLabel] = {}
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(8)
        for key, caption in (("count", "Zlecenia"), ("units", "Wyprodukowano (suma ilości)"),
                             ("cost", "Koszt materiałów"), ("avg", "Średni koszt zlecenia")):
            kpi_row.addWidget(self._kpi_card(key, caption))

        top = QWidget()
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(6)
        top_lay.addLayout(kpi_row)
        top_lay.addWidget(filter_bar)
        top_lay.addWidget(self.table, 1)

        # --- karta zlecenia ---
        self._placeholder = QLabel("Zaznacz zlecenie na liście, aby zobaczyć zużyte materiały.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)

        self._title = QLabel("")
        self._title.setStyleSheet("font-size:17px;font-weight:700;")
        self._title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._date = QLabel("")
        self._date.setObjectName("subtitle")
        self._chip = QLabel("")
        self._batch = QLabel("")
        self._batch.setWordWrap(True)
        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setTextInteractionFlags(Qt.TextSelectableByMouse)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.addWidget(self._title)
        title_row.addWidget(self._chip)
        title_row.addWidget(self._date)
        title_row.addStretch(1)

        header_card = QFrame()
        header_card.setObjectName("orderHeader")
        header_card.setStyleSheet("QFrame#orderHeader{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(header_card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(2)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._batch)
        card_lay.addWidget(self._note)

        self.lines_model = ConsumptionModel()
        self.lines_model.cost_getter = self._cost_getter
        self.lines_table = PieselTableView(
            empty_text="Brak zapisu zużycia materiałów dla tego zlecenia (starsze zlecenie sprzed wprowadzenia zapisu)")
        self.lines_table.setModel(self.lines_model)
        self.lines_table.setSortingEnabled(False)
        self.lines_table.setItemDelegateForColumn(5, ShareBarDelegate(self.lines_table))
        self.lines_table.verticalHeader().setVisible(False)
        header = self.lines_table.horizontalHeader()
        header.setSectionsMovable(False)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.Stretch)

        self._footer_left = QLabel("")
        self._footer_left.setObjectName("subtitle")
        self._footer_total = QLabel("")       # zachowane dla zgodnosci; kafelki pokazuja wartosci
        self._footer_total.setVisible(False)
        tiles = QHBoxLayout()
        tiles.setSpacing(8)
        self._tiles: dict[str, QLabel] = {}
        for key, caption in (("cost", "Koszt materiałów"), ("unit", "Koszt na 1 szt."),
                             ("lines", "Materiałów"), ("waste", "Odpad (wartość)")):
            tiles.addWidget(self._tile(key, caption))
        footer = QVBoxLayout()
        footer.setSpacing(4)
        footer.addLayout(tiles)
        footer.addWidget(self._footer_left)

        detail = QWidget()
        detail_lay = QVBoxLayout(detail)
        detail_lay.setContentsMargins(0, 0, 0, 0)
        detail_lay.setSpacing(6)
        detail_lay.addWidget(header_card)
        detail_lay.addWidget(self.lines_table, 1)
        detail_lay.addLayout(footer)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._placeholder)   # 0
        self._stack.addWidget(detail)              # 1
        self._stack.setMinimumHeight(190)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self._stack)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)
        splitter.setChildrenCollapsible(False)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(splitter)

        for sig in (self.proxy.rowsInserted, self.proxy.rowsRemoved, self.proxy.layoutChanged):
            sig.connect(lambda *_: self._update_summary())
        self.proxy.modelAboutToBeReset.connect(self._remember_selection)
        self.proxy.modelReset.connect(self._on_model_reset)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.update_card())

        self._update_summary()
        self.update_card()

    def _tile(self, key: str, caption: str) -> QFrame:
        tile = QFrame()
        tile.setObjectName("detailTile")
        tile.setStyleSheet("QFrame#detailTile{border:1px solid palette(mid);border-radius:8px;}")
        lay = QVBoxLayout(tile)
        lay.setContentsMargins(12, 4, 12, 4)
        lay.setSpacing(0)
        name = QLabel(caption)
        name.setObjectName("subtitle")
        value = QLabel("—")
        value.setStyleSheet("font-size:15px;font-weight:700;")
        lay.addWidget(name)
        lay.addWidget(value)
        self._tiles[key] = value
        return tile

    def _kpi_card(self, key: str, caption: str) -> QFrame:
        card = QFrame()
        card.setObjectName("kpiCard")
        card.setStyleSheet("QFrame#kpiCard{border:1px solid palette(mid);border-radius:8px;}")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 6, 12, 6)
        lay.setSpacing(0)
        name = QLabel(caption)
        name.setObjectName("subtitle")
        value = QLabel("—")
        value.setStyleSheet("font-size:16px;font-weight:700;")
        lay.addWidget(name)
        lay.addWidget(value)
        self._kpis[key] = value
        return card

    # ------------------------------------------------------------------
    # Dane i obliczenia
    # ------------------------------------------------------------------

    def set_data(self, orders: Sequence, consumptions: Sequence) -> None:
        by_order: dict[int, list] = {}
        for c in consumptions:
            by_order.setdefault(c.order_id, []).append(c)
        self._by_order = by_order
        self.model.set_rows(list(orders))

    def _order_cost(self, order) -> float | None:
        """Koszt materialow zlecenia wg sredniej ceny zakupu; None gdy brak zapisu zuzycia
        albo zaden material nie ma ceny."""
        lines = self._by_order.get(order.id, [])
        costs = [self._cost_getter(l.material_id) for l in lines]
        known = [c * l.quantity for c, l in zip(costs, lines) if c is not None]
        return sum(known) if known else None

    def _materials_summary(self, order) -> str:
        n = len(self._by_order.get(order.id, []))
        return str(n) if n else "—"

    def _unit_cost_text(self, order) -> str:
        cost = self._order_cost(order)
        return "—" if cost is None or not order.quantity else fmt_currency(cost / order.quantity)

    @staticmethod
    def _plain_note(order) -> str:
        """Notatka bez technicznego znacznika partii (rodzaj widac w osobnej kolumnie)."""
        note = (order.note or "").replace(" · ", " ").strip()
        return BATCH_RE.sub("", note).strip(" ·") if BATCH_RE.search(note) else (order.note or "")

    def _batch_siblings(self, order) -> list:
        m = BATCH_RE.search(order.note or "")
        if not m:
            return []
        tag = m.group(0)
        return [o for o in (self.model.row_object(i) for i in range(self.model.rowCount()))
                if tag in (o.note or "")]

    def _order_cost_text(self, order) -> str:
        cost = self._order_cost(order)
        return "—" if cost is None else fmt_currency(cost)

    def selected_order(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row())

    # ------------------------------------------------------------------
    # Zaznaczenie i odświeżanie
    # ------------------------------------------------------------------

    def _remember_selection(self) -> None:
        order = self.selected_order()
        self._restore_id = order.id if order else None

    def _on_model_reset(self) -> None:
        """Po odświeżeniu zaznacza to samo zlecenie; przy pierwszym wypełnieniu - najnowsze."""
        self._update_summary()
        target, self._restore_id = self._restore_id, None
        select = None
        for r in range(self.proxy.rowCount()):
            src = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            if target is not None and self.model.row_object(src).id == target:
                select = r
                break
        if select is None and target is None and self.proxy.rowCount():
            select = 0
        if select is not None:
            self.table.selectRow(select)
        self.update_card()

    def _update_summary(self) -> None:
        count = self.proxy.rowCount()
        units = cost = 0.0
        for r in range(count):
            order = self.model.row_object(self.proxy.mapToSource(self.proxy.index(r, 0)).row())
            units += order.quantity
            cost += self._order_cost(order) or 0.0
        self._kpis["count"].setText(str(count))
        self._kpis["units"].setText(fmt_qty(units, 0) if count else "—")
        self._kpis["cost"].setText(fmt_currency(cost) if count else "—")
        self._kpis["avg"].setText(fmt_currency(cost / count) if count else "—")


    def update_card(self) -> None:
        order = self.selected_order()
        if order is None:
            self._stack.setCurrentIndex(0)
            return
        self._stack.setCurrentIndex(1)
        self._title.setText(f"{order.product_name} × {fmt_qty(order.quantity)}")
        self._date.setText(str(order.created_at)[:16])
        kind = order_kind(order)
        color = KIND_COLORS[kind]
        self._chip.setText(kind)
        self._chip.setStyleSheet(f"color:{color};border:1px solid {color};border-radius:9px;padding:1px 9px;font-weight:600;")
        siblings = [o for o in self._batch_siblings(order) if o.id != order.id]
        if siblings:
            self._batch.setText("W tej samej partii: " + "  ·  ".join(f"{o.product_name} × {fmt_qty(o.quantity)}" for o in siblings))
        elif kind == KIND_SEMI:
            self._batch.setText("Półprodukt dowyprodukowany automatycznie na potrzeby innego zlecenia.")
        self._batch.setVisible(bool(siblings) or kind == KIND_SEMI)
        note = self._plain_note(order)
        self._note.setText(note)
        self._note.setVisible(bool(note) and kind != KIND_SEMI)

        lines = self._by_order.get(order.id, [])
        self.lines_model.set_rows(lines)

        if not lines:
            self._footer_left.setText("")
            for t in self._tiles.values():
                t.setText("—")
            return
        missing = sum(1 for l in lines if self._cost_getter(l.material_id) is None)
        total = self._order_cost(order)
        self._footer_left.setText("Koszt wg średniej ceny zakupu materiałów"
                                  + (f" · {missing} poz. bez ceny (nie wliczone)" if missing else ""))
        per_unit = (total / order.quantity) if (total is not None and order.quantity) else None
        waste_value = sum((self._cost_getter(l.material_id) or 0.0) * (getattr(l, "waste", 0.0) or 0.0) for l in lines)
        has_waste = any((getattr(l, "waste", 0.0) or 0.0) > 1e-9 for l in lines)
        self._tiles["cost"].setText(fmt_currency(total) if total is not None else "—")
        self._tiles["unit"].setText(fmt_currency(per_unit) if per_unit is not None else "—")
        self._tiles["lines"].setText(str(len(lines)))
        self._tiles["waste"].setText(fmt_currency(waste_value) if has_waste else "brak")


class _OrdersProxy(DateRangeProxyModel):
    """Filtr dat + tekstu; ilość, liczba materiałów i koszt sortują się liczbowo."""

    def __init__(self, cost_fn: Callable, count_fn: Callable, date_column: int = 0, parent=None) -> None:
        super().__init__(date_column, parent)
        self._cost_fn = cost_fn
        self._count_fn = count_fn

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        col = left.column()
        if col in (COL_QTY, COL_MATERIALS, COL_COST, COL_UNIT_COST):
            model = self.sourceModel()
            a, b = model.row_object(left.row()), model.row_object(right.row())
            if col == COL_QTY:
                return a.quantity < b.quantity
            if col == COL_MATERIALS:
                return self._count_fn(a) < self._count_fn(b)
            if col == COL_UNIT_COST:
                ua = (self._cost_fn(a) or 0.0) / a.quantity if a.quantity else 0.0
                ub = (self._cost_fn(b) or 0.0) / b.quantity if b.quantity else 0.0
                return ua < ub
            return (self._cost_fn(a) or 0.0) < (self._cost_fn(b) or 0.0)
        return super().lessThan(left, right)
