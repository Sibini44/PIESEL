from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
)

from mini_erp.csv_io_service import EXPORTS, PERIOD_EXPORTS, CsvIoService, ImportReport

IMPORTS = {
    "clients": "Klienci",
    "prices": "Cennik",
}
TEMPLATES = {
    "clients": "Nazwa;NIP;Email;Telefon;Adres\nFirma Przykład Sp. z o.o.;1234567890;biuro@przyklad.pl;600100200;ul. Długa 1, Gdańsk\n",
    "prices": "Kod;Klient;Cena;Od kiedy\nP-1;;49,90;\nP-1;Firma Przykład Sp. z o.o.;45,00;2026-11-01\n",
}


class CsvExportDialog(QDialog):
    """Eksport danych do CSV (otwiera się w Excelu): rejestry dla księgowej, pozycje, klienci, cennik, magazyn."""

    def __init__(self, parent=None, service: CsvIoService | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Eksport do CSV")
        self.setMinimumWidth(420)
        self._service = service or CsvIoService()

        self._kind = QComboBox()
        for key, (label, _name) in EXPORTS.items():
            self._kind.addItem(label, key)
        self._all_time = QCheckBox("Cały okres")
        self._all_time.setChecked(False)
        today = QDate.currentDate()
        self._from = QDateEdit(QDate(today.year(), today.month(), 1))
        self._to = QDateEdit(today)
        for edit in (self._from, self._to):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy-MM-dd")
        self._hint = QLabel("")
        self._hint.setWordWrap(True)
        self._hint.setObjectName("subtitle")

        form = QFormLayout()
        form.addRow("Zestawienie:", self._kind)
        form.addRow("", self._all_time)
        form.addRow("Od:", self._from)
        form.addRow("Do:", self._to)

        buttons = QDialogButtonBox()
        export_btn = buttons.addButton("Eksportuj…", QDialogButtonBox.AcceptRole)
        export_btn.setObjectName("primary")
        buttons.addButton("Zamknij", QDialogButtonBox.RejectRole)
        buttons.accepted.connect(self._export)
        buttons.rejected.connect(self.reject)

        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addWidget(self._hint)
        root.addWidget(buttons)
        self._kind.currentIndexChanged.connect(self._sync)
        self._all_time.toggled.connect(self._sync)
        self._sync()

    def _sync(self) -> None:
        kind = self._kind.currentData()
        uses_period = kind in PERIOD_EXPORTS
        self._all_time.setEnabled(uses_period)
        for edit in (self._from, self._to):
            edit.setEnabled(uses_period and not self._all_time.isChecked())
        self._hint.setText(
            "Kwoty są netto (program nie prowadzi VAT). Plik: UTF-8, separator „;”, przecinek dziesiętny — "
            "otwiera się prosto w Excelu." if uses_period else
            "Plik: UTF-8, separator „;” — otwiera się prosto w Excelu.")

    def _export(self) -> None:
        kind = self._kind.currentData()
        start = end = None
        if kind in PERIOD_EXPORTS and not self._all_time.isChecked():
            start, end = self._from.date().toPython(), self._to.date().toPython()
            if start > end:
                QMessageBox.warning(self, "Eksport", "Data „Od” jest późniejsza niż „Do”.")
                return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz plik CSV", self._service.default_filename(kind),
                                              "CSV (*.csv)")
        if not path:
            return
        try:
            count = self._service.export(kind, Path(path), start, end)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Błąd eksportu", str(e))
            return
        QMessageBox.information(self, "Eksport gotowy", f"Zapisano {count} wierszy:\n{path}")


