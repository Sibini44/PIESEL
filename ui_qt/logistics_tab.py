from __future__ import annotations

import csv
from datetime import date, timedelta

from PySide6.QtCore import QDate, QSortFilterProxyModel, Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mini_erp.logistics_service import LogisticsError, LogisticsService
from ui_qt.dialogs import BaseDialog, ask_yes_no, _save_cancel_buttons as save_cancel_buttons
from ui_qt.formatters import fmt_currency, fmt_currency_signed, fmt_qty
from ui_qt.models import Column, EditableColumn, EditableListTableModel, ListTableModel
from ui_qt.searchable_combo import SearchableItemCombo
from ui_qt.tab_helpers import (
    NEG_COLOR,
    POS_COLOR,
    ColoredListTableModel,
    add_button,
    add_more_menu,
    enable_on_selection,
    fmt_qty_signed,
    month_label,
    parse_float,
    selected_object,
)
from ui_qt.table_view import PieselTableView

# Wartosci zapisywane w bazie -> etykiety czytelne dla uzytkownika
PERIOD_LABELS = {
    "zmiana": "zmianę",
    "dzień": "dzień",
    "tydzień": "tydzień",
    "szt_produkcji": "sztukę produkcji",
}


def _period(value: str) -> str:
    return PERIOD_LABELS.get(value, value)


def _unit_price(value: float) -> str:
    """Cena jednostkowa: 2 miejsca po przecinku, a wiecej tylko gdy cena ich wymaga (np. 0,0125 zł)."""
    if abs(value - round(value, 2)) < 1e-9:
        return fmt_currency(value)
    return f"{value:.4f}".rstrip("0").replace(".", ",") + " zł"


# ---------------------------------------------------------------------------
# Filtr dat (wspolny dla dziennika zuzycia i raportu kosztow)
# ---------------------------------------------------------------------------

DATE_PRESETS = ["Ten miesiąc", "Poprzedni miesiąc", "Ostatnie 30 dni", "Ten rok", "Cały okres", "Własny zakres"]
_CUSTOM = len(DATE_PRESETS) - 1


def preset_range(index: int, today: date | None = None) -> tuple[date | None, date | None]:
    today = today or date.today()
    first = today.replace(day=1)
    if index == 0:
        return first, today
    if index == 1:
        last_prev = first - timedelta(days=1)
        return last_prev.replace(day=1), last_prev
    if index == 2:
        return today - timedelta(days=29), today
    if index == 3:
        return today.replace(month=1, day=1), today
    return None, None


class DateRangeBar(QWidget):
    """Wybor okresu: gotowe zakresy + wlasne daty Od/Do. Sygnal changed po kazdej zmianie."""

    changed = Signal()

    def __init__(self, default_preset: int = 0, parent=None) -> None:
        super().__init__(parent)
        self._preset = QComboBox()
        self._preset.addItems(DATE_PRESETS)
        self._from = QDateEdit()
        self._to = QDateEdit()
        for edit in (self._from, self._to):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("dd.MM.yyyy")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(6)
        lay.addWidget(QLabel("Okres:"))
        lay.addWidget(self._preset)
        lay.addWidget(QLabel("Od:"))
        lay.addWidget(self._from)
        lay.addWidget(QLabel("Do:"))
        lay.addWidget(self._to)
        self._preset.currentIndexChanged.connect(self._on_preset)
        self._from.dateChanged.connect(self._on_dates)
        self._to.dateChanged.connect(self._on_dates)
        self._preset.setCurrentIndex(default_preset)
        self._on_preset()

    def _set_dates(self, start: date | None, end: date | None) -> None:
        for edit, value in ((self._from, start), (self._to, end)):
            edit.blockSignals(True)
            if value is not None:
                edit.setDate(QDate(value.year, value.month, value.day))
            edit.setEnabled(value is not None or self._preset.currentIndex() == _CUSTOM)
            edit.blockSignals(False)

    def _on_preset(self, *_args) -> None:
        index = self._preset.currentIndex()
        if index == _CUSTOM:
            for edit in (self._from, self._to):
                edit.setEnabled(True)
        else:
            start, end = preset_range(index)
            self._set_dates(start, end)
            for edit in (self._from, self._to):
                edit.setEnabled(False)
        self.changed.emit()

    def _on_dates(self, *_args) -> None:
        if self._preset.currentIndex() != _CUSTOM:
            self._preset.blockSignals(True)
            self._preset.setCurrentIndex(_CUSTOM)
            self._preset.blockSignals(False)
        self.changed.emit()

    def range(self) -> tuple[str, str]:
        """(od, do) jako RRRR-MM-DD; pusty tekst = bez ograniczenia ("Cały okres")."""
        if self._preset.currentIndex() == len(DATE_PRESETS) - 2:
            return "", ""
        start = self._from.date().toString("yyyy-MM-dd")
        end = self._to.date().toString("yyyy-MM-dd")
        return (start, end) if start <= end else (end, start)

    def label(self) -> str:
        start, end = self.range()
        return "cały okres" if not start and not end else f"{start} – {end}"


