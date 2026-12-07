from __future__ import annotations

import logging
from pathlib import Path
from PySide6.QtCore import QDate, Qt, QUrl
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTreeWidget,
    QTreeWidgetItem,
    QVBoxLayout,
    QWidget,
)

from mini_erp.portfolio_service import INTEREST_CLASS, PROFIT_CATEGORIES, PortfolioError
from ..formatters import fmt_currency, fmt_currency_signed, fmt_pct_signed, fmt_qty
from ._common import BaseDialog, _add_delete_shortcut, _pnl_color, _save_cancel_buttons, ask_number, ask_text, ask_yes_no


# ---------------------------------------------------------------------------
# Portfel
# ---------------------------------------------------------------------------


class AssetDialog(BaseDialog):
    """Nowe aktywo albo zakup aktywa, ktore juz jest w portfelu. Gdy nazwa i klasa pasuja do
    istniejacego aktywa, okno proponuje dopisanie zakupu do niego (zamiast osobnej pozycji).
    Nowa klasa aktywow dodaje sie przyciskiem obok listy klas - bez wychodzenia z okna."""

    def __init__(self, portfolio_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self.setWindowTitle("Nowe aktywo")
        self.setMinimumWidth(460)
        self.result_data: dict | None = None

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("np. Złoto, Obrazy, Akcje XYZ")
        names = sorted({a.name for a in self._svc.list_assets()}, key=str.casefold)
        if names:
            completer = QCompleter(names, self)
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            completer.setFilterMode(Qt.MatchContains)
            self.name_edit.setCompleter(completer)

        self.class_combo = QComboBox()
        new_class_btn = QPushButton("+  Nowa klasa")
        new_class_btn.clicked.connect(self._new_class)
        class_row = QHBoxLayout()
        class_row.addWidget(self.class_combo, 1)
        class_row.addWidget(new_class_btn)

        self.qty_spin = _qty_spin()
        self.price_spin = _price_spin()
        self.date_edit = _date_edit()
        self.note_edit = QLineEdit()

        self._existing_hint = QLabel("")
        self._existing_hint.setObjectName("subtitle")
        self._existing_hint.setWordWrap(True)
        self.name_edit.textChanged.connect(self._update_hint)
        self.class_combo.currentIndexChanged.connect(self._update_hint)

        form = QFormLayout()
        form.addRow("Nazwa", self.name_edit)
        form.addRow("Klasa aktywów", class_row)
        form.addRow("", self._existing_hint)
        form.addRow("Ilość", self.qty_spin)
        form.addRow("Cena zakupu (za jednostkę)", self.price_spin)
        form.addRow("Data zakupu", self.date_edit)
        form.addRow("Notatka", self.note_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

        self._reload_classes()
        self.name_edit.setFocus()

    def _reload_classes(self, select_name: str | None = None) -> None:
        current = self.class_combo.currentData()
        self.class_combo.clear()
        for cls in self._svc.list_asset_classes():
            self.class_combo.addItem(cls.name, cls.id)
        idx = self.class_combo.findText(select_name) if select_name else self.class_combo.findData(current)
        if idx >= 0:
            self.class_combo.setCurrentIndex(idx)

    def _new_class(self) -> None:
        name, ok = ask_text(self, "Nowa klasa aktywów", "Nazwa klasy (np. Surowce, Sztuka):")
        name = name.strip()
        if not ok or not name:
            return
        try:
            self._svc.create_asset_class(name)
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.clear_error()
        self._reload_classes(select_name=name)

    def _existing(self):
        class_id = self.class_combo.currentData()
        name = self.name_edit.text().strip()
        if not name or class_id is None:
            return None
        return self._svc.find_asset(name, class_id)

    def _update_hint(self, *_a) -> None:
        a = self._existing()
        self._existing_hint.setText(
            f"Masz już „{a.name}” ({fmt_qty(a.quantity, 4)} po śr. {fmt_currency(a.purchase_price)}) — "
            "ten zakup zostanie do niego dopisany." if a else "")

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        class_id = self.class_combo.currentData()
        if not name:
            self.show_error("Podaj nazwę aktywa.", self.name_edit)
            return
        if class_id is None:
            self.show_error("Wybierz klasę aktywów albo dodaj nową.", self.class_combo)
            return
        data = {
            "name": name,
            "asset_class_id": class_id,
            "quantity": self.qty_spin.value(),
            "purchase_price": self.price_spin.value(),
            "purchase_date": self.date_edit.date().toString("yyyy-MM-dd"),
            "note": self.note_edit.text().strip(),
        }
        existing = self._existing()
        try:
            if existing is not None:
                self._svc.add_lot(existing.id, quantity=data["quantity"], unit_price=data["purchase_price"],
                                  bought_on=data["purchase_date"], note=data["note"])
                data["asset_id"] = existing.id
            else:
                data["asset_id"] = self._svc.create_asset(**data)
        except (ValueError, PortfolioError) as exc:
            self.show_error(str(exc))
            return
        self.result_data = data
        self.accept()


def _qty_spin() -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(0.0001, 1_000_000_000)
    spin.setDecimals(4)
    spin.setValue(1)
    return spin


def _price_spin() -> QDoubleSpinBox:
    spin = QDoubleSpinBox()
    spin.setRange(0, 100_000_000)
    spin.setDecimals(2)
    spin.setSuffix(" zł")
    return spin


def _date_edit(iso: str | None = None) -> QDateEdit:
    edit = QDateEdit(QDate.fromString(iso[:10], "yyyy-MM-dd") if iso else QDate.currentDate())
    edit.setCalendarPopup(True)
    edit.setDisplayFormat("dd.MM.yyyy")
    return edit


class LotDialog(BaseDialog):
    """Dokupienie aktywa albo poprawka jednego zakupu (ilosc, cena, data)."""

    def __init__(self, asset, lot=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"{'Popraw zakup' if lot else 'Dokup'} — {asset.name}")
        self.setMinimumWidth(400)
        self.values: dict | None = None
        self.qty_spin = _qty_spin()
        self.price_spin = _price_spin()
        self.date_edit = _date_edit(lot.bought_on if lot else None)
        self.note_edit = QLineEdit(lot.note if lot else "")
        if lot:
            self.qty_spin.setValue(lot.quantity)
            self.price_spin.setValue(lot.unit_price)
        else:
            self.price_spin.setValue(asset.current_price)   # najczesciej dokupuje sie po biezacej cenie
        info = QLabel(f"Teraz: {fmt_qty(asset.quantity, 4)} po średnio {fmt_currency(asset.purchase_price)}. "
                      "Średnia cena zakupu przeliczy się sama.")
        info.setObjectName("subtitle")
        info.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Ilość", self.qty_spin)
        form.addRow("Cena zakupu (za jednostkę)", self.price_spin)
        form.addRow("Data zakupu", self.date_edit)
        form.addRow("Notatka", self.note_edit)
        layout = QVBoxLayout(self)
        layout.addWidget(info)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.qty_spin.setFocus()
        self.qty_spin.selectAll()

    def _save(self) -> None:
        self.values = {"quantity": self.qty_spin.value(), "unit_price": self.price_spin.value(),
                       "bought_on": self.date_edit.date().toString("yyyy-MM-dd"),
                       "note": self.note_edit.text().strip()}
        self.accept()


def _is_account(asset) -> bool:
    return asset.asset_class_name == INTEREST_CLASS


class SellDialog(BaseDialog):
    """Sprzedaz calosci albo czesci aktywa (dla konta odsetkowego: wyplata). Pokazuje na zywo koszt
    sprzedawanej czesci (FIFO - najpierw najstarsze zakupy) i zysk zrealizowany."""

    def __init__(self, svc, asset, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc, self._asset = svc, asset
        account = _is_account(asset)
        self.setWindowTitle(f"{'Wypłata' if account else 'Sprzedaż'} — {asset.name}")
        self.setMinimumWidth(430)
        self.values: dict | None = None

        self.qty_spin = _qty_spin()
        self.qty_spin.setMaximum(asset.quantity)
        self.qty_spin.setValue(asset.quantity)
        all_btn = QPushButton("Wszystko")
        all_btn.clicked.connect(lambda: self.qty_spin.setValue(asset.quantity))
        qty_row = QHBoxLayout()
        qty_row.addWidget(self.qty_spin, 1)
        qty_row.addWidget(all_btn)
        self.price_spin = _price_spin()
        self.price_spin.setValue(asset.current_price)
        self.fee_spin = _price_spin()
        self.date_edit = _date_edit()
        self.note_edit = QLineEdit()
        self._preview = QLabel()
        self._preview.setWordWrap(True)

        info = QLabel(f"W portfelu: {fmt_qty(asset.quantity, 4)} po średnio {fmt_currency(asset.purchase_price)}. "
                      "Koszt sprzedawanej części liczony jest od najstarszych zakupów (FIFO).")
        info.setObjectName("subtitle")
        info.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Kwota (zł)" if account else "Ilość", qty_row)
        if not account:
            form.addRow("Cena sprzedaży (za jednostkę)", self.price_spin)
            form.addRow("Prowizja / opłaty", self.fee_spin)
        form.addRow("Data", self.date_edit)
        form.addRow("Notatka", self.note_edit)
        layout = QVBoxLayout(self)
        layout.addWidget(info)
        layout.addLayout(form)
        layout.addWidget(self._preview)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        for spin in (self.qty_spin, self.price_spin, self.fee_spin):
            spin.valueChanged.connect(self._update_preview)
        self._update_preview()
        self.qty_spin.setFocus()
        self.qty_spin.selectAll()

    def _update_preview(self, *_a) -> None:
        try:
            cost = self._svc.fifo_cost(self._asset.id, self.qty_spin.value())
        except (ValueError, PortfolioError) as exc:
            self._preview.setText(str(exc))
            return
        proceeds = self.qty_spin.value() * self.price_spin.value() - self.fee_spin.value()
        profit = proceeds - cost
        color = "#16a34a" if profit > 0.005 else "#dc2626" if profit < -0.005 else "inherit"
        self._preview.setText(f"Przychód: <b>{fmt_currency(proceeds)}</b> &nbsp; Koszt zakupu: {fmt_currency(cost)}"
                              f" &nbsp; Zysk: <b style='color:{color}'>{fmt_currency_signed(profit)}</b>")

    def _save(self) -> None:
        self.values = {"quantity": self.qty_spin.value(), "unit_price": self.price_spin.value(),
                       "fee": self.fee_spin.value(), "sold_on": self.date_edit.date().toString("yyyy-MM-dd"),
                       "note": self.note_edit.text().strip()}
        self.accept()


class IncomeDialog(BaseDialog):
    """Odsetki (konto, lokata, obligacje) albo dywidenda od aktywa - dochod bez sprzedazy aktywa."""

    def __init__(self, asset, kind: str = "odsetki", parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._kind = kind
        dividend = kind == "dywidenda"
        self.setWindowTitle(f"{'Dywidenda' if dividend else 'Odsetki'} — {asset.name}")
        self.setMinimumWidth(440)
        self.values: dict | None = None
        self.amount_spin = _price_spin()
        self.amount_spin.setMinimum(0.01)
        self.tax_spin = _price_spin()
        self.date_edit = _date_edit()
        self.capitalize_check = QCheckBox("Dopisz do salda (odsetki zostały na tym koncie)")
        self.capitalize_check.setChecked(_is_account(asset) and not dividend)
        self.note_edit = QLineEdit()
        self._gross = QLabel()
        if dividend:
            text = ("Wpisz kwotę, która wpłynęła na rachunek (netto), i podatek pobrany przez brokera "
                    "(19% w Polsce; przy spółkach zagranicznych podatek pobrany za granicą — przyda się do PIT-38). "
                    "Dywidendy to osobna kategoria zysku. Jeśli kupiłeś za nie akcje, zapisz to zwykłym „Dokup…”.")
            self.note_edit.setPlaceholderText("np. 2,50 zł / akcję")
        else:
            text = ("Wpisz kwotę, która faktycznie wpłynęła (po podatku Belki). Odsetki liczą się "
                    "w zyskach jako osobna kategoria — nie jako zysk ze sprzedaży aktywów.")
        info = QLabel(text)
        info.setObjectName("subtitle")
        info.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Kwota netto (wpłynęła)" if dividend else "Kwota odsetek", self.amount_spin)
        if dividend:
            form.addRow("Podatek pobrany", self.tax_spin)
            form.addRow("Brutto", self._gross)
        form.addRow("Data", self.date_edit)
        if not dividend:
            form.addRow("", self.capitalize_check)
        form.addRow("Notatka", self.note_edit)
        layout = QVBoxLayout(self)
        layout.addWidget(info)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        for spin in (self.amount_spin, self.tax_spin):
            spin.valueChanged.connect(self._update_gross)
        self._update_gross()
        self.amount_spin.setFocus()
        self.amount_spin.selectAll()

    def _update_gross(self, *_a) -> None:
        self._gross.setText(fmt_currency(self.amount_spin.value() + self.tax_spin.value()))

    def _save(self) -> None:
        dividend = self._kind == "dywidenda"
        self.values = {"kind": self._kind, "amount": self.amount_spin.value(),
                       "tax": self.tax_spin.value() if dividend else 0.0,
                       "received_on": self.date_edit.date().toString("yyyy-MM-dd"),
                       "capitalize": self.capitalize_check.isChecked() and not dividend,
                       "note": self.note_edit.text().strip()}
        self.accept()


class ProfitsDialog(QDialog):
    """Zysk zrealizowany wg kategorii (sprzedaz firmowa / sprzedaz aktywow / odsetki) za wybrany rok
    oraz historia sprzedazy aktywow i odsetek - z mozliwoscia cofniecia pomylki."""

    def __init__(self, svc, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = svc
        self.changed = False
        self.setWindowTitle("Zyski wg kategorii")
        self.setMinimumSize(860, 560)
        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("Zysk zrealizowany")
        title.setStyleSheet("font-weight:700;")
        top.addWidget(title)
        top.addStretch(1)
        top.addWidget(QLabel("Okres:"))
        self._year_combo = QComboBox()
        self._year_combo.currentIndexChanged.connect(lambda *_: self.refresh())
        top.addWidget(self._year_combo)
        layout.addLayout(top)

        self._cats = QTreeWidget()
        self._cats.setRootIsDecorated(False)
        self._cats.setHeaderLabels(["Kategoria", "Przychód", "Koszt", "Zysk", "Pozycji"])
        self._cats.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._cats.header().setSectionResizeMode(0, QHeaderView.Stretch)
        self._cats.header().setStretchLastSection(False)
        self._cats.setFixedHeight(145)
        layout.addWidget(self._cats)
        self._info = QLabel()
        self._info.setObjectName("subtitle")
        self._info.setWordWrap(True)
        layout.addWidget(self._info)

        hist_title = QLabel("Historia: sprzedaże aktywów, dywidendy i odsetki")
        hist_title.setStyleSheet("font-weight:700; margin-top:8px;")
        layout.addWidget(hist_title)
        self._hist = QTreeWidget()
        self._hist.setHeaderLabels(["Data", "Aktywo", "Szczegóły", "Przychód", "Koszt", "Zysk"])
        self._hist.header().setSectionResizeMode(QHeaderView.ResizeToContents)
        self._hist.header().setSectionResizeMode(2, QHeaderView.Stretch)
        self._hist.header().setStretchLastSection(False)
        self._hist.setAlternatingRowColors(True)
        self._hist.itemSelectionChanged.connect(self._update_buttons)
        layout.addWidget(self._hist, 1)

        btn_row = QHBoxLayout()
        self._undo_btn = QPushButton("Cofnij wpis…")
        self._undo_btn.setToolTip("Sprzedaż: zakupy wracają do aktywa. Odsetki: wpis znika (i kwota z salda, "
                                  "jeśli była dopisana).")
        self._undo_btn.clicked.connect(self._undo)
        btn_row.addWidget(self._undo_btn)
        btn_row.addStretch(1)
        report_btn = QPushButton("Raport do wydruku / PDF…")
        report_btn.setObjectName("primary")
        report_btn.clicked.connect(self._open_report)
        btn_row.addWidget(report_btn)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        years = self._svc.profit_report()["years"]
        self._year_combo.blockSignals(True)
        self._year_combo.addItem("Cały okres", None)
        for y in years:
            self._year_combo.addItem(str(y), y)
        current = self._year_combo.findData(QDate.currentDate().year())
        self._year_combo.setCurrentIndex(current if current >= 0 else 0)
        self._year_combo.blockSignals(False)
        self.refresh()

    def refresh(self) -> None:
        rep = self._svc.profit_report(self._year_combo.currentData())
        self._cats.clear()
        bold = self._cats.font()
        bold.setBold(True)
        for key, label in PROFIT_CATEGORIES:
            c = rep["categories"][key]
            row = QTreeWidgetItem([label, fmt_currency(c["revenue"]), fmt_currency(c["cost"]) if c["cost"] else "—",
                                   fmt_currency_signed(c["profit"]), str(c["count"])])
            _align(row, range(1, 5))
            _color(row, 3, c["profit"])
            self._cats.addTopLevelItem(row)
        total = QTreeWidgetItem(["Razem", "", "", fmt_currency_signed(rep["total_profit"]), ""])
        for col in range(5):
            total.setFont(col, bold)
        _align(total, range(1, 5))
        _color(total, 3, rep["total_profit"])
        self._cats.addTopLevelItem(total)

        notes = [f"Zysk niezrealizowany (aktywa, które masz, wg bieżącej wyceny): "
                 f"{fmt_currency_signed(rep['unrealized'])} — nie wchodzi do sumy, dopóki nie sprzedasz."]
        if rep["categories"]["sprzedaz"].get("estimated"):
            notes.append("Część kosztu sprzedaży firmowej jest szacowana (z receptury / średniej ceny zakupu).")
        self._info.setText("<br>".join(notes))

        self._hist.clear()
        sales = QTreeWidgetItem([f"Sprzedaże aktywów ({len(rep['sales'])})"])
        dividends = QTreeWidgetItem([f"Dywidendy ({len(rep['dividends'])})"])
        income = QTreeWidgetItem([f"Odsetki ({len(rep['interest'])})"])
        for group in (sales, dividends, income):
            group.setFont(0, bold)
        for s in reversed(rep["sales"]):
            detail = f"{fmt_qty(s.quantity, 4)} × {fmt_currency(s.unit_price)}"
            if s.fee:
                detail += f", prowizja {fmt_currency(s.fee)}"
            if s.asset_id is None:
                detail += " — sprzedane w całości"
            if s.note:
                detail += f" — {s.note}"
            it = QTreeWidgetItem([_dmy(s.sold_on), s.asset_name, detail, fmt_currency(s.proceeds),
                                  fmt_currency(s.cost_basis), fmt_currency_signed(s.profit)])
            it.setData(0, Qt.UserRole, ("sale", s.id))
            _align(it, range(3, 6))
            _color(it, 5, s.profit)
            sales.addChild(it)
        for group, entries in ((dividends, rep["dividends"]), (income, rep["interest"])):
            for i in reversed(entries):
                if i.kind == "dywidenda":
                    detail = f"brutto {fmt_currency(i.gross)}, podatek {fmt_currency(i.tax)}"
                else:
                    detail = "dopisane do salda" if i.capitalized else "wypłacone"
                if i.note:
                    detail += f" — {i.note}"
                it = QTreeWidgetItem([_dmy(i.received_on), i.asset_name, detail, fmt_currency(i.amount), "",
                                      fmt_currency_signed(i.amount)])
                it.setData(0, Qt.UserRole, ("income", i.id))
                _align(it, range(3, 6))
                _color(it, 5, i.amount)
                group.addChild(it)
        self._hist.addTopLevelItems([sales, dividends, income])
        for group in (sales, dividends, income):
            group.setExpanded(True)
        self._update_buttons()

    def _open_report(self) -> None:
        from .system import ReportDialog
        year = self._year_combo.currentData()
        ReportDialog(self, initial_key="zyski", initial_preset="Ten rok" if year == QDate.currentDate().year()
                     else "Poprzedni rok" if year == QDate.currentDate().year() - 1
                     else "Od początku").exec()

    def _selected(self):
        items = self._hist.selectedItems()
        return items[0].data(0, Qt.UserRole) if items else None

    def _update_buttons(self) -> None:
        self._undo_btn.setEnabled(bool(self._selected()))

    def _undo(self) -> None:
        sel = self._selected()
        if not sel:
            return
        kind, obj_id = sel
        text = ("Cofnąć tę sprzedaż? Sprzedane zakupy wrócą do aktywa (jeśli aktywo było sprzedane w całości, "
                "pojawi się z powrotem w portfelu)." if kind == "sale" else
                "Usunąć ten wpis odsetek? Jeśli był dopisany do salda, saldo zmniejszy się o tę kwotę.")
        if ask_yes_no(self, "Cofnij wpis", text, yes_text="Cofnij", no_text="Anuluj") != QMessageBox.Yes:
            return
        try:
            if kind == "sale":
                self._svc.delete_sale(obj_id)
            else:
                self._svc.delete_income(obj_id)
        except (ValueError, PortfolioError) as e:
            QMessageBox.warning(self, "Nie można cofnąć", str(e))
            return
        self.changed = True
        self.refresh()


def _align(item: QTreeWidgetItem, cols) -> None:
    for col in cols:
        item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)


def _color(item: QTreeWidgetItem, col: int, value: float) -> None:
    color = _pnl_color(value)
    if color is not None:
        item.setForeground(col, color)


_ASSET, _LOT = "asset", "lot"


class PortfolioManageDialog(QDialog):
    """Aktywa z ich zakupami: wiersz aktywa = suma i srednia cena zakupu, pod nim (rozwijane)
    poszczegolne zakupy. Dwuklik na aktywie = aktualizacja wyceny, na zakupie = poprawka zakupu."""

    COLS = ["Nazwa / zakup", "Klasa", "Ilość", "Cena zakupu", "Wycena", "Wartość", "Zysk", "Zysk %"]

    def __init__(self, portfolio_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self.setWindowTitle("Zarządzanie portfelem")
        self.setMinimumSize(900, 560)
        self._assets: dict[int, object] = {}
        self._lots: dict[int, object] = {}

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("Twoje aktywa")
        title.setStyleSheet("font-weight:700;")
        top.addWidget(title)
        top.addStretch(1)
        profits_btn = QPushButton("Zyski i historia…")
        profits_btn.clicked.connect(self._open_profits)
        top.addWidget(profits_btn)
        account_btn = QPushButton("+  Konto odsetkowe")
        account_btn.setToolTip("Konto oszczędnościowe / lokata: saldo w zł. Wpłata = Dokup, wypłata = Sprzedaj, "
                               "odsetki = Odsetki…")
        account_btn.clicked.connect(self._add_account)
        top.addWidget(account_btn)
        new_btn = QPushButton("+  Nowe aktywo / zakup")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._add_asset)
        top.addWidget(new_btn)
        layout.addLayout(top)

        self._summary_label = QLabel()
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)

        self._tree = QTreeWidget()
        self._tree.setColumnCount(len(self.COLS))
        self._tree.setHeaderLabels(self.COLS)
        self._tree.setAlternatingRowColors(True)
        self._tree.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._tree.setUniformRowHeights(True)
        header = self._tree.header()
        header.setSectionResizeMode(QHeaderView.ResizeToContents)
        header.setStretchLastSection(False)
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        self._tree.itemSelectionChanged.connect(self._update_buttons)
        self._tree.itemDoubleClicked.connect(self._on_double_click)
        _add_delete_shortcut(self._tree, self._delete_selected)
        layout.addWidget(self._tree, 1)

        self._empty_label = QLabel("Portfel jest pusty — dodaj pierwsze aktywo przyciskiem powyżej.")
        self._empty_label.setObjectName("subtitle")
        self._empty_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._empty_label)

        hint = QLabel("Każde aktywo grupuje swoje zakupy (rozwiń ▸). „Dokup…” dopisuje zakup po nowej cenie — "
                      "ilość i średnia cena przeliczą się same. „Sprzedaj…” zdejmuje najstarsze zakupy (FIFO) "
                      "i zapisuje zysk. Dwuklik na aktywie = nowa wycena, na zakupie = poprawka.")
        hint.setObjectName("subtitle")
        hint.setWordWrap(True)
        layout.addWidget(hint)

        btn_row = QHBoxLayout()
        self._buy_btn = QPushButton("Dokup…")
        self._buy_btn.clicked.connect(self._buy_more)
        self._sell_btn = QPushButton("Sprzedaj…")
        self._sell_btn.setToolTip("Sprzedaż całości albo części (konto odsetkowe: wypłata). "
                                  "Zysk trafia do kategorii „Aktywa”.")
        self._sell_btn.clicked.connect(self._sell)
        self._interest_btn = QPushButton("Odsetki…")
        self._interest_btn.clicked.connect(lambda: self._add_income("odsetki"))
        self._dividend_btn = QPushButton("Dywidenda…")
        self._dividend_btn.clicked.connect(lambda: self._add_income("dywidenda"))
        self._price_btn = QPushButton("Aktualizuj wycenę…")
        self._price_btn.clicked.connect(self._update_selected_price)
        self._edit_lot_btn = QPushButton("Popraw zakup…")
        self._edit_lot_btn.clicked.connect(self._edit_lot)
        self._merge_btn = QPushButton("Połącz zaznaczone…")
        self._merge_btn.setToolTip("Zaznacz kilka pozycji tego samego aktywa (Ctrl+klik) — "
                                   "ich zakupy trafią do jednego aktywa.")
        self._merge_btn.clicked.connect(self._merge_selected)
        self._del_btn = QPushButton("Usuń…")
        self._del_btn.clicked.connect(self._delete_selected)
        for b in (self._buy_btn, self._sell_btn, self._dividend_btn, self._interest_btn, self._price_btn,
                  self._edit_lot_btn, self._merge_btn, self._del_btn):
            btn_row.addWidget(b)
        btn_row.addStretch(1)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.refresh()

    # ----- zaznaczenie

    def _selected(self) -> list[tuple[str, int]]:
        return [it.data(0, Qt.UserRole) for it in self._tree.selectedItems() if it.data(0, Qt.UserRole)]

    def _selected_asset_ids(self) -> list[int]:
        out = []
        for kind, obj_id in self._selected():
            aid = obj_id if kind == _ASSET else self._lots[obj_id].asset_id
            if aid not in out:
                out.append(aid)
        return out

    def _selected_asset_id(self):
        ids = self._selected_asset_ids()
        return ids[0] if ids else None

    def _selected_lot(self):
        lots = [self._lots[i] for k, i in self._selected() if k == _LOT]
        return lots[0] if len(lots) == 1 else None

    def _update_buttons(self) -> None:
        assets = self._selected_asset_ids()
        for b in (self._buy_btn, self._sell_btn, self._dividend_btn, self._interest_btn, self._price_btn):
            b.setEnabled(len(assets) == 1)
        self._edit_lot_btn.setEnabled(self._selected_lot() is not None)
        self._merge_btn.setEnabled(len([1 for k, _ in self._selected() if k == _ASSET]) >= 2)
        self._del_btn.setEnabled(bool(self._selected()))

    # ----- akcje

    def _add_asset(self) -> None:
        dlg = AssetDialog(self._svc, self)
        if dlg.exec() == QDialog.Accepted:
            self.refresh(expand=dlg.result_data.get("asset_id") if dlg.result_data else None)

    def _add_account(self) -> None:
        name, ok = ask_text(self, "Konto odsetkowe", "Nazwa (np. Konto oszczędnościowe mBank, Lokata 6M):")
        name = name.strip()
        if not ok or not name:
            return
        balance, ok = ask_number(self, "Konto odsetkowe", f"{name} — obecne saldo (zł):",
                                 value=0, minimum=0.01, maximum=1_000_000_000, decimals=2)
        if not ok:
            return
        try:
            asset_id = self._svc.create_interest_account(name, balance)
        except (ValueError, PortfolioError) as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh(expand=asset_id)

    def _sell(self) -> None:
        asset_id = self._selected_asset_id()
        if asset_id is None:
            return
        dlg = SellDialog(self._svc, self._assets[asset_id], self)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            self._svc.sell_asset(asset_id, **dlg.values)
        except (ValueError, PortfolioError) as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh(expand=asset_id)

    def _add_income(self, kind: str) -> None:
        asset_id = self._selected_asset_id()
        if asset_id is None:
            return
        dlg = IncomeDialog(self._assets[asset_id], kind, self)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            self._svc.add_income(asset_id, **dlg.values)
        except (ValueError, PortfolioError) as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh(expand=asset_id)

    def _open_profits(self) -> None:
        dlg = ProfitsDialog(self._svc, self)
        dlg.exec()
        if dlg.changed:
            self.refresh()

    def _on_double_click(self, item, _col) -> None:
        kind, _obj_id = item.data(0, Qt.UserRole) or (None, None)
        if kind == _LOT:
            self._edit_lot()
        elif kind == _ASSET:
            self._update_selected_price()

    def _buy_more(self) -> None:
        asset_id = self._selected_asset_id()
        if asset_id is None:
            return
        asset = self._assets[asset_id]
        dlg = LotDialog(asset, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            self._svc.add_lot(asset_id, **dlg.values)
        except (ValueError, PortfolioError) as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh(expand=asset_id)

    def _edit_lot(self) -> None:
        lot = self._selected_lot()
        if lot is None:
            return
        dlg = LotDialog(self._assets[lot.asset_id], lot, parent=self)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            self._svc.update_lot(lot.id, **dlg.values)
        except (ValueError, PortfolioError) as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh(expand=lot.asset_id)

    def _update_selected_price(self) -> None:
        asset_id = self._selected_asset_id()
        if asset_id is None:
            return
        asset = self._assets[asset_id]
        value, ok = ask_number(
            self, "Aktualizacja wyceny", f"{asset.name} — nowa cena za jednostkę (zł):",
            value=asset.current_price, minimum=0, maximum=100_000_000, decimals=2,
        )
        if not ok:
            return
        try:
            self._svc.update_current_price(asset_id, value)
        except (ValueError, PortfolioError) as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh()

    def _merge_selected(self) -> None:
        ids = [i for k, i in self._selected() if k == _ASSET]
        if len(ids) < 2:
            return
        assets = [self._assets[i] for i in ids]
        target = max(assets, key=lambda a: a.updated_at or "")      # zostaje najswiezsza wycena
        classes = {a.asset_class_name for a in assets}
        text = (f"Połączyć {len(assets)} pozycje w jedno aktywo „{target.name}”?\n\n"
                + "\n".join(f"• {a.name} ({a.asset_class_name}): {fmt_qty(a.quantity, 4)} po "
                            f"{fmt_currency(a.purchase_price)}" for a in assets)
                + f"\n\nWszystkie zakupy zostaną zachowane. Wycena: {fmt_currency(target.current_price)} "
                  f"(z „{target.name}”), klasa: {target.asset_class_name}.")
        if len(classes) > 1:
            text += "\n\nUwaga: pozycje są w różnych klasach aktywów."
        if ask_yes_no(self, "Połącz aktywa", text, yes_text="Połącz", no_text="Anuluj") != QMessageBox.Yes:
            return
        try:
            self._svc.merge_assets(target.id, [a.id for a in assets])
        except PortfolioError as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh(expand=target.id)

    def _delete_selected(self) -> None:
        sel = self._selected()
        if not sel:
            return
        asset_ids = [i for k, i in sel if k == _ASSET]
        lot_ids = [i for k, i in sel if k == _LOT and self._lots[i].asset_id not in asset_ids]
        parts = [f"aktywa: {', '.join(self._assets[i].name for i in asset_ids)} (ze wszystkimi zakupami)"] if asset_ids else []
        if lot_ids:
            parts.append(f"zakupy: {len(lot_ids)}")
        if ask_yes_no(self, "Potwierdź", "Usunąć " + " oraz ".join(parts) + "?") != QMessageBox.Yes:
            return
        try:
            for lot_id in lot_ids:
                self._svc.delete_lot(lot_id)
            for asset_id in asset_ids:
                self._svc.delete_asset(asset_id)
        except PortfolioError as e:
            QMessageBox.warning(self, "Nie można usunąć", str(e))
        self.refresh()

    # ----- dane

    def refresh(self, expand: int | None = None) -> None:
        expanded = {self._tree.topLevelItem(i).data(0, Qt.UserRole)[1]
                    for i in range(self._tree.topLevelItemCount()) if self._tree.topLevelItem(i).isExpanded()}
        if expand is not None:
            expanded.add(expand)
        assets = self._svc.list_assets()
        lots_by_asset: dict[int, list] = {}
        for lot in self._svc.list_lots():
            lots_by_asset.setdefault(lot.asset_id, []).append(lot)
        self._assets = {a.id: a for a in assets}
        self._lots = {l.id: l for lots in lots_by_asset.values() for l in lots}

        self._tree.clear()
        bold = self._tree.font()
        bold.setBold(True)
        for asset in assets:
            lots = lots_by_asset.get(asset.id, [])
            color = _pnl_color(asset.profit)
            name = asset.name + (f"   ({len(lots)} zakupy)" if 1 < len(lots) < 5 else
                                 f"   ({len(lots)} zakupów)" if len(lots) >= 5 else "")
            top = QTreeWidgetItem([name, asset.asset_class_name, fmt_qty(asset.quantity, 4),
                                   fmt_currency(asset.purchase_price) + (" śr." if len(lots) > 1 else ""),
                                   fmt_currency(asset.current_price), fmt_currency(asset.current_value),
                                   fmt_currency_signed(asset.profit), fmt_pct_signed(asset.profit_pct)])
            top.setData(0, Qt.UserRole, (_ASSET, asset.id))
            top.setFont(0, bold)
            _paint(top, color)
            for lot in lots:
                profit = lot.profit(asset.current_price)
                pct = profit / lot.cost * 100 if lot.cost else 0.0
                if lot.note == "odsetki":
                    label = "odsetki " + _dmy(lot.bought_on)
                else:
                    label = (("wpłata " if _is_account(asset) else "zakup ") + _dmy(lot.bought_on)
                             + (f" — {lot.note}" if lot.note else ""))
                child = QTreeWidgetItem([label, "", fmt_qty(lot.quantity, 4), fmt_currency(lot.unit_price), "",
                                         fmt_currency(lot.value(asset.current_price)),
                                         fmt_currency_signed(profit), fmt_pct_signed(pct)])
                child.setData(0, Qt.UserRole, (_LOT, lot.id))
                child.setToolTip(0, "Dwuklik — popraw zakup")
                _paint(child, _pnl_color(profit))
                top.addChild(child)
            self._tree.addTopLevelItem(top)
            top.setExpanded(asset.id in expanded)
        self._empty_label.setVisible(not assets)

        summary = self._svc.portfolio_summary()
        lines = [
            f"<b>Wartość portfela: {fmt_currency(summary['total_value'])}</b>  "
            f"(koszt: {fmt_currency(summary['total_cost'])}, "
            f"zysk: {fmt_currency_signed(summary['total_profit'])})"
        ]
        for class_name, bucket in sorted(summary["by_class"].items(), key=lambda kv: -kv[1]["value"]):
            lines.append(
                f"&nbsp;&nbsp;• {class_name}: {fmt_currency(bucket['value'])} "
                f"({bucket['share_pct']:.1f}%, zysk {fmt_currency_signed(bucket['profit'])})"
            )
        self._summary_label.setText("<br>".join(lines) if summary["by_class"] else "")
        self._update_buttons()


def _paint(item: QTreeWidgetItem, pnl_color) -> None:
    for col in range(2, 8):
        item.setTextAlignment(col, Qt.AlignRight | Qt.AlignVCenter)
    if pnl_color is not None:
        item.setForeground(6, pnl_color)
        item.setForeground(7, pnl_color)


def _dmy(iso: str) -> str:
    d = QDate.fromString((iso or "")[:10], "yyyy-MM-dd")
    return d.toString("dd.MM.yyyy") if d.isValid() else (iso or "")


class PortfolioTab(QWidget):
    """Karty KPI + widok Analityka (QML) jako glowna zawartosc - to jest to,
    co appka juz umiala pokazac najciekawiej, wiec staje sie domyslnym
    widokiem zamiast bycia "druga strona" za przeciskiem. Dodawanie/edycja/
    usuwanie zyje wylacznie w PortfolioManageDialog."""

    def __init__(self, portfolio_service, parent: QWidget | None = None, theme=None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self._theme = theme
        self._profit_negative = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # --- Karty KPI ---
        kpi_row = QHBoxLayout()
        kpi_colors = self._kpi_colors()
        self._value_card, self._value_value = self._make_kpi_card("Wartość portfela", kpi_colors[0])
        kpi_row.addWidget(self._value_card)
        self._cost_card, self._cost_value = self._make_kpi_card("Koszt nabycia", kpi_colors[1])
        kpi_row.addWidget(self._cost_card)
        self._profit_card, self._profit_value = self._make_kpi_card("Zysk / strata", kpi_colors[2])
        kpi_row.addWidget(self._profit_card)
        layout.addLayout(kpi_row)

        # --- Przycisk zarzadzania ---
        manage_row = QHBoxLayout()
        manage_row.addStretch(1)
        profits_btn = QPushButton("Zyski wg kategorii…")
        profits_btn.clicked.connect(self._open_profits)
        manage_row.addWidget(profits_btn)
        manage_btn = QPushButton("Zarządzaj aktywami…")
        manage_btn.clicked.connect(self._open_manage_window)
        manage_row.addWidget(manage_btn)
        add_btn = QPushButton("+  Nowe aktywo")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add_asset)
        manage_row.addWidget(add_btn)
        layout.addLayout(manage_row)

        # --- Analityka (QML) - glowna zawartosc karty ---
        from PySide6.QtQuickWidgets import QQuickWidget
        from ..portfolio_analytics_bridge import PortfolioAnalyticsBridge

        self._analytics_bridge = PortfolioAnalyticsBridge(self._svc)

        self._analytics_view = QQuickWidget()
        self._analytics_view.setResizeMode(QQuickWidget.SizeRootObjectToView)
        self._apply_qml_theme_context(theme)
        self._analytics_view.rootContext().setContextProperty("bridge", self._analytics_bridge)
        qml_path = Path(__file__).parent.parent / "qml" / "PortfolioAnalytics.qml"
        self._analytics_view.setSource(QUrl.fromLocalFile(str(qml_path)))
        if self._analytics_view.status() == QQuickWidget.Error:
            for error in self._analytics_view.errors():
                logging.getLogger(__name__).warning("Blad QML analityki portfela: %s", error.toString())

        layout.addWidget(self._analytics_view, 1)

        self.refresh()

    def _make_kpi_card(self, title: str, color: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("kpiCard")
        card.setMinimumHeight(84)
        card.setStyleSheet(
            f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}"
        )
        card_layout = QVBoxLayout(card)
        title_label = QLabel(title.upper())
        title_label.setStyleSheet("color: rgba(255,255,255,0.85); font-size: 11px; font-weight: 600; letter-spacing: 0.5px;")
        card_layout.addWidget(title_label)
        value_label = QLabel("—")
        value_font = value_label.font()
        value_font.setPointSize(value_font.pointSize() + 9)
        value_font.setBold(True)
        value_label.setFont(value_font)
        value_label.setStyleSheet("color: white; font-size: 24px; font-weight: 700;")
        card_layout.addWidget(value_label)
        return card, value_label

    def _kpi_colors(self) -> list[str]:
        palette = getattr(self._theme, "stat_palette", None) if self._theme else None
        if palette:
            return [palette[i % len(palette)] for i in range(3)]
        return ["#4f46e5", "#16a34a", "#d97706"]

    def _open_manage_window(self) -> None:
        dlg = PortfolioManageDialog(self._svc, self)
        dlg.exec()
        self.refresh()

    def _add_asset(self) -> None:
        if AssetDialog(self._svc, self).exec() == QDialog.Accepted:
            self.refresh()

    def _open_profits(self) -> None:
        ProfitsDialog(self._svc, self).exec()
        self.refresh()

    def _restyle_cards(self) -> None:
        colors = self._kpi_colors()
        if self._profit_negative:
            colors[2] = "#dc2626"  # strata = czerwony kafelek
        for card, color in zip((self._value_card, self._cost_card, self._profit_card), colors):
            card.setStyleSheet(f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}")

    def apply_theme(self, theme) -> None:
        self._theme = theme
        self._apply_qml_theme_context(theme)
        self._restyle_cards()

    def _apply_qml_theme_context(self, theme) -> None:
        """Wystawia kolory motywu jako context properties dla QML - ten sam
        motyw co reszta appki (patrz theme.py), QML nie ma wlasnej palety."""
        ctx = self._analytics_view.rootContext() if hasattr(self, "_analytics_view") else None
        if ctx is None:
            return
        if theme:
            ctx.setContextProperty("themeBackground", QColor(theme.background))
            ctx.setContextProperty("themePanel", QColor(theme.panel_background))
            ctx.setContextProperty("themeText", QColor(theme.text))
            ctx.setContextProperty("themeMuted", QColor(theme.muted_text))
            ctx.setContextProperty("themeBorder", QColor(theme.border))
            ctx.setContextProperty("themeDanger", QColor(theme.danger))
            ctx.setContextProperty("themeAccent", QColor(theme.accent))
            ctx.setContextProperty("themePalette", [QColor(c) for c in (theme.stat_palette or [])])
        else:
            for name, fallback in (
                ("themeBackground", "#1c1c1e"), ("themePanel", "#2c2c2e"),
                ("themeText", "#e5e5ea"), ("themeMuted", "#8e8e93"),
                ("themeBorder", "#48484a"), ("themeDanger", "#ff453a"),
                ("themeAccent", "#0a84ff"),
            ):
                ctx.setContextProperty(name, QColor(fallback))
            ctx.setContextProperty("themePalette", [QColor(c) for c in (
                "#0a84ff", "#30d158", "#ffd60a", "#ff9f0a", "#ff375f", "#bf5af2")])

    def refresh(self) -> None:
        summary = self._svc.portfolio_summary()
        self._value_value.setText(fmt_currency(summary["total_value"]))
        self._cost_value.setText(fmt_currency(summary["total_cost"]))
        self._profit_value.setText(fmt_currency_signed(summary["total_profit"]))
        self._profit_negative = summary["total_profit"] < 0
        self._restyle_cards()
        self._analytics_bridge.refresh()