class CsvImportDialog(QDialog):
    """Import klientów i cennika z CSV z podglądem: najpierw sprawdzenie pliku (nic się nie zapisuje),
    potem „Importuj”. Po udanym imporcie wywołuje on_done (odświeżenie widoków)."""

    def __init__(self, parent=None, service: CsvIoService | None = None, on_done=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Import z CSV")
        self.setMinimumSize(560, 460)
        self._service = service or CsvIoService()
        self._on_done = on_done
        self._path: Path | None = None
        self._previewed = False

        self._kind = QComboBox()
        for key, label in IMPORTS.items():
            self._kind.addItem(label, key)
        self._file_label = QLabel("Nie wybrano pliku")
        self._file_label.setObjectName("subtitle")
        pick = QPushButton("Wybierz plik…")
        pick.clicked.connect(self._pick_file)
        template = QPushButton("Zapisz wzór pliku…")
        template.clicked.connect(self._save_template)

        top = QHBoxLayout()
        top.addWidget(QLabel("Co importować:"))
        top.addWidget(self._kind)
        top.addWidget(pick)
        top.addWidget(template)
        top.addStretch(1)

        self._help = QLabel("")
        self._help.setObjectName("subtitle")
        self._help.setWordWrap(True)
        self._summary = QLabel("")
        self._summary.setStyleSheet("font-weight:600;")
        self._summary.setWordWrap(True)

        self._errors = QTableWidget(0, 2)
        self._errors.setHorizontalHeaderLabels(["Wiersz", "Problem"])
        self._errors.verticalHeader().setVisible(False)
        self._errors.setEditTriggers(QTableWidget.NoEditTriggers)
        self._errors.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)

        self._import_btn = QPushButton("Importuj")
        self._import_btn.setObjectName("primary")
        self._import_btn.setEnabled(False)
        self._import_btn.clicked.connect(self._do_import)
        close = QPushButton("Zamknij")
        close.clicked.connect(self.accept)
        bottom = QHBoxLayout()
        bottom.addStretch(1)
        bottom.addWidget(close)
        bottom.addWidget(self._import_btn)

        root = QVBoxLayout(self)
        root.addLayout(top)
        root.addWidget(self._help)
        root.addWidget(self._file_label)
        root.addWidget(self._summary)
        root.addWidget(self._errors, 1)
        root.addLayout(bottom)
        self._kind.currentIndexChanged.connect(self._on_kind_changed)
        self._on_kind_changed()

    def _on_kind_changed(self) -> None:
        if self._kind.currentData() == "clients":
            self._help.setText("Kolumny: Nazwa (wymagana), NIP, Email, Telefon, Adres. Klient o tym samym NIP-ie "
                               "lub nazwie nie jest dublowany — tylko uzupełniamy jego puste pola.")
        else:
            self._help.setText("Kolumny: Kod (SKU pozycji), Cena, opcjonalnie Klient (puste = cena ogólna) "
                               "i Od kiedy (RRRR-MM-DD). Istniejąca cena tej pary jest nadpisywana.")
        self._reset_preview()

    def _reset_preview(self) -> None:
        self._previewed = False
        self._import_btn.setEnabled(False)
        self._summary.setText("")
        self._errors.setRowCount(0)
        if self._path:
            self._preview()

    def _pick_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(self, "Wybierz plik CSV", "", "CSV (*.csv *.txt)")
        if path:
            self._path = Path(path)
            self._file_label.setText(str(self._path))
            self._preview()

    def _save_template(self) -> None:
        kind = self._kind.currentData()
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz wzór", f"wzor_{kind}.csv", "CSV (*.csv)")
        if not path:
            return
        try:
            Path(path).write_text(TEMPLATES[kind], encoding="utf-8-sig", newline="")
        except OSError as e:
            QMessageBox.critical(self, "Błąd", str(e))

    def _run(self, apply: bool) -> ImportReport | None:
        method = self._service.import_clients if self._kind.currentData() == "clients" else self._service.import_prices
        try:
            return method(self._path, apply=apply)
        except (OSError, ValueError) as e:
            self._summary.setText(f"⚠ {e}")
            self._errors.setRowCount(0)
            self._import_btn.setEnabled(False)
            return None

    def _show(self, report: ImportReport) -> None:
        self._errors.setRowCount(len(report.errors))
        for r, (line, message) in enumerate(report.errors):
            self._errors.setItem(r, 0, QTableWidgetItem(str(line)))
            self._errors.setItem(r, 1, QTableWidgetItem(message))

    def _preview(self) -> None:
        report = self._run(apply=False)
        if report is None:
            return
        self._show(report)
        self._previewed = True
        changes = report.added + report.updated
        self._summary.setText(f"Podgląd: {report.summary()}."
                              + ("" if changes else " Nic do zaimportowania."))
        self._import_btn.setEnabled(changes > 0)

    def _do_import(self) -> None:
        report = self._run(apply=True)
        if report is None:
            return
        self._show(report)
        self._summary.setText(f"Zaimportowano: {report.summary()}.")
        self._import_btn.setEnabled(False)
        if self._on_done:
            self._on_done()
