from __future__ import annotations

import unicodedata
from typing import Callable, Sequence

from PySide6.QtCore import QModelIndex, QSortFilterProxyModel, Qt, QUrl
from PySide6.QtGui import QDesktopServices, QGuiApplication
from PySide6.QtWidgets import (
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QSplitter,
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from .models import Column, ListTableModel
from .table_view import PieselTableView


def _fold(text) -> str:
    text = str(text or "").lower().replace("ł", "l")
    return "".join(ch for ch in unicodedata.normalize("NFKD", text) if not unicodedata.combining(ch))


class _ContactsProxy(QSortFilterProxyModel):
    """Szukanie po wszystkich polach kontaktu (takze adres i notatka), bez rozroznienia
    wielkosci liter i polskich znakow; kilka slow = wszystkie musza pasowac."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._tokens: list[str] = []

    def set_search(self, text: str) -> None:
        self._tokens = _fold(text).split()
        self.invalidateFilter()

    @property
    def filter_active(self) -> bool:
        return bool(self._tokens)

    def filterAcceptsRow(self, source_row: int, source_parent: QModelIndex) -> bool:
        if not self._tokens:
            return True
        c = self.sourceModel().row_object(source_row)
        hay = _fold(" ".join(str(getattr(c, f, "") or "") for f in
                             ("first_name", "last_name", "company", "phone", "email", "address", "note")))
        return all(tok in hay for tok in self._tokens)

    def lessThan(self, left: QModelIndex, right: QModelIndex) -> bool:
        return _fold(left.data()) < _fold(right.data())


class ContactsView(QWidget):
    """Zakładka Książka adresowa: szukanie, lista i pod nią karta zaznaczonego kontaktu
    z szybkimi akcjami (napisz e-mail, kopiuj e-mail, kopiuj telefon, edytuj).

    Udostępnia: model, table, proxy, search_edit (jak inne zakładki w MainWindow)."""

    def __init__(self, on_edit: Callable | None = None, on_delete: Callable | None = None,
                 on_notify: Callable[[str], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._on_edit = on_edit
        self._on_notify = on_notify
        self._restore_id: int | None = None

        self.model = ListTableModel([
            Column("Nazwisko", lambda c: c.last_name),
            Column("Imię",     lambda c: c.first_name),
            Column("Firma",    lambda c: c.company),
            Column("Telefon",  lambda c: c.phone),
            Column("Email",    lambda c: c.email),
        ])
        self.proxy = _ContactsProxy(self)
        self.proxy.setSourceModel(self.model)

        self.table = PieselTableView(
            empty_text="Brak kontaktów — dodaj pierwszy przyciskiem „+ Nowy kontakt”",
            on_edit_request=on_edit,
            on_delete_request=on_delete,
        )
        self.table.setModel(self.proxy)
        self.table.sortByColumn(0, Qt.AscendingOrder)

        self.search_edit = QLineEdit()
        self.search_edit.setPlaceholderText("Szukaj (imię, nazwisko, firma, telefon, e-mail…)")
        self.search_edit.setClearButtonEnabled(True)
        self.search_edit.setMinimumWidth(300)
        self.search_edit.setMaximumWidth(380)
        self.search_edit.textChanged.connect(self._on_search)
        self._count = QLabel("")
        self._count.setObjectName("subtitle")

        bar = QHBoxLayout()
        bar.setSpacing(8)
        bar.addWidget(self.search_edit)
        bar.addWidget(self._count)
        bar.addStretch(1)

        top = QWidget()
        top_lay = QVBoxLayout(top)
        top_lay.setContentsMargins(0, 0, 0, 0)
        top_lay.setSpacing(6)
        top_lay.addLayout(bar)
        top_lay.addWidget(self.table, 1)

        # --- karta kontaktu ---
        self._placeholder = QLabel("Zaznacz kontakt na liście, aby zobaczyć jego kartę.")
        self._placeholder.setObjectName("subtitle")
        self._placeholder.setAlignment(Qt.AlignCenter)

        self._name = QLabel("")
        self._name.setStyleSheet("font-size:17px;font-weight:700;")
        self._name.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._company = QLabel("")
        self._company.setObjectName("subtitle")
        self._details = QLabel("")
        self._details.setWordWrap(True)
        self._details.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self._note = QLabel("")
        self._note.setWordWrap(True)
        self._note.setObjectName("subtitle")
        self._note.setTextInteractionFlags(Qt.TextSelectableByMouse)

        self._mail_btn = QPushButton("Napisz e-mail")
        self._mail_btn.clicked.connect(self._write_mail)
        self._copy_mail_btn = QPushButton("Kopiuj e-mail")
        self._copy_mail_btn.clicked.connect(lambda: self._copy("email", "e-mail"))
        self._copy_phone_btn = QPushButton("Kopiuj telefon")
        self._copy_phone_btn.clicked.connect(lambda: self._copy("phone", "telefon"))
        self._edit_btn = QPushButton("Edytuj…")
        self._edit_btn.clicked.connect(lambda: self._on_edit() if self._on_edit else None)

        buttons = QHBoxLayout()
        buttons.setSpacing(8)
        for btn in (self._mail_btn, self._copy_mail_btn, self._copy_phone_btn):
            buttons.addWidget(btn)
        buttons.addStretch(1)
        buttons.addWidget(self._edit_btn)

        title_row = QHBoxLayout()
        title_row.setSpacing(10)
        title_row.addWidget(self._name)
        title_row.addWidget(self._company)
        title_row.addStretch(1)

        card = QFrame()
        card.setObjectName("contactCard")
        card.setStyleSheet("QFrame#contactCard{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(12, 8, 12, 8)
        card_lay.setSpacing(4)
        card_lay.addLayout(title_row)
        card_lay.addWidget(self._details)
        card_lay.addWidget(self._note)
        card_lay.addSpacing(4)
        card_lay.addLayout(buttons)

        self._stack = QStackedWidget()
        self._stack.addWidget(self._placeholder)   # 0
        self._stack.addWidget(card)                # 1
        self._stack.setMinimumHeight(130)

        splitter = QSplitter(Qt.Vertical)
        splitter.addWidget(top)
        splitter.addWidget(self._stack)
        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 1)
        splitter.setChildrenCollapsible(False)

        root = QVBoxLayout(self)
        root.setContentsMargins(6, 6, 6, 6)
        root.addWidget(splitter)

        for sig in (self.proxy.rowsInserted, self.proxy.rowsRemoved, self.proxy.layoutChanged):
            sig.connect(lambda *_: self._update_count())
        self.proxy.modelAboutToBeReset.connect(self._remember_selection)
        self.proxy.modelReset.connect(self._on_model_reset)
        self.table.selectionModel().selectionChanged.connect(lambda *_: self.update_card())

        self._update_count()
        self.update_card()

    # ------------------------------------------------------------------

    def set_data(self, contacts: Sequence) -> None:
        self.model.set_rows(list(contacts))

    def selected_contact(self):
        rows = self.table.selectionModel().selectedRows()
        if not rows:
            return None
        return self.model.row_object(self.proxy.mapToSource(rows[0]).row())

    def _on_search(self, text: str) -> None:
        self.proxy.set_search(text)
        self._update_count()
        if self.selected_contact() is None and self.proxy.rowCount():
            self.table.selectRow(0)
        self.update_card()

    def _update_count(self) -> None:
        visible, total = self.proxy.rowCount(), self.model.rowCount()
        self._count.setText(f"Wyników: {visible} z {total}" if self.proxy.filter_active else f"Kontaktów: {total}")

    def _remember_selection(self) -> None:
        contact = self.selected_contact()
        self._restore_id = contact.id if contact else None

    def _on_model_reset(self) -> None:
        """Po odświeżeniu zaznacza ten sam kontakt; przy pierwszym wypełnieniu - pierwszy z listy."""
        self._update_count()
        target, self._restore_id = self._restore_id, None
        select = None
        for r in range(self.proxy.rowCount()):
            src = self.proxy.mapToSource(self.proxy.index(r, 0)).row()
            if target is not None and self.model.row_object(src).id == target:
                select = r
                break
        if select is None and target is None and self.proxy.rowCount():
            select = 0
        if select is not None:
            self.table.selectRow(select)
        self.update_card()

    # ------------------------------------------------------------------
    # Karta
    # ------------------------------------------------------------------

    def update_card(self) -> None:
        c = self.selected_contact()
        if c is None:
            self._stack.setCurrentIndex(0)
            return
        self._stack.setCurrentIndex(1)
        name = (getattr(c, "full_name", "") or f"{c.first_name} {c.last_name}".strip() or c.company)
        self._name.setText(name)
        self._company.setText(c.company if c.company and c.company != name else "")

        lines = []
        if c.phone:
            lines.append(f"Telefon: {c.phone}")
        if c.email:
            lines.append(f"E-mail: {c.email}")
        if c.address:
            lines.append(f"Adres: {c.address}")
        self._details.setText("\n".join(lines) if lines else "Brak danych kontaktowych — uzupełnij je przyciskiem „Edytuj…”")
        self._note.setText(f"Notatka: {c.note}" if c.note else "")
        self._note.setVisible(bool(c.note))

        self._mail_btn.setEnabled(bool(c.email))
        self._copy_mail_btn.setEnabled(bool(c.email))
        self._copy_phone_btn.setEnabled(bool(c.phone))

    def _write_mail(self) -> None:
        c = self.selected_contact()
        if c is not None and c.email:
            QDesktopServices.openUrl(QUrl(f"mailto:{c.email}"))

    def _copy(self, field: str, label: str) -> None:
        c = self.selected_contact()
        value = getattr(c, field, "") if c is not None else ""
        if value:
            QGuiApplication.clipboard().setText(value)
            if self._on_notify:
                self._on_notify(f"Skopiowano {label}: {value}")
