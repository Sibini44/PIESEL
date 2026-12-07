"""Zakladka Ogloszenia: hurtowy generator ogloszen do serwisow sprzedazowych dla pozycji z magazynu.

Dla zaznaczonych pozycji generuje tytul, opis, sugerowana cene i sugerowany typ paczki, a takze
pamieta, w ktorych serwisach (Allegro, OLX... - lista serwisow mozna pobrac z Klientow) ogloszenie jest wystawione.
Nic nie zmienia w stanach ani w cenniku."""
from __future__ import annotations

import unicodedata
from datetime import date
from typing import Callable

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QDoubleSpinBox, QFileDialog,
    QFormLayout, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QListWidget, QListWidgetItem, QMenu, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget,
)

from mini_erp.listing_service import (
    CONDITIONS, DEFAULT_MARKUP_PCT, STATUSES, TITLE_MAX, Channel, Draft, ItemRow, ListingError, ListingService,
    build_title, listing_plain_text, suggest_package,
)
from ui_qt.formatters import fmt_currency, fmt_qty

NEG_COLOR = "#dc2626"
WARN_COLOR = "#d97706"
POS_COLOR = "#16a34a"
FILTERS = ["Wszystkie", "Ze stanem", "Bez opisu", "Bez ogłoszeń", "Wystawione", "Do zdjęcia (brak stanu)"]


def _fold(text) -> str:
    text = str(text or "").lower().replace("ł", "l")
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


def _spin(maximum: float = 100000, decimals: int = 2, suffix: str = "") -> QDoubleSpinBox:
    s = QDoubleSpinBox()
    s.setRange(0, maximum)
    s.setDecimals(decimals)
    s.setSpecialValueText("—")      # 0 = brak danych
    s.setSuffix(suffix)
    s.setGroupSeparatorShown(False)
    return s


def _none_if_zero(v: float) -> float | None:
    return v if v > 0 else None


# --------------------------------------------------------------------------- edycja jednego ogloszenia

