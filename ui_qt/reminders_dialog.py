"""Okno 'Przypomnienia o platnosciach': dluznicy z fakturami po terminie, gotowy tekst maila i SMS,
dziennik wyslanych przypomnien. Niczego nie wysyla samo - otwiera program pocztowy lub kopiuje tekst."""
from __future__ import annotations

from datetime import datetime

from PySide6.QtCore import QByteArray, Qt, QUrl
from PySide6.QtGui import QColor, QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QCheckBox, QComboBox, QDialog, QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox,
    QPlainTextEdit, QPushButton, QSplitter, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from mini_erp.reminder_service import CHANNELS, LEVELS, Debtor, ReminderService, dmy, money

MAILTO_LIMIT = 1800      # dluzsze mailto: bywa ucinane przez Windows / klienta poczty


class RemindersDialog(QDialog):
    def __init__(self, service: ReminderService, company_getter=None, preselect_client_id: int | None = None, parent=None) -> None:
        super().__init__(parent)
        self._svc, self._company_getter = service, company_getter
        self.setWindowTitle("Przypomnienia o płatnościach")
        self.resize(1040, 620)
        self._debtors: list[Debtor] = []
        self._shown: list[Debtor] = []
        self._loading = False

        self._only_due = QCheckBox("Tylko wymagający przypomnienia (bez kontaktu od 7 dni)")
        self._only_due.toggled.connect(self._reload)
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["Klient", "Zaległość", "Dni", "Faktur", "Ostatnie przypomnienie"])
        self._table.verticalHeader().hide()
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        h = self._table.horizontalHeader(); h.setSectionResizeMode(QHeaderView.ResizeToContents); h.setSectionResizeMode(0, QHeaderView.Stretch)
        self._table.itemSelectionChanged.connect(self._on_select)
        left = QWidget(); ll = QVBoxLayout(left); ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(self._only_due); ll.addWidget(self._table, 1)
        self._summary = QLabel(""); self._summary.setObjectName("subtitle"); ll.addWidget(self._summary)

        self._title = QLabel(""); self._title.setStyleSheet("font-size:14px;font-weight:600;")
        self._meta = QLabel(""); self._meta.setObjectName("subtitle"); self._meta.setWordWrap(True)
        self._level = QComboBox(); self._level.addItems(LEVELS)
        self._level.currentIndexChanged.connect(self._fill_text)
        self._subject = QLineEdit()
        self._body = QPlainTextEdit(); self._body.setMinimumHeight(210)
        self._sms = QPlainTextEdit(); self._sms.setMaximumHeight(76)
        self._sms_count = QLabel(""); self._sms_count.setObjectName("subtitle")
        self._sms.textChanged.connect(lambda: self._sms_count.setText(f"SMS: {len(self._sms.toPlainText())} znaków"))
        self._history = QLabel(""); self._history.setObjectName("subtitle"); self._history.setWordWrap(True)

        self._b_mail = QPushButton("Otwórz w programie pocztowym"); self._b_mail.setObjectName("primary"); self._b_mail.clicked.connect(self._open_mail)
        self._b_copy = QPushButton("Kopiuj e-mail"); self._b_copy.clicked.connect(lambda: self._copy(self._subject.text() + "\n\n" + self._body.toPlainText(), "Skopiowano e-mail"))
        self._b_copy_sms = QPushButton("Kopiuj SMS"); self._b_copy_sms.clicked.connect(lambda: self._copy(self._sms.toPlainText(), "Skopiowano SMS"))
        self._channel = QComboBox(); self._channel.addItems(CHANNELS)
        self._b_log = QPushButton("Zapisz jako wysłane"); self._b_log.clicked.connect(self._log_sent)
        close = QPushButton("Zamknij"); close.clicked.connect(self.accept)

        right = QWidget(); rl = QVBoxLayout(right); rl.setContentsMargins(8, 0, 0, 0)
        rl.addWidget(self._title); rl.addWidget(self._meta)
        lv = QHBoxLayout(); lv.addWidget(QLabel("Poziom")); lv.addWidget(self._level, 1); rl.addLayout(lv)
        rl.addWidget(QLabel("Temat")); rl.addWidget(self._subject)
        rl.addWidget(QLabel("Treść e-maila (możesz edytować)")); rl.addWidget(self._body, 1)
        rl.addWidget(QLabel("Wersja SMS")); rl.addWidget(self._sms); rl.addWidget(self._sms_count)
        b1 = QHBoxLayout()
        for w in (self._b_mail, self._b_copy, self._b_copy_sms):
            b1.addWidget(w)
        b1.addStretch(1); rl.addLayout(b1)
        b2 = QHBoxLayout(); b2.addWidget(QLabel("Wysłano przez")); b2.addWidget(self._channel); b2.addWidget(self._b_log); b2.addStretch(1); b2.addWidget(close)
        rl.addLayout(b2); rl.addWidget(self._history)
        note = QLabel("Teksty to szkice — przeczytaj je przed wysłaniem. Program niczego nie wysyła sam; „Zapisz jako wysłane” "
                      "tylko odnotowuje przypomnienie, żeby nie dzwonić dwa razy do tego samego klienta.")
        note.setObjectName("subtitle"); note.setWordWrap(True); rl.addWidget(note)

        sp = QSplitter(Qt.Horizontal); sp.addWidget(left); sp.addWidget(right); sp.setStretchFactor(0, 4); sp.setStretchFactor(1, 6)
        root = QVBoxLayout(self); root.addWidget(sp)
        self._preselect = preselect_client_id
        self._reload()

    # ----- dane

    def _reload(self, *_a) -> None:
        keep = self._current().client_id if self._current() else self._preselect
        self._debtors = self._svc.debtors()
        self._shown = [d for d in self._debtors if not self._only_due.isChecked() or d.needs_reminder]
        self._loading = True
        self._table.setRowCount(len(self._shown))
        for r, d in enumerate(self._shown):
            last = f"{dmy(d.last_reminder)} (poz. {d.last_level})" if d.last_reminder else "—"
            for c, t in enumerate((d.client_name, money(d.overdue_total), str(d.max_days), str(len(d.invoices)), last)):
                it = QTableWidgetItem(t)
                if c in (1, 2, 3):
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                if c == 4 and d.last_reminder and not d.needs_reminder:
                    it.setForeground(QColor("#16a34a"))
                self._table.setItem(r, c, it)
        self._loading = False
        n_due = sum(1 for d in self._debtors if d.needs_reminder)
        self._summary.setText(f"Dłużników po terminie: {len(self._debtors)}  ·  do przypomnienia: {n_due}  ·  razem: "
                              f"{money(sum(d.overdue_total for d in self._debtors))}")
        row = next((i for i, d in enumerate(self._shown) if d.client_id == keep), 0 if self._shown else -1)
        if row >= 0:
            self._table.selectRow(row)
        self._on_select()

    def _current(self) -> Debtor | None:
        r = self._table.currentRow()
        return self._shown[r] if 0 <= r < len(self._shown) else None

    def _on_select(self) -> None:
        d = self._current()
        enabled = d is not None
        for w in (self._b_mail, self._b_copy, self._b_copy_sms, self._b_log, self._level, self._subject, self._body, self._sms):
            w.setEnabled(enabled)
        if d is None:
            self._title.setText("Brak dłużników po terminie" if not self._debtors else "Wybierz klienta")
            self._meta.setText(""); self._subject.clear(); self._body.clear(); self._sms.clear(); self._history.setText("")
            return
        self._title.setText(d.client_name)
        self._meta.setText(f"E-mail: {d.email or 'brak'}  ·  telefon: {d.phone or 'brak'}  ·  zaległość {money(d.overdue_total)} "
                           f"({len(d.invoices)} faktur, najstarsza {d.max_days} dni po terminie)")
        self._loading = True
        self._level.setCurrentIndex(d.suggested_level - 1)
        self._loading = False
        self._fill_text()
        hist = self._svc.history(d.client_id, 4)
        self._history.setText("Historia: " + ("; ".join(f"{dmy(s)} — poz. {lv}, {ch}" for s, lv, ch, _ in hist) if hist else "brak przypomnień."))

    def _company(self) -> tuple[str, str]:
        try:
            c = self._company_getter() if self._company_getter else None
            return (c.data.name, c.data.bank_account) if c is not None else ("", "")
        except Exception:
            return "", ""

    def _fill_text(self, *_a) -> None:
        d = self._current()
        if d is None or self._loading:
            return
        name, acct = self._company()
        subject, body, sms = self._svc.build(self._level.currentIndex() + 1, d, name, acct)
        self._subject.setText(subject); self._body.setPlainText(body); self._sms.setPlainText(sms)

    # ----- akcje

    def _copy(self, text: str, msg: str) -> None:
        QGuiApplication.clipboard().setText(text)
        self._history.setText(msg + ".")

    def _open_mail(self) -> None:
        d = self._current()
        if d is None:
            return
        if not d.email:
            QMessageBox.information(self, "Przypomnienie", "Ten klient nie ma adresu e-mail w karcie. Skopiuj tekst albo uzupełnij kartę klienta.")
            return
        body = self._body.toPlainText().replace("\n", "\r\n")
        enc = lambda s: bytes(QUrl.toPercentEncoding(s)).decode()
        url = f"mailto:{d.email}?subject={enc(self._subject.text())}&body={enc(body)}"
        if len(url) > MAILTO_LIMIT:
            QGuiApplication.clipboard().setText(self._body.toPlainText())
            QMessageBox.information(self, "Przypomnienie", "Treść jest długa, więc skopiowałem ją do schowka — wklej ją (Ctrl+V) do wiadomości.")
            url = f"mailto:{d.email}?subject={enc(self._subject.text())}"
        if not QDesktopServices.openUrl(QUrl(url)):
            QMessageBox.warning(self, "Przypomnienie", "Nie udało się otworzyć programu pocztowego. Użyj „Kopiuj e-mail”.")

    def _log_sent(self) -> None:
        d = self._current()
        if d is None:
            return
        self._svc.log(d, self._level.currentIndex() + 1, self._channel.currentText())
        self._reload()
