from __future__ import annotations

import logging
import sys

# UWAGA: piesel_bootstrap MUSI byc zaimportowany i uruchomiony PRZED
# jakimkolwiek importem mini_erp/ui_qt - decyduje, czy kod programu ma byc
# wziety z aktualizacji pobranej z GitHuba, czy z wnetrza .exe.
import piesel_bootstrap as boot

from PySide6.QtCore import QLoggingCategory, QTimer
from PySide6.QtWidgets import QApplication, QMessageBox


def _confirm_schema_compatible() -> bool:
    """Baza nowsza niz kod (aktualizacja wykonala migracje, potem powrot do wersji
    z .exe)? Ostrzez, zanim stary kod zacznie zapisywac do nowego schematu.
    Zwraca False, gdy uzytkownik woli zamknac program."""
    from mini_erp import database

    ahead = database.schema_ahead()
    if ahead is None:
        return True
    logging.getLogger("piesel").warning(
        "Baza w wersji schematu %s, uruchomiony kod zna tylko %s", ahead["db_version"], ahead["code_version"])
    backup = ahead["backup"]
    backup_line = (f"Kopia bazy sprzed migracji: {backup}\n\n" if backup else "")
    box = QMessageBox(QMessageBox.Icon.Warning, "PIESEL - baza nowsza niż program",
                      f"Baza danych jest w nowszej wersji (schemat {ahead['db_version']}) niż uruchomiony "
                      f"program (zna schemat do {ahead['code_version']}).\n\n"
                      "Zwykle oznacza to, że aktualizacja zmieniła bazę, a potem program wrócił do wersji "
                      "wbudowanej. Praca na takiej bazie może zapisywać niepełne dane.\n\n"
                      "Zalecane: zainstaluj aktualizację ponownie (Ustawienia → Sprawdź aktualizacje…) "
                      "albo nowszy instalator.\n\n" + backup_line +
                      "Kontynuować mimo to?")
    box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
    box.button(QMessageBox.StandardButton.Yes).setText("Kontynuuj")
    box.button(QMessageBox.StandardButton.No).setText("Zamknij program")
    box.setDefaultButton(QMessageBox.StandardButton.No)
    return box.exec() == QMessageBox.StandardButton.Yes


def _load_and_build():
    from mini_erp.database import init_db
    from ui_qt.main_window import MainWindow

    init_db()
    # Przed zbudowaniem okna - zeby stary kod niczego nie zapisal, zanim uzytkownik zdecyduje.
    if not _confirm_schema_compatible():
        return None
    return MainWindow()


def main() -> None:
    boot.setup_logging()
    boot.activate_update()

    # Qt Multimedia (dzwieki powiadomien / asystentki) wypisuje przy starcie info "Using Qt multimedia with
    # FFmpeg version ..." - to nie blad, tylko szum w konsoli. Ostrzezenia i bledy FFmpeg zostaja.
    QLoggingCategory.setFilterRules("qt.multimedia.ffmpeg.info=false\nqt.multimedia.ffmpeg.debug=false")
    app = QApplication(sys.argv)
    app.setStyle("Fusion")  # spojna baza pod wlasne arkusze stylow na kazdej platformie

    try:
        window = _load_and_build()
    except Exception:
        if boot.ACTIVE_UPDATE is None:
            raise
        logging.getLogger("piesel").exception("Start z aktualizacja %s nieudany", boot.ACTIVE_UPDATE)
        boot.fallback_to_bundled("blad przy starcie programu")
        window = _load_and_build()

    if window is None:
        # Uzytkownik wybral "Zamknij program" (baza nowsza niz kod) - to nie jest awaria aktualizacji.
        boot.mark_started_ok()
        sys.exit(0)

    window.show()
    # Okno sie pokazalo - aktualizacja (jesli jest) uznana za dzialajaca.
    QTimer.singleShot(3000, boot.mark_started_ok)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
