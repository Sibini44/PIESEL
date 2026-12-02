from __future__ import annotations

import sys

from PySide6.QtWidgets import QApplication

from mini_erp.database import init_db
from ui_qt.main_window import MainWindow


def main() -> None:
    init_db()
    app = QApplication(sys.argv)
    app.setStyle("Fusion")  # spojna baza pod wlasne arkusze stylow na kazdej platformie
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
