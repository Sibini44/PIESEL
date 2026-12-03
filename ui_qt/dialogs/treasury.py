from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QCompleter,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QButtonGroup,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)
from ..formatters import fmt_currency, fmt_currency_signed, fmt_date
from ._common import BaseDialog, _NEG_COLOR, _POS_COLOR, _add_delete_shortcut, _item, _save_cancel_buttons, _style_table, ask_yes_no


# ---------------------------------------------------------------------------
# Treasury
# ---------------------------------------------------------------------------


class AccountDialog(BaseDialog):
    """Nowe konto (bank / gotowka). Zapisuje przez on_submit(data); jesli serwis
    rzuci ValueError, blad pokazuje sie w oknie i okno zostaje otwarte."""

    def __init__(self, on_submit=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_submit = on_submit
        self.setWindowTitle("Nowe konto")
        self.setMinimumWidth(380)
        self.result_data: dict | None = None

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("np. Konto firmowe, Kasa")
        self.type_combo = QComboBox()
        self.type_combo.addItem("Bank", "bank")
        self.type_combo.addItem("Gotówka", "gotowka")
        self.opening_spin = QDoubleSpinBox()
        self.opening_spin.setRange(-1_000_000, 1_000_000)
        self.opening_spin.setDecimals(2)
        self.opening_spin.setSuffix(" zł")

        form = QFormLayout()
        form.addRow("Nazwa", self.name_edit)
        form.addRow("Typ", self.type_combo)
        form.addRow("Saldo początkowe", self.opening_spin)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.name_edit.setFocus()

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        if not name:
            self.show_error("Podaj nazwę konta.", self.name_edit)
            return
        data = {
            "name": name,
            "account_type": self.type_combo.currentData(),
            "opening_balance": self.opening_spin.value(),
        }
        if self._on_submit is not None:
            try:
                self._on_submit(data)
            except ValueError as exc:
                self.show_error(str(exc))
                return
        self.result_data = data
        self.accept()


class TransactionDialog(BaseDialog):
    """Nowa operacja na koncie. Rodzaj (przychod/koszt) wybiera sie dwoma
    przyciskami; pole KUP pojawia sie tylko przy koszcie. Kategorie podpowiadaja
    sie z poprzednich operacji."""

    def __init__(self, accounts, categories=(), on_submit=None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._on_submit = on_submit
        self.setWindowTitle("Nowa operacja")
        self.setMinimumWidth(440)
        self.result_data: dict | None = None

        self.income_btn = QPushButton("＋  Przychód")
        self.expense_btn = QPushButton("－  Koszt")
        direction_group = QButtonGroup(self)
        direction_group.setExclusive(True)
        direction_row = QHBoxLayout()
        for btn, color in ((self.income_btn, "#16a34a"), (self.expense_btn, "#dc2626")):
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setStyleSheet(
                f"QPushButton:checked{{background:{color};color:white;border:none;font-weight:600;}}"
            )
            direction_group.addButton(btn)
            direction_row.addWidget(btn, 1)
        self.income_btn.setChecked(True)
        self.income_btn.toggled.connect(self._on_direction_changed)

        self.account_combo = QComboBox()
        for acc in accounts:
            self.account_combo.addItem(f"{acc.name} ({fmt_currency(acc.balance)})", acc.id)

        self.amount_spin = QDoubleSpinBox()
        self.amount_spin.setRange(0.01, 1_000_000)
        self.amount_spin.setDecimals(2)
        self.amount_spin.setSuffix(" zł")

        self.category_edit = QLineEdit()
        self.category_edit.setPlaceholderText("np. paliwo, usługi, materiały")
        if categories:
            completer = QCompleter(list(categories), self.category_edit)
            completer.setCaseSensitivity(Qt.CaseInsensitive)
            self.category_edit.setCompleter(completer)

        self.kup_check = QCheckBox("Koszt uzyskania przychodu (KUP)")
        self.kup_check.setVisible(False)
        self.note_edit = QLineEdit()

        form = QFormLayout()
        form.addRow("Rodzaj", direction_row)
        form.addRow("Konto", self.account_combo)
        form.addRow("Kwota", self.amount_spin)
        form.addRow("Kategoria", self.category_edit)
        form.addRow("", self.kup_check)
        form.addRow("Notatka", self.note_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self.amount_spin.setFocus()
        self.amount_spin.selectAll()

    def _on_direction_changed(self, income: bool) -> None:
        self.kup_check.setVisible(not income)
        if income:
            self.kup_check.setChecked(False)

    def _save(self) -> None:
        account_id = self.account_combo.currentData()
        if account_id is None:
            self.show_error("Dodaj najpierw konto.", self.account_combo)
            return
        is_cost = self.expense_btn.isChecked()
        data = {
            "account_id": account_id,
            "direction": "koszt" if is_cost else "przychod",
            "amount": self.amount_spin.value(),
            "category": self.category_edit.text().strip(),
            "is_tax_deductible": is_cost and self.kup_check.isChecked(),
            "note": self.note_edit.text().strip(),
        }
        if self._on_submit is not None:
            try:
                self._on_submit(data)
            except ValueError as exc:
                self.show_error(str(exc))
                return
        self.result_data = data
        self.accept()


def new_account(svc, parent) -> bool:
    """Otwiera okno nowego konta i zapisuje je. True, gdy konto powstalo."""
    def submit(data: dict) -> None:
        svc.create_account(
            name=data["name"],
            account_type=data["account_type"],
            opening_balance=data["opening_balance"],
        )
    return AccountDialog(submit, parent).exec() == QDialog.Accepted


def new_transaction(svc, parent) -> bool:
    """Otwiera okno nowej operacji i zapisuje ja. Gdy nie ma jeszcze zadnego
    konta, proponuje najpierw dodanie konta. True, gdy operacja powstala."""
    accounts = svc.list_accounts()
    if not accounts:
        if ask_yes_no(parent, "Brak kont",
                      "Najpierw trzeba dodać konto. Dodać je teraz?") != QMessageBox.Yes:
            return False
        if not new_account(svc, parent):
            return False
        accounts = svc.list_accounts()
        if not accounts:
            return False
    categories = sorted({t.category for t in svc.list_transactions() if t.category})

    def submit(data: dict) -> None:
        svc.record_transaction(
            account_id=data["account_id"],
            direction=data["direction"],
            amount=data["amount"],
            category=data["category"],
            is_tax_deductible=data["is_tax_deductible"],
            note=data["note"],
        )
    return TransactionDialog(accounts, categories, submit, parent).exec() == QDialog.Accepted


class TreasuryAccountsDialog(QDialog):
    """Lista kont z saldami. Dodawanie w osobnym, prostym oknie (AccountDialog)."""

    def __init__(self, treasury_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = treasury_service
        self.setWindowTitle("Konta")
        self.setMinimumSize(520, 380)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("Twoje konta")
        title.setStyleSheet("font-weight:700;")
        top.addWidget(title)
        top.addStretch(1)
        new_btn = QPushButton("+  Nowe konto")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._new_account)
        top.addWidget(new_btn)
        layout.addLayout(top)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Nazwa", "Typ", "Saldo"])
        _style_table(self._table, stretch_col=0)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        _add_delete_shortcut(self._table, self._delete_selected)
        layout.addWidget(self._table, 1)

        self._empty_label = QLabel("Brak kont — dodaj pierwsze przyciskiem powyżej.")
        self._empty_label.setObjectName("subtitle")
        self._empty_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._empty_label)

        btn_row = QHBoxLayout()
        self._del_btn = QPushButton("Usuń zaznaczone")
        self._del_btn.clicked.connect(self._delete_selected)
        btn_row.addWidget(self._del_btn)
        btn_row.addStretch(1)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.refresh()

    def _new_account(self) -> None:
        if new_account(self._svc, self):
            self.refresh()

    def _update_buttons(self) -> None:
        self._del_btn.setEnabled(bool(self._table.selectedItems()))

    def _delete_selected(self) -> None:
        items = self._table.selectedItems()
        if not items:
            return
        account_id = self._table.item(items[0].row(), 0).data(Qt.UserRole)
        if ask_yes_no(self, "Potwierdź", "Usunąć zaznaczone konto?") != QMessageBox.Yes:
            return
        try:
            self._svc.delete_account(account_id)
        except Exception as e:
            QMessageBox.warning(self, "Nie można usunąć", str(e))
            return
        self.refresh()

    def refresh(self) -> None:
        accounts = self._svc.list_accounts()
        self._table.setRowCount(len(accounts))
        for row, acc in enumerate(accounts):
            name_item = _item(acc.name)
            name_item.setData(Qt.UserRole, acc.id)
            self._table.setItem(row, 0, name_item)
            self._table.setItem(row, 1, _item("Bank" if acc.account_type == "bank" else "Gotówka"))
            self._table.setItem(row, 2, _item(fmt_currency(acc.balance),
                                              _NEG_COLOR if acc.balance < 0 else None, right=True))
        self._empty_label.setVisible(not accounts)
        self._update_buttons()


class TreasuryTransactionsDialog(QDialog):
    """Pelny widok operacji: filtr konta, wyszukiwanie, podsumowanie widocznych
    operacji i eksport do XLSX. Eksportuje dokladnie to, co widac (z filtrem
    konta i wyszukiwaniem). Nowa operacja - osobne, proste okno."""

    def __init__(self, treasury_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = treasury_service
        self._transactions: list = []
        self.setWindowTitle("Operacje na kontach")
        self.setMinimumSize(860, 560)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        top.setSpacing(8)
        top.addWidget(QLabel("Konto:"))
        self._account_filter = QComboBox()
        self._account_filter.currentIndexChanged.connect(self.refresh)
        top.addWidget(self._account_filter)
        self._search = QLineEdit()
        self._search.setPlaceholderText("Szukaj (kategoria, notatka…)")
        self._search.setClearButtonEnabled(True)
        self._search.setMaximumWidth(260)
        self._search.textChanged.connect(self._apply_search)
        top.addWidget(self._search)
        top.addStretch(1)
        new_btn = QPushButton("+  Nowa operacja")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._new_transaction)
        top.addWidget(new_btn)
        layout.addLayout(top)

        self._table = QTableWidget(0, 7)
        self._table.setHorizontalHeaderLabels(
            ["Data", "Konto", "Rodzaj", "Kwota", "Kategoria", "KUP", "Notatka"]
        )
        _style_table(self._table)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        _add_delete_shortcut(self._table, self._delete_selected)
        layout.addWidget(self._table, 1)

        self._summary = QLabel("")
        self._summary.setObjectName("subtitle")
        layout.addWidget(self._summary)

        btn_row = QHBoxLayout()
        self._del_btn = QPushButton("Usuń zaznaczoną")
        self._del_btn.clicked.connect(self._delete_selected)
        btn_row.addWidget(self._del_btn)
        btn_row.addStretch(1)
        export_btn = QPushButton("Eksportuj do XLSX…")
        export_btn.clicked.connect(self._export_xlsx)
        btn_row.addWidget(export_btn)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self._load_accounts()
        self.refresh()

    def _load_accounts(self) -> None:
        current = self._account_filter.currentData()
        self._account_filter.blockSignals(True)
        self._account_filter.clear()
        self._account_filter.addItem("Wszystkie konta", None)
        for acc in self._svc.list_accounts():
            self._account_filter.addItem(acc.name, acc.id)
        idx = self._account_filter.findData(current)
        if idx >= 0:
            self._account_filter.setCurrentIndex(idx)
        self._account_filter.blockSignals(False)

    def _new_transaction(self) -> None:
        if new_transaction(self._svc, self):
            self._load_accounts()
            self.refresh()

    def refresh(self, *_args) -> None:
        self._transactions = self._svc.list_transactions(account_id=self._account_filter.currentData())
        table = self._table
        table.setRowCount(len(self._transactions))
        for row, tx in enumerate(self._transactions):
            income = tx.direction == "przychod"
            color = _POS_COLOR if income else _NEG_COLOR
            date_item = _item(fmt_date(tx.date))
            date_item.setData(Qt.UserRole, tx.id)
            table.setItem(row, 0, date_item)
            table.setItem(row, 1, _item(tx.account_name))
            table.setItem(row, 2, _item("Przychód" if income else "Koszt", color))
            table.setItem(row, 3, _item(("+" if income else "\u2212") + fmt_currency(tx.amount), color, right=True))
            table.setItem(row, 4, _item(tx.category or ""))
            table.setItem(row, 5, _item("✓" if tx.is_tax_deductible else ""))
            table.setItem(row, 6, _item(tx.note or ""))
        self._apply_search()

    def _apply_search(self, *_args) -> None:
        text = self._search.text().strip().lower()
        income = cost = 0.0
        shown = 0
        for row, tx in enumerate(self._transactions):
            hay = f"{tx.date} {tx.account_name} {tx.category or ''} {tx.note or ''}".lower()
            visible = not text or text in hay
            self._table.setRowHidden(row, not visible)
            if visible:
                shown += 1
                if tx.direction == "przychod":
                    income += tx.amount
                else:
                    cost += tx.amount
        self._summary.setText(
            f"Operacji: {shown}   ·   Przychody: {fmt_currency(income)}   ·   "
            f"Koszty: {fmt_currency(cost)}   ·   Wynik: {fmt_currency_signed(income - cost)}"
        )
        self._update_buttons()

    def _visible_transactions(self) -> list:
        return [tx for row, tx in enumerate(self._transactions) if not self._table.isRowHidden(row)]

    def _update_buttons(self) -> None:
        self._del_btn.setEnabled(bool(self._table.selectedItems()))

    def _delete_selected(self) -> None:
        items = self._table.selectedItems()
        if not items:
            return
        tx_id = self._table.item(items[0].row(), 0).data(Qt.UserRole)
        if ask_yes_no(self, "Potwierdź", "Usunąć zaznaczoną operację?") != QMessageBox.Yes:
            return
        self._svc.delete_transaction(tx_id)
        self._load_accounts()
        self.refresh()

    def _export_xlsx(self) -> None:
        transactions = self._visible_transactions()
        if not transactions:
            QMessageBox.information(self, "Brak danych", "Brak operacji do wyeksportowania.")
            return
        path, _ = QFileDialog.getSaveFileName(
            self, "Zapisz jako", "operacje_treasury.xlsx", "Excel (*.xlsx)"
        )
        if not path:
            return
        try:
            from mini_erp.excel_export import export_treasury_transactions
            export_treasury_transactions(Path(path), transactions)
            QMessageBox.information(self, "Gotowe", f"Wyeksportowano {len(transactions)} operacji.")
        except OSError as e:
            QMessageBox.warning(self, "Błąd zapisu", str(e))


class TreasuryTab(QWidget):
    """Podglad (salda kont, ostatnie operacje) + szybkie akcje. Dodawanie
    operacji i kont zyje w prostych oknach (TransactionDialog/AccountDialog),
    pelne zarzadzanie w TreasuryAccountsDialog/TreasuryTransactionsDialog."""

    RECENT_TX_LIMIT = 8

    def __init__(self, treasury_service, parent: QWidget | None = None, theme=None) -> None:
        super().__init__(parent)
        self._svc = treasury_service
        self._theme = theme

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # --- Karty KPI ---
        kpi_row = QHBoxLayout()
        kpi_colors = self._kpi_colors()
        self._balance_card, self._balance_value = self._make_kpi_card("Łączne saldo", kpi_colors[0])
        kpi_row.addWidget(self._balance_card)
        self._accounts_card, self._accounts_value = self._make_kpi_card("Liczba kont", kpi_colors[1])
        kpi_row.addWidget(self._accounts_card)
        self._last_tx_card, self._last_tx_value = self._make_kpi_card("Ostatnia operacja", kpi_colors[2])
        kpi_row.addWidget(self._last_tx_card)
        layout.addLayout(kpi_row)

        # --- Pusty stan: zachecenie do dodania pierwszego konta ---
        self._empty_box = QFrame()
        self._empty_box.setObjectName("emptyBox")
        self._empty_box.setStyleSheet(
            "QFrame#emptyBox{border:1px dashed palette(mid);border-radius:10px;}"
        )
        empty_lay = QHBoxLayout(self._empty_box)
        empty_lay.setContentsMargins(16, 12, 16, 12)
        empty_text = QLabel("Nie masz jeszcze żadnego konta. Dodaj pierwsze, aby zacząć zapisywać operacje.")
        empty_text.setWordWrap(True)
        empty_lay.addWidget(empty_text, 1)
        empty_btn = QPushButton("+  Dodaj konto")
        empty_btn.setObjectName("primary")
        empty_btn.clicked.connect(self._new_account)
        empty_lay.addWidget(empty_btn)
        layout.addWidget(self._empty_box)

        # --- Konta (podglad) ---
        accounts_header = QHBoxLayout()
        accounts_title = QLabel("Konta")
        accounts_title.setStyleSheet("font-weight:700;")
        accounts_header.addWidget(accounts_title)
        accounts_header.addStretch(1)
        accounts_btn = QPushButton("Zarządzaj kontami…")
        accounts_btn.clicked.connect(self._open_accounts_window)
        accounts_header.addWidget(accounts_btn)
        layout.addLayout(accounts_header)

        self._accounts_preview = QTableWidget(0, 3)
        self._accounts_preview.setHorizontalHeaderLabels(["Nazwa", "Typ", "Saldo"])
        _style_table(self._accounts_preview, stretch_col=0)
        self._accounts_preview.setSelectionMode(QAbstractItemView.NoSelection)
        self._accounts_preview.setMaximumHeight(160)
        self._accounts_preview.doubleClicked.connect(self._open_accounts_window)
        layout.addWidget(self._accounts_preview)

        # --- Ostatnie operacje (podglad) ---
        tx_header = QHBoxLayout()
        tx_title = QLabel("Ostatnie operacje")
        tx_title.setStyleSheet("font-weight:700;")
        tx_header.addWidget(tx_title)
        tx_header.addStretch(1)
        all_btn = QPushButton("Wszystkie operacje…")
        all_btn.clicked.connect(self._open_transactions_window)
        tx_header.addWidget(all_btn)
        new_btn = QPushButton("+  Nowa operacja")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._new_transaction)
        tx_header.addWidget(new_btn)
        layout.addLayout(tx_header)

        self._tx_preview = QTableWidget(0, 5)
        self._tx_preview.setHorizontalHeaderLabels(["Data", "Konto", "Rodzaj", "Kwota", "Kategoria"])
        _style_table(self._tx_preview)
        self._tx_preview.setSelectionMode(QAbstractItemView.NoSelection)
        self._tx_preview.doubleClicked.connect(self._open_transactions_window)
        layout.addWidget(self._tx_preview, 1)

        self.refresh()

    def _make_kpi_card(self, title: str, color: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("kpiCard")
        card.setMinimumHeight(84)
        card.setStyleSheet(
            f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}"
        )
        card_layout = QVBoxLayout(card)
        # na jasnym tle (np. zolta karta) bialy tekst jest nieczytelny - wtedy ciemny
        bg = QColor(color)
        light = (0.299 * bg.red() + 0.587 * bg.green() + 0.114 * bg.blue()) > 170
        fg, fg_dim = ("#1f2937", "rgba(31,41,55,0.8)") if light else ("white", "rgba(255,255,255,0.85)")
        title_label = QLabel(title.upper())
        title_label.setStyleSheet(f"color: {fg_dim}; font-size: 11px; font-weight: 600; letter-spacing: 0.5px;")
        card_layout.addWidget(title_label)
        value_label = QLabel("—")
        value_font = value_label.font()
        value_font.setPointSize(value_font.pointSize() + 9)
        value_font.setBold(True)
        value_label.setFont(value_font)
        value_label.setStyleSheet(f"color: {fg}; font-size: 24px; font-weight: 700;")
        card_layout.addWidget(value_label)
        return card, value_label

    def _kpi_colors(self) -> list[str]:
        """Kolory kafelkow - z aktywnego motywu (stat_palette) jesli jest
        dostepny, ten sam zestaw co karty KPI w naglowku appki, zeby appka
        byla wizualnie spojna. Fallback na stale kolory, gdy motyw jeszcze
        nie jest znany (np. wywolanie przed pelnym zaladowaniem)."""
        palette = getattr(self._theme, "stat_palette", None) if self._theme else None
        if palette:
            return [palette[i % len(palette)] for i in range(3)]
        return ["#4f46e5", "#0891b2", "#d97706"]

    def _new_account(self) -> None:
        if new_account(self._svc, self):
            self.refresh()

    def _new_transaction(self) -> None:
        if new_transaction(self._svc, self):
            self.refresh()

    def _open_accounts_window(self, *_args) -> None:
        dlg = TreasuryAccountsDialog(self._svc, self)
        dlg.exec()
        self.refresh()

    def _open_transactions_window(self, *_args) -> None:
        dlg = TreasuryTransactionsDialog(self._svc, self)
        dlg.exec()
        self.refresh()

    def apply_theme(self, theme) -> None:
        self._theme = theme
        colors = self._kpi_colors()
        for card, color in zip((self._balance_card, self._accounts_card, self._last_tx_card), colors):
            card.setStyleSheet(f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}")

    def refresh(self) -> None:
        accounts = self._svc.list_accounts()
        total = sum(a.balance for a in accounts)

        self._balance_value.setText(fmt_currency(total))
        self._accounts_value.setText(str(len(accounts)))
        self._empty_box.setVisible(not accounts)
        self._accounts_preview.setVisible(bool(accounts))

        self._accounts_preview.setRowCount(len(accounts))
        for row, acc in enumerate(accounts):
            self._accounts_preview.setItem(row, 0, _item(acc.name))
            self._accounts_preview.setItem(
                row, 1, _item("Bank" if acc.account_type == "bank" else "Gotówka")
            )
            self._accounts_preview.setItem(
                row, 2, _item(fmt_currency(acc.balance), _NEG_COLOR if acc.balance < 0 else None, right=True)
            )

        transactions = self._svc.list_transactions()[: self.RECENT_TX_LIMIT]
        self._last_tx_value.setText(fmt_date(transactions[0].date) if transactions else "—")

        self._tx_preview.setRowCount(len(transactions))
        for row, tx in enumerate(transactions):
            income = tx.direction == "przychod"
            color = _POS_COLOR if income else _NEG_COLOR
            self._tx_preview.setItem(row, 0, _item(fmt_date(tx.date)))
            self._tx_preview.setItem(row, 1, _item(tx.account_name))
            self._tx_preview.setItem(row, 2, _item("Przychód" if income else "Koszt", color))
            self._tx_preview.setItem(
                row, 3, _item(("+" if income else "\u2212") + fmt_currency(tx.amount), color, right=True)
            )
            self._tx_preview.setItem(row, 4, _item(tx.category or ""))
