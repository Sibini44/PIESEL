from __future__ import annotations

from PySide6.QtCore import QDate, Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QAbstractItemView, QComboBox, QDateEdit, QDialog, QDoubleSpinBox, QFormLayout, QHBoxLayout, QHeaderView,
    QLabel, QLineEdit, QMessageBox, QProgressBar, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget,
)

from mini_erp.goals_service import (
    DONE, FAILED, MARGIN, OVERDUE, RESULT, REVENUE, TYPE_LABELS, UNITS, GoalError,
)

from .formatters import fmt_currency

POS, NEG, WARN = "#16a34a", "#dc2626", "#d97706"
PERIODS = ["Ten miesiąc", "Ten kwartał", "Ten rok", "Własny zakres"]


def fmt_value(goal_type: str, value: float) -> str:
    return f"{value:.1f}%".replace(".", ",") if goal_type == MARGIN else fmt_currency(value)


def period_dates(kind: str) -> tuple[QDate, QDate]:
    today = QDate.currentDate()
    if kind == "Ten miesiąc":
        start = QDate(today.year(), today.month(), 1)
        return start, start.addMonths(1).addDays(-1)
    if kind == "Ten kwartał":
        month = (today.month() - 1) // 3 * 3 + 1
        start = QDate(today.year(), month, 1)
        return start, start.addMonths(3).addDays(-1)
    if kind == "Ten rok":
        return QDate(today.year(), 1, 1), QDate(today.year(), 12, 31)
    return today, today.addDays(30)


class GoalDialog(QDialog):
    HINTS = {
        REVENUE: "Suma sprzedaży netto w okresie (po zwrotach i korektach) ma osiągnąć wartość docelową.",
        RESULT: "Przychód minus zakupy w okresie ma osiągnąć wartość docelową.",
        MARGIN: "Średnia marża FIFO sprzedaży z okresu (bez pozycji bez znanego kosztu) ma być co najmniej taka.",
        OVERDUE: "Suma zaległych należności ma być nie większa niż limit — 0 zł oznacza brak faktur po terminie.",
    }

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Nowy cel finansowy")
        self.setMinimumWidth(440)
        self.result_data: dict | None = None
        self._title = QLineEdit()
        self._title.setPlaceholderText("np. Listopad: obrót 50 tys.")
        self._type = QComboBox()
        for key, label in TYPE_LABELS.items():
            self._type.addItem(label, key)
        self._target = QDoubleSpinBox()
        self._target.setRange(0, 1_000_000_000)
        self._target.setDecimals(2)
        self._period = QComboBox()
        self._period.addItems(PERIODS)
        self._from, self._to = QDateEdit(), QDateEdit()
        for edit in (self._from, self._to):
            edit.setCalendarPopup(True)
            edit.setDisplayFormat("yyyy-MM-dd")
        self._hint = QLabel("")
        self._hint.setObjectName("subtitle")
        self._hint.setWordWrap(True)
        form = QFormLayout()
        form.addRow("Nazwa:", self._title)
        form.addRow("Rodzaj:", self._type)
        form.addRow("Wartość docelowa:", self._target)
        form.addRow("Okres:", self._period)
        form.addRow("Od:", self._from)
        form.addRow("Do (termin):", self._to)
        save = QPushButton("Zapisz")
        save.setObjectName("primary")
        save.clicked.connect(self._save)
        cancel = QPushButton("Anuluj")
        cancel.clicked.connect(self.reject)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(cancel)
        row.addWidget(save)
        root = QVBoxLayout(self)
        root.addLayout(form)
        root.addWidget(self._hint)
        root.addLayout(row)
        self._type.currentIndexChanged.connect(self._sync)
        self._period.currentIndexChanged.connect(self._sync)
        self._sync()

    def _sync(self) -> None:
        kind = self._type.currentData()
        self._target.setSuffix(f" {UNITS[kind]}")
        self._target.setMaximum(100 if kind == MARGIN else 1_000_000_000)
        self._hint.setText(self.HINTS[kind])
        custom = self._period.currentText() == "Własny zakres"
        if not custom:
            start, end = period_dates(self._period.currentText())
            self._from.setDate(start)
            self._to.setDate(end)
        for edit in (self._from, self._to):
            edit.setEnabled(custom)

    def _save(self) -> None:
        self.result_data = {"title": self._title.text(), "goal_type": self._type.currentData(),
                            "target": self._target.value(),
                            "date_from": self._from.date().toString("yyyy-MM-dd"),
                            "date_to": self._to.date().toString("yyyy-MM-dd")}
        self.accept()


