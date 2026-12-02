from __future__ import annotations

from PySide6.QtCore import Qt, QTimer
from PySide6.QtGui import QColor, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QAbstractItemView,
    QDialog,
    QDialogButtonBox,
    QHeaderView,
    QInputDialog,
    QLabel,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QToolButton,
    QVBoxLayout,
    QWidget,
)


def _save_cancel_buttons(on_save, on_cancel) -> QDialogButtonBox:
    buttons = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
    buttons.button(QDialogButtonBox.Save).setText("Zapisz")
    buttons.button(QDialogButtonBox.Save).setObjectName("primary")
    buttons.button(QDialogButtonBox.Cancel).setText("Anuluj")
    buttons.accepted.connect(on_save)
    buttons.rejected.connect(on_cancel)
    return buttons


def ask_yes_no(parent, title: str, text: str, yes_text: str | None = None,
               no_text: str | None = None):
    """Pytanie Tak/Nie z POLSKIMI przyciskami (standardowe QMessageBox.question
    pokazuje angielskie Yes/No). Zwraca QMessageBox.Yes albo QMessageBox.No,
    wiec mozna je podmienic 1:1 w miejsce QMessageBox.question(...).
    Gdy pytanie dotyczy usuwania (tekst zaczyna sie od 'Usun...'), przyciski
    to czerwone 'Usuń' i 'Anuluj', a domyslnie zaznaczone jest 'Anuluj'."""
    destructive = text.lstrip().lower().startswith(("usun", "usuń"))
    yes_text = yes_text or ("Usuń" if destructive else "Tak")
    no_text = no_text or ("Anuluj" if destructive else "Nie")
    box = QMessageBox(QMessageBox.Question, title, text, QMessageBox.NoButton, parent)
    yes_btn = box.addButton(yes_text, QMessageBox.YesRole)
    no_btn = box.addButton(no_text, QMessageBox.NoRole)
    if destructive:
        yes_btn.setObjectName("danger")
    box.setDefaultButton(no_btn)
    box.exec()
    return QMessageBox.Yes if box.clickedButton() is yes_btn else QMessageBox.No


_ERROR_FIELD_STYLE = (
    "QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox, QTableWidget "
    "{ border: 1px solid #dc2626; }"
)


class BaseDialog(QDialog):
    """Wspolna baza dialogow z formularzem.

    * show_error(tekst, pole) - zamiast wyskakujacego okienka pokazuje czerwony
      komunikat nad przyciskami i podswietla pole; znika, gdy uzytkownik
      zacznie je poprawiac.
    * Ctrl+Enter zapisuje dialog z dowolnego pola (wola self._save).

    Zakladamy uklad QVBoxLayout z przyciskami Zapisz/Anuluj jako ostatnim
    elementem (tak jak w _save_cancel_buttons).
    """

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._error_label: QLabel | None = None
        self._error_widget: QWidget | None = None
        QShortcut(QKeySequence("Ctrl+Return"), self, activated=self._submit)

    def _submit(self) -> None:
        save = getattr(self, "_save", None)
        if callable(save):
            save()

    def show_error(self, message: str, widget: QWidget | None = None) -> None:
        if self._error_label is None:
            label = QLabel()
            label.setObjectName("formError")
            label.setWordWrap(True)
            label.setStyleSheet(
                "QLabel#formError{color:#b91c1c;background:#fee2e2;"
                "border-radius:5px;padding:6px 10px;}"
            )
            layout = self.layout()
            if layout is not None:
                layout.insertWidget(max(layout.count() - 1, 0), label)
            self._error_label = label
        self._clear_flag()
        self._error_label.setText("⚠  " + message)
        self._error_label.show()
        if widget is not None:
            widget.setStyleSheet(_ERROR_FIELD_STYLE)
            self._error_widget = widget
            for sig_name in ("textChanged", "valueChanged", "currentIndexChanged"):
                sig = getattr(widget, sig_name, None)
                if sig is not None:
                    try:
                        sig.connect(self.clear_error)
                    except Exception:
                        pass
            getattr(widget, "_search_edit", widget).setFocus()

    def _clear_flag(self) -> None:
        if self._error_widget is not None:
            self._error_widget.setStyleSheet("")
            self._error_widget = None

    def clear_error(self, *_args) -> None:
        self._clear_flag()
        if self._error_label is not None:
            self._error_label.hide()


