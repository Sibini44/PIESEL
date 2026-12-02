"""Zakladka Kalendarz: terminy platnosci, zamowien i ofert oraz wlasne wydarzenia na jednej osi czasu."""
from __future__ import annotations

from datetime import date, timedelta
from typing import Callable

from PySide6.QtCore import QDate, QLocale, QPoint, Qt
from PySide6.QtGui import QColor, QPainter
from PySide6.QtWidgets import (
    QAbstractItemView, QCalendarWidget, QCheckBox, QComboBox, QDateEdit, QDialog, QDialogButtonBox, QFormLayout,
    QHBoxLayout, QHeaderView, QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem,
    QVBoxLayout, QWidget,
)

from mini_erp.calendar_service import KINDS, REPEATS, CalendarError, CalendarService, CalEvent
from ui_qt.formatters import fmt_currency

PL = QLocale(QLocale.Polish, QLocale.Poland)
NEG = "#dc2626"


def _qd(d: date) -> QDate:
    return QDate(d.year, d.month, d.day)


def _pd(q: QDate) -> date:
    return date(q.year(), q.month(), q.day())


def _dmy(iso: str) -> str:
    y, m, d = iso.split("-")
    return f"{d}.{m}.{y}"


class _MarkedCalendar(QCalendarWidget):
    """Kalendarz z kolorowymi kropkami pod dniami, w ktorych sa terminy."""

    def __init__(self) -> None:
        super().__init__()
        self.marks: dict[QDate, list[str]] = {}
        self.setLocale(PL)
        self.setGridVisible(False)
        self.setFirstDayOfWeek(Qt.Monday)
        self.setVerticalHeaderFormat(QCalendarWidget.NoVerticalHeader)
        self.setMinimumSize(420, 300)

    def paintCell(self, painter: QPainter, rect, qdate: QDate) -> None:
        super().paintCell(painter, rect, qdate)
        colors = self.marks.get(qdate)
        if not colors:
            return
        uniq = list(dict.fromkeys(colors))[:5]
        painter.save()
        painter.setRenderHint(QPainter.Antialiasing)
        r, gap = 3, 9
        x0 = rect.center().x() - (len(uniq) - 1) * gap / 2
        y = rect.bottom() - 6
        for i, c in enumerate(uniq):
            painter.setBrush(QColor(c)); painter.setPen(Qt.NoPen)
            painter.drawEllipse(QPoint(int(x0 + i * gap), y), r, r)
        painter.restore()


