"""Zakladka Zdrowie bazy: wyniki kontroli spojnosci danych z podpowiedzia, co zrobic."""
from __future__ import annotations

from typing import Callable

from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QGuiApplication
from PySide6.QtWidgets import (
    QAbstractItemView, QHBoxLayout, QHeaderView, QLabel, QPlainTextEdit, QPushButton, QSplitter, QTableWidget,
    QTableWidgetItem, QVBoxLayout, QWidget,
)

from mini_erp.health_service import ERROR, INFO, WARN, HealthService, Issue

COLORS = {ERROR: "#dc2626", WARN: "#d97706", INFO: "#2563eb"}


class HealthTab(QWidget):
    def __init__(self, service: HealthService | None = None, on_open: Callable[[str], None] | None = None,
                 on_notify: Callable[[str], None] | None = None, parent=None) -> None:
        super().__init__(parent)
        self._svc = service or HealthService()
        self._open = on_open or (lambda _k: None)
        self._notify = on_notify or (lambda _t: None)
        self._issues: list[Issue] = []

        self._summary = QLabel(""); self._summary.setStyleSheet("font-size:15px;font-weight:600;")
        self._table = QTableWidget(0, 4); self._table.setHorizontalHeaderLabels(["Ważność", "Kontrola", "Liczba", "Co zrobić"])
        self._table.verticalHeader().hide(); self._table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self._table.setSelectionBehavior(QAbstractItemView.SelectRows); self._table.setSelectionMode(QAbstractItemView.SingleSelection)
        h = self._table.horizontalHeader(); h.setSectionResizeMode(QHeaderView.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.Stretch); h.setSectionResizeMode(3, QHeaderView.Stretch)
        self._table.itemSelectionChanged.connect(self._show_details)
        from ui_qt.empty_state import attach
        from ui_qt import table_toolkit
        table_toolkit.attach(self, self._table)
        self._empty = attach(self._table, lambda: ("Nic nie znaleziono", "Kontrole nie wykryły problemów w danych.", None, None))
        self._table.doubleClicked.connect(lambda *_: self._open_module())
        self._details = QPlainTextEdit(); self._details.setReadOnly(True)

        self._b_run = QPushButton("Sprawdź ponownie"); self._b_run.setObjectName("primary"); self._b_run.clicked.connect(self.refresh)
        self._b_open = QPushButton("Otwórz moduł"); self._b_open.clicked.connect(self._open_module)
        self._b_copy = QPushButton("Kopiuj raport"); self._b_copy.clicked.connect(self._copy)
        bar = QHBoxLayout(); bar.setSpacing(8)
        for b in (self._b_run, self._b_open, self._b_copy):
            bar.addWidget(b)
        bar.addStretch(1)
        info = QLabel("Kontrole tylko czytają dane — niczego nie zmieniają. Zaznacz wiersz, by zobaczyć wszystkie pozycje, "
                      "a dwukrotne kliknięcie otwiera właściwy moduł. Przed poprawianiem większych błędów zrób kopię zapasową.")
        info.setObjectName("subtitle"); info.setWordWrap(True)
        sp = QSplitter(Qt.Vertical); sp.addWidget(self._table); sp.addWidget(self._details); sp.setStretchFactor(0, 3); sp.setStretchFactor(1, 2)
        root = QVBoxLayout(self); root.setContentsMargins(6, 6, 6, 6); root.setSpacing(6)
        root.addWidget(self._summary); root.addLayout(bar); root.addWidget(sp, 1); root.addWidget(info)
        self._update_buttons()

    def refresh(self, *_a) -> None:
        self._issues = self._svc.run()
        self._svc.invalidate()
        self._table.setRowCount(len(self._issues))
        for r, i in enumerate(self._issues):
            for c, t in enumerate((i.severity, i.title, str(i.count), i.advice)):
                it = QTableWidgetItem(t)
                if c == 0:
                    it.setForeground(QColor(COLORS[i.severity])); f = it.font(); f.setBold(True); it.setFont(f)
                if c == 2:
                    it.setTextAlignment(int(Qt.AlignRight | Qt.AlignVCenter))
                self._table.setItem(r, c, it)
        err = sum(1 for i in self._issues if i.severity == ERROR)
        warn = sum(1 for i in self._issues if i.severity == WARN)
        info = sum(1 for i in self._issues if i.severity == INFO)
        if not self._issues:
            self._summary.setText("Wszystko w porządku — kontrole nie znalazły problemów."); self._summary.setStyleSheet("font-size:15px;font-weight:600;color:#16a34a;")
        else:
            color = COLORS[ERROR] if err else COLORS[WARN] if warn else COLORS[INFO]
            self._summary.setText(f"Znaleziono: błędy {err}, ostrzeżenia {warn}, informacje {info}")
            self._summary.setStyleSheet(f"font-size:15px;font-weight:600;color:{color};")
        if self._issues:
            self._table.selectRow(0)
        self._show_details(); self._update_buttons()

    def _current(self) -> Issue | None:
        r = self._table.currentRow()
        return self._issues[r] if 0 <= r < len(self._issues) else None

    def _show_details(self) -> None:
        i = self._current()
        self._details.setPlainText("" if i is None else f"{i.title} ({i.count})\n{i.advice}\n\n" + "\n".join("• " + r for r in i.rows))
        self._update_buttons()

    def _update_buttons(self) -> None:
        self._b_open.setEnabled(self._current() is not None)
        self._b_copy.setEnabled(bool(self._issues))

    def _open_module(self) -> None:
        i = self._current()
        if i:
            self._open(i.tab)

    def _copy(self) -> None:
        text = "\n\n".join(f"[{i.severity.upper()}] {i.title} ({i.count})\n{i.advice}\n" + "\n".join("  - " + r for r in i.rows) for i in self._issues)
        QGuiApplication.clipboard().setText(text)
        self._notify("Skopiowano raport kontroli")