class EditDraftDialog(QDialog):
    def __init__(self, row: ItemRow, service: ListingService, channels: list[Channel], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle(f"Ogłoszenie — {row.name}")
        self.setMinimumWidth(560)
        self._row, self._svc = row, service
        d = row.draft or Draft(row.item_id)
        self.result_draft: Draft | None = None

        self._title = QLineEdit(d.title)
        self._title.setMaxLength(TITLE_MAX)
        self._count = QLabel("")
        self._count.setObjectName("subtitle")
        self._title.textChanged.connect(lambda t: self._count.setText(f"{len(t)}/{TITLE_MAX}"))
        self._count.setText(f"{len(d.title)}/{TITLE_MAX}")
        self._cond = QComboBox()
        self._cond.addItems(CONDITIONS)
        self._cond.setCurrentText(d.condition)
        self._price = _spin(1_000_000, 2, " zł")
        self._price.setValue(d.price or 0)
        self._weight = _spin(2000, 3, " kg"); self._weight.setValue(d.weight_kg or 0)
        self._len = _spin(1000, 1, " cm"); self._len.setValue(d.length_cm or 0)
        self._wid = _spin(1000, 1, " cm"); self._wid.setValue(d.width_cm or 0)
        self._hei = _spin(1000, 1, " cm"); self._hei.setValue(d.height_cm or 0)
        self._package = QComboBox()
        self._package.setEditable(True)
        self._package.addItems(["Paczkomat A", "Paczkomat B", "Paczkomat C", "Kurier — paczka",
                                "Kurier — przesyłka gabarytowa / paleta", "Odbiór osobisty"])
        self._package.setCurrentText(d.package)
        self._package.lineEdit().setPlaceholderText("np. Paczkomat B")
        auto = QPushButton("Podpowiedz paczkę")
        auto.setToolTip("Dobiera paczkę na podstawie wymiarów i wagi")
        auto.clicked.connect(self._auto_package)
        # Pola, z ktorych generator buduje opis - im wiecej konkretow, tym mniej "szablonowy" tekst.
        self._highlights = QPlainTextEdit(d.highlights)
        self._highlights.setPlaceholderText("Jedna cecha w linii, np.\nRęcznie szlifowane krawędzie\n"
                                            "Impregnowane drewno — wytrzymuje deszcz")
        self._highlights.setFixedHeight(78)
        self._usage = QLineEdit(d.usage)
        self._usage.setPlaceholderText("np. do ogrodu, na balkon, jako prezent dla działkowca")
        self._in_box = QPlainTextEdit(d.in_box)
        self._in_box.setPlaceholderText("Jedna pozycja w linii, np.\nBudka\nZestaw wkrętów montażowych")
        self._in_box.setFixedHeight(58)
        self._desc = QPlainTextEdit(d.description)
        self._desc.setMinimumHeight(190)
        regen = QPushButton("Wygeneruj opis od nowa")
        regen.setToolTip("Buduje opis z nazwy, materiałów z receptury, wymiarów, wagi, paczki "
                         "oraz pól Cechy / Zastosowanie / W zestawie.")
        regen.clicked.connect(self._regen)
        copy_title = QPushButton("Kopiuj tytuł")
        copy_title.clicked.connect(lambda: QGuiApplication.clipboard().setText(self._title.text().strip()))
        copy_desc = QPushButton("Kopiuj opis")
        copy_desc.clicked.connect(lambda: QGuiApplication.clipboard().setText(self._desc.toPlainText().strip()))

        price_hint, source = service.suggest_price(row)
        hint = (f"Sugestia: {fmt_currency(price_hint)} ({source})" if price_hint is not None else "Brak ceny w cenniku i kosztu.")
        fees = [f"{c.name}: {fmt_currency(self._gross(c.fee_pct))}" for c in channels if c.fee_pct > 0 and c.active]
        self._fee_label = QLabel("")
        self._fee_label.setObjectName("subtitle")
        self._fee_label.setWordWrap(True)
        self._price.valueChanged.connect(self._update_fees)
        self._channels = channels

        form = QFormLayout()
        form.addRow("Tytuł", self._title)
        form.addRow("", self._count)
        form.addRow("Stan towaru", self._cond)
        form.addRow("Cena (netto)", self._price)
        form.addRow("", QLabel(hint))
        form.addRow("", self._fee_label)
        dims = QHBoxLayout()
        for w in (self._len, self._wid, self._hei):
            dims.addWidget(w)
        form.addRow("Wymiary (dł. × szer. × wys.)", dims)
        form.addRow("Waga", self._weight)
        pk = QHBoxLayout(); pk.addWidget(self._package, 1); pk.addWidget(auto)
        form.addRow("Sugerowana paczka", pk)
        form.addRow("Najważniejsze cechy", self._highlights)
        form.addRow("Zastosowanie", self._usage)
        form.addRow("W zestawie", self._in_box)
        form.addRow("Opis", self._desc)
        actions = QHBoxLayout()
        actions.addWidget(regen); actions.addStretch(1); actions.addWidget(copy_title); actions.addWidget(copy_desc)
        form.addRow("", actions)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Zapisz")
        buttons.button(QDialogButtonBox.Cancel).setText("Anuluj")
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addWidget(buttons)
        self._update_fees()

    def _gross(self, fee_pct: float) -> float:
        return self._price.value() / (1 - fee_pct / 100) if fee_pct < 100 else 0.0

    def _update_fees(self) -> None:
        ch = [c for c in self._channels if c.fee_pct > 0 and c.active]
        if not ch or not self._price.value():
            self._fee_label.setText("")
            return
        self._fee_label.setText("Cena w serwisie, by po prowizji zostało " + fmt_currency(self._price.value()) + ": "
                                + "; ".join(f"{c.name} {fmt_currency(self._gross(c.fee_pct))}" for c in ch))

    def _auto_package(self) -> None:
        self._package.setCurrentText(suggest_package(_none_if_zero(self._weight.value()), _none_if_zero(self._len.value()),
                                                     _none_if_zero(self._wid.value()), _none_if_zero(self._hei.value())))

    def _current_draft(self) -> Draft:
        return Draft(self._row.item_id, self._title.text().strip(), self._desc.toPlainText().strip(),
                     _none_if_zero(self._price.value()), self._cond.currentText(),
                     _none_if_zero(self._weight.value()), _none_if_zero(self._len.value()),
                     _none_if_zero(self._wid.value()), _none_if_zero(self._hei.value()),
                     self._package.currentText().strip(), self._highlights.toPlainText().strip(),
                     self._usage.text().strip(), self._in_box.toPlainText().strip())

    def _regen(self) -> None:
        self._auto_package() if not self._package.currentText().strip() else None
        self._title.setText(build_title(self._row.name, self._cond.currentText()))
        self._desc.setPlainText(self._svc.describe(self._row, self._current_draft()))

    def _save(self) -> None:
        d = self._current_draft()
        try:
            self._svc.save_draft(d)
        except ListingError as exc:
            QMessageBox.warning(self, "Ogłoszenie", str(exc))
            return
        self.result_draft = d
        self.accept()


# --------------------------------------------------------------------------- gdzie wystawione

class PublishDialog(QDialog):
    """Zaznacz serwisy, w ktorych ogloszenie jest (albo ma byc) wystawione. Dla jednej pozycji mozna tez wpisac linki."""

    def __init__(self, rows: list[ItemRow], channels: list[Channel], service: ListingService, parent=None) -> None:
        super().__init__(parent)
        self._rows, self._svc = rows, service
        self._single = len(rows) == 1
        self._channels = [c for c in channels if c.active]
        self.setWindowTitle("Gdzie wystawione — " + (rows[0].name if self._single else f"{len(rows)} pozycji"))
        self.setMinimumSize(640, 380)
        existing = {l.channel_id: l for l in rows[0].listings} if self._single else {}
        self._existing = existing

        self._table = QTableWidget(len(self._channels), 4)
        self._table.setHorizontalHeaderLabels(["Wystawione", "Serwis", "Status", "Link do ogłoszenia"])
        self._table.verticalHeader().hide()
        self._table.setSelectionMode(QAbstractItemView.NoSelection)
        self._checks: list[QCheckBox] = []
        self._status: list[QComboBox] = []
        self._urls: list[QLineEdit] = []
        for r, ch in enumerate(self._channels):
            ex = existing.get(ch.id)
            chk = QCheckBox(); chk.setChecked(ex is not None)
            holder = QWidget(); hl = QHBoxLayout(holder); hl.setContentsMargins(10, 0, 0, 0); hl.addWidget(chk)
            self._table.setCellWidget(r, 0, holder)
            name = QTableWidgetItem(ch.name + (f"  (klient: {ch.client_name})" if ch.client_name else ""))
            name.setFlags(Qt.ItemIsEnabled)
            self._table.setItem(r, 1, name)
            st = QComboBox(); st.addItems(STATUSES); st.setCurrentText(ex.status if ex else "aktywne")
            self._table.setCellWidget(r, 2, st)
            url = QLineEdit(ex.url if ex else ""); url.setEnabled(self._single)
            url.setPlaceholderText("https://…" if self._single else "(przy wielu pozycjach niedostępne)")
            self._table.setCellWidget(r, 3, url)
            self._checks.append(chk); self._status.append(st); self._urls.append(url)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(3, QHeaderView.Stretch)
        self._table.resizeColumnToContents(0); self._table.resizeColumnToContents(2)

        self._date = QDateEdit(QDate.currentDate()); self._date.setCalendarPopup(True)
        self._date.setDisplayFormat("dd.MM.yyyy")
        info = QLabel("Zaznaczone serwisy dostaną status z listy. " + (
            "Odznaczenie serwisu usuwa wpis o ogłoszeniu." if self._single else
            "Odznaczone serwisy zostają bez zmian (nic nie jest usuwane)."))
        info.setObjectName("subtitle"); info.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Zapisz")
        buttons.button(QDialogButtonBox.Cancel).setText("Anuluj")
        buttons.accepted.connect(self._save); buttons.rejected.connect(self.reject)
        dl = QHBoxLayout(); dl.addWidget(QLabel("Data wystawienia (dla nowych)")); dl.addWidget(self._date); dl.addStretch(1)
        root = QVBoxLayout(self)
        root.addWidget(self._table, 1); root.addLayout(dl); root.addWidget(info); root.addWidget(buttons)

    def _save(self) -> None:
        ids = [r.item_id for r in self._rows]
        on = self._date.date().toString("yyyy-MM-dd")
        try:
            for i, ch in enumerate(self._channels):
                status = self._status[i].currentText()
                if self._checks[i].isChecked():
                    if self._single and ch.id in self._existing:
                        ex = self._existing[ch.id]
                        self._svc.update_listing(ex.id, status=status, url=self._urls[i].text())
                    else:
                        self._svc.set_listings(ids, [ch.id], status, listed_on=on)
                        if self._single and self._urls[i].text().strip():
                            fresh = [l for l in self._svc.list_rows(cost_getter=None)
                                     if l.item_id == ids[0]][0].listings
                            for l in fresh:
                                if l.channel_id == ch.id:
                                    self._svc.update_listing(l.id, url=self._urls[i].text())
                    if not self._single:
                        # wiele pozycji: ustaw status takze tam, gdzie wpis juz byl
                        self._svc.set_listings(ids, [ch.id], status, listed_on=on)
                elif self._single and ch.id in self._existing:
                    self._svc.remove_listing(self._existing[ch.id].id)
        except ListingError as exc:
            QMessageBox.warning(self, "Ogłoszenia", str(exc))
            return
        self.accept()


# --------------------------------------------------------------------------- serwisy

class ChannelEditDialog(QDialog):
    def __init__(self, ch: Channel | None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Serwis" if ch is None else f"Serwis — {ch.name}")
        self._name = QLineEdit(ch.name if ch else "")
        self._url = QLineEdit(ch.url if ch else ""); self._url.setPlaceholderText("https://…")
        self._fee = _spin(99, 2, " %"); self._fee.setValue(ch.fee_pct if ch else 0); self._fee.setSpecialValueText("0 % (brak)")
        self._note = QLineEdit(ch.note if ch else "")
        self._active = QCheckBox("Używany (pokazuj przy wystawianiu)"); self._active.setChecked(ch.active if ch else True)
        form = QFormLayout()
        form.addRow("Nazwa", self._name); form.addRow("Adres serwisu", self._url)
        form.addRow("Prowizja serwisu", self._fee); form.addRow("Notatka", self._note); form.addRow("", self._active)
        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Save).setText("Zapisz"); buttons.button(QDialogButtonBox.Cancel).setText("Anuluj")
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self); root.addLayout(form); root.addWidget(buttons)

    def values(self) -> dict:
        return dict(name=self._name.text(), url=self._url.text(), fee_pct=self._fee.value(),
                    note=self._note.text(), active=self._active.isChecked())