class GoalsPanel(QWidget):
    """Sekcja „Cele finansowe” w zakładce Questy: tabela z paskami postępu, terminem i oceną tempa.
    on_changed: opcjonalne callable() po dodaniu/usunięciu celu; on_done(goal): powiadomienie o osiągnięciu."""

    def __init__(self, goals_service, on_done=None, parent=None) -> None:
        super().__init__(parent)
        self._svc = goals_service
        self._on_done = on_done
        self._notified: set[int] = set()
        self._goals = []
        self._first = True
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(6)
        top = QHBoxLayout()
        self._caption = QLabel("Cele finansowe")
        self._caption.setStyleSheet("font-weight:600;")
        top.addWidget(self._caption)
        top.addStretch(1)
        add = QPushButton("+  Nowy cel")
        add.clicked.connect(self._add)
        delete = QPushButton("Usuń zaznaczony")
        delete.setObjectName("danger")
        delete.clicked.connect(self._delete)
        top.addWidget(add)
        top.addWidget(delete)
        layout.addLayout(top)
        self._table = QTableWidget(0, 5)
        self._table.setHorizontalHeaderLabels(["Cel", "Rodzaj", "Okres (termin = „do”)", "Postęp", "Stan"])
        self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        self._table.setAlternatingRowColors(True)
        self._table.verticalHeader().setVisible(False)
        head = self._table.horizontalHeader()
        head.setSectionResizeMode(0, QHeaderView.Stretch)
        head.setSectionResizeMode(1, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(2, QHeaderView.ResizeToContents)
        head.setSectionResizeMode(3, QHeaderView.Interactive)
        self._table.setColumnWidth(3, 260)
        self._table.setMinimumHeight(170)
        head.setStretchLastSection(True)
        layout.addWidget(self._table)
        self._empty = QLabel("Brak celów — „+ Nowy cel” ustawia np. obrót miesięczny, marżę albo limit zaległości.")
        self._empty.setObjectName("subtitle")
        self._empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._empty)
        self.refresh()

    def _add(self) -> None:
        dlg = GoalDialog(self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.create_goal(**dlg.result_data)
        except GoalError as e:
            QMessageBox.warning(self, "Cel", str(e))
            return
        self.refresh()

    def _delete(self) -> None:
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            return
        goal = self._goals[rows[0].row()]
        if QMessageBox.question(self, "Usuwanie celu", f"Usunąć cel „{goal.title}”?") != QMessageBox.Yes:
            return
        self._svc.delete_goal(goal.id)
        self.refresh()

    def _bar(self, goal) -> QProgressBar:
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(max(0, min(100, goal.pct)))
        bar.setAlignment(Qt.AlignCenter)
        if goal.is_limit:
            bar.setFormat(f"{fmt_value(goal.goal_type, goal.value)} / limit {fmt_value(goal.goal_type, goal.target)}")
        else:
            bar.setFormat(f"{fmt_value(goal.goal_type, goal.value)} / {fmt_value(goal.goal_type, goal.target)}  ({goal.pct}%)")
        color = POS if goal.status == DONE else (NEG if goal.status == FAILED else (POS if goal.on_track else WARN))
        bar.setStyleSheet(f"QProgressBar::chunk {{ background-color: {color}; }}")
        return bar

    def _state(self, goal) -> tuple[str, str]:
        if goal.status == DONE:
            return ("✓ osiągnięty" if goal.days_left >= 0 or not goal.is_limit else "✓ w limicie"), POS
        if goal.status == FAILED:
            return "✗ nieosiągnięty", NEG
        left = f"{goal.days_left} dni" if goal.days_left > 0 else "dziś ostatni dzień"
        if goal.is_limit:
            return (f"w limicie, {left}", POS) if goal.on_track else (f"limit przekroczony, {left}", NEG)
        if goal.on_track:
            return f"w planie, zostało {left}", POS
        return f"za wolno (plan {goal.expected_pct}%), zostało {left}", WARN

    def refresh(self) -> None:
        self._goals = self._svc.list_goals()
        self._table.setRowCount(len(self._goals))
        for r, g in enumerate(self._goals):
            self._table.setItem(r, 0, QTableWidgetItem(g.title))
            self._table.setItem(r, 1, QTableWidgetItem(TYPE_LABELS[g.goal_type]))
            self._table.setItem(r, 2, QTableWidgetItem(f"{g.date_from} → {g.date_to}"))
            self._table.setCellWidget(r, 3, self._bar(g))
            text, color = self._state(g)
            item = QTableWidgetItem(text)
            item.setForeground(QColor(color))
            self._table.setItem(r, 4, item)
            if g.status == DONE and not g.is_limit and g.id not in self._notified:
                self._notified.add(g.id)
                if self._on_done and not self._first:
                    self._on_done(g)
            elif g.status == DONE:
                self._notified.add(g.id)
        self._first = False
        self._table.setVisible(bool(self._goals))
        self._empty.setVisible(not self._goals)
        done = sum(1 for g in self._goals if g.status == DONE)
        self._caption.setText(f"Cele finansowe ({done}/{len(self._goals)} osiągnięte)" if self._goals else "Cele finansowe")
