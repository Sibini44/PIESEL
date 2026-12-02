"""Interfejs aktualizacji kodu z GitHuba (patrz mini_erp/code_update.py)."""
from __future__ import annotations

import logging
import threading

from PySide6.QtCore import QObject, QTimer, Signal
from PySide6.QtWidgets import (
    QApplication,
    QCheckBox,
    QDialog,
    QDialogButtonBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from mini_erp import code_update as cu

log = logging.getLogger(__name__)

AUTO_CHECK_DELAY_MS = 8000


class _Bridge(QObject):
    """Wyniki z watku tla wracaja do watku GUI przez sygnaly."""
    checked = Signal(object, bool)        # UpdateInfo | None, manual
    check_failed = Signal(str, bool)      # komunikat, manual
    progress = Signal(int)
    installed = Signal(str)               # wersja
    install_failed = Signal(str)


class UpdateManager(QObject):
    def __init__(self, window, notifications) -> None:
        super().__init__(window)
        self._window = window
        self._notifications = notifications
        self._bridge = _Bridge(self)
        self._bridge.checked.connect(self._on_checked)
        self._bridge.check_failed.connect(self._on_check_failed)
        self._pending: cu.UpdateInfo | None = None
        self._busy = False
        if cu.updates_supported() and cu.UpdateSettings.load().auto_check:
            QTimer.singleShot(AUTO_CHECK_DELAY_MS, lambda: self.check(manual=False))

    # -- sprawdzanie ---------------------------------------------------------

    def check(self, manual: bool = True) -> None:
        if not cu.updates_supported():
            if manual:
                QMessageBox.information(
                    self._window, "Aktualizacje",
                    "Program działa ze źródeł (python app_qt.py).\n"
                    "Aktualizacje z repozytorium działają w zbudowanym PIESEL.exe — "
                    "tutaj aktualizujesz kod przez git pull.")
            return
        if self._busy:
            return
        self._busy = True
        settings = cu.UpdateSettings.load()

        def worker():
            try:
                info = cu.check_for_update(settings, include_failed=manual)
                self._bridge.checked.emit(info, manual)
            except cu.UpdateError as exc:
                self._bridge.check_failed.emit(str(exc), manual)
            except Exception as exc:  # noqa: BLE001 - nie wywalaj programu przez siec
                log.exception("Blad sprawdzania aktualizacji")
                self._bridge.check_failed.emit(f"Nieoczekiwany błąd: {exc}", manual)

        threading.Thread(target=worker, daemon=True).start()

    def _on_checked(self, info, manual: bool) -> None:
        self._busy = False
        if info is None:
            if manual:
                self._notifications.notify(kind="success", title="Masz najnowszą wersję",
                                           subtitle=f"Wersja {cu.running_version()}")
            return
        self._pending = info
        if manual:
            self.show_dialog()
        else:
            self._notifications.notify(kind="info", title=f"Dostępna aktualizacja {info.version}",
                                       subtitle="Kliknij, aby zainstalować", on_click=self.show_dialog)

    def _on_check_failed(self, message: str, manual: bool) -> None:
        self._busy = False
        log.warning("Sprawdzanie aktualizacji: %s", message)
        if manual:
            QMessageBox.warning(self._window, "Aktualizacje", message)

    def show_dialog(self) -> None:
        if self._pending:
            UpdateDialog(self._pending, self._window).exec()

    # -- inne akcje z menu ---------------------------------------------------

    def open_settings(self) -> None:
        UpdateSettingsDialog(self._window).exec()

    def revert_to_bundled(self) -> None:
        if not cu.active_update():
            QMessageBox.information(self._window, "Aktualizacje",
                                    "Program już działa w wersji wbudowanej w PIESEL.exe.")
            return
        if QMessageBox.question(
                self._window, "Przywróć wersję wbudowaną",
                f"Działa wersja {cu.running_version()} pobrana z repozytorium.\n"
                "Wrócić do wersji wbudowanej w PIESEL.exe? Program uruchomi się ponownie.") \
                != QMessageBox.Yes:
            return
        cu.revert_to_bundled()
        _restart(self._window)


def _restart(window) -> None:
    cu.restart_app()
    window.close()
    QApplication.quit()


class UpdateDialog(QDialog):
    def __init__(self, info: cu.UpdateInfo, parent=None) -> None:
        super().__init__(parent)
        self._info = info
        self.setWindowTitle("Dostępna aktualizacja")
        self.setMinimumWidth(460)
        lay = QVBoxLayout(self)
        lay.addWidget(QLabel(f"Aktualna wersja: <b>{cu.running_version()}</b>  →  "
                             f"Nowa wersja: <b>{info.version}</b>"))
        if not info.compatible:
            msg = QLabel("Ta wersja wymaga nowego PIESEL.exe (zmieniły się biblioteki programu).\n"
                         "Pobierz i zainstaluj nowy instalator — dane w folderze data\\ zostaną.")
            msg.setWordWrap(True)
            lay.addWidget(msg)
        else:
            hint = QLabel("Zostanie pobrany tylko kod programu z repozytorium (kilka MB). "
                          "Baza danych nie jest zmieniana poza zwykłymi migracjami, "
                          "a przed migracją powstaje jej kopia.")
            hint.setWordWrap(True)
            hint.setObjectName("subtitle")
            lay.addWidget(hint)
        self._progress = QProgressBar()
        self._progress.setVisible(False)
        lay.addWidget(self._progress)
        self._status = QLabel("")
        self._status.setObjectName("subtitle")
        lay.addWidget(self._status)

        row = QHBoxLayout()
        self._install_btn = QPushButton("Zainstaluj i uruchom ponownie")
        self._install_btn.setObjectName("primary")
        self._install_btn.setEnabled(info.compatible)
        self._install_btn.clicked.connect(self._install)
        later = QPushButton("Później")
        later.clicked.connect(self.reject)
        row.addWidget(self._install_btn)
        row.addWidget(later)
        lay.addLayout(row)

        self._bridge = _Bridge(self)
        self._bridge.progress.connect(self._progress.setValue)
        self._bridge.installed.connect(self._on_installed)
        self._bridge.install_failed.connect(self._on_failed)

    def _install(self) -> None:
        self._install_btn.setEnabled(False)
        self._progress.setVisible(True)
        self._progress.setRange(0, 0)     # do pierwszej informacji o rozmiarze: pasek "w ruchu"
        self._status.setText("Pobieranie…")
        info, bridge = self._info, self._bridge

        def progress(p: int) -> None:
            bridge.progress.emit(p)

        def worker():
            try:
                cu.install_update(info, on_progress=progress)
                bridge.installed.emit(info.version)
            except cu.UpdateError as exc:
                bridge.install_failed.emit(str(exc))
            except Exception as exc:  # noqa: BLE001
                log.exception("Blad instalacji aktualizacji")
                bridge.install_failed.emit(f"Nieoczekiwany błąd: {exc}")

        self._bridge.progress.connect(lambda _: self._progress.setRange(0, 100))
        threading.Thread(target=worker, daemon=True).start()

    def _on_installed(self, version: str) -> None:
        self._progress.setRange(0, 100)
        self._progress.setValue(100)
        self._status.setText(f"Zainstalowano wersję {version}.")
        QMessageBox.information(self, "Aktualizacja", "Gotowe. Program uruchomi się ponownie.")
        _restart(self.parent())

    def _on_failed(self, message: str) -> None:
        self._progress.setVisible(False)
        self._status.setText("")
        self._install_btn.setEnabled(True)
        QMessageBox.warning(self, "Aktualizacja nieudana", message)


class UpdateSettingsDialog(QDialog):
    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ustawienia aktualizacji")
        self.setMinimumWidth(480)
        s = cu.UpdateSettings.load()
        lay = QVBoxLayout(self)
        form = QFormLayout()
        self._repo = QLineEdit(s.repo)
        self._repo.setPlaceholderText("login/nazwa-repo")
        self._branch = QLineEdit(s.branch)
        self._token = QLineEdit(s.token)
        self._token.setEchoMode(QLineEdit.Password)
        self._token.setPlaceholderText("tylko dla prywatnego repozytorium")
        self._auto = QCheckBox("Sprawdzaj automatycznie przy starcie")
        self._auto.setChecked(s.auto_check)
        form.addRow("Repozytorium GitHub:", self._repo)
        form.addRow("Gałąź:", self._branch)
        form.addRow("Token dostępu:", self._token)
        form.addRow("", self._auto)
        lay.addLayout(form)

        active = cu.active_update()
        info = QLabel(
            f"Uruchomiona wersja: <b>{cu.running_version()}</b>"
            + (" (z aktualizacji)" if active else " (wbudowana w PIESEL.exe)")
            + "<br><br>Token potrzebny jest tylko, gdy repozytorium jest prywatne: GitHub → Settings → "
              "Developer settings → Fine-grained tokens, dostęp tylko do tego repozytorium, "
              "uprawnienie <i>Contents: Read-only</i>. Token zapisuje się lokalnie w data\\update.json.")
        info.setWordWrap(True)
        info.setObjectName("subtitle")
        lay.addWidget(info)

        buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self._save)
        buttons.rejected.connect(self.reject)
        lay.addWidget(buttons)

    def _save(self) -> None:
        repo = self._repo.text().strip().strip("/")
        if repo.startswith("https://github.com/"):
            repo = repo[len("https://github.com/"):]
        if repo.count("/") != 1:
            QMessageBox.warning(self, "Ustawienia aktualizacji", "Podaj repozytorium w formacie login/nazwa.")
            return
        cu.UpdateSettings(repo=repo, branch=self._branch.text().strip() or cu.DEFAULT_BRANCH,
                          token=self._token.text().strip(), auto_check=self._auto.isChecked()).save()
        self.accept()
