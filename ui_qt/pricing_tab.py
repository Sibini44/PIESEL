"""Zakladka Kalkulator wyceny: z czego sklada sie koszt produktu i jaka cena daje zysk (takze po prowizji serwisu)."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QCompleter, QDoubleSpinBox, QFormLayout, QGroupBox, QHBoxLayout, QHeaderView, QLabel,
    QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from mini_erp.pricing_service import ROUNDINGS, PricingError, PricingService, Settings
from ui_qt.formatters import fmt_currency

NEG, WARN, POS = "#dc2626", "#d97706", "#16a34a"


def _spin(maximum: float, decimals: int, suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox(); s.setRange(0, maximum); s.setDecimals(decimals); s.setSuffix(suffix); s.setGroupSeparatorShown(False)
    return s


def _num(v: float, d: int = 2) -> str:
    return f"{v:.{d}f}".rstrip("0").rstrip(".").replace(".", ",") if d > 2 else f"{v:.{d}f}".replace(".", ",")


class PricingTab(QWidget):
    def __init__(self, service: PricingService | None = None, cost_getter: Callable[[int], float | None] | None = None,
                 on_notify: Callable[[str], None] | None = None, on_price_saved: Callable[[], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._svc = service or PricingService()
        self._cost_getter = cost_getter or (lambda _i: None)
        self._notify = on_notify or (lambda _t: None)
        self._on_price = on_price_saved or (lambda: None)
        self._quote = None
        self._loading = False

        self._product = QComboBox(); self._product.setEditable(True); self._product.setInsertPolicy(QComboBox.NoInsert)
        self._product.completer().setCompletionMode(QCompleter.PopupCompletion); self._product.completer().setFilterMode(Qt.MatchContains)
        self._product.completer().setCaseSensitivity(Qt.CaseInsensitive)
        self._product.setMinimumWidth(320)
        self._product.currentIndexChanged.connect(self._load_product)

        self._rate = _spin(10000, 2, " zł/h"); self._overhead = _spin(500, 1, " %"); self._margin = _spin(99, 1, " %")
        self._rounding = QComboBox(); self._rounding.addItems(ROUNDINGS)
        self._labor = _spin(100000, 1, " min"); self._extra = _spin(1_000_000, 2, " zł")
        self._rate.setToolTip("Ile kosztuje godzina pracy (Twoja lub pracownika).")
        self._overhead.setToolTip("Koszty stałe (prąd, wynajem, narzędzia…) jako % kosztu bezpośredniego.")
        self._margin.setToolTip("Docelowy zysk jako % ceny sprzedaży (po prowizji serwisu).")
        self._rounding.setToolTip("Ceny są zaokrąglane w górę, żeby zaokrąglenie nie zmniejszyło marży.")
        for w in (self._rate, self._overhead, self._margin, self._labor, self._extra):
            w.valueChanged.connect(self._recalc)
        self._rounding.currentIndexChanged.connect(self._recalc)

        g1 = QGroupBox("Ustawienia ogólne"); f1 = QFormLayout(g1)
        f1.addRow("Stawka robocizny", self._rate); f1.addRow("Koszty stałe (narzut)", self._overhead)
        f1.addRow("Docelowa marża", self._margin); f1.addRow("Zaokrąglenie ceny", self._rounding)
        b_set = QPushButton("Zapisz ustawienia"); b_set.clicked.connect(self._save_settings); f1.addRow("", b_set)
        g2 = QGroupBox("Ten produkt"); f2 = QFormLayout(g2)
        f2.addRow("Czas pracy na 1 szt.", self._labor); f2.addRow("Koszty dodatkowe (opakowanie…)", self._extra)
        b_prod = QPushButton("Zapisz dla produktu"); b_prod.clicked.connect(self._save_product); f2.addRow("", b_prod)
        side = QVBoxLayout(); side.addWidget(g1); side.addWidget(g2); side.addStretch(1)

        self._mat = QTableWidget(0, 5); self._mat.setHorizontalHeaderLabels(["Materiał", "Ilość / szt.", "Odpad", "Koszt jedn.", "Wartość"])
        self._mat.verticalHeader().hide(); self._mat.setEditTriggers(QAbstractItemView.NoEditTriggers)
        h = self._mat.horizontalHeader(); h.setSectionResizeMode(QHeaderView.ResizeToContents); h.setSectionResizeMode(0, QHeaderView.Stretch)
        self._sum = QTableWidget(0, 2); self._sum.horizontalHeader().hide(); self._sum.verticalHeader().hide()
        self._sum.setEditTriggers(QAbstractItemView.NoEditTriggers); self._sum.setSelectionMode(QAbstractItemView.NoSelection)
        self._sum.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch); self._sum.setMaximumHeight(170)
        self._warn = QLabel(""); self._warn.setWordWrap(True); self._warn.setStyleSheet(f"color:{WARN};")
        self._cur = QLabel(""); self._cur.setStyleSheet("font-weight:600;")

        self._ch = QTableWidget(0, 6)
        self._ch.setHorizontalHeaderLabels(["Gdzie sprzedajesz", "Prowizja", "Cena minimalna (zysk 0)", "Cena docelowa", "Zysk przy obecnej cenie", "Marża przy obecnej"])
        self._ch.verticalHeader().hide(); self._ch.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._ch.setSelectionBehavior(QAbstractItemView.SelectRows); self._ch.setSelectionMode(QAbstractItemView.SingleSelection)
        hh = self._ch.horizontalHeader(); hh.setSectionResizeMode(QHeaderView.ResizeToContents); hh.setSectionResizeMode(0, QHeaderView.Stretch)
        self._b_apply = QPushButton("Zapisz cenę docelową z zaznaczonego wiersza jako cenę ogólną w cenniku…")
        self._b_apply.clicked.connect(self._apply_price)

        main = QVBoxLayout()
        pr = QHBoxLayout(); pr.addWidget(QLabel("Produkt")); pr.addWidget(self._product, 1); pr.addWidget(self._cur)
        main.addLayout(pr); main.addWidget(QLabel("Materiały z receptury (z odpadem %)")); main.addWidget(self._mat, 2)
        main.addWidget(self._sum); main.addWidget(self._warn)
        main.addWidget(QLabel("Ceny po prowizjach serwisów (prowizje ustawiasz w Ogłoszenia → Serwisy)")); main.addWidget(self._ch, 2)
        main.addWidget(self._b_apply, 0, Qt.AlignLeft)
        info = QLabel("Koszt = materiały (z odpadem) + robocizna + dodatki + narzut kosztów stałych. Cena minimalna daje zysk 0; docelowa daje wybraną marżę "
                      "liczoną od ceny, po odliczeniu prowizji serwisu. Koszty materiałów to średnie ceny zakupu — brak ceny zaznaczam na czerwono.")
        info.setObjectName("subtitle"); info.setWordWrap(True); main.addWidget(info)
        root = QHBoxLayout(self); root.setContentsMargins(6, 6, 6, 6); root.addLayout(main, 1); root.addLayout(side, 0)
        self._load_settings()

    # ----- ladowanie

    def refresh(self, *_a) -> None:
        keep = self._product.currentData()
        self._loading = True
        self._product.clear()
        for pid, name, sku in self._svc.list_products():
            self._product.addItem(f"{name}  ({sku})", pid)
        i = self._product.findData(keep) if keep is not None else -1
        self._product.setCurrentIndex(i if i >= 0 else (0 if self._product.count() else -1))
        self._loading = False
        self._load_settings(); self._load_product()

    def select_product(self, product_id: int) -> None:
        i = self._product.findData(product_id)
        if i >= 0:
            self._product.setCurrentIndex(i)

    def _load_settings(self) -> None:
        s = self._svc.get_settings()
        self._loading = True
        self._rate.setValue(s.hourly_rate); self._overhead.setValue(s.overhead_pct); self._margin.setValue(s.margin_pct)
        self._rounding.setCurrentText(s.rounding)
        self._loading = False

    def _load_product(self, *_a) -> None:
        pid = self._product.currentData()
        if pid is None or self._loading:
            return
        minutes, extra, _n = self._svc.product_inputs(pid)
        self._loading = True
        self._labor.setValue(minutes); self._extra.setValue(extra)
        self._loading = False
        self._recalc()

    def _settings(self) -> Settings:
        return Settings(self._rate.value(), self._overhead.value(), self._margin.value(), self._rounding.currentText())

    def _recalc(self, *_a) -> None:
        pid = self._product.currentData()
        if pid is None or self._loading:
            return
        try:
            q = self._svc.quote(pid, self._cost_getter, self._settings(), self._labor.value(), self._extra.value())
        except PricingError as exc:
            QMessageBox.warning(self, "Wycena", str(exc)); return
        self._quote = q
        self._mat.setRowCount(len(q.materials))
        for r, m in enumerate(q.materials):
            vals = [m.name, f"{_num(m.quantity, 3)} {m.unit}", f"{_num(m.waste_pct, 1)} %" if m.waste_pct else "—",
                    fmt_currency(m.unit_cost) if m.unit_cost is not None else "brak ceny", fmt_currency(m.total)]
            for c, t in enumerate(vals):
                it = QTableWidgetItem(t)
                if c:
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                if m.unit_cost is None and c == 3:
                    it.setForeground(QColor(NEG))
                self._mat.setItem(r, c, it)
        rows = [("Materiały", q.materials_total), ("Robocizna", q.labor_total), ("Koszty dodatkowe", q.extra_cost),
                (f"Koszty stałe ({_num(q.settings.overhead_pct, 1)} %)", q.overhead), ("KOSZT 1 szt.", q.cost)]
        self._sum.setRowCount(len(rows))
        for r, (label, v) in enumerate(rows):
            a, b = QTableWidgetItem(label), QTableWidgetItem(fmt_currency(v)); b.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
            if r == len(rows) - 1:
                for it in (a, b):
                    f = it.font(); f.setBold(True); it.setFont(f)
            self._sum.setItem(r, 0, a); self._sum.setItem(r, 1, b)
        self._sum.setMaximumHeight(self._sum.rowHeight(0) * len(rows) + 6)
        self._warn.setText(("Brak ceny zakupu dla: " + ", ".join(q.missing_costs) + " — koszt jest zaniżony.") if q.missing_costs else
                           ("Produkt nie ma receptury — koszt to tylko robocizna i dodatki." if not q.materials else ""))
        self._cur.setText(f"Obecna cena w cenniku: {fmt_currency(q.current_price)}" if q.current_price else "Brak ceny w cenniku")
        self._ch.setRowCount(len(q.channels))
        for r, c in enumerate(q.channels):
            vals = [c.name, f"{_num(c.fee_pct, 1)} %" if c.fee_pct else "—",
                    fmt_currency(c.break_even) if c.break_even is not None else "—", fmt_currency(c.target) if c.target is not None else "niemożliwa",
                    fmt_currency(c.profit_at_current) if c.profit_at_current is not None else "—",
                    f"{_num(c.margin_at_current, 1)} %" if c.margin_at_current is not None else "—"]
            for col, t in enumerate(vals):
                it = QTableWidgetItem(t)
                if col:
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                if col in (4, 5) and c.profit_at_current is not None:
                    it.setForeground(QColor(NEG if c.profit_at_current < 0 else WARN if (c.margin_at_current or 0) < q.settings.margin_pct else POS))
                if col == 3:
                    f = it.font(); f.setBold(True); it.setFont(f)
                self._ch.setItem(r, col, it)
        if self._ch.rowCount() and self._ch.currentRow() < 0:
            self._ch.selectRow(0)

    # ----- zapis

    def _save_settings(self) -> None:
        try:
            self._svc.save_settings(self._settings())
        except PricingError as exc:
            QMessageBox.warning(self, "Wycena", str(exc)); return
        self._notify("Zapisano ustawienia wyceny")

    def _save_product(self) -> None:
        pid = self._product.currentData()
        if pid is None:
            return
        try:
            self._svc.save_product(pid, self._labor.value(), self._extra.value())
        except PricingError as exc:
            QMessageBox.warning(self, "Wycena", str(exc)); return
        self._notify("Zapisano czas pracy i koszty produktu")

    def _apply_price(self) -> None:
        q, r = self._quote, self._ch.currentRow()
        if q is None or not 0 <= r < len(q.channels) or q.channels[r].target is None:
            QMessageBox.information(self, "Wycena", "Wybierz wiersz z możliwą ceną docelową."); return
        price = q.channels[r].target
        old = f" (obecnie {fmt_currency(q.current_price)})" if q.current_price else ""
        if QMessageBox.question(self, "Cennik", f"Ustawić cenę ogólną „{q.product_name}” na {fmt_currency(price)}{old}?\n"
                                "Ceny indywidualne klientów zostają bez zmian.") != QMessageBox.Yes:
            return
        try:
            self._svc.save_general_price(q.product_id, price)
        except PricingError as exc:
            QMessageBox.warning(self, "Wycena", str(exc)); return
        self._on_price(); self._recalc()
        self._notify(f"Cena ogólna zapisana: {fmt_currency(price)}")
