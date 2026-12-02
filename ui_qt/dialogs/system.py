from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QKeySequence, QDesktopServices, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QButtonGroup,
    QScrollArea,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ..constants import ALL_TABS, EXPORT_TAB_TO_SHEET
from ._common import BaseDialog, _save_cancel_buttons, ask_yes_no


class ExportDialog(BaseDialog):
    def __init__(self, active_tab: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Eksport do Excela")
        self.setMinimumWidth(320)
        self.result_sheets: list[str] | None = None
        self._checks: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("Wybierz zakladki do eksportu:"))

        for tab_name in ALL_TABS:
            checkbox = QCheckBox(tab_name)
            checkbox.setChecked(tab_name == active_tab)
            self._checks[tab_name] = checkbox
            layout.addWidget(checkbox)

        toggle_row = QHBoxLayout()
        select_all_btn = QPushButton("Zaznacz wszystko")
        select_all_btn.clicked.connect(self._select_all)
        select_none_btn = QPushButton("Odznacz wszystko")
        select_none_btn.clicked.connect(self._select_none)
        toggle_row.addWidget(select_all_btn)
        toggle_row.addWidget(select_none_btn)
        toggle_row.addStretch(1)
        layout.addLayout(toggle_row)

        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

    def _select_all(self) -> None:
        for checkbox in self._checks.values():
            checkbox.setChecked(True)

    def _select_none(self) -> None:
        for checkbox in self._checks.values():
            checkbox.setChecked(False)

    def _save(self) -> None:
        selected = [tab for tab, checkbox in self._checks.items() if checkbox.isChecked()]
        if not selected:
            self.show_error("Zaznacz co najmniej jedną zakładkę.")
            return
        self.result_sheets = [EXPORT_TAB_TO_SHEET[tab] for tab in selected]
        self.accept()


# ---------------------------------------------------------------------------
# Dialog aktualizacji
# ---------------------------------------------------------------------------

class UpdateDialog(QDialog):
    """Pokazuje informacje o dostepnej aktualizacji i pozwala ja pobrac.
    Postep pobierania widoczny w pasku. Pobieranie dzieje sie w watku tle
    - UI pozostaje responsywne."""

    def __init__(self, version_info: dict, parent=None) -> None:
        super().__init__(parent)
        self.version_info = version_info
        self.setWindowTitle("Dostępna aktualizacja")
        self.setMinimumWidth(460)
        self._download_thread = None

        layout = QVBoxLayout(self)

        from mini_erp._version import __version__
        layout.addWidget(QLabel(
            f"Aktualna wersja: <b>{__version__}</b>  →  "
            f"Nowa wersja: <b>{version_info.get('version', '?')}</b>"
        ))

        changelog = version_info.get("changelog", "")
        if changelog:
            layout.addWidget(QLabel("Co nowego:"))
            notes = QLabel(changelog)
            notes.setWordWrap(True)
            notes.setObjectName("subtitle")
            layout.addWidget(notes)

        from PySide6.QtWidgets import QProgressBar
        self._progress = QProgressBar()
        self._progress.setVisible(False)
        layout.addWidget(self._progress)

        self._status = QLabel("")
        self._status.setObjectName("subtitle")
        layout.addWidget(self._status)

        btn_row = QHBoxLayout()
        self._download_btn = QPushButton("Pobierz i zainstaluj")
        self._download_btn.setObjectName("primary")
        self._download_btn.clicked.connect(self._start_download)
        later_btn = QPushButton("Pozniej")
        later_btn.clicked.connect(self.reject)
        btn_row.addWidget(self._download_btn)
        btn_row.addWidget(later_btn)
        layout.addLayout(btn_row)

    def _start_download(self) -> None:
        from mini_erp.auto_update import download_update, extract_update
        import threading
        import sys
        from pathlib import Path
        from PySide6.QtCore import QObject, Signal

        url = self.version_info.get("download_url", "")
        if not url:
            QMessageBox.warning(self, "Błąd", "Brak adresu pobierania w pliku wersji.")
            return

        self._download_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._status.setText("Pobieranie...")

        # Watki nie moga dotykac widgetow bezposrednio - caly postep i wynik
        # wraca przez sygnaly (Qt sam kolejkuje polaczenia miedzy watkami).
        class _Bridge(QObject):
            progress = Signal(int)          # procent 0-100
            failed = Signal(str, str)       # tytul, tresc
            extracting = Signal()
            ready_to_restart = Signal()      # gotowe do restartu, nic wiecej nie trzeba przekazywac

        bridge = _Bridge(self)
        self._download_bridge = bridge  # trzymaj referencje, zeby nie zniknela

        bridge.progress.connect(self._progress.setValue)
        bridge.failed.connect(self._on_download_failed)
        bridge.extracting.connect(lambda: self._status.setText("Rozpakowywanie..."))
        bridge.ready_to_restart.connect(self._on_ready_to_restart)

        def _on_progress(downloaded, total):
            if total:
                bridge.progress.emit(int(downloaded / total * 100))

        def _worker():
            zip_path = download_update(url, _on_progress)
            if zip_path is None:
                bridge.failed.emit("Błąd pobierania", "Nie udało się pobrać aktualizacji. Sprawdź połączenie.")
                return

            target = Path(sys.executable).parent
            bridge.extracting.emit()
            ok = extract_update(zip_path, target)
            if not ok:
                bridge.failed.emit("Błąd", "Nie udało się rozpakować archiwum.")
                return

            bridge.ready_to_restart.emit()

        self._download_thread = threading.Thread(target=_worker, daemon=True)
        self._download_thread.start()

    def _on_download_failed(self, title: str, message: str) -> None:
        QMessageBox.warning(self, title, message)
        self._download_btn.setEnabled(True)
        self._progress.setVisible(False)
        self._status.setText("")

    def _on_ready_to_restart(self) -> None:
        from mini_erp.auto_update import restart_into_update
        self._status.setText("Gotowe.")
        if ask_yes_no(
            self, "Restart",
            "Aktualizacja gotowa. Uruchomić nową wersję teraz?"
        ) == QMessageBox.Yes:
            restart_into_update()


