from __future__ import annotations

import unicodedata
from dataclasses import dataclass, field
from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .formatters import fmt_currency, fmt_qty, item_label
from .models import Column, ListTableModel
from .table_view import PieselTableView

WARN_COLOR = "#d97706"   # czytelne na jasnych i ciemnych motywach
NEG_COLOR = "#dc2626"
RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)

LINE_HEADERS = ["Składnik", "Ilość na 1 szt.", "Śr. cena zakupu", "Koszt na 1 szt.", "Na stanie"]
LINE_RIGHT_COLUMNS = {1, 2, 3, 4}


def _fold(text: str) -> str:
    text = str(text or "").lower().replace("ł", "l")
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


@dataclass
class RecipeGroup:
    """Produkt razem z jego skladnikami (obiekty RecipeLine)."""
    product: object
    lines: list = field(default_factory=list)


class _GroupsModel(ListTableModel):
    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        group = self._rows[index.row()]
        col = index.column()
        if role == Qt.TextAlignmentRole and col in (1, 2):
            return RIGHT
        if role == Qt.ForegroundRole and col == 1 and not group.lines:
            return QColor(WARN_COLOR)
        return super().data(index, role)


class _GroupsProxy(QSortFilterProxyModel):
    """Szukanie po nazwie/kodzie produktu i skladnikach; liczba skladnikow i koszt sortuja sie liczbowo."""

    def __init__(self, cost_fn: Callable, parent=None) -> None:
        super().__init__(parent)
        self._cost_fn = cost_fn
        self._tokens: list[str] = []

    def set_search(self, text: str) -> None:
        self._tokens = _fold(text).split()
        self.invalidateFilter()

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if not self._tokens:
            return True
        g = self.sourceModel().row_object(source_row)
        hay = _fold(f"{g.product.name} {getattr(g.product, 'sku', '')} "
                    + " ".join(l.material_name for l in g.lines))
        return all(tok in hay for tok in self._tokens)

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        col = left.column()
        model = self.sourceModel()
        a, b = model.row_object(left.row()), model.row_object(right.row())
        if col == 1:
            return len(a.lines) < len(b.lines)
        if col == 2:
            return (self._cost_fn(a) or 0.0) < (self._cost_fn(b) or 0.0)
        return _fold(a.product.name) < _fold(b.product.name)


class _LinesModel(ListTableModel):
    """Skladniki wybranego produktu (RecipeLine) z cena, kosztem i stanem materialu."""

    def __init__(self, view: "RecipesView") -> None:
        super().__init__([Column(h, lambda r: "") for h in LINE_HEADERS])
        self._view = view

    def data(self, index: QModelIndex, role: int = Qt.DisplayRole):
        if not index.isValid():
            return None
        line = self._rows[index.row()]
        col = index.column()
        v = self._view
        if role == Qt.TextAlignmentRole:
            return RIGHT if col in LINE_RIGHT_COLUMNS else None
        if role == Qt.ForegroundRole and col == 4:
            stock = v.material_stock(line.material_id)
            if stock is not None and stock < v.line_quantity(line) and not v.is_semi(line.material_id):
                return QColor(NEG_COLOR)   # nie starcza nawet na 1 szt.
            return None
        if role != Qt.DisplayRole:
            return None
        unit = v.material_unit(line.material_id)
        waste = v.waste_getter(line.id)
        if col == 0:
            return line.material_name + (" (półprodukt)" if v.is_semi(line.material_id) else "")
        if col == 1:
            text = f"{fmt_qty(line.quantity_per_unit)} {unit}".strip()
            return text + (f"  +{fmt_qty(waste, 1)}% odpadu" if waste else "")
        price = v.cost_getter(line.material_id)
        if col == 2:
            return "—" if price is None else fmt_currency(price)
        if col == 3:
            return "—" if price is None else fmt_currency(price * v.line_quantity(line))
        stock = v.material_stock(line.material_id)
        return "—" if stock is None else f"{fmt_qty(stock)} {unit}".strip()


