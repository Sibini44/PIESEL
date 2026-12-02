from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import Qt, QSize
from PySide6.QtGui import QColor, QIcon, QPixmap
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QHeaderView,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)
from ..formatters import fmt_qty
from ..searchable_combo import SearchableItemCombo
from ._common import BaseDialog, _save_cancel_buttons
import logging

_log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dziennik questow - prosty widget bez grafiki (portrety mentora/dialogi
# doda sie w kolejnym etapie). Pokazuje aktywne i zakonczone questy oraz
# pozwala dodac nowy quest recznie (do testow, zanim dojda auto-generowane).
# ---------------------------------------------------------------------------

class QuestDialog(BaseDialog):
    """Nowy quest (tytul, typ, produkt, ilosc docelowa, nagroda XP, obrazek)."""

    ICON_SIZE = 40

    def __init__(self, products, theme=None, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        from mini_erp.quest_service import QuestType
        self.setWindowTitle("Nowy quest")
        self.setMinimumWidth(420)
        self.result_data: dict[str, object] | None = None
        self._icon_path: str | None = None
        self._theme = theme

        self._title_edit = QLineEdit()
        self._type_combo = QComboBox()
        self._type_combo.addItem("Sprzedaj", QuestType.SELL)
        self._type_combo.addItem("Wyprodukuj", QuestType.PRODUCE)
        self._product_combo = SearchableItemCombo()
        self._product_combo.set_items(products, label_fn=lambda p: p.name, code_fn=lambda p: p.sku)
        self._qty_spin = QDoubleSpinBox()
        self._qty_spin.setRange(0.001, 1_000_000)
        self._qty_spin.setDecimals(3)
        self._qty_spin.setValue(10)
        self._xp_spin = QDoubleSpinBox()
        self._xp_spin.setRange(0, 100_000)
        self._xp_spin.setDecimals(0)
        self._xp_spin.setValue(50)

        icon_row = QHBoxLayout()
        self._icon_preview = QLabel("brak")
        self._icon_preview.setFixedSize(self.ICON_SIZE, self.ICON_SIZE)
        self._icon_preview.setAlignment(Qt.AlignCenter)
        self._icon_preview.setStyleSheet(QuestTab.icon_preview_style(theme))
        icon_row.addWidget(self._icon_preview)
        pick = QPushButton("Wybierz obrazek…")
        pick.clicked.connect(self._pick_icon)
        icon_row.addWidget(pick)
        clear = QPushButton("Usuń")
        clear.clicked.connect(self._clear_icon)
        icon_row.addWidget(clear)
        icon_row.addStretch(1)

        form = QFormLayout()
        form.addRow("Tytuł", self._title_edit)
        form.addRow("Typ", self._type_combo)
        form.addRow("Produkt", self._product_combo)
        form.addRow("Ilość docelowa", self._qty_spin)
        form.addRow("Nagroda XP", self._xp_spin)
        form.addRow("Obrazek", icon_row)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))
        self._title_edit.setFocus()

    def _pick_icon(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Wybierz obrazek questa", "", "Obrazy (*.png *.jpg *.jpeg *.bmp *.webp)")
        if path:
            self._icon_path = path
            self._icon_preview.setPixmap(QPixmap(path).scaled(
                self.ICON_SIZE, self.ICON_SIZE, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation))
            self._icon_preview.setText("")

    def _clear_icon(self) -> None:
        self._icon_path = None
        self._icon_preview.clear()
        self._icon_preview.setText("brak")

    def _save(self) -> None:
        title = self._title_edit.text().strip()
        product = self._product_combo.selected_object()
        if not title:
            self.show_error("Podaj tytuł questa.", self._title_edit)
            return
        if product is None:
            self.show_error("Wybierz produkt.", self._product_combo)
            return
        self.result_data = {
            "title": title,
            "quest_type": self._type_combo.currentData(),
            "target_product_id": product.id,
            "target_qty": self._qty_spin.value(),
            "reward_xp": int(self._xp_spin.value()),
            "icon_path": self._icon_path,
        }
        self.accept()


class QuestTab(QWidget):
    """Zakladka questow: pasek z przyciskiem „+ Nowy quest”, aktywne questy z paskami
    postepu i zakonczone. Formularz nowego questa jest w osobnym oknie (QuestDialog).

    products_getter: opcjonalne callable() -> lista produktow, odswiezana przy kazdym
    refresh() - dzieki temu nowo dodane produkty od razu da sie wybrac w nowym queście."""

    ICON_SIZE = 40

    def __init__(self, quest_service, products, parent: QWidget | None = None, theme=None,
                 products_getter=None, goals_panel=None) -> None:
        super().__init__(parent)
        self._svc = quest_service
        self._goals_panel = goals_panel
        self._products_getter = products_getter
        self._theme = theme
        self._set_products(products)

        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(8)

        top = QHBoxLayout()
        add_btn = QPushButton("+  Nowy quest")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add_quest)
        top.addWidget(add_btn)
        refresh_btn = QPushButton("Odśwież")
        refresh_btn.clicked.connect(self.refresh)
        top.addWidget(refresh_btn)
        top.addStretch(1)
        self._summary = QLabel("")
        self._summary.setStyleSheet("font-weight:600;")
        top.addWidget(self._summary)
        layout.addLayout(top)
        if goals_panel is not None:
            layout.addWidget(goals_panel)

        self._active_caption = QLabel("Aktywne")
        self._active_caption.setStyleSheet("font-weight:600;")
        layout.addWidget(self._active_caption)
        self._active_table = self._make_table(["", "Tytuł", "Typ", "Produkt", "Postęp", "Nagroda XP"])
        self._active_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self._active_table.horizontalHeader().setSectionResizeMode(4, QHeaderView.Interactive)
        self._active_table.setColumnWidth(4, 220)
        layout.addWidget(self._active_table, 3)
        self._active_empty = QLabel("Brak aktywnych questów — dodaj pierwszy przyciskiem „+ Nowy quest”.")
        self._active_empty.setObjectName("subtitle")
        self._active_empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._active_empty)

        self._done_caption = QLabel("Zakończone")
        self._done_caption.setStyleSheet("font-weight:600;")
        layout.addWidget(self._done_caption)
        self._done_table = self._make_table(["", "Tytuł", "Typ", "Produkt", "Nagroda XP"])
        self._done_table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        layout.addWidget(self._done_table, 2)
        self._done_empty = QLabel("Ukończone questy pojawią się tutaj.")
        self._done_empty.setObjectName("subtitle")
        self._done_empty.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._done_empty)

        self.refresh()

    # ------------------------------------------------------------------

    def _make_table(self, headers: list[str]) -> QTableWidget:
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.NoSelection)
        table.setAlternatingRowColors(True)
        table.verticalHeader().setVisible(False)
        table.setIconSize(QSize(self.ICON_SIZE, self.ICON_SIZE))
        table.setColumnWidth(0, self.ICON_SIZE + 12)
        table.verticalHeader().setDefaultSectionSize(self.ICON_SIZE + 8)
        header = table.horizontalHeader()
        header.setStretchLastSection(True)
        header.setSectionResizeMode(0, QHeaderView.Fixed)
        return table

    def _set_products(self, products) -> None:
        self._products = list(products)
        self._products_by_id = {p.id: p for p in self._products}

    @staticmethod
    def icon_preview_style(theme=None) -> str:
        if theme:
            bg = QColor(theme.panel_background)
            return f"background-color: rgba({bg.red()},{bg.green()},{bg.blue()},0.15); border-radius: 6px;"
        return "background-color: rgba(255,255,255,0.06); border-radius: 6px;"

    def apply_theme(self, theme) -> None:
        """Wolane z main_window._apply_theme_now() przy zmianie motywu na zywo."""
        self._theme = theme

    def _quest_type_label(self, quest_type) -> str:
        from mini_erp.quest_service import QuestType
        return "Sprzedaj" if quest_type == QuestType.SELL else "Wyprodukuj"

    def _product_name(self, product_id: int) -> str:
        item = self._products_by_id.get(product_id)
        return item.name if item else f"#{product_id}"

    def _add_quest(self) -> None:
        if not self._products:
            QMessageBox.information(self, "Brak produktów", "Dodaj najpierw produkt gotowy w Magazynie.")
            return
        dlg = QuestDialog(self._products, self._theme, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        self._svc.create_quest(**dlg.result_data)
        self.refresh()

    def _icon_item(self, icon_path: str | None) -> QTableWidgetItem:
        item = QTableWidgetItem()
        if icon_path and Path(icon_path).exists():
            item.setIcon(QIcon(QPixmap(icon_path)))
        return item

    def _progress_bar(self, quest) -> QProgressBar:
        bar = QProgressBar()
        bar.setRange(0, 100)
        bar.setValue(max(0, min(100, int(quest.progress_pct))))
        bar.setFormat(f"{fmt_qty(quest.progress_qty)} / {fmt_qty(quest.target_qty)}  ({quest.progress_pct}%)")
        bar.setAlignment(Qt.AlignCenter)
        return bar

    def refresh(self) -> None:
        if self._products_getter is not None:
            try:
                self._set_products(self._products_getter())
            except Exception:   # zostaja produkty z poprzedniego odswiezenia
                _log.warning("Zignorowany blad", exc_info=True)

        active = self._svc.list_active()
        self._active_table.setRowCount(len(active))
        for row, quest in enumerate(active):
            self._active_table.setItem(row, 0, self._icon_item(quest.icon_path))
            self._active_table.setItem(row, 1, QTableWidgetItem(quest.title))
            self._active_table.setItem(row, 2, QTableWidgetItem(self._quest_type_label(quest.quest_type)))
            self._active_table.setItem(row, 3, QTableWidgetItem(self._product_name(quest.target_product_id)))
            self._active_table.setCellWidget(row, 4, self._progress_bar(quest))
            self._active_table.setItem(row, 5, QTableWidgetItem(str(quest.reward_xp)))

        done = self._svc.list_completed()
        self._done_table.setRowCount(len(done))
        for row, quest in enumerate(done):
            self._done_table.setItem(row, 0, self._icon_item(quest.icon_path))
            self._done_table.setItem(row, 1, QTableWidgetItem(quest.title))
            self._done_table.setItem(row, 2, QTableWidgetItem(self._quest_type_label(quest.quest_type)))
            self._done_table.setItem(row, 3, QTableWidgetItem(self._product_name(quest.target_product_id)))
            self._done_table.setItem(row, 4, QTableWidgetItem(str(quest.reward_xp)))

        self._active_table.setVisible(bool(active))
        self._active_empty.setVisible(not active)
        self._done_table.setVisible(bool(done))
        self._done_empty.setVisible(not done)
        self._active_caption.setText(f"Aktywne ({len(active)})")
        self._done_caption.setText(f"Zakończone ({len(done)})")
        xp = sum(q.reward_xp for q in done)
        self._summary.setText(f"Zdobyte XP z questów: {xp}" if done else "")
        if self._goals_panel is not None:
            self._goals_panel.refresh()