# ---------------------------------------------------------------------------
# Dialog kopii zapasowej
# ---------------------------------------------------------------------------

class BackupDialog(QDialog):
    """Okno kopii zapasowej: status ostatniej kopii, tworzenie, lista istniejacych
    kopii (najnowsze na gorze), folder kopii i opcja auto-backup przy starcie."""

    STALE_DAYS = 7   # starsza kopia jest oznaczana jako nieaktualna

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from mini_erp.backup_service import BackupService
        self._svc = BackupService()
        self.setWindowTitle("Kopia zapasowa")
        self.setMinimumSize(620, 480)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # --- status ostatniej kopii ---
        self._status_card = QLabel("")
        self._status_card.setObjectName("backupStatus")
        self._status_card.setWordWrap(True)
        layout.addWidget(self._status_card)

        # --- akcje ---
        actions = QHBoxLayout()
        self._backup_btn = QPushButton("Utwórz kopię teraz")
        self._backup_btn.setObjectName("primary")
        self._backup_btn.clicked.connect(self._do_backup)
        actions.addWidget(self._backup_btn)
        open_btn = QPushButton("Otwórz folder")
        open_btn.clicked.connect(self._open_folder)
        actions.addWidget(open_btn)
        actions.addStretch(1)
        layout.addLayout(actions)

        self._message = QLabel("")
        self._message.setWordWrap(True)
        self._message.hide()
        layout.addWidget(self._message)

        # --- lista kopii ---
        self._list_caption = QLabel("")
        self._list_caption.setStyleSheet("font-weight:600;")
        layout.addWidget(self._list_caption)

        self._table = QTableWidget(0, 3)
        self._table.setHorizontalHeaderLabels(["Plik", "Data", "Rozmiar"])
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        header = self._table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.Stretch)
        header.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        self._table.itemSelectionChanged.connect(self._update_buttons)
        QShortcut(QKeySequence(Qt.Key_Delete), self._table, activated=self._delete_backup)
        layout.addWidget(self._table, 1)

        self._empty = QLabel("Brak kopii zapasowych — utwórz pierwszą przyciskiem powyżej.")
        self._empty.setObjectName("subtitle")
        self._empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._empty)

        bottom = QHBoxLayout()
        self._del_btn = QPushButton("Usuń zaznaczoną kopię")
        self._del_btn.setObjectName("danger")
        self._del_btn.clicked.connect(self._delete_backup)
        bottom.addWidget(self._del_btn)
        bottom.addStretch(1)
        layout.addLayout(bottom)

        # --- ustawienia ---
        settings = QFrame()
        settings.setObjectName("backupSettings")
        settings.setStyleSheet("QFrame#backupSettings{border-top:1px solid palette(mid);}")
        set_lay = QVBoxLayout(settings)
        set_lay.setContentsMargins(0, 8, 0, 0)
        self._auto_chk = QCheckBox("Twórz kopię automatycznie przy każdym starcie aplikacji")
        self._auto_chk.setChecked(self._svc.get_auto_backup())
        self._auto_chk.toggled.connect(self._svc.set_auto_backup)
        set_lay.addWidget(self._auto_chk)
        path_row = QHBoxLayout()
        path_row.addWidget(QLabel("Folder kopii:"))
        self._path_edit = QLineEdit(str(self._svc.get_backup_dir()))
        self._path_edit.setReadOnly(True)
        path_row.addWidget(self._path_edit, 1)
        browse_btn = QPushButton("Zmień…")
        browse_btn.clicked.connect(self._browse)
        path_row.addWidget(browse_btn)
        set_lay.addLayout(path_row)
        layout.addWidget(settings)

        buttons = QDialogButtonBox(QDialogButtonBox.Close)
        buttons.button(QDialogButtonBox.Close).setText("Zamknij")
        buttons.rejected.connect(self.accept)
        layout.addWidget(buttons)

        self._reload_list()

    # ------------------------------------------------------------------

    @staticmethod
    def _fmt_size(size: int) -> str:
        if size >= 1024 * 1024:
            return f"{size / (1024 * 1024):.1f} MB".replace(".", ",")
        return f"{max(size // 1024, 1)} KB"

    def _show_message(self, text: str, ok: bool = True) -> None:
        color = "#16a34a" if ok else "#dc2626"
        self._message.setStyleSheet(f"color:{color};font-weight:600;")
        self._message.setText(text)
        self._message.show()

    def _update_buttons(self) -> None:
        self._del_btn.setEnabled(bool(self._table.selectionModel().selectedRows()))

    def _browse(self) -> None:
        path = QFileDialog.getExistingDirectory(self, "Wybierz folder kopii zapasowych",
                                                str(self._svc.get_backup_dir()))
        if path:
            self._svc.set_backup_dir(Path(path))
            self._path_edit.setText(path)
            self._reload_list()

    def _open_folder(self) -> None:
        folder = Path(self._svc.get_backup_dir())
        folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(folder)))

    def _do_backup(self) -> None:
        try:
            backup_path = self._svc.create_backup()
        except Exception as exc:
            self._show_message(f"Nie udało się utworzyć kopii: {exc}", ok=False)
            return
        self._reload_list()
        self._show_message(f"Kopia zapisana: {Path(backup_path).name}")

    def _reload_list(self) -> None:
        from datetime import datetime
        backups = []
        for path in self._svc.list_backups():
            try:
                stat = path.stat()
            except OSError:
                continue
            backups.append((path, datetime.fromtimestamp(stat.st_mtime), stat.st_size))
        backups.sort(key=lambda b: b[1], reverse=True)

        self._table.setRowCount(len(backups))
        for row, (path, when, size) in enumerate(backups):
            name_item = QTableWidgetItem(path.name)
            name_item.setData(Qt.UserRole, path)
            size_item = QTableWidgetItem(self._fmt_size(size))
            size_item.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
            self._table.setItem(row, 0, name_item)
            self._table.setItem(row, 1, QTableWidgetItem(when.strftime("%d.%m.%Y %H:%M")))
            self._table.setItem(row, 2, size_item)

        has_any = bool(backups)
        self._table.setVisible(has_any)
        self._empty.setVisible(not has_any)
        total = sum(b[2] for b in backups)
        self._list_caption.setText(
            f"Istniejące kopie: {len(backups)}  ·  razem {self._fmt_size(total)}" if has_any else "Istniejące kopie")

        # Status ostatniej kopii: czerwony/pomaranczowy, gdy jej nie ma albo jest stara
        if not has_any:
            text, color = "Nie masz jeszcze żadnej kopii zapasowej. Zrób ją teraz — dane są tylko na tym komputerze.", "#dc2626"
        else:
            days = (datetime.now() - backups[0][1]).days
            when_text = backups[0][1].strftime("%d.%m.%Y %H:%M")
            ago = "dziś" if days == 0 else ("wczoraj" if days == 1 else f"{days} dni temu")
            if days > self.STALE_DAYS:
                text, color = f"Ostatnia kopia: {when_text} ({ago}) — warto zrobić nową.", "#d97706"
            else:
                text, color = f"Ostatnia kopia: {when_text} ({ago}).", "#16a34a"
        self._status_card.setStyleSheet(
            f"QLabel#backupStatus{{color:{color};font-weight:600;border:1px solid {color};"
            f"border-radius:8px;padding:8px 12px;}}")
        self._status_card.setText(text)
        self._update_buttons()

    def _delete_backup(self) -> None:
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            return
        path = self._table.item(rows[0].row(), 0).data(Qt.UserRole)
        if ask_yes_no(self, "Potwierdź", f"Usunąć kopię:\n{path.name}?") != QMessageBox.Yes:
            return
        try:
            self._svc.delete_backup(path)
        except Exception as exc:
            self._show_message(f"Nie udało się usunąć kopii: {exc}", ok=False)
            return
        self._reload_list()
        self._show_message(f"Usunięto: {path.name}")