# ---------------------------------------------------------------------------
# Dialogi
# ---------------------------------------------------------------------------

class LogisticsItemDialog(BaseDialog):
    def __init__(self, item=None, categories=(), parent=None):
        super().__init__(parent)
        self.setWindowTitle("Edytuj pozycję" if item else "Nowa pozycja logistyki")
        self.setMinimumWidth(400)
        self.result_data = None

        self.name_edit     = QLineEdit(item.name     if item else "")
        self.name_edit.setPlaceholderText("np. Rękawice robocze, Taśma pakowa")
        self.unit_edit     = QLineEdit(item.unit     if item else "szt.")
        self.category_edit = QLineEdit(item.category if item else "")
        self.category_edit.setPlaceholderText("np. BHP, Opakowania")
        if categories:
            completer = QCompleter(list(categories), self.category_edit)
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            self.category_edit.setCompleter(completer)
        self.note_edit     = QLineEdit(item.note     if item else "")

        self.cpu_spin = QDoubleSpinBox()
        self.cpu_spin.setRange(0, 1_000_000)
        self.cpu_spin.setDecimals(4)
        self.cpu_spin.setSuffix(" zł / jedn.")
        self.cpu_spin.setValue(item.cost_per_unit if item else 0.0)

        form = QFormLayout()
        form.addRow("Nazwa*",           self.name_edit)
        form.addRow("Jednostka",        self.unit_edit)
        form.addRow("Kategoria",        self.category_edit)
        form.addRow("Cena / jednostka", self.cpu_spin)
        form.addRow("Notatka",          self.note_edit)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(save_cancel_buttons(self._save, self.reject))
        self.name_edit.setFocus()

    def _save(self):
        if not self.name_edit.text().strip():
            self.show_error("Podaj nazwę pozycji.", self.name_edit)
            return
        self.result_data = dict(
            name=self.name_edit.text().strip(),
            unit=self.unit_edit.text().strip() or "szt.",
            category=self.category_edit.text().strip(),
            cost_per_unit=self.cpu_spin.value(),
            note=self.note_edit.text().strip(),
        )
        self.accept()