class EventDialog(QDialog):
    def __init__(self, day: date, data: dict | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Wydarzenie" if data is None else "Edytuj wydarzenie")
        self.setMinimumWidth(420)
        self._title = QLineEdit(data["title"] if data else ""); self._title.setPlaceholderText("np. OC samochodu, przegląd, urlop")
        self._date = QDateEdit(_qd(date.fromisoformat(data["date"]) if data else day)); self._date.setCalendarPopup(True)
        self._date.setDisplayFormat("dd.MM.yyyy")
        self._repeat = QComboBox(); self._repeat.addItems(["nie powtarzaj", "co miesiąc", "co rok"])
        self._repeat.setCurrentIndex({"": 0, "miesięcznie": 1, "rocznie": 2}.get(data["repeat"], 0) if data else 0)
        self._note = QLineEdit(data["note"] if data else "")
        form = QFormLayout()
        form.addRow("Nazwa", self._title); form.addRow("Data", self._date); form.addRow("Powtarzanie", self._repeat); form.addRow("Notatka", self._note)
        bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
        bb.button(QDialogButtonBox.Save).setText("Zapisz"); bb.button(QDialogButtonBox.Cancel).setText("Anuluj")
        bb.accepted.connect(self._ok); bb.rejected.connect(self.reject)
        root = QVBoxLayout(self); root.addLayout(form); root.addWidget(bb)

    def _ok(self) -> None:
        if not self._title.text().strip():
            QMessageBox.information(self, "Wydarzenie", "Wpisz nazwę wydarzenia.")
            return
        self.accept()

    def values(self) -> dict:
        return dict(title=self._title.text(), day=self._date.date().toString("yyyy-MM-dd"), note=self._note.text(),
                    repeat=REPEATS[self._repeat.currentIndex()])


class CalendarTab(QWidget):
    def __init__(self, service: CalendarService, on_open: Callable[[str], None] | None = None,
                 on_notify: Callable[[str], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._svc = service
        self._open = on_open or (lambda _k: None)
        self._notify = on_notify or (lambda _t: None)
        self._day_events: list[CalEvent] = []
        self._upcoming: list[CalEvent] = []

        self._cal = _MarkedCalendar()
        self._cal.selectionChanged.connect(self._show_day)
        self._cal.currentPageChanged.connect(lambda *_: self._load_marks())
        self._checks: dict[str, QCheckBox] = {}
        legend = QVBoxLayout(); legend.setSpacing(2)
        for key, (label, color, _t) in KINDS.items():
            cb = QCheckBox(label); cb.setChecked(True)
            cb.setStyleSheet(f"QCheckBox {{ color:{color}; font-weight:600; }}")
            cb.toggled.connect(lambda *_: self.refresh())
            self._checks[key] = cb; legend.addWidget(cb)
        today = QPushButton("Dziś"); today.clicked.connect(lambda: self._cal.setSelectedDate(QDate.currentDate()))
        left = QVBoxLayout(); left.addWidget(self._cal); left.addLayout(legend); left.addWidget(today, 0, Qt.AlignLeft); left.addStretch(1)

        self._day_title = QLabel(""); self._day_title.setStyleSheet("font-size:14px;font-weight:600;")
        self._day_table = self._make_table(["Rodzaj", "Opis", "Szczegóły", "Kwota"])
        self._day_table.doubleClicked.connect(lambda *_: self._open_selected(self._day_table, self._day_events))
        self._day_table.itemSelectionChanged.connect(self._update_buttons)
        self._b_add = QPushButton("+  Dodaj wydarzenie"); self._b_add.setObjectName("primary"); self._b_add.clicked.connect(self.add_event)
        self._b_edit = QPushButton("Edytuj…"); self._b_edit.clicked.connect(self.edit_event)
        self._b_done = QPushButton("Zrobione"); self._b_done.clicked.connect(self.toggle_done)
        self._b_del = QPushButton("Usuń"); self._b_del.clicked.connect(self.delete_event)
        self._b_open = QPushButton("Otwórz moduł"); self._b_open.clicked.connect(lambda: self._open_selected(self._day_table, self._day_events))
        bar = QHBoxLayout()
        for b in (self._b_add, self._b_edit, self._b_done, self._b_del, self._b_open):
            bar.addWidget(b)
        bar.addStretch(1)
        self._soon_title = QLabel("Zaległe i najbliższe 14 dni"); self._soon_title.setStyleSheet("font-size:13px;font-weight:600;")
        self._soon_table = self._make_table(["Data", "Rodzaj", "Opis", "Kwota"])
        self._soon_table.doubleClicked.connect(lambda *_: self._open_selected(self._soon_table, self._upcoming))
        self._soon_table.itemClicked.connect(lambda it: self._cal.setSelectedDate(_qd(date.fromisoformat(self._upcoming[it.row()].date))))
        right = QVBoxLayout(); right.addWidget(self._day_title); right.addWidget(self._day_table, 1); right.addLayout(bar)
        right.addWidget(self._soon_title); right.addWidget(self._soon_table, 1)

        root = QHBoxLayout(self); root.setContentsMargins(6, 6, 6, 6)
        root.addLayout(left, 0); root.addLayout(right, 1)
        self._update_buttons()

    @staticmethod
    def _make_table(headers: list[str]) -> QTableWidget:
        t = QTableWidget(0, len(headers))
        t.setHorizontalHeaderLabels(headers); t.verticalHeader().hide()
        t.setEditTriggers(QAbstractItemView.NoEditTriggers)
        t.setSelectionBehavior(QAbstractItemView.SelectRows); t.setSelectionMode(QAbstractItemView.SingleSelection)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        t.horizontalHeader().setSectionResizeMode(1 if headers[0] == "Rodzaj" else 2, QHeaderView.Stretch)
        return t

    def _kinds(self) -> set[str]:
        return {k for k, cb in self._checks.items() if cb.isChecked()}

    # ----- dane

    def refresh(self, *_) -> None:
        self._load_marks()
        self._show_day()
        today = date.today()
        self._upcoming = self._svc.open_overdue(today, 90) + self._svc.events_between(today, today + timedelta(days=14), self._kinds())
        self._upcoming = [e for e in self._upcoming if e.kind in self._kinds()]
        self._upcoming.sort(key=lambda e: (e.date, e.kind))
        self._fill(self._soon_table, self._upcoming, with_date=True)
        self._soon_title.setText(f"Zaległe i najbliższe 14 dni ({len(self._upcoming)})")

    def _load_marks(self) -> None:
        y, m = self._cal.yearShown(), self._cal.monthShown()
        first = date(y, m, 1) - timedelta(days=7)
        last = date(y, m, 28) + timedelta(days=14)
        marks: dict[QDate, list[str]] = {}
        for e in self._svc.events_between(first, last, self._kinds()):
            if e.done:
                continue
            marks.setdefault(_qd(date.fromisoformat(e.date)), []).append(e.color)
        self._cal.marks = marks
        self._cal.updateCells()

    def _show_day(self) -> None:
        d = _pd(self._cal.selectedDate())
        self._day_events = self._svc.events_between(d, d, self._kinds())
        self._day_title.setText(PL.toString(self._cal.selectedDate(), "dddd, d MMMM yyyy"))
        self._fill(self._day_table, self._day_events, with_date=False)
        self._update_buttons()

    def _fill(self, table: QTableWidget, events: list[CalEvent], with_date: bool) -> None:
        table.setRowCount(len(events))
        for r, e in enumerate(events):
            kind = KINDS[e.kind][0]
            amount = fmt_currency(e.amount) if e.amount is not None else ""
            cells = ([_dmy(e.date), kind, e.title, amount] if with_date else [kind, e.title, e.detail, amount])
            for c, t in enumerate(cells):
                it = QTableWidgetItem(("✓ " if e.done and c == (2 if with_date else 1) else "") + t)
                if (with_date and c == 1) or (not with_date and c == 0):
                    it.setForeground(QColor(e.color))
                if e.overdue and (c == 0 and with_date):
                    it.setForeground(QColor(NEG))
                if (with_date and c == 3) or (not with_date and c == 3):
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                if e.done:
                    f = it.font(); f.setStrikeOut(True); it.setFont(f)
                table.setItem(r, c, it)

    def _selected_event(self) -> CalEvent | None:
        r = self._day_table.currentRow()
        return self._day_events[r] if 0 <= r < len(self._day_events) else None

    def _update_buttons(self) -> None:
        e = self._selected_event()
        own = bool(e and e.kind == "wlasne")
        self._b_edit.setEnabled(own); self._b_del.setEnabled(own); self._b_done.setEnabled(own)
        self._b_done.setText("Cofnij „zrobione”" if own and e.done else "Zrobione")
        self._b_open.setEnabled(bool(e) and bool(KINDS[e.kind][2]))

    # ----- akcje

    def _open_selected(self, table: QTableWidget, events: list[CalEvent]) -> None:
        r = table.currentRow()
        if 0 <= r < len(events):
            target = KINDS[events[r].kind][2]
            if target:
                self._open(target)

    def add_event(self) -> None:
        dlg = EventDialog(_pd(self._cal.selectedDate()), None, self)
        if dlg.exec() != QDialog.Accepted:
            return
        try:
            self._svc.add_event(**dlg.values())
        except CalendarError as exc:
            QMessageBox.warning(self, "Kalendarz", str(exc)); return
        self.refresh(); self._notify("Dodano wydarzenie")

    def edit_event(self) -> None:
        e = self._selected_event()
        if not e or e.kind != "wlasne":
            return
        data = self._svc.get_event(e.event_id)
        if not data:
            return
        dlg = EventDialog(date.fromisoformat(data["date"]), data, self)
        if dlg.exec() != QDialog.Accepted:
            return
        v = dlg.values()
        try:
            self._svc.update_event(e.event_id, v["title"], v["day"], v["note"], v["repeat"])
        except CalendarError as exc:
            QMessageBox.warning(self, "Kalendarz", str(exc)); return
        self.refresh()

    def toggle_done(self) -> None:
        e = self._selected_event()
        if e and e.kind == "wlasne":
            self._svc.set_done(e.event_id, e.date, not e.done)
            self.refresh()

    def delete_event(self) -> None:
        e = self._selected_event()
        if not e or e.kind != "wlasne":
            return
        from ui_qt.undo_toast import show_undo
        snap = self._svc.delete_event_undoable(e.event_id)
        self.refresh()
        show_undo(self, f"Usunięto wydarzenie „{e.title}”" + (" (także kolejne powtórzenia)" if "(" in e.detail else ""), snap.restore, self.refresh)
