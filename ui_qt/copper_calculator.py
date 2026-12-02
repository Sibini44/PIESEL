from __future__ import annotations

from dataclasses import dataclass

from PySide6.QtCore import QSettings, Qt
from PySide6.QtGui import QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDialog, QDoubleSpinBox, QFormLayout, QFrame, QGridLayout, QHBoxLayout,
    QHeaderView, QLabel, QLineEdit, QPushButton, QSpinBox, QTableWidget, QTableWidgetItem, QVBoxLayout,
)

from .formatters import fmt_currency, fmt_qty

COPPER_DENSITY = 8.96          # g/cm³ — miedź elektrolityczna; 1 mm² × 1 m = 1 cm³
STANDARD_SECTIONS = [0.5, 0.75, 1, 1.5, 2.5, 4, 6, 10, 16, 25, 35, 50, 70, 95, 120, 150, 185, 240]
# (opis, liczba żył, przekrój mm²) — typowe kable i przewody
PRESETS = [
    ("2×0,75 przewód zasilający", 2, 0.75), ("3×1,5 (YDY)", 3, 1.5), ("3×2,5 (YDY)", 3, 2.5),
    ("5×1,5", 5, 1.5), ("5×2,5", 5, 2.5), ("4×4", 4, 4), ("5×6", 5, 6), ("4×10 (YKY)", 4, 10),
    ("4×16", 4, 16), ("4×25", 4, 25), ("4×35", 4, 35), ("4×50", 4, 50),
]
RIGHT = int(Qt.AlignRight | Qt.AlignVCenter)


def copper_mass_kg(cores: int, cross_mm2: float, length_m: float, density: float = COPPER_DENSITY) -> float:
    """Masa miedzi w kablu: liczba żył × przekrój [mm²] × długość [m] × gęstość [g/cm³] / 1000 = kg.
    (1 mm² × 1 m = 1 cm³, więc 1 mm² na metr to `density` gramów.)"""
    return max(cores, 0) * max(cross_mm2, 0.0) * max(length_m, 0.0) * density / 1000.0


@dataclass
class CopperResult:
    length_m: float
    theoretical_kg: float
    recovered_kg: float
    value: float | None
    copper_share_pct: float | None
    purchase_cost: float | None
    margin: float | None


def calculate(rows: list[tuple[int, float, float]], yield_pct: float, price_per_kg: float, density: float,
              cable_weight_kg: float = 0.0, cable_price_per_kg: float = 0.0) -> CopperResult:
    theoretical = sum(copper_mass_kg(c, s, l, density) for c, s, l in rows)
    recovered = theoretical * yield_pct / 100.0
    value = recovered * price_per_kg if price_per_kg > 0 else None
    share = theoretical / cable_weight_kg * 100 if cable_weight_kg > 0 else None
    cost = cable_weight_kg * cable_price_per_kg if cable_weight_kg > 0 and cable_price_per_kg > 0 else None
    margin = value - cost if (value is not None and cost is not None) else None
    return CopperResult(sum(l for _c, _s, l in rows), theoretical, recovered, value, share, cost, margin)