class RecipesView(QWidget):
    """Zakładka Receptury: po lewej produkty (z liczbą składników i kosztem na 1 szt.),
    po prawej składniki zaznaczonego produktu, koszt materiałów na 1 szt. i informacja,
    ile sztuk da się wyprodukować z obecnego stanu magazynu.

    Udostępnia: lines_model, lines_table (tabela składników - na niej działa Delete
    i „Usuń zaznaczone”), products_table, selected_product(), selected_line()."""

    def __init__(self, on_delete: Callable | None = None, on_edit: Callable | None = None,
                 cost_getter: Callable[[int], float | None] | None = None,
                 waste_getter: Callable[[int], float] | None = None,
                 producible_getter: Callable[[int], int | None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self.cost_getter = cost_getter or (lambda _mid: None)
        self.waste_getter = waste_getter or (lambda _line_id: 0.0)      # id linii -> odpad %
        self.producible_getter = producible_getter                       # id produktu -> ile sztuk (wielopoziomowo)
        self._materials: dict[int, object] = {}
        self._restore_id: int | None = None

        # --- lista produktow ---
        columns = [
            Column("Produkt",       lambda g: item_label(g.product)),
            Column("Składników",    lambda g: len(g.lines) if g.lines else "brak"),
            Column("Koszt na 1 szt.", lambda g: self._group_cost_text(g)),
        ]
        self.groups_model = _GroupsModel(columns)
        self.groups_proxy = _GroupsProxy(self._group_cost)
        self.groups_proxy.setSourceModel(self.groups_model)

        self.products_table = PieselTableView(
            empty_text="Brak produktów — dodaj produkt gotowy w Magazynie")
        self.products_table.setModel(self.groups_proxy)
        self.products_table.sortByColumn(0, Qt.AscendingOrder)
        ph = self.products_table.horizontalHeader()
        ph.setSectionResizeMode(QHeaderView.ResizeToContents)
        ph.setSectionResizeMode(0, QHeaderView.Stretch)

        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj produktu lub składnika…")
        self._search.setClearButtonEnabled(True)
        self._search.textChanged.connect(self.groups_proxy.set_search)

        left = QWidget()
        left_lay = QVBoxLayout(left)
        left_lay.setContentsMargins(0, 0, 0, 0)
        left_lay.setSpacing(6)
        left_lay.addWidget(self._search)
        left_lay.addWidget(self.products_table, 1)

        # --- szczegoly produktu ---
        self._placeholder = QLabel("Zaznacz produkt po lewej, aby zobaczyć jego recepturę.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)

        self._title = QLabel("")
        self._title.setStyleSheet("font-size:17px;font-weight:700;")
        self._title.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._subtitle = QLabel("")
        self._subtitle.setObjectName("subtitle")

        header_card = QFrame()
        header_card.setObjectName("recipeHeader")
        header_card.setStyleSheet("QFrame#recipeHeader{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(header_card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(2)
        card_lay.addWidget(self._title)
        card_lay.addWidget(self._subtitle)

        self.lines_model = _LinesModel(self)
        self.lines_proxy = QSortFilterProxyModel(self)
        self.lines_proxy.setSourceModel(self.lines_model)
        self.lines_table = PieselTableView(
            empty_text="Ten produkt nie ma jeszcze receptury — dodaj składnik przyciskiem „+ Dodaj składnik”",
            on_edit_request=on_edit,
            on_delete_request=on_delete,
        )
        self.lines_table.setModel(self.lines_proxy)
        self.lines_table.setSortingEnabled(False)
        self.lines_table.verticalHeader().setVisible(False)
        lh = self.lines_table.horizontalHeader()
        lh.setSectionsMovable(False)
        lh.setStretchLastSection(False)
        lh.setSectionResizeMode(QHeaderView.ResizeToContents)
        lh.setSectionResizeMode(0, QHeaderView.Stretch)

        self._hint = QLabel("Dwuklik na składniku zmienia jego ilość i odpad. Składnikiem może być półprodukt — brakujący zostanie dowyprodukowany automatycznie.")
        self._hint.setObjectName("subtitle")
        self._can_make = QLabel("")
        self._cost_total = QLabel("")
        self._cost_total.setStyleSheet("font-size:15px;font-weight:700;")
        footer = QHBoxLayout()
        footer.addWidget(self._can_make)
        footer.addStretch(1)
        footer.addWidget(self._cost_total)

        detail = QWidget()
        detail_lay = QVBoxLayout(detail)
        detail_lay.setContentsMargins(0, 0, 0, 0)
        detail_lay.setSpacing(6)
        detail_lay.addWidget(header_card)
        detail_lay.addWidget(self.lines_table, 1)
        detail_lay.addWidget(self._hint)
        detail_lay.addLayout(footer)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._placeholder)   # 0
        self._stack.addWidget(detail)              # 1

        splitter = QSplitter(Qt.Horizontal)
        splitter.addWidget(left)
        splitter.addWidget(self._stack)
        splitter.setStretchFactor(0, 2)
        splitter.setStretchFactor(1, 3)
        splitter.setChildrenCollapsible(False)
        left.setMinimumWidth(260)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(splitter)

        self.groups_proxy.modelAboutToBeReset.connect(self._remember_selection)
        self.groups_proxy.modelReset.connect(self._on_model_reset)
        self.products_table.selectionModel().selectionChanged.connect(lambda *_: self.update_card())
        self.update_card()

    # ------------------------------------------------------------------
    # Dane i obliczenia
    # ------------------------------------------------------------------

    def set_data(self, recipes: Sequence, products: Sequence, materials: Sequence = ()) -> None:
        """recipes: list_recipes(); products: pozycje typu produkt (takze te bez receptury);
        materials: pozycje typu material (stan i jednostka)."""
        self._materials = {m.id: m for m in materials}
        groups = {p.id: RecipeGroup(p) for p in products}
        for line in recipes:
            group = groups.get(line.product_id)
            if group is not None:
                group.lines.append(line)
        self.groups_model.set_rows(list(groups.values()))

    def material_unit(self, material_id: int) -> str:
        m = self._materials.get(material_id)
        return (m.unit or "") if m is not None else ""

    def material_stock(self, material_id: int) -> float | None:
        m = self._materials.get(material_id)
        return None if m is None else m.stock_quantity

    def line_quantity(self, line) -> float:
        """Ilosc na 1 szt. razem z odpadem."""
        return line.quantity_per_unit * (1 + (self.waste_getter(line.id) or 0.0) / 100)

    def is_semi(self, item_id: int) -> bool:
        m = self._materials.get(item_id)
        return getattr(m, "item_type", "") == "produkt"

    def _line_cost(self, line) -> float | None:
        price = self.cost_getter(line.material_id)
        return None if price is None else price * self.line_quantity(line)

    def _group_cost(self, group: RecipeGroup) -> float | None:
        costs = [self._line_cost(l) for l in group.lines]
        known = [c for c in costs if c is not None]
        return sum(known) if known else None

    def _group_cost_text(self, group: RecipeGroup) -> str:
        cost = self._group_cost(group)
        return "—" if cost is None else fmt_currency(cost)

    def selected_group(self) -> RecipeGroup | None:
        rows = self.products_table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.groups_model.row_object(self.groups_proxy.mapToSource(rows[0]).row())

    def selected_product(self):
        group = self.selected_group()
        return group.product if group else None

    def selected_line(self):
        rows = self.lines_table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.lines_model.row_object(self.lines_proxy.mapToSource(rows[0]).row())

    # ------------------------------------------------------------------
    # Zaznaczenie i odświeżanie
    # ------------------------------------------------------------------

    def _remember_selection(self) -> None:
        product = self.selected_product()
        self._restore_id = product.id if product else None

    def _on_model_reset(self) -> None:
        """Po odświeżeniu zaznacza ten sam produkt; przy pierwszym wypełnieniu - pierwszy z listy."""
        target, self._restore_id = self._restore_id, None
        select = None
        for r in range(self.groups_proxy.rowCount()):
            src = self.groups_proxy.mapToSource(self.groups_proxy.index(r, 0)).row()
            if target is not None and self.groups_model.row_object(src).product.id == target:
                select = r
                break
        if select is None and target is None and self.groups_proxy.rowCount():
            select = 0
        if select is not None:
            self.products_table.selectRow(select)
        self.update_card()

    def update_card(self) -> None:
        group = self.selected_group()
        if group is None:
            self._stack.setCurrentIndex(0)
            return
        self._stack.setCurrentIndex(1)
        product = group.product
        self._title.setText(product.name)
        code = f"Kod {product.sku}  ·  " if getattr(product, "sku", "") else ""
        self._subtitle.setText(f"{code}Składników: {len(group.lines)}" if group.lines else f"{code}Brak receptury")

        self.lines_model.set_rows(list(group.lines))
        self._hint.setVisible(bool(group.lines))

        if not group.lines:
            self._can_make.setText("")
            self._cost_total.setText("")
            return

        # ile sztuk da sie zrobic z obecnych stanow (wielopoziomowo: serwis uwzglednia polprodukty)
        if self.producible_getter is not None:
            deep = self.producible_getter(product.id)
            if deep is not None:
                self._can_make.setText(f"Z obecnego stanu można wyprodukować: {fmt_qty(deep, 0)} szt."
                                       + (" (z półproduktami)" if any(self.is_semi(l.material_id) for l in group.lines) else ""))
                self._can_make.setStyleSheet(f"color:{NEG_COLOR};" if deep < 1 else "")
                self._show_cost(group)
                return
        limit: float | None = None
        limiting = ""
        for line in group.lines:
            stock = self.material_stock(line.material_id)
            if stock is None or line.quantity_per_unit <= 0:
                continue
            possible = stock / self.line_quantity(line)
            if limit is None or possible < limit:
                limit, limiting = possible, line.material_name
        if limit is None:
            self._can_make.setText("")
        else:
            self._can_make.setText(f"Z obecnego stanu można wyprodukować: {fmt_qty(int(limit + 1e-9), 0)} szt."
                                   + f" (ogranicza: {limiting})")
            self._can_make.setStyleSheet(f"color:{NEG_COLOR};" if limit < 1 else "")

        self._show_cost(group)

    def _show_cost(self, group: RecipeGroup) -> None:
        missing = sum(1 for l in group.lines if self.cost_getter(l.material_id) is None)
        total = self._group_cost(group)
        if total is None:
            self._cost_total.setText("Koszt materiałów na 1 szt.: —")
        else:
            text = f"Koszt materiałów na 1 szt.: {fmt_currency(total)}"
            if missing:
                text += f"  (bez ceny: {missing})"
            self._cost_total.setText(text)