class ClientPickDialog(QDialog):
    def __init__(self, clients: list[tuple[int, str]], parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Pobierz serwisy z listy klientów")
        self.setMinimumSize(420, 440)
        self._search = QLineEdit(); self._search.setPlaceholderText("Szukaj klienta…"); self._search.setClearButtonEnabled(True)
        self._list = QListWidget()
        for cid, name in clients:
            it = QListWidgetItem(name); it.setData(Qt.UserRole, cid)
            it.setFlags(it.flags() | Qt.ItemIsUserCheckable); it.setCheckState(Qt.Unchecked)
            self._list.addItem(it)
        self._search.textChanged.connect(self._filter)
        info = QLabel("Zaznacz klientów, którzy są serwisami sprzedażowymi (np. Allegro). "
                      "Zostaną dodani do listy serwisów razem z powiązaniem z kartą klienta.")
        info.setObjectName("subtitle"); info.setWordWrap(True)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.button(QDialogButtonBox.Ok).setText("Dodaj zaznaczonych"); buttons.button(QDialogButtonBox.Cancel).setText("Anuluj")
        buttons.accepted.connect(self.accept); buttons.rejected.connect(self.reject)
        root = QVBoxLayout(self); root.addWidget(info); root.addWidget(self._search); root.addWidget(self._list, 1); root.addWidget(buttons)

    def _filter(self, text: str) -> None:
        f = _fold(text)
        for i in range(self._list.count()):
            self._list.item(i).setHidden(bool(f) and f not in _fold(self._list.item(i).text()))

    def selected_ids(self) -> list[int]:
        return [self._list.item(i).data(Qt.UserRole) for i in range(self._list.count())
                if self._list.item(i).checkState() == Qt.Checked]


class ChannelsDialog(QDialog):
    def __init__(self, service: ListingService, parent=None) -> None:
        super().__init__(parent)
        self._svc = service
        self.setWindowTitle("Serwisy sprzedażowe")
        self.setMinimumSize(640, 380)
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["Serwis", "Adres", "Prowizja", "Klient", "Używany"])
        self._table.verticalHeader().hide()
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._table.doubleClicked.connect(lambda *_: self._edit())
        self._channels: list[Channel] = []
        add = QPushButton("Dodaj…"); add.clicked.connect(self._add)
        edit = QPushButton("Edytuj…"); edit.clicked.connect(self._edit)
        dele = QPushButton("Usuń"); dele.clicked.connect(self._delete)
        imp = QPushButton("Pobierz z klientów…"); imp.clicked.connect(self._import)
        close = QPushButton("Zamknij"); close.clicked.connect(self.accept)
        bar = QHBoxLayout()
        for b in (add, edit, dele, imp):
            bar.addWidget(b)
        bar.addStretch(1); bar.addWidget(close)
        root = QVBoxLayout(self); root.addWidget(self._table, 1); root.addLayout(bar)
        self._reload()

    def _reload(self) -> None:
        self._channels = self._svc.list_channels()
        self._table.setRowCount(len(self._channels))
        for r, c in enumerate(self._channels):
            for col, text in enumerate((c.name, c.url, f"{c.fee_pct:g} %" if c.fee_pct else "—", c.client_name or "—",
                                        "tak" if c.active else "nie")):
                self._table.setItem(r, col, QTableWidgetItem(text))

    def _current(self) -> Channel | None:
        r = self._table.currentRow()
        return self._channels[r] if 0 <= r < len(self._channels) else None

    def _add(self) -> None:
        dlg = ChannelEditDialog(None, self)
        if dlg.exec() == QDialog.Accepted:
            self._try(lambda: self._svc.save_channel(None, **dlg.values()))

    def _edit(self) -> None:
        c = self._current()
        if not c:
            return
        dlg = ChannelEditDialog(c, self)
        if dlg.exec() == QDialog.Accepted:
            self._try(lambda: self._svc.save_channel(c.id, client_id=c.client_id, **dlg.values()))

    def _delete(self) -> None:
        c = self._current()
        if not c:
            return
        from ui_qt.undo_toast import show_undo
        snap = self._svc.delete_channel_undoable(c.id)
        self._reload()
        n = len(dict(snap.tables).get("listings", []))
        show_undo(self, f"Usunięto serwis „{c.name}”" + (f" i {n} wpisów o ogłoszeniach" if n else ""), snap.restore, self._reload)

    def _import(self) -> None:
        dlg = ClientPickDialog(self._svc.list_clients(), self)
        if dlg.exec() == QDialog.Accepted:
            n = self._svc.import_channels_from_clients(dlg.selected_ids())
            self._reload()
            QMessageBox.information(self, "Serwisy", f"Dodano serwisów: {n}." if n else "Nic nowego — wybrani klienci są już na liście.")

    def _try(self, fn) -> None:
        try:
            fn()
        except ListingError as exc:
            QMessageBox.warning(self, "Serwis", str(exc))
        self._reload()