class CopperCalculatorDialog(QDialog):
    """Kalkulator odzysku miedzi z kabli: żyły × przekrój × metraż → miedź teoretyczna i szacowany odzysk."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Kalkulator odzysku miedzi z kabli")
        self.setMinimumSize(780, 620)
        self._settings = QSettings("PIESEL", "copper_calculator")

        intro = QLabel("Wpisz kable: liczbę żył, przekrój jednej żyły i metraż. Masa miedzi = żyły × przekrój × długość × "
                       "gęstość (1 mm² na 1 m to ok. 8,96 g miedzi).")
        intro.setWordWrap(True)
        intro.setObjectName("subtitle")

        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["Opis", "Żył", "Przekrój żyły [mm²]", "Długość [m]", "Miedź [kg]"])
        self._table.verticalHeader().setVisible(False)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        head = self._table.horizontalHeader()
        head.setSectionResizeMode(QHeaderView.ResizeToContents)
        head.setSectionResizeMode(0, QHeaderView.Stretch)

        self._preset = QComboBox()
        self._preset.addItem("Dodaj typowy kabel…", None)
        for label, cores, section in PRESETS:
            self._preset.addItem(label, (label, cores, section))
        self._preset.activated.connect(self._add_preset)
        add = QPushButton("+ Pusty wiersz")
        add.clicked.connect(lambda: self._add_row())
        remove = QPushButton("Usuń zaznaczony")
        remove.clicked.connect(self._remove_row)
        buttons = QHBoxLayout()
        for w in (add, self._preset, remove):
            buttons.addWidget(w)
        buttons.addStretch(1)

        self._yield = self._spin(float(self._settings.value("yield", 96.0)), 1, 100, 1, " %")
        self._yield.setToolTip("Ile teoretycznej miedzi faktycznie odzyskasz. Ręczna obróbka ok. 98–99 %, "
                               "granulator zwykle 94–98 % (zależy od jakości separacji).")
        self._price = self._spin(float(self._settings.value("price", 35.0)), 0, 10_000, 2, " zł/kg")
        self._density = self._spin(float(self._settings.value("density", COPPER_DENSITY)), 1, 20, 2, " g/cm³")
        self._weight = self._spin(0.0, 0, 10_000_000, 1, " kg")
        self._weight.setToolTip("Opcjonalnie: waga kabli razem z izolacją — policzy udział miedzi i opłacalność.")
        self._cable_price = self._spin(float(self._settings.value("cable_price", 0.0)), 0, 10_000, 2, " zł/kg")
        form = QFormLayout()
        form.addRow("Uzysk po obróbce:", self._yield)
        form.addRow("Cena skupu miedzi:", self._price)
        form.addRow("Gęstość miedzi:", self._density)
        form.addRow("Waga kabli z izolacją (opcjonalnie):", self._weight)
        form.addRow("Cena zakupu kabli (opcjonalnie):", self._cable_price)

        self._labels: dict[str, QLabel] = {}
        grid = QGridLayout()
        for i, (key, title) in enumerate([
                ("length", "Łączna długość"), ("theory", "Miedź teoretycznie"), ("recovered", "Szacowany odzysk miedzi"),
                ("value", "Wartość odzysku"), ("share", "Udział miedzi w wadze kabla"), ("margin", "Wynik (wartość − zakup kabli)")]):
            name = QLabel(title)
            name.setObjectName("subtitle")
            value = QLabel("—")
            value.setStyleSheet("font-size:14pt;font-weight:700;" if key in ("recovered", "value") else "font-weight:600;")
            grid.addWidget(name, i // 3 * 2, i % 3)
            grid.addWidget(value, i // 3 * 2 + 1, i % 3)
            self._labels[key] = value
        frame = QFrame()
        frame.setObjectName("copperResult")
        frame.setStyleSheet("QFrame#copperResult{border:1px solid palette(mid);border-radius:8px;}")
        frame.setLayout(grid)

        copy = QPushButton("Kopiuj podsumowanie")
        copy.clicked.connect(self._copy)
        close = QPushButton("Zamknij")
        close.setObjectName("primary")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addWidget(copy)
        bottom.addStretch(1)
        bottom.addWidget(close)

        root = QVBoxLayout(self)
        root.addWidget(intro)
        root.addWidget(self._table, 1)
        root.addLayout(buttons)
        root.addLayout(form)
        root.addWidget(frame)
        root.addLayout(bottom)

        for w in (self._yield, self._price, self._density, self._weight, self._cable_price):
            w.valueChanged.connect(self._recalc)
        self._add_row("3×2,5 (YDY)", 3, 2.5, 100)
        self._recalc()

    @staticmethod
    def _spin(value, low, high, decimals, suffix) -> QDoubleSpinBox:
        s = QDoubleSpinBox()
        s.setRange(low, high)
        s.setDecimals(decimals)
        s.setSuffix(suffix)
        s.setValue(value)
        s.setGroupSeparatorShown(True)
        return s

    # ---------------------------------------------------------------- wiersze

    def _add_preset(self, index: int) -> None:
        data = self._preset.itemData(index)
        if data:
            self._add_row(data[0], data[1], data[2], 0)
        self._preset.setCurrentIndex(0)

    def _add_row(self, name: str = "", cores: int = 1, section: float = 1.5, length: float = 0.0) -> None:
        r = self._table.rowCount()
        self._table.insertRow(r)
        edit = QLineEdit(name)
        edit.setPlaceholderText("np. kabel z rozbiórki hali")
        edit.setFrame(False)
        cores_spin = QSpinBox()
        cores_spin.setRange(1, 200)
        cores_spin.setValue(cores)
        section_box = QComboBox()
        section_box.setEditable(True)
        for v in STANDARD_SECTIONS:
            section_box.addItem(f"{v:g}".replace(".", ","), v)
        section_box.setCurrentText(f"{section:g}".replace(".", ","))
        length_spin = self._spin(length, 0, 10_000_000, 1, " m")
        for col, widget in enumerate((edit, cores_spin, section_box, length_spin)):
            self._table.setCellWidget(r, col, widget)
        out = QTableWidgetItem("0,000")
        out.setTextAlignment(RIGHT)
        self._table.setItem(r, 4, out)
        cores_spin.valueChanged.connect(self._recalc)
        section_box.currentTextChanged.connect(self._recalc)
        length_spin.valueChanged.connect(self._recalc)
        self._recalc()

    def _remove_row(self) -> None:
        row = self._table.currentRow()
        if row >= 0:
            self._table.removeRow(row)
            self._recalc()

    def _row_values(self, r: int) -> tuple[int, float, float]:
        cores = self._table.cellWidget(r, 1).value()
        try:
            section = float(self._table.cellWidget(r, 2).currentText().replace(",", ".").strip() or 0)
        except ValueError:
            section = 0.0
        return cores, section, self._table.cellWidget(r, 3).value()

    # ---------------------------------------------------------------- obliczenia

    def _recalc(self) -> None:
        if not hasattr(self, "_labels"):
            return
        density = self._density.value()
        rows = []
        for r in range(self._table.rowCount()):
            values = self._row_values(r)
            rows.append(values)
            item = self._table.item(r, 4)
            if item is not None:
                item.setText(fmt_qty(copper_mass_kg(*values, density)))
        res = calculate(rows, self._yield.value(), self._price.value(), density,
                        self._weight.value(), self._cable_price.value())
        self._result = res
        set_ = lambda key, text: self._labels[key].setText(text)
        set_("length", f"{fmt_qty(res.length_m, 1)} m")
        set_("theory", f"{fmt_qty(res.theoretical_kg)} kg")
        set_("recovered", f"{fmt_qty(res.recovered_kg)} kg")
        set_("value", fmt_currency(res.value) if res.value is not None else "— (podaj cenę miedzi)")
        set_("share", f"{res.copper_share_pct:.1f} %".replace(".", ",") if res.copper_share_pct is not None else "— (podaj wagę kabli)")
        if res.margin is None:
            set_("margin", "— (podaj wagę i cenę kabli)")
            self._labels["margin"].setStyleSheet("font-weight:600;")
        else:
            sign = "+" if res.margin > 0 else ("−" if res.margin < 0 else "")
            set_("margin", sign + fmt_currency(abs(res.margin)))
            self._labels["margin"].setStyleSheet(
                "font-weight:700;color:" + ("#15803d;" if res.margin > 0 else "#b91c1c;" if res.margin < 0 else "inherit;"))
        for key, widget in (("yield", self._yield), ("price", self._price), ("density", self._density),
                            ("cable_price", self._cable_price)):
            self._settings.setValue(key, widget.value())

    def _copy(self) -> None:
        res = self._result
        lines = [f"Odzysk miedzi z kabli — łącznie {fmt_qty(res.length_m, 1)} m",
                 f"Miedź teoretycznie: {fmt_qty(res.theoretical_kg)} kg",
                 f"Szacowany odzysk ({self._yield.value():.0f} %): {fmt_qty(res.recovered_kg)} kg"]
        if res.value is not None:
            lines.append(f"Wartość przy {self._price.value():.2f} zł/kg: {fmt_currency(res.value)}")
        if res.margin is not None:
            lines.append(f"Wynik po odjęciu zakupu kabli: {fmt_currency(res.margin)}")
        QGuiApplication.clipboard().setText("\n".join(lines))