# ---------------------------------------------------------------------------
# Dialog raportów
# ---------------------------------------------------------------------------

class ReportDialog(QDialog):
    """Raporty: wybor rodzaju i okresu, podglad HTML na zywo (bez przycisku
    „Generuj”), zapis do HTML / PDF i drukowanie z podgladem."""

    # (etykieta, klucz, czy zalezy od okresu)
    _REPORT_TYPES = [
        ("Sprzedaż",      "sprzedaz", True),
        ("Zakupy",        "zakupy",   True),
        ("Stan magazynu", "magazyn",  False),
        ("Wynik (P&L)",   "wynik",    True),
    ]
    _PRESETS = ["Ten miesiąc", "Poprzedni miesiąc", "Ten kwartał", "Ten rok", "Poprzedni rok", "Własny zakres…"]

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Raporty")
        self.setMinimumSize(900, 640)
        self.resize(1020, 700)

        from PySide6.QtWidgets import QSplitter, QTextBrowser, QDateEdit
        from PySide6.QtCore import QDate

        root = QHBoxLayout(self)
        splitter = QSplitter()
        root.addWidget(splitter)

        # --- panel lewy ---
        left = QWidget()
        left.setMaximumWidth(250)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 8, 0)
        left_layout.setSpacing(8)

        left_layout.addWidget(QLabel("Rodzaj raportu:"))
        self._type_group = QButtonGroup(self)
        for label, key, _uses_period in self._REPORT_TYPES:
            rb = QRadioButton(label)
            rb.setProperty("report_key", key)
            self._type_group.addButton(rb)
            left_layout.addWidget(rb)
        self._type_group.buttons()[0].setChecked(True)

        self._period_box = QGroupBox("Okres")
        period_layout = QVBoxLayout(self._period_box)
        self._preset = QComboBox()
        self._preset.addItems(self._PRESETS)
        period_layout.addWidget(self._preset)
        self._custom = QWidget()
        custom_form = QFormLayout(self._custom)
        custom_form.setContentsMargins(0, 0, 0, 0)
        self._date_from = QDateEdit()
        self._date_from.setCalendarPopup(True)
        self._date_from.setDisplayFormat("dd.MM.yyyy")
        self._date_to = QDateEdit()
        self._date_to.setCalendarPopup(True)
        self._date_to.setDisplayFormat("dd.MM.yyyy")
        custom_form.addRow("Od:", self._date_from)
        custom_form.addRow("Do:", self._date_to)
        period_layout.addWidget(self._custom)
        self._period_label = QLabel("")
        self._period_label.setObjectName("subtitle")
        self._period_label.setWordWrap(True)
        period_layout.addWidget(self._period_label)
        left_layout.addWidget(self._period_box)

        self._error = QLabel("")
        self._error.setStyleSheet("color:#dc2626;")
        self._error.setWordWrap(True)
        self._error.hide()
        left_layout.addWidget(self._error)

        left_layout.addSpacing(6)
        print_btn = QPushButton("Podgląd wydruku…")
        print_btn.setObjectName("primary")
        print_btn.clicked.connect(self._print_preview)
        left_layout.addWidget(print_btn)
        pdf_btn = QPushButton("Zapisz jako PDF…")
        pdf_btn.clicked.connect(self._save_pdf)
        left_layout.addWidget(pdf_btn)
        html_btn = QPushButton("Zapisz jako HTML…")
        html_btn.clicked.connect(self._save_html)
        left_layout.addWidget(html_btn)
        left_layout.addStretch(1)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        left_layout.addWidget(close_btn)
        splitter.addWidget(left)

        # --- panel prawy: podglad HTML ---
        self._browser = QTextBrowser()
        self._browser.setOpenLinks(False)
        splitter.addWidget(self._browser)
        splitter.setStretchFactor(1, 1)

        self._current_html: str = ""
        self._today = QDate.currentDate()
        self._apply_preset(0)

        # Raport odswieza sie sam po kazdej zmianie rodzaju albo okresu
        self._type_group.buttonClicked.connect(lambda *_: self._generate())
        self._preset.currentIndexChanged.connect(lambda i: self._apply_preset(i))
        self._date_from.dateChanged.connect(lambda *_: self._generate())
        self._date_to.dateChanged.connect(lambda *_: self._generate())
        self._generate()

    # ------------------------------------------------------------------
    # Okres
    # ------------------------------------------------------------------

    def _current_key(self) -> str:
        return next(b.property("report_key") for b in self._type_group.buttons() if b.isChecked())

    def _uses_period(self) -> bool:
        key = self._current_key()
        return next(p for _l, k, p in self._REPORT_TYPES if k == key)

    def _apply_preset(self, index: int) -> None:
        from PySide6.QtCore import QDate
        today = self._today
        y, m = today.year(), today.month()
        if index == 0:        # ten miesiac
            start, end = QDate(y, m, 1), today
        elif index == 1:      # poprzedni miesiac
            first_this = QDate(y, m, 1)
            end = first_this.addDays(-1)
            start = QDate(end.year(), end.month(), 1)
        elif index == 2:      # ten kwartal
            q_start_month = 3 * ((m - 1) // 3) + 1
            start, end = QDate(y, q_start_month, 1), today
        elif index == 3:      # ten rok
            start, end = QDate(y, 1, 1), today
        elif index == 4:      # poprzedni rok
            start, end = QDate(y - 1, 1, 1), QDate(y - 1, 12, 31)
        else:                 # wlasny zakres - zostawiamy daty bez zmian
            start, end = self._date_from.date(), self._date_to.date()
        self._custom.setVisible(index == 5)
        for edit, value in ((self._date_from, start), (self._date_to, end)):
            edit.blockSignals(True)
            edit.setDate(value)
            edit.blockSignals(False)
        self._generate()

    # ------------------------------------------------------------------
    # Generowanie
    # ------------------------------------------------------------------

    def _generate(self) -> None:
        from mini_erp import report_service as rs

        key = self._current_key()
        period = self._uses_period()
        self._period_box.setVisible(period)
        d_from = self._date_from.date().toPython()
        d_to = self._date_to.date().toPython()

        self._error.hide()
        if period:
            self._period_label.setText(f"{d_from.strftime('%d.%m.%Y')} – {d_to.strftime('%d.%m.%Y')}")
            if d_from > d_to:
                self._error.setText("Data „Od” jest późniejsza niż „Do”.")
                self._error.show()
                return

        try:
            if key == "sprzedaz":
                html = rs.report_sprzedaz(d_from, d_to)
            elif key == "zakupy":
                html = rs.report_zakupy(d_from, d_to)
            elif key == "magazyn":
                html = rs.report_magazyn()
            else:
                html = rs.report_wynik(d_from, d_to)
        except Exception as exc:
            html = f"<h2 style='color:red'>Błąd generowania raportu</h2><pre>{exc}</pre>"

        self._current_html = html
        self._browser.setHtml(html)

    # ------------------------------------------------------------------
    # Eksport i druk
    # ------------------------------------------------------------------

    def _default_name(self) -> str:
        from datetime import date as dt_date
        key = self._current_key()
        return f"raport_{key}_{dt_date.today().strftime('%Y-%m-%d')}"

    def _require_report(self) -> bool:
        if not self._current_html:
            QMessageBox.information(self, "Brak raportu", "Najpierw wybierz poprawny okres.")
            return False
        return True

    @staticmethod
    def _new_printer():
        from PySide6.QtCore import QMarginsF
        from PySide6.QtGui import QPageLayout, QPageSize
        from PySide6.QtPrintSupport import QPrinter
        printer = QPrinter(QPrinter.HighResolution)
        printer.setPageLayout(QPageLayout(QPageSize(QPageSize.A4), QPageLayout.Portrait, QMarginsF(15, 15, 15, 15),
                                          QPageLayout.Millimeter))
        return printer

    def _document(self):
        from PySide6.QtGui import QTextDocument
        doc = QTextDocument()
        doc.setHtml(self._current_html)
        return doc

    def _print_preview(self) -> None:
        if not self._require_report():
            return
        from PySide6.QtPrintSupport import QPrintPreviewDialog
        printer = self._new_printer()          # musi zyc, dopoki okno podgladu jest otwarte
        document = self._document()
        dialog = QPrintPreviewDialog(printer, self)
        dialog.setWindowTitle("Podgląd wydruku raportu")
        dialog.paintRequested.connect(lambda p: document.print_(p))
        dialog.exec()

    def _save_pdf(self) -> None:
        if not self._require_report():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz raport jako PDF", self._default_name() + ".pdf",
                                              "PDF (*.pdf)")
        if not path:
            return
        from PySide6.QtPrintSupport import QPrinter
        printer = self._new_printer()
        printer.setOutputFormat(QPrinter.PdfFormat)
        printer.setOutputFileName(path)
        self._document().print_(printer)
        QMessageBox.information(self, "Zapisano", f"Raport zapisany:\n{path}")

    def _save_html(self) -> None:
        if not self._require_report():
            return
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz raport", self._default_name() + ".html",
                                              "HTML (*.html)")
        if path:
            Path(path).write_text(self._current_html, encoding="utf-8")
            QMessageBox.information(self, "Zapisano", f"Raport zapisany:\n{path}")