class NormDialog(BaseDialog):
    PERIODS = list(PERIOD_LABELS)

    def __init__(self, items, preselect=None, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Ustaw normę zużycia")
        self.setMinimumWidth(400)
        self.result_data = None

        self.item_combo = SearchableItemCombo()
        self.item_combo.set_items(items, label_fn=lambda it: it.display)
        if preselect:
            match = next((it for it in items if it.id == preselect.id), None)
            if match is not None:
                self.item_combo.select_object(match)

        self.qty_spin = QDoubleSpinBox()
        self.qty_spin.setRange(0.001, 100_000)
        self.qty_spin.setDecimals(3)
        self.qty_spin.setValue(1)

        self.period_combo = QComboBox()
        for value in self.PERIODS:
            self.period_combo.addItem(PERIOD_LABELS[value], value)

        form = QFormLayout()
        form.addRow("Pozycja",  self.item_combo)
        form.addRow("Norma",    self.qty_spin)
        form.addRow("Na każdą", self.period_combo)

        info = QLabel("Przykład: 2 rolki na zmianę, 1 para rękawic na dzień")
        info.setObjectName("subtitle")

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(info)
        lay.addWidget(save_cancel_buttons(self._save, self.reject))
        self.qty_spin.setFocus()
        self.qty_spin.selectAll()

    def _save(self):
        it = self.item_combo.selected_object()
        if not it:
            self.show_error("Wybierz pozycję.", self.item_combo)
            return
        self.result_data = dict(
            item_id=it.id,
            norm_qty=self.qty_spin.value(),
            norm_per=self.period_combo.currentData(),
        )
        self.accept()


class UsageDialog(BaseDialog):
    def __init__(self, items, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Dodaj zużycie")
        self.setMinimumWidth(420)
        self.result_data = None

        self.item_combo = SearchableItemCombo()
        self.item_combo.set_items(items, label_fn=lambda it: it.display)

        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")

        self.qty_spin = QDoubleSpinBox()
        self.qty_spin.setRange(0.001, 1_000_000)
        self.qty_spin.setDecimals(3)
        self.qty_spin.setValue(1)

        self.note_edit = QLineEdit()

        self.cost_spin = QDoubleSpinBox()
        self.cost_spin.setRange(0, 1_000_000_000)
        self.cost_spin.setDecimals(2)
        self.cost_spin.setSuffix(" zł")
        self.cost_spin.setSpecialValueText("auto (wg ceny jednostkowej)")
        self.cost_spin.setValue(0)
        self.item_combo.currentIndexChanged.connect(self._on_item_changed)
        self.qty_spin.valueChanged.connect(self._autofill_cost)

        form = QFormLayout()
        form.addRow("Pozycja",       self.item_combo)
        form.addRow("Data",          self.date_edit)
        form.addRow("Ilość",         self.qty_spin)
        form.addRow("Koszt (opcja)", self.cost_spin)
        form.addRow("Notatka",       self.note_edit)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(save_cancel_buttons(self._save, self.reject))
        self._on_item_changed()
        self.qty_spin.setFocus()
        self.qty_spin.selectAll()

    def _on_item_changed(self, *_args) -> None:
        it = self.item_combo.selected_object()
        # jednostka przy ilosci - od razu wiadomo, w czym liczymy
        self.qty_spin.setSuffix(f" {it.unit}" if it is not None and getattr(it, "unit", "") else "")
        self._autofill_cost()

    def _autofill_cost(self, *_args):
        it = self.item_combo.selected_object()
        if it and it.cost_per_unit > 0:
            self.cost_spin.setValue(
                round(self.qty_spin.value() * it.cost_per_unit, 2)
            )

    def _save(self):
        it = self.item_combo.selected_object()
        if not it:
            self.show_error("Wybierz pozycję.", self.item_combo)
            return
        cost = self.cost_spin.value() if self.cost_spin.value() > 0 else None
        self.result_data = dict(
            item_id=it.id,
            date=self.date_edit.date().toString("yyyy-MM-dd"),
            quantity=self.qty_spin.value(),
            cost=cost,
            note=self.note_edit.text().strip(),
        )
        self.accept()


# ---------------------------------------------------------------------------
# Kolumny tabel
# ---------------------------------------------------------------------------

ITEM_COLS = [
    EditableColumn("Nazwa",      lambda i: i.name,     field="name",     parser=str),
    EditableColumn("Jednostka",  lambda i: i.unit,     field="unit",     parser=str),
    EditableColumn("Kategoria",  lambda i: i.category, field="category", parser=str),
    EditableColumn("Cena/jedn.", lambda i: _unit_price(i.cost_per_unit) if i.cost_per_unit else "—",
                   field="cost_per_unit", parser=parse_float),
    EditableColumn("Notatka",    lambda i: i.note,     field="note",     parser=str),
]

NORM_COLS = [
    Column("Pozycja",  lambda n: n.item_name),
    Column("Jedn.",    lambda n: n.item_unit),
    Column("Norma",    lambda n: fmt_qty(n.norm_qty, 3)),
    Column("Na każdą", lambda n: _period(n.norm_per)),
]

USAGE_COLS = [
    Column("Data",    lambda u: u.date),
    Column("Pozycja", lambda u: u.item_name),
    Column("Jedn.",   lambda u: u.item_unit),
    Column("Ilość",   lambda u: fmt_qty(u.quantity, 3)),
    Column("Koszt",   lambda u: fmt_currency(u.cost) if u.cost else "—"),
    Column("Notatka", lambda u: u.note),
]

COST_GROUPINGS = [("Pozycje", "item", "Pozycja"), ("Kategorie", "category", "Kategoria"), ("Miesiące", "month", "Miesiąc")]

COST_COLS = [
    Column("Grupa",    lambda r: r["label"]),
    Column("Wpisów",   lambda r: str(r["entries"])),
    Column("Ilość",    lambda r: f"{fmt_qty(r['quantity'], 3)} {r['unit']}".strip() if r["quantity"] is not None else "—"),
    Column("Koszt",    lambda r: fmt_currency(r["cost"])),
    Column("Udział %", lambda r: f"{r['share']:.1f}".replace(".", ",") + "%"),
]

PLAN_COLS = [
    Column("Pozycja",       lambda r: r["name"]),
    Column("Kategoria",     lambda r: r["category"]),
    Column("Norma",         lambda r: f"{fmt_qty(r['norm_qty'], 3)} / {_period(r['norm_per'])}" if r["has_norm"] else "— brak normy —"),
    Column("Plan (ilość)",  lambda r: fmt_qty(r["planned_qty"], 2) if r["has_norm"] else "—"),
    Column("Zużycie (il.)", lambda r: fmt_qty(r["used_qty"], 3)),
    Column("Różnica (il.)", lambda r: fmt_qty_signed(r["diff_qty"]) if r["has_norm"] else "—"),
    Column("Plan (koszt)",  lambda r: fmt_currency(r["planned_cost"]) if r["has_norm"] and r["cost_per_unit"] else "—"),
    Column("Koszt rzecz.",  lambda r: fmt_currency(r["used_cost"])),
    Column("Różnica (zł)",  lambda r: fmt_currency_signed(r["diff_cost"]) if r["has_norm"] and r["cost_per_unit"] else "—"),
]


def _plan_color(row, col: int):
    """Zuzycie ponad plan = czerwone, ponizej planu = zielone."""
    if col not in (5, 8) or not row["has_norm"]:
        return None
    diff = row["diff_qty"] if col == 5 else row["diff_cost"]
    if diff > 0:
        return NEG_COLOR
    if diff < 0:
        return POS_COLOR
    return None


# ---------------------------------------------------------------------------
# Główny widget zakładki
# ---------------------------------------------------------------------------

class LogisticsTab(QWidget):
    """Logistyka: pozycje, normy zużycia, dziennik zużycia i raport plan vs
    wykonanie. Na każdej pod-zakładce jeden główny przycisk (+ dodaj) i menu
    „⋯” z usuwaniem (Delete i prawy przycisk też działają)."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self._svc = LogisticsService()
        self._build()
        self.refresh()

    # ------------------------------------------------------------------
    def _build(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        self._inner = QTabWidget()
        root.addWidget(self._inner)

        self._inner.addTab(self._build_items_tab(),   "Pozycje")
        self._inner.addTab(self._build_norms_tab(),   "Normy zużycia")
        self._inner.addTab(self._build_usage_tab(),   "Dziennik zużycia")
        self._inner.addTab(self._build_cost_report_tab(), "Raport kosztów")
        self._inner.addTab(self._build_report_tab(),  "Plan vs wykonanie")
        self._inner.currentChanged.connect(lambda _: self.refresh())

    # --- pozycje ---
    def _build_items_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6)

        bar = QHBoxLayout()
        add_button(bar, "Nowa pozycja", self._add_item, primary=True, plus=True)
        self._edit_item_btn = add_button(bar, "Edytuj…", self._edit_item)
        _, actions = add_more_menu(bar, [("🗑  Usuń zaznaczoną pozycję", self._del_item)])
        bar.addStretch(1)
        hint = QLabel("Dwuklik na komórce = szybka edycja.")
        hint.setObjectName("subtitle")
        bar.addWidget(hint)
        lay.addLayout(bar)

        self._items_model = EditableListTableModel(ITEM_COLS, on_edit=self._inline_edit_item)
        self._items_table = self._make_table(
            self._items_model, "Brak pozycji logistyki — dodaj pierwszą",
            editable=True, on_delete=self._del_item)
        enable_on_selection(self._items_table, [self._edit_item_btn, *actions])
        lay.addWidget(self._items_table)
        return w

    # --- normy ---
    def _build_norms_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6)

        bar = QHBoxLayout()
        add_button(bar, "Ustaw normę", self._add_norm, primary=True, plus=True)
        _, actions = add_more_menu(bar, [("🗑  Usuń zaznaczoną normę", self._del_norm)])
        bar.addStretch(1)
        info = QLabel("Norma = planowane zużycie na zmianę / dzień / tydzień / sztukę produkcji")
        info.setObjectName("subtitle")
        bar.addWidget(info)
        lay.addLayout(bar)

        self._norms_model = ListTableModel(NORM_COLS)
        self._norms_table = self._make_table(
            self._norms_model, "Brak norm — kliknij „Ustaw normę”", on_delete=self._del_norm)
        enable_on_selection(self._norms_table, actions)
        lay.addWidget(self._norms_table)
        return w

    # --- dziennik zużycia ---
    def _build_usage_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6)

        bar = QHBoxLayout()
        add_button(bar, "Dodaj zużycie", self._add_usage, primary=True, plus=True)
        _, actions = add_more_menu(bar, [("🗑  Usuń zaznaczony wpis", self._del_usage)])
        bar.addStretch(1)
        lay.addLayout(bar)

        filters = QHBoxLayout()
        self._usage_dates = DateRangeBar(default_preset=4)      # domyslnie caly okres - nic nie znika
        self._usage_item_filter = QComboBox()
        self._usage_item_filter.setMinimumWidth(200)
        self._usage_dates.changed.connect(self._refresh_usage)
        self._usage_item_filter.currentIndexChanged.connect(self._refresh_usage)
        filters.addWidget(self._usage_dates)
        filters.addWidget(QLabel("Pozycja:"))
        filters.addWidget(self._usage_item_filter)
        filters.addStretch(1)
        lay.addLayout(filters)

        self._usage_model = ListTableModel(USAGE_COLS)
        self._usage_table = self._make_table(
            self._usage_model, "Brak wpisów zużycia w wybranym okresie", on_delete=self._del_usage)
        enable_on_selection(self._usage_table, actions)
        lay.addWidget(self._usage_table, 1)

        self._usage_summary = QLabel("")
        self._usage_summary.setStyleSheet("font-weight:600;")
        lay.addWidget(self._usage_summary)
        return w

    # --- raport kosztow zuzycia ---
    def _build_cost_report_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6)

        bar = QHBoxLayout()
        self._cost_dates = DateRangeBar(default_preset=0)
        self._cost_group = QComboBox()
        for label, key, _col in COST_GROUPINGS:
            self._cost_group.addItem(label, key)
        self._cost_dates.changed.connect(self._refresh_cost_report)
        self._cost_group.currentIndexChanged.connect(self._refresh_cost_report)
        export_btn = QPushButton("Eksport do CSV…")
        export_btn.clicked.connect(self._export_cost_report)
        bar.addWidget(self._cost_dates)
        bar.addWidget(QLabel("Grupuj wg:"))
        bar.addWidget(self._cost_group)
        bar.addStretch(1)
        bar.addWidget(export_btn)
        lay.addLayout(bar)

        self._cost_cards: dict[str, QLabel] = {}
        cards = QHBoxLayout()
        cards.setSpacing(28)
        for key, title in (("cost", "Koszt łączny"), ("entries", "Wpisów zużycia"),
                           ("items", "Użytych pozycji"), ("daily", "Średnio na dzień zużycia")):
            box = QVBoxLayout(); box.setSpacing(0)
            cap = QLabel(title); cap.setObjectName("subtitle")
            val = QLabel("—"); val.setStyleSheet("font-size:18px;font-weight:700;"); val.setMinimumWidth(140)
            box.addWidget(cap); box.addWidget(val)
            cards.addLayout(box)
            self._cost_cards[key] = val
        cards.addStretch(1)
        lay.addLayout(cards)

        self._cost_model = ListTableModel(COST_COLS)
        self._cost_table = self._make_table(self._cost_model, "Brak zużycia w wybranym okresie")
        hdr = self._cost_table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(0, QHeaderView.Stretch)
        lay.addWidget(self._cost_table, 1)

        self._cost_note = QLabel("")
        self._cost_note.setObjectName("subtitle")
        self._cost_note.setWordWrap(True)
        self._cost_note.setMinimumHeight(40)
        lay.addWidget(self._cost_note)
        return w

    # --- plan vs wykonanie ---
    def _build_report_tab(self):
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6)

        bar = QHBoxLayout()
        bar.addWidget(QLabel("Miesiąc:"))
        self._month_combo = QComboBox()
        self._month_combo.setMinimumWidth(170)
        today = date.today()
        for i in range(12):
            m = today.month - i
            y = today.year
            while m <= 0:
                m += 12
                y -= 1
            self._month_combo.addItem(month_label(f"{y}-{m:02d}"), f"{y}-{m:02d}")
        self._month_combo.currentIndexChanged.connect(self._refresh_report)
        bar.addWidget(self._month_combo)
        bar.addStretch(1)
        lay.addLayout(bar)

        self._plan_model = ColoredListTableModel(PLAN_COLS, _plan_color)
        self._plan_table = self._make_table(self._plan_model, "Brak danych do raportu")
        lay.addWidget(self._plan_table)

        self._summary_label = QLabel("")
        self._summary_label.setWordWrap(True)
        lay.addWidget(self._summary_label)

        self._cost_breakdown_label = QLabel("")
        self._cost_breakdown_label.setObjectName("subtitle")
        self._cost_breakdown_label.setWordWrap(True)
        lay.addWidget(self._cost_breakdown_label)
        return w

    # ------------------------------------------------------------------
    def _make_table(self, model, empty_text: str, editable: bool = False, on_delete=None):
        proxy = QSortFilterProxyModel(self)
        proxy.setSourceModel(model)
        t = PieselTableView(empty_text=empty_text, on_delete_request=on_delete)
        t.setModel(proxy)
        if editable:
            t.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        return t

    def _ensure_items(self):
        """Lista pozycji; gdy pusta, proponuje dodanie pierwszej."""
        items = self._svc.list_items()
        if items:
            return items
        if ask_yes_no(self, "Brak pozycji",
                      "Najpierw trzeba dodać pozycję logistyki. Dodać ją teraz?") != QMessageBox.Yes:
            return None
        self._add_item()
        return self._svc.list_items() or None

    def _categories(self) -> list[str]:
        return sorted({i.category for i in self._svc.list_items() if i.category})

    # ------------------------------------------------------------------
    def refresh(self, *_):
        self._items_model.set_rows(self._svc.list_items())
        self._norms_model.set_rows(self._svc.list_norms())
        self._reload_usage_item_filter()
        self._refresh_usage()
        self._refresh_cost_report()
        self._refresh_report()

    def _reload_usage_item_filter(self) -> None:
        current = self._usage_item_filter.currentData()
        self._usage_item_filter.blockSignals(True)
        self._usage_item_filter.clear()
        self._usage_item_filter.addItem("Wszystkie pozycje", None)
        for item in self._svc.list_items():
            self._usage_item_filter.addItem(item.name, item.id)
        index = self._usage_item_filter.findData(current)
        self._usage_item_filter.setCurrentIndex(max(index, 0))
        self._usage_item_filter.blockSignals(False)

    def _refresh_usage(self, *_):
        start, end = self._usage_dates.range()
        rows = self._svc.list_usage(self._usage_item_filter.currentData(), start, end)
        self._usage_model.set_rows(rows)
        total = sum(u.cost or 0 for u in rows)
        self._usage_summary.setText(
            f"Wpisów: {len(rows)}  |  Koszt: {fmt_currency(total)}  |  Okres: {self._usage_dates.label()}")

    def _refresh_cost_report(self, *_):
        start, end = self._cost_dates.range()
        report = self._svc.usage_report(start, end, self._cost_group.currentData())
        self._last_cost_report = report
        self._cost_model.set_rows(report["rows"])
        self._cost_cards["cost"].setText(fmt_currency(report["total_cost"]))
        self._cost_cards["entries"].setText(str(report["entries"]))
        self._cost_cards["items"].setText(str(report["items_used"]))
        self._cost_cards["daily"].setText(
            fmt_currency(report["total_cost"] / report["days"]) if report["days"] else "—")
        grouping = self._cost_group.currentData()
        self._cost_note.setText(
            ("Ilości są sumowane tylko przy grupowaniu wg pozycji (w kategoriach i miesiącach jednostki są różne). "
             if grouping != "item" else "")
            + f"Okres: {self._cost_dates.label()}. Koszt z wpisów dziennika (cena z karty pozycji lub wpisana ręcznie).")

    def _export_cost_report(self) -> None:
        report = getattr(self, "_last_cost_report", None)
        if not report or not report["rows"]:
            QMessageBox.information(self, "Eksport", "Brak danych do wyeksportowania w tym okresie.")
            return
        grouping = self._cost_group.currentData()
        column = next(col for _l, key, col in COST_GROUPINGS if key == grouping)
        start, end = self._cost_dates.range()
        default = f"koszty_logistyki_{start or 'poczatek'}_{end or 'dzis'}.csv"
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz raport", default, "CSV (*.csv)")
        if not path:
            return

        def num(value: float, decimals: int) -> str:
            return f"{value:.{decimals}f}".replace(".", ",")

        def safe(text: str) -> str:
            return "'" + text if text[:1] in ("=", "+", "@") else text

        try:
            with open(path, "w", newline="", encoding="utf-8-sig") as handle:
                writer = csv.writer(handle, delimiter=";")
                writer.writerow([column, "Wpisów", "Ilość", "Jednostka", "Koszt", "Udział %"])
                for r in report["rows"]:
                    writer.writerow([safe(r["label"]), r["entries"],
                                     num(r["quantity"], 3) if r["quantity"] is not None else "",
                                     r["unit"], num(r["cost"], 2), num(r["share"], 1)])
                writer.writerow(["RAZEM", report["entries"], "", "", num(report["total_cost"], 2), "100,0"])
        except OSError as e:
            QMessageBox.critical(self, "Błąd eksportu", str(e))
            return
        QMessageBox.information(self, "Eksport gotowy", f"Zapisano raport:\n{path}")

    def _refresh_report(self, *_):
        month = self._month_combo.currentData() or date.today().strftime("%Y-%m")
        rows = self._svc.usage_vs_norm(month)
        self._plan_model.set_rows(rows)

        total_used_qty     = sum(r["used_qty"]     for r in rows)
        total_planned_qty  = sum(r["planned_qty"]  for r in rows if r["has_norm"])
        total_used_cost    = sum(r["used_cost"]    for r in rows)
        total_planned_cost = sum(r["planned_cost"] for r in rows if r["has_norm"])
        diff_qty  = total_used_qty  - total_planned_qty
        diff_cost = total_used_cost - total_planned_cost

        self._summary_label.setText(
            f"<b>{month_label(month)}</b>  |  "
            f"Zużycie: {fmt_qty(total_used_qty, 2)} (plan {fmt_qty(total_planned_qty, 2)}, "
            f"różnica {fmt_qty_signed(diff_qty)})  |  "
            f"Koszt: {fmt_currency(total_used_cost)} (plan {fmt_currency(total_planned_cost)}, "
            f"różnica {fmt_currency_signed(diff_cost)})"
        )

        costs = self._svc.total_cost(date_from=f"{month}-01", date_to=f"{month}-31")
        parts = [f"Łącznie: {fmt_currency(costs['total'])}"]
        for cat in costs["by_category"]:
            parts.append(f"{cat['category']}: {fmt_currency(cat['cost'])}")
        self._cost_breakdown_label.setText("  |  ".join(parts))

    # ------------------------------------------------------------------
    # Akcje
    # ------------------------------------------------------------------

    def _add_item(self):
        dlg = LogisticsItemDialog(categories=self._categories(), parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.create_item(**dlg.result_data)
            self.refresh()
        except LogisticsError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _edit_item(self):
        it = selected_object(self._items_table)
        if not it:
            return
        dlg = LogisticsItemDialog(item=it, categories=self._categories(), parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.update_item(it.id, **dlg.result_data)
            self.refresh()
        except LogisticsError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_item(self):
        it = selected_object(self._items_table)
        if not it:
            return
        if ask_yes_no(self, "Potwierdź",
                      f"Usunąć „{it.name}” wraz z historią zużycia?") != QMessageBox.Yes:
            return
        self._svc.delete_item(it.id)
        self.refresh()

    def _inline_edit_item(self, item, field, value) -> bool:
        try:
            if field != "cost_per_unit":
                value = str(value).strip()
            self._svc.update_item(item.id, **{field: value})
            self.refresh()
            return True
        except LogisticsError as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return False

    def _add_norm(self):
        items = self._ensure_items()
        if not items:
            return
        pre = selected_object(self._items_table)
        dlg = NormDialog(items, preselect=pre, parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.set_norm(**dlg.result_data)
            self.refresh()
        except LogisticsError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_norm(self):
        norm = selected_object(self._norms_table)
        if not norm:
            return
        if ask_yes_no(self, "Potwierdź",
                      f"Usunąć normę dla „{norm.item_name}”?") != QMessageBox.Yes:
            return
        self._svc.delete_norm(norm.id)
        self.refresh()

    def _add_usage(self):
        items = self._ensure_items()
        if not items:
            return
        dlg = UsageDialog(items, parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.add_usage(**dlg.result_data)
            self.refresh()
        except LogisticsError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_usage(self):
        usage = selected_object(self._usage_table)
        if not usage:
            return
        if ask_yes_no(self, "Potwierdź", "Usunąć ten wpis zużycia?") != QMessageBox.Yes:
            return
        self._svc.delete_usage(usage.id)
        self.refresh()