# --------------------------------------------------------------------------- zakladka

class ListingsTab(QWidget):
    COLS = ["SKU", "Nazwa", "Stan", "Cena", "Paczka", "Opis", "Wystawione w"]

    def __init__(self, service: ListingService | None = None, cost_getter: Callable[[int], float | None] | None = None,
                 on_notify: Callable[[str], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._svc = service or ListingService()
        self._cost_getter = cost_getter
        self._notify = on_notify or (lambda _t: None)
        self._rows: list[ItemRow] = []
        self._shown: list[ItemRow] = []

        self._search = QLineEdit(); self._search.setPlaceholderText("Szukaj (nazwa, SKU…)")
        self._search.setClearButtonEnabled(True); self._search.setMaximumWidth(300)
        self._filter = QComboBox(); self._filter.addItems(FILTERS)
        self._materials = QCheckBox("Pokaż też materiały")
        self._count = QLabel(""); self._count.setObjectName("subtitle")
        self._search.textChanged.connect(self._apply_filter)
        self._filter.currentIndexChanged.connect(self._apply_filter)
        self._materials.toggled.connect(lambda *_: self.refresh())

        self._table = QTableWidget(0, len(self.COLS))
        self._table.setHorizontalHeaderLabels(self.COLS)
        self._table.verticalHeader().hide()
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.ExtendedSelection)
        self._table.setAlternatingRowColors(True)
        self._table.setSortingEnabled(False)
        hdr = self._table.horizontalHeader()
        hdr.setSectionResizeMode(QHeaderView.ResizeToContents)
        hdr.setSectionResizeMode(1, QHeaderView.Stretch)
        hdr.setSectionResizeMode(6, QHeaderView.Stretch)
        self._table.doubleClicked.connect(lambda *_: self.edit_selected())
        self._table.itemSelectionChanged.connect(self._update_buttons)
        self._table.setContextMenuPolicy(Qt.CustomContextMenu)
        self._table.customContextMenuRequested.connect(self._context_menu)
        from ui_qt.empty_state import attach
        self._empty = attach(self._table, self._empty_text)
        from ui_qt import table_toolkit
        table_toolkit.attach(self, self._table, search=self._search, filter_combo=self._filter, key="ogloszenia")

        self._btn_gen = QPushButton("Generuj ogłoszenia"); self._btn_gen.setObjectName("primary")
        self._btn_gen.setToolTip("Tytuł, opis, cena i paczka dla zaznaczonych pozycji (bez zaznaczenia: wszystkie widoczne). "
                                 "Uzupełnia tylko puste pola — Twoje poprawki zostają.")
        self._btn_gen.clicked.connect(self.generate)
        self._btn_edit = QPushButton("Edytuj…"); self._btn_edit.clicked.connect(self.edit_selected)
        self._btn_pub = QPushButton("Gdzie wystawione…"); self._btn_pub.clicked.connect(self.publish_selected)
        self._btn_ch = QPushButton("Serwisy…"); self._btn_ch.clicked.connect(self.manage_channels)
        self._more = QToolButton(); self._more.setText("⋯"); self._more.setPopupMode(QToolButton.InstantPopup)
        menu = QMenu(self._more)
        menu.addAction("Nadpisz ogłoszenia od nowa (zaznaczone)…").triggered.connect(lambda: self.generate(overwrite=True))
        menu.addAction("Kopiuj tytuł i opis").triggered.connect(self.copy_text)
        menu.addAction("Zakończ aktywne ogłoszenia zaznaczonych").triggered.connect(self.end_selected)
        self._more.setMenu(menu)

        self._save_btn = QToolButton(); self._save_btn.setText("Zapisz do pliku")
        self._save_btn.setPopupMode(QToolButton.InstantPopup)
        self._save_btn.setToolTip("Zaznaczone ogłoszenia (bez zaznaczenia: wszystkie widoczne z gotowym opisem)")
        save_menu = QMenu(self._save_btn)
        save_menu.addAction("Tekst (.txt) — do kopiowania…").triggered.connect(self.export_txt)
        save_menu.addAction("PDF (.pdf) — każde ogłoszenie na osobnej stronie…").triggered.connect(self.export_pdf)
        save_menu.addSeparator()
        save_menu.addAction("Arkusz CSV (.csv)…").triggered.connect(self.export_csv)
        self._save_btn.setMenu(save_menu)

        # Podglad zaznaczonego ogloszenia - zwykly tekst do zaznaczenia i Ctrl+C albo przyciskami.
        self._preview = QPlainTextEdit(); self._preview.setReadOnly(True)
        self._preview.setPlaceholderText("Zaznacz pozycję z wygenerowanym opisem, żeby zobaczyć ogłoszenie.")
        self._pv_title = QPushButton("Kopiuj tytuł"); self._pv_title.clicked.connect(lambda: self._copy_part("title"))
        self._pv_desc = QPushButton("Kopiuj opis"); self._pv_desc.clicked.connect(lambda: self._copy_part("desc"))
        self._pv_all = QPushButton("Kopiuj całość"); self._pv_all.clicked.connect(lambda: self._copy_part("all"))
        pv_head = QLabel("Podgląd ogłoszenia"); pv_head.setObjectName("subtitle")
        pv_bar = QHBoxLayout(); pv_bar.setSpacing(6)
        for b in (self._pv_title, self._pv_desc, self._pv_all):
            pv_bar.addWidget(b)
        pv_bar.addStretch(1)
        preview_box = QWidget()
        pv = QVBoxLayout(preview_box); pv.setContentsMargins(0, 0, 0, 0); pv.setSpacing(4)
        pv.addWidget(pv_head); pv.addWidget(self._preview, 1); pv.addLayout(pv_bar)
        self._splitter = QSplitter(Qt.Horizontal)
        self._splitter.addWidget(self._table); self._splitter.addWidget(preview_box)
        self._splitter.setStretchFactor(0, 3); self._splitter.setStretchFactor(1, 2)

        top = QHBoxLayout(); top.setSpacing(8)
        for w in (self._search, self._filter, self._materials, self._count):
            top.addWidget(w)
        top.addStretch(1)
        bar = QHBoxLayout(); bar.setSpacing(8)
        for w in (self._btn_gen, self._btn_edit, self._btn_pub, self._btn_ch, self._save_btn, self._more):
            bar.addWidget(w)
        bar.addStretch(1)
        info = QLabel("Zaznacz pozycje (Ctrl/Shift) i kliknij „Generuj ogłoszenia”: program przygotuje tytuł, opis, cenę "
                      "(z cennika, a bez niej koszt + 30%) i sugerowaną paczkę z wymiarów i wagi. Opis będzie konkretniejszy, "
                      "gdy w „Edytuj…” dopiszesz cechy, zastosowanie i zawartość zestawu. Kolumna „Wystawione w” "
                      "pokazuje serwisy z aktywnym ogłoszeniem; na czerwono — towar bez stanu, który warto zdjąć.")
        info.setObjectName("subtitle"); info.setWordWrap(True)
        root = QVBoxLayout(self); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(6)
        root.addLayout(top); root.addLayout(bar); root.addWidget(self._splitter, 1); root.addWidget(info)
        self._update_buttons()

    def _empty_text(self):
        if not self._rows:
            return ("Brak pozycji do ogłoszeń", "Dodaj towar w Magazynie — tutaj wygenerujesz opisy, ceny i sugerowane paczki.", None, None)
        return ("Brak wyników", "Zmień filtr albo wyczyść wyszukiwanie.", "Wyczyść filtry", self._clear_filters)

    def _clear_filters(self) -> None:
        self._search.clear(); self._filter.setCurrentIndex(0)

    # ----- dane

    def refresh(self, *_) -> None:
        self._rows = self._svc.list_rows(include_materials=self._materials.isChecked(), cost_getter=self._cost_getter)
        self._apply_filter()

    def _apply_filter(self, *_) -> None:
        tokens = _fold(self._search.text()).split()
        mode = self._filter.currentIndex()
        out = []
        for r in self._rows:
            if tokens and not all(t in _fold(f"{r.name} {r.sku}") for t in tokens):
                continue
            if mode == 1 and r.stock <= 0:
                continue
            if mode == 2 and r.draft and r.draft.has_content:
                continue
            if mode == 3 and r.active_channels:
                continue
            if mode == 4 and not r.active_channels:
                continue
            if mode == 5 and not (r.stock <= 0 and r.active_channels):
                continue
            out.append(r)
        self._shown = out
        selected = {r.item_id for r in self._selected_rows()}
        self._table.setRowCount(len(out))
        for i, r in enumerate(out):
            d = r.draft
            price = d.price if d and d.price is not None else None
            if price is None:
                p, src = self._svc.suggest_price(r)
                price_text = f"{fmt_currency(p)} (sugestia)" if p is not None else "—"
            else:
                price_text = fmt_currency(price)
            stale = r.stock <= 0 and bool(r.active_channels)
            cells = [r.sku, r.name, f"{fmt_qty(r.stock, 0 if abs(r.stock - round(r.stock)) < 1e-9 else 3)} {r.unit}",
                     price_text, (d.package if d and d.package else "—"), "✓" if d and d.has_content else "—",
                     ", ".join(r.active_channels) or "—"]
            for c, text in enumerate(cells):
                it = QTableWidgetItem(text)
                if c in (2, 3):
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                if c == 5:
                    it.setTextAlignment(int(Qt.AlignCenter))
                    it.setForeground(QColor(POS_COLOR if d and d.has_content else WARN_COLOR))
                if c == 6 and stale:
                    it.setForeground(QColor(NEG_COLOR)); it.setToolTip("Brak towaru na stanie, a ogłoszenie jest aktywne.")
                if c == 4 and d and d.package.startswith("uzupełnij"):
                    it.setForeground(QColor(WARN_COLOR))
                self._table.setItem(i, c, it)
            if r.item_id in selected:
                self._table.selectRow(i)
        n_desc = sum(1 for r in out if r.draft and r.draft.has_content)
        n_live = sum(1 for r in out if r.active_channels)
        self._count.setText(f"Pozycji: {len(out)}  ·  z opisem: {n_desc}  ·  wystawionych: {n_live}")
        self._update_buttons()

    def show_filter(self, mode: int) -> None:
        """Ustawia filtr z zewnatrz (np. z Pulpitu): 5 = do zdjecia, 3 = bez ogloszen."""
        self._search.clear()
        self._filter.setCurrentIndex(mode)
        self.refresh()

    def _selected_rows(self) -> list[ItemRow]:
        idx = sorted({i.row() for i in self._table.selectedIndexes()})
        return [self._shown[i] for i in idx if 0 <= i < len(self._shown)]

    def _update_buttons(self) -> None:
        e = getattr(self, "_empty", None)
        if e:
            e.update_state()
        sel = bool(self._selected_rows())
        self._btn_edit.setEnabled(len(self._selected_rows()) == 1)
        self._btn_pub.setEnabled(sel)
        self._more.setEnabled(True)
        n = len(self._selected_rows())
        self._btn_gen.setText(f"Generuj ogłoszenia ({n})" if n else "Generuj ogłoszenia")
        self._update_preview()

    def _preview_row(self) -> ItemRow | None:
        ready = [r for r in self._selected_rows() if r.draft and r.draft.has_content]
        return ready[0] if ready else None

    def _update_preview(self) -> None:
        if not hasattr(self, "_preview"):
            return
        r = self._preview_row()
        self._preview.setPlainText(listing_plain_text(r.draft.title, r.draft.description, r.draft.price) if r else "")
        for b in (self._pv_title, self._pv_desc, self._pv_all):
            b.setEnabled(r is not None)

    def _copy_part(self, part: str) -> None:
        r = self._preview_row()
        if r is None:
            return
        d = r.draft
        text = {"title": d.title, "desc": d.description}.get(part) or listing_plain_text(d.title, d.description)
        QGuiApplication.clipboard().setText(text.strip())
        self._notify({"title": "Skopiowano tytuł", "desc": "Skopiowano opis"}.get(part, "Skopiowano ogłoszenie"))

    def _context_menu(self, pos) -> None:
        if not self._selected_rows():
            return
        m = QMenu(self)
        if len(self._selected_rows()) == 1:
            m.addAction("Edytuj…").triggered.connect(self.edit_selected)
        m.addAction("Generuj ogłoszenia").triggered.connect(self.generate)
        m.addAction("Gdzie wystawione…").triggered.connect(self.publish_selected)
        m.addAction("Kopiuj tytuł i opis").triggered.connect(self.copy_text)
        m.exec(self._table.viewport().mapToGlobal(pos))

    # ----- akcje

    def generate(self, *_a, overwrite: bool = False) -> None:
        if not isinstance(overwrite, bool):
            overwrite = False
        rows = self._selected_rows() or list(self._shown)
        if not rows:
            return
        if overwrite:
            if QMessageBox.question(self, "Nadpisz ogłoszenia",
                                    f"Wygenerować od nowa tytuł, opis, cenę i paczkę dla {len(rows)} pozycji?\n"
                                    "Ręczne zmiany w tych polach zostaną zastąpione.") != QMessageBox.Yes:
                return
        elif len(rows) > 25 and not self._selected_rows():
            if QMessageBox.question(self, "Generuj ogłoszenia",
                                    f"Nic nie zaznaczono — przygotować ogłoszenia dla wszystkich widocznych pozycji ({len(rows)})?") != QMessageBox.Yes:
                return
        try:
            changed, skipped = self._svc.generate(rows, overwrite=overwrite)
        except ListingError as exc:
            QMessageBox.warning(self, "Ogłoszenia", str(exc))
            return
        self.refresh()
        self._notify(f"Ogłoszenia: przygotowano {changed}" + (f", bez zmian {skipped}" if skipped else ""))

    def edit_selected(self, *_a) -> None:
        rows = self._selected_rows()
        if len(rows) != 1:
            return
        dlg = EditDraftDialog(rows[0], self._svc, self._svc.list_channels(), self)
        if dlg.exec() == QDialog.Accepted:
            self.refresh()

    def publish_selected(self) -> None:
        rows = self._selected_rows()
        if not rows:
            return
        channels = self._svc.list_channels(only_active=True)
        if not channels:
            QMessageBox.information(self, "Ogłoszenia", "Najpierw dodaj serwisy (przycisk „Serwisy…”).")
            return
        missing = [r for r in rows if not (r.draft and r.draft.has_content)]
        if missing and QMessageBox.question(
                self, "Ogłoszenia", f"{len(missing)} z zaznaczonych pozycji nie ma jeszcze opisu. Wygenerować go teraz?") == QMessageBox.Yes:
            self._svc.generate(missing)
        if PublishDialog(rows, channels, self._svc, self).exec() == QDialog.Accepted:
            self.refresh()

    def manage_channels(self) -> None:
        ChannelsDialog(self._svc, self).exec()
        self.refresh()

    def end_selected(self) -> None:
        rows = self._selected_rows()
        live = [r for r in rows if r.active_channels]
        if not live:
            QMessageBox.information(self, "Ogłoszenia", "Zaznaczone pozycje nie mają aktywnych ogłoszeń.")
            return
        if QMessageBox.question(self, "Zakończ ogłoszenia",
                                f"Oznaczyć jako zakończone aktywne ogłoszenia {len(live)} pozycji?\n"
                                "To tylko notatka w programie — ogłoszenia w serwisach zdejmij ręcznie.") != QMessageBox.Yes:
            return
        n = self._svc.end_listings_for([r.item_id for r in live])
        self.refresh()
        self._notify(f"Zakończono ogłoszeń: {n}")

    def copy_text(self) -> None:
        rows = [r for r in self._selected_rows() if r.draft and r.draft.has_content]
        if not rows:
            QMessageBox.information(self, "Ogłoszenia", "Zaznacz pozycję z wygenerowanym opisem.")
            return
        QGuiApplication.clipboard().setText(
            ("\n\n" + "─" * 40 + "\n\n").join(listing_plain_text(r.draft.title, r.draft.description) for r in rows))
        self._notify("Skopiowano tytuł i opis" + (f" ({len(rows)} pozycji)" if len(rows) > 1 else ""))

    def _export(self, kind: str, title: str, filt: str, write: Callable[[str, list[ItemRow]], int]) -> None:
        rows = self._selected_rows() or list(self._shown)
        ready = [r for r in rows if r.draft and r.draft.has_content]
        if not ready:
            QMessageBox.information(self, "Eksport", "Brak pozycji z gotowym opisem — najpierw użyj „Generuj ogłoszenia”.")
            return
        name = (ready[0].name if len(ready) == 1 else f"ogloszenia_{date.today().isoformat()}")
        name = "".join(ch for ch in name if ch not in '\\/:*?"<>|').strip() or "ogloszenie"
        path, _ = QFileDialog.getSaveFileName(self, title, f"{name}.{kind}", filt)
        if not path:
            return
        try:
            n = write(path, ready)
        except OSError as exc:
            QMessageBox.warning(self, "Eksport", f"Nie udało się zapisać pliku: {exc}")
            return
        self._notify(f"Zapisano ogłoszeń: {n} → {path}")

    def export_txt(self) -> None:
        self._export("txt", "Zapisz ogłoszenia jako tekst", "Tekst (*.txt)", self._svc.export_txt)

    def export_pdf(self) -> None:
        from ui_qt.listing_export import export_pdf
        self._export("pdf", "Zapisz ogłoszenia jako PDF", "PDF (*.pdf)", export_pdf)

    def export_csv(self) -> None:
        self._export("csv", "Eksport ogłoszeń", "CSV (*.csv)", self._svc.export_csv)