class CollapsibleSection(QWidget):
    """Zwijana sekcja ('Zaawansowane...') - zawartosc ukryta, dopoki ktos jej
    nie potrzebuje. Rozmiar okna dopasowuje sie przy rozwijaniu/zwijaniu."""

    def __init__(self, title: str, content: QWidget, expanded: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._title = title
        self._content = content
        self._toggle = QToolButton()
        self._toggle.setCheckable(True)
        self._toggle.setChecked(expanded)
        self._toggle.setToolButtonStyle(Qt.ToolButtonTextOnly)
        self._toggle.setCursor(Qt.PointingHandCursor)
        self._toggle.setStyleSheet(
            "QToolButton{border:none;background:transparent;font-weight:600;padding:4px 0;}"
        )
        self._toggle.toggled.connect(self._on_toggled)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        lay.addWidget(self._toggle, 0, Qt.AlignLeft)
        lay.addWidget(content)
        content.setVisible(expanded)
        self._refresh_title()

    def _refresh_title(self) -> None:
        arrow = "▾" if self._toggle.isChecked() else "▸"
        self._toggle.setText(f"{arrow}  {self._title}")

    def _on_toggled(self, checked: bool) -> None:
        self._content.setVisible(checked)
        self._refresh_title()
        QTimer.singleShot(0, self._resize_window)

    def _resize_window(self) -> None:
        win = self.window()
        if win is not None and win is not self:
            hint = win.sizeHint()
            win.resize(max(win.width(), hint.width()), hint.height())


# ---------------------------------------------------------------------------
# Treasury - konta i transakcje firmowe (ten sam wzorzec widgetu-zakladki co
# QuestTab: formularz "Nowy X" na gorze + tabele ponizej, bez osobnych
# dialogow, edycja przez zaznacz+przycisk zamiast inline).
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Treasury i Portfel - wspolne helpery
# ---------------------------------------------------------------------------

_POS_COLOR = QColor("#16a34a")   # czytelne i na jasnych, i na ciemnych motywach
_NEG_COLOR = QColor("#dc2626")


def _pnl_color(value: float):
    if value > 0:
        return _POS_COLOR
    if value < 0:
        return _NEG_COLOR
    return None


def _style_table(table: QTableWidget, stretch_col: int | None = None) -> None:
    """Jednolity wyglad tabel w Treasury/Portfelu: bez numerow wierszy,
    paski naprzemienne, kolumny dopasowane do tresci, ostatnia rozciagnieta."""
    table.verticalHeader().setVisible(False)
    table.setAlternatingRowColors(True)
    table.setEditTriggers(QAbstractItemView.NoEditTriggers)
    table.setSelectionBehavior(QAbstractItemView.SelectRows)
    table.setSelectionMode(QAbstractItemView.SingleSelection)
    header = table.horizontalHeader()
    header.setSectionResizeMode(QHeaderView.ResizeToContents)
    if stretch_col is None:
        header.setStretchLastSection(True)
    else:
        header.setStretchLastSection(False)
        header.setSectionResizeMode(stretch_col, QHeaderView.Stretch)


def _item(text: str, color=None, right: bool = False) -> QTableWidgetItem:
    cell = QTableWidgetItem(text)
    if color is not None:
        cell.setForeground(color)
    if right:
        cell.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
    return cell


def _add_delete_shortcut(table: QTableWidget, callback) -> None:
    shortcut = QShortcut(QKeySequence("Delete"), table)
    shortcut.setContext(Qt.WidgetShortcut)
    shortcut.activated.connect(callback)


def ask_number(parent, title: str, label: str, value: float = 0.0, minimum: float = 0.0,
               maximum: float = 10_000_000.0, decimals: int = 2, ok_text: str = "Zapisz"):
    """Pytanie o liczbe z polskimi przyciskami (QInputDialog.getDouble pokazuje
    angielskie OK/Cancel). Zwraca (wartosc, czy_zatwierdzono)."""
    dlg = QInputDialog(parent)
    dlg.setInputMode(QInputDialog.DoubleInput)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setDoubleRange(minimum, maximum)
    dlg.setDoubleDecimals(decimals)
    dlg.setDoubleValue(value)
    dlg.setOkButtonText(ok_text)
    dlg.setCancelButtonText("Anuluj")
    ok = dlg.exec() == QDialog.Accepted
    return dlg.doubleValue(), ok


def ask_text(parent, title: str, label: str, ok_text: str = "Dodaj"):
    """Jak ask_number, tylko dla tekstu. Zwraca (tekst, czy_zatwierdzono)."""
    dlg = QInputDialog(parent)
    dlg.setInputMode(QInputDialog.TextInput)
    dlg.setWindowTitle(title)
    dlg.setLabelText(label)
    dlg.setOkButtonText(ok_text)
    dlg.setCancelButtonText("Anuluj")
    ok = dlg.exec() == QDialog.Accepted
    return dlg.textValue(), ok