class NotificationHistoryDialog(QDialog):
    """Log ostatnich powiadomien (toastow) z tej sesji - dzwoneczek w naglowku."""

    KIND_ICONS = {"achievement": "🏆", "warning": "⚠️", "info": "ℹ️", "success": "✅", "error": "❌"}

    def __init__(self, history: list[dict], parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Historia powiadomień")
        self.setMinimumSize(420, 480)

        layout = QVBoxLayout(self)

        if not history:
            layout.addWidget(QLabel("Brak powiadomień w tej sesji."))
        else:
            lst = QListWidget()
            for entry in history:
                icon = self.KIND_ICONS.get(entry["kind"], "•")
                text = f"{entry['time']}  {icon}  {entry['title']}"
                if entry.get("subtitle"):
                    text += f"\n        {entry['subtitle']}"
                lst.addItem(QListWidgetItem(text))
            layout.addWidget(lst)

        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)


class AboutDialog(QDialog):
    """Zastepuje QMessageBox.about() - ten byl statyczny i nie pozwalal
    dodac wlasnego przycisku (status bazy danych) ani dluzszej tresci.

    Tresc instrukcji NIE jest zaszyta w kodzie - mieszka w zwyklym pliku
    tekstowym instrukcje.txt obok bazy danych (get_app_dir()). Format jest
    celowo najprostszy jak sie da - zeby otworzyc plik w Notatniku i po
    prostu pisac:

        ## Nazwa sekcji
        Zwykly tekst akapitu. Moze byc dlugi, zawijany automatycznie.

        ## Kolejna sekcja
        Kolejny akapit.

    Linia zaczynajaca sie od "## " to naglowek, pusta linia rozdziela
    akapity - i to WSZYSTKO, zadnych innych znacznikow. Przy pierwszym
    uruchomieniu appka tworzy ten plik z domyslna trescia; pozniej appka go
    tylko CZYTA. Przycisk "Edytuj plik instrukcji" otwiera go w domyslnym
    edytorze tekstu Windows (zwykle Notatnik) - zmiany widac od razu przy
    nastepnym otwarciu okna "O programie", bez zadnej zmiany w kodzie."""

    DEFAULT_INSTRUCTIONS_TXT = """## Magazyn
Materialy i produkty gotowe. Stan i prog niskiego stanu edytujesz dwuklikiem wprost w tabeli. Przelacznik "Widok: Kafelki/Lista" jest zapamietywany miedzy uruchomieniami. W widoku kafelkowym dwuklik na kafelku zmienia zdjecie pozycji.

## Klienci
Dane kontaktowe + narastajacy przychod/koszty. Przy dodawaniu appka ostrzega, jesli podobny klient (ten sam NIP albo bardzo podobna nazwa) juz istnieje.

## Sprzedaz
Jedna faktura moze miec wiele pozycji (rozne produkty/ilosci pod jednym numerem faktury). Cena podpowiada sie z Cennika, jesli jest ustawiona dla danego klienta/produktu.

## Zakupy
Rejestr zakupow materialow lub produktow od dostawcy - zwieksza stan magazynowy pozycji.

## Receptury
Sklad produktu: ile konkretnego materialu potrzeba na 1 sztuke produktu. Wymagane, zeby "Utworz produkcje" mogla policzyc zuzycie.

## Historia produkcji
Zlecenia produkcyjne. "Utworz produkcje" sprawdza dostepnosc materialow wg receptury, automatycznie zdejmuje je ze stanu i dodaje wyprodukowana ilosc gotowego produktu.

## Ksiazka adresowa
Dodatkowe kontakty niezwiazane bezposrednio ze sprzedaza/zakupami (np. urzedy, serwisanci). Celowo poza eksportem do Excela.

## Flota
Pojazdy, tankowania i przeglady. Appka sama alarmuje (powiadomienie w rogu ekranu), gdy przebieg pojazdu osiagnie prog kolejnego przegladu z ostatniego wpisu serwisowego.

## Cennik
Indywidualne ceny per klient i produkt - jesli dla danej pary nie ma wpisu, sprzedaz uzywa ceny wpisanej recznie w fakturze.

## Logistyka
Materialy pomocnicze (opakowania, BHP, biuro) i normy zuzycia - osobny obieg od glownego magazynu produkcyjnego.

## Przyjecia zewnetrzne
Dokumenty PZ ze statusem "robocze"/"zatwierdzone" - przyjecie materialow do produkcji spoza zwyklego zakupu.

## Dashboard
Podsumowanie KPI (magazyn, klienci, przychod, zysk) w jednym miejscu.

## Questy
Zadania typu "sprzedaj X szt." / "wyprodukuj X szt." z nagroda XP. Ukonczenie questa pokazuje powiadomienie-osiagniecie w rogu ekranu (klikniecie przenosi do zakladki Questy).

## Powiadomienia
Kolorowe "toasty" w prawym dolnym rogu ekranu (sukces/blad/ostrzezenie/info/osiagniecie) - niektore sa klikalne i przenosza od razu do wlasciwej zakladki. Dzwoneczek w naglowku pokazuje historie powiadomien z biezacej sesji.

## Kopia zapasowa
Recznie: menu Plik, Kopia zapasowa (Ctrl+B). Automatycznie: appka sama kopiuje baze do folderu backups/ tuz przed kazda migracja schematu, zachowujac 10 ostatnich kopii.

## Wyglad i motywy
Ustawienia, Wyglad i motywy - gotowe motywy jasne/ciemne albo wlasny, zapisywany na dysku.

## Skroty klawiszowe
Ctrl+N nowa sprzedaz, Ctrl+K nowy klient, Ctrl+M nowa pozycja magazynowa, Ctrl+Z nowy zakup, Ctrl+P nowa produkcja, Ctrl+B kopia zapasowa, Ctrl+R raporty, F5 odswiez.

## Eksport i raporty
Plik, Eksport do Excela (glowne dane ERP) oraz Raporty, Otworz raporty (podglad HTML, mozliwosc zapisu do pliku).
"""

    def __init__(self, version: str, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setWindowTitle("O programie")
        self.setMinimumSize(520, 600)

        layout = QVBoxLayout(self)

        info = QLabel(
            f"<b>PIESEL ERP</b> v{version}<br>"
            "Prosty i efektywny system ewidencji logistyki."
        )
        info.setWordWrap(True)
        layout.addWidget(info)

        instructions = QLabel(self._txt_to_html(self._load_instructions_text()))
        instructions.setWordWrap(True)
        instructions.setTextFormat(Qt.RichText)
        instructions.setAlignment(Qt.AlignTop)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setWidget(instructions)
        layout.addWidget(scroll, 1)

        edit_btn = QPushButton("Edytuj plik instrukcji…")
        edit_btn.setToolTip(str(self._instructions_path()))
        edit_btn.clicked.connect(self._open_instructions_file)
        layout.addWidget(edit_btn)

        status_btn = QPushButton("Status bazy danych…")
        status_btn.clicked.connect(self._show_schema_status)
        layout.addWidget(status_btn)

        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        layout.addWidget(close_btn)

    @staticmethod
    def _instructions_path() -> Path:
        from mini_erp.paths import get_app_dir
        return get_app_dir() / "instrukcje.txt"

    def _load_instructions_text(self) -> str:
        """Czyta instrukcje z pliku .txt - tworzy go z domyslna trescia,
        jesli jeszcze nie istnieje (pierwsze uruchomienie)."""
        path = self._instructions_path()
        if not path.exists():
            try:
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_text(self.DEFAULT_INSTRUCTIONS_TXT, encoding="utf-8")
            except OSError:
                return self.DEFAULT_INSTRUCTIONS_TXT  # brak uprawnien do zapisu - pokaz chociaz domyslna tresc
        try:
            return path.read_text(encoding="utf-8")
        except OSError:
            return self.DEFAULT_INSTRUCTIONS_TXT

    @staticmethod
    def _txt_to_html(text: str) -> str:
        """Jedyna regula: linia zaczynajaca sie od '## ' to naglowek, pusta
        linia rozdziela akapity. Reszta to zwykly tekst - eskejpujemy go,
        zeby przypadkowy '<' czy '&' wpisany przez uzytkownika nie psul
        renderowania w QLabel (ktory i tak czyta to jako HTML)."""
        import html as html_lib

        parts: list[str] = []
        paragraph: list[str] = []

        def flush() -> None:
            if paragraph:
                parts.append("<p>" + " ".join(paragraph) + "</p>")
                paragraph.clear()

        for raw_line in text.splitlines():
            line = raw_line.strip()
            if line.startswith("## "):
                flush()
                parts.append(f"<h3>{html_lib.escape(line[3:].strip())}</h3>")
            elif not line:
                flush()
            else:
                paragraph.append(html_lib.escape(line))
        flush()
        return "\n".join(parts)

    def _open_instructions_file(self) -> None:
        path = self._instructions_path()
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(self.DEFAULT_INSTRUCTIONS_TXT, encoding="utf-8")
        opened = QDesktopServices.openUrl(QUrl.fromLocalFile(str(path)))
        if not opened:
            QMessageBox.information(
                self, "Plik instrukcji",
                f"Nie udalo sie otworzyc domyslnej aplikacji.\n\nEdytuj recznie:\n{path}",
            )

    def _show_schema_status(self) -> None:
        from mini_erp.database import get_schema_status
        status = get_schema_status()
        pending = status["pending"]

        text = (
            f"Aktualna wersja schematu: {status['current_version']}\n"
            f"Znane migracje: {', '.join(str(v) for v in status['known_migrations'])}\n"
            f"Zastosowane: {', '.join(str(v) for v in status['applied_versions'])}\n"
            f"Oczekujące: {', '.join(str(v) for v in pending) if pending else 'brak'}"
        )
        if pending:
            QMessageBox.warning(self, "Status bazy danych", text)
        else:
            QMessageBox.information(self, "Status bazy danych", text)
