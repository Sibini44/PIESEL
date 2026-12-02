from __future__ import annotations

import logging
import sys

# UWAGA: piesel_bootstrap MUSI byc zaimportowany i uruchomiony PRZED
# jakimkolwiek importem mini_erp/ui_qt - decyduje, czy kod programu ma byc
# wziety z aktualizacji pobranej z GitHuba, czy z wnetrza .exe.
import piesel_bootstrap as boot

from PySide6.QtCore import QTimer
from PySide6.QtWidgets import QApplication


def _load_and_build():
    from mini_erp.database import init_db
    from ui_qt.main_window import MainWindow

    init_db()
    return MainWindow()


def main() -> None:
    boot.setup_logging()
    boot.activate_update()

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

    window.show()
    # Okno sie pokazalo - aktualizacja (jesli jest) uznana za dzialajaca.
    QTimer.singleShot(3000, boot.mark_started_ok)
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
