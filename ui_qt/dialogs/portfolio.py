from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import Qt, QUrl
from PySide6.QtGui import QColor
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QVBoxLayout,
    QWidget,
)
from ..formatters import fmt_currency, fmt_currency_signed, fmt_pct_signed, fmt_qty
from ._common import BaseDialog, _add_delete_shortcut, _item, _pnl_color, _save_cancel_buttons, _style_table, ask_number, ask_text, ask_yes_no


# ---------------------------------------------------------------------------
# Portfel
# ---------------------------------------------------------------------------


class AssetDialog(BaseDialog):
    """Nowe aktywo. Nowa klasa aktywow dodaje sie przyciskiem obok listy klas -
    bez wychodzenia z okna."""

    def __init__(self, portfolio_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self.setWindowTitle("Nowe aktywo")
        self.setMinimumWidth(460)
        self.result_data: dict | None = None

        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("np. Złoto, Obrazy, Akcje XYZ")

        self.class_combo = QComboBox()
        new_class_btn = QPushButton("+  Nowa klasa")
        new_class_btn.clicked.connect(self._new_class)
        class_row = QHBoxLayout()
        class_row.addWidget(self.class_combo, 1)
        class_row.addWidget(new_class_btn)

        self.qty_spin = QDoubleSpinBox()
        self.qty_spin.setRange(0.0001, 1_000_000)
        self.qty_spin.setDecimals(4)
        self.qty_spin.setValue(1)

        self.price_spin = QDoubleSpinBox()
        self.price_spin.setRange(0, 1_000_000)
        self.price_spin.setDecimals(2)
        self.price_spin.setSuffix(" zł")

        self.note_edit = QLineEdit()

        form = QFormLayout()
        form.addRow("Nazwa", self.name_edit)
        form.addRow("Klasa aktywów", class_row)
        form.addRow("Ilość", self.qty_spin)
        form.addRow("Cena zakupu (za jednostkę)", self.price_spin)
        form.addRow("Notatka", self.note_edit)

        layout = QVBoxLayout(self)
        layout.addLayout(form)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

        self._reload_classes()
        self.name_edit.setFocus()

    def _reload_classes(self, select_name: str | None = None) -> None:
        current = self.class_combo.currentData()
        self.class_combo.clear()
        for cls in self._svc.list_asset_classes():
            self.class_combo.addItem(cls.name, cls.id)
        idx = self.class_combo.findText(select_name) if select_name else self.class_combo.findData(current)
        if idx >= 0:
            self.class_combo.setCurrentIndex(idx)

    def _new_class(self) -> None:
        name, ok = ask_text(self, "Nowa klasa aktywów", "Nazwa klasy (np. Surowce, Sztuka):")
        name = name.strip()
        if not ok or not name:
            return
        try:
            self._svc.create_asset_class(name)
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.clear_error()
        self._reload_classes(select_name=name)

    def _save(self) -> None:
        name = self.name_edit.text().strip()
        class_id = self.class_combo.currentData()
        if not name:
            self.show_error("Podaj nazwę aktywa.", self.name_edit)
            return
        if class_id is None:
            self.show_error("Wybierz klasę aktywów albo dodaj nową.", self.class_combo)
            return
        data = {
            "name": name,
            "asset_class_id": class_id,
            "quantity": self.qty_spin.value(),
            "purchase_price": self.price_spin.value(),
            "note": self.note_edit.text().strip(),
        }
        try:
            self._svc.create_asset(**data)
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.result_data = data
        self.accept()


class PortfolioManageDialog(QDialog):
    """Lista aktywow z wyceną. Dodawanie - AssetDialog; dwuklik na wierszu
    (albo przycisk) aktualizuje wycene; Delete usuwa zaznaczone."""

    def __init__(self, portfolio_service, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self.setWindowTitle("Zarządzanie portfelem")
        self.setMinimumSize(820, 520)

        layout = QVBoxLayout(self)

        top = QHBoxLayout()
        title = QLabel("Twoje aktywa")
        title.setStyleSheet("font-weight:700;")
        top.addWidget(title)
        top.addStretch(1)
        new_btn = QPushButton("+  Nowe aktywo")
        new_btn.setObjectName("primary")
        new_btn.clicked.connect(self._add_asset)
        top.addWidget(new_btn)
        layout.addLayout(top)

        self._summary_label = QLabel()
        self._summary_label.setWordWrap(True)
        layout.addWidget(self._summary_label)

        self._assets_table = QTableWidget(0, 8)
        self._assets_table.setHorizontalHeaderLabels(
            ["Nazwa", "Klasa", "Ilość", "Cena zakupu", "Wycena", "Wartość", "Zysk", "Zysk %"]
        )
        _style_table(self._assets_table, stretch_col=0)
        self._assets_table.itemSelectionChanged.connect(self._update_buttons)
        self._assets_table.doubleClicked.connect(lambda _idx: self._update_selected_price())
        _add_delete_shortcut(self._assets_table, self._delete_selected_asset)
        layout.addWidget(self._assets_table, 1)

        self._empty_label = QLabel("Portfel jest pusty — dodaj pierwsze aktywo przyciskiem powyżej.")
        self._empty_label.setObjectName("subtitle")
        self._empty_label.setAlignment(Qt.AlignCenter)
        layout.addWidget(self._empty_label)

        hint = QLabel("Dwuklik na aktywie = aktualizacja wyceny.")
        hint.setObjectName("subtitle")
        layout.addWidget(hint)

        btn_row = QHBoxLayout()
        self._price_btn = QPushButton("Aktualizuj wycenę…")
        self._price_btn.clicked.connect(self._update_selected_price)
        btn_row.addWidget(self._price_btn)
        self._del_btn = QPushButton("Usuń zaznaczone")
        self._del_btn.clicked.connect(self._delete_selected_asset)
        btn_row.addWidget(self._del_btn)
        btn_row.addStretch(1)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.accept)
        btn_row.addWidget(close_btn)
        layout.addLayout(btn_row)

        self.refresh()

    def _add_asset(self) -> None:
        if AssetDialog(self._svc, self).exec() == QDialog.Accepted:
            self.refresh()

    def _update_buttons(self) -> None:
        has_selection = bool(self._assets_table.selectedItems())
        self._price_btn.setEnabled(has_selection)
        self._del_btn.setEnabled(has_selection)

    def _selected_asset_id(self):
        items = self._assets_table.selectedItems()
        if not items:
            return None
        return self._assets_table.item(items[0].row(), 0).data(Qt.UserRole)

    def _update_selected_price(self) -> None:
        asset_id = self._selected_asset_id()
        if asset_id is None:
            return
        current = next((a.current_price for a in self._svc.list_assets() if a.id == asset_id), 0.0)
        value, ok = ask_number(
            self, "Aktualizacja wyceny", "Nowa cena za jednostkę (zł):",
            value=current, minimum=0, maximum=10_000_000, decimals=2,
        )
        if not ok:
            return
        try:
            self._svc.update_current_price(asset_id, value)
        except ValueError as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return
        self.refresh()

    def _delete_selected_asset(self) -> None:
        asset_id = self._selected_asset_id()
        if asset_id is None:
            return
        if ask_yes_no(self, "Potwierdź", "Usunąć zaznaczone aktywo?") != QMessageBox.Yes:
            return
        self._svc.delete_asset(asset_id)
        self.refresh()

    def refresh(self) -> None:
        assets = self._svc.list_assets()
        self._assets_table.setRowCount(len(assets))
        for row, asset in enumerate(assets):
            name_item = _item(asset.name)
            name_item.setData(Qt.UserRole, asset.id)
            color = _pnl_color(asset.profit)
            cells = [
                name_item,
                _item(asset.asset_class_name),
                _item(fmt_qty(asset.quantity, 4), right=True),
                _item(fmt_currency(asset.purchase_price), right=True),
                _item(fmt_currency(asset.current_price), right=True),
                _item(fmt_currency(asset.current_value), right=True),
                _item(fmt_currency_signed(asset.profit), color, right=True),
                _item(fmt_pct_signed(asset.profit_pct), color, right=True),
            ]
            for col, cell in enumerate(cells):
                self._assets_table.setItem(row, col, cell)
        self._empty_label.setVisible(not assets)

        summary = self._svc.portfolio_summary()
        lines = [
            f"<b>Wartość portfela: {fmt_currency(summary['total_value'])}</b>  "
            f"(koszt: {fmt_currency(summary['total_cost'])}, "
            f"zysk: {fmt_currency_signed(summary['total_profit'])})"
        ]
        for class_name, bucket in sorted(summary["by_class"].items(), key=lambda kv: -kv[1]["value"]):
            lines.append(
                f"&nbsp;&nbsp;• {class_name}: {fmt_currency(bucket['value'])} "
                f"({bucket['share_pct']:.1f}%, zysk {fmt_currency_signed(bucket['profit'])})"
            )
        self._summary_label.setText("<br>".join(lines) if summary["by_class"] else "")
        self._update_buttons()


class PortfolioTab(QWidget):
    """Karty KPI + widok Analityka (QML) jako glowna zawartosc - to jest to,
    co appka juz umiala pokazac najciekawiej, wiec staje sie domyslnym
    widokiem zamiast bycia "druga strona" za przeciskiem. Dodawanie/edycja/
    usuwanie zyje wylacznie w PortfolioManageDialog."""

    def __init__(self, portfolio_service, parent: QWidget | None = None, theme=None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self._theme = theme
        self._profit_negative = False

        layout = QVBoxLayout(self)
        layout.setSpacing(10)

        # --- Karty KPI ---
        kpi_row = QHBoxLayout()
        kpi_colors = self._kpi_colors()
        self._value_card, self._value_value = self._make_kpi_card("Wartość portfela", kpi_colors[0])
        kpi_row.addWidget(self._value_card)
        self._cost_card, self._cost_value = self._make_kpi_card("Koszt nabycia", kpi_colors[1])
        kpi_row.addWidget(self._cost_card)
        self._profit_card, self._profit_value = self._make_kpi_card("Zysk / strata", kpi_colors[2])
        kpi_row.addWidget(self._profit_card)
        layout.addLayout(kpi_row)

        # --- Przycisk zarzadzania ---
        manage_row = QHBoxLayout()
        manage_row.addStretch(1)
        manage_btn = QPushButton("Zarządzaj aktywami…")
        manage_btn.clicked.connect(self._open_manage_window)
        manage_row.addWidget(manage_btn)
        add_btn = QPushButton("+  Nowe aktywo")
        add_btn.setObjectName("primary")
        add_btn.clicked.connect(self._add_asset)
        manage_row.addWidget(add_btn)
        layout.addLayout(manage_row)

        # --- Analityka (QML) - glowna zawartosc karty ---
        from PySide6.QtQuickWidgets import QQuickWidget
        from ..portfolio_analytics_bridge import PortfolioAnalyticsBridge

        self._analytics_bridge = PortfolioAnalyticsBridge(self._svc)

        self._analytics_view = QQuickWidget()
        self._analytics_view.setResizeMode(QQuickWidget.SizeRootObjectToView)
        self._apply_qml_theme_context(theme)
        self._analytics_view.rootContext().setContextProperty("bridge", self._analytics_bridge)
        qml_path = Path(__file__).parent.parent / "qml" / "PortfolioAnalytics.qml"
        self._analytics_view.setSource(QUrl.fromLocalFile(str(qml_path)))
        if self._analytics_view.status() == QQuickWidget.Error:
            for error in self._analytics_view.errors():
                print(f"[portfolio-qml] {error.toString()}")

        layout.addWidget(self._analytics_view, 1)

        self.refresh()

    def _make_kpi_card(self, title: str, color: str) -> tuple[QFrame, QLabel]:
        card = QFrame()
        card.setObjectName("kpiCard")
        card.setMinimumHeight(84)
        card.setStyleSheet(
            f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}"
        )
        card_layout = QVBoxLayout(card)
        title_label = QLabel(title.upper())
        title_label.setStyleSheet("color: rgba(255,255,255,0.85); font-size: 11px; font-weight: 600; letter-spacing: 0.5px;")
        card_layout.addWidget(title_label)
        value_label = QLabel("—")
        value_font = value_label.font()
        value_font.setPointSize(value_font.pointSize() + 9)
        value_font.setBold(True)
        value_label.setFont(value_font)
        value_label.setStyleSheet("color: white; font-size: 24px; font-weight: 700;")
        card_layout.addWidget(value_label)
        return card, value_label

    def _kpi_colors(self) -> list[str]:
        palette = getattr(self._theme, "stat_palette", None) if self._theme else None
        if palette:
            return [palette[i % len(palette)] for i in range(3)]
        return ["#4f46e5", "#16a34a", "#d97706"]

    def _open_manage_window(self) -> None:
        dlg = PortfolioManageDialog(self._svc, self)
        dlg.exec()
        self.refresh()

    def _add_asset(self) -> None:
        if AssetDialog(self._svc, self).exec() == QDialog.Accepted:
            self.refresh()

    def _restyle_cards(self) -> None:
        colors = self._kpi_colors()
        if self._profit_negative:
            colors[2] = "#dc2626"  # strata = czerwony kafelek
        for card, color in zip((self._value_card, self._cost_card, self._profit_card), colors):
            card.setStyleSheet(f"QFrame#kpiCard {{ background-color: {color}; border-radius: 10px; }}")

    def apply_theme(self, theme) -> None:
        self._theme = theme
        self._apply_qml_theme_context(theme)
        self._restyle_cards()

    def _apply_qml_theme_context(self, theme) -> None:
        """Wystawia kolory motywu jako context properties dla QML - ten sam
        motyw co reszta appki (patrz theme.py), QML nie ma wlasnej palety."""
        ctx = self._analytics_view.rootContext() if hasattr(self, "_analytics_view") else None
        if ctx is None:
            return
        if theme:
            ctx.setContextProperty("themeBackground", QColor(theme.background))
            ctx.setContextProperty("themePanel", QColor(theme.panel_background))
            ctx.setContextProperty("themeText", QColor(theme.text))
            ctx.setContextProperty("themeMuted", QColor(theme.muted_text))
            ctx.setContextProperty("themeBorder", QColor(theme.border))
            ctx.setContextProperty("themeDanger", QColor(theme.danger))
            ctx.setContextProperty("themeAccent", QColor(theme.accent))
            ctx.setContextProperty("themePalette", [QColor(c) for c in (theme.stat_palette or [])])
        else:
            for name, fallback in (
                ("themeBackground", "#1c1c1e"), ("themePanel", "#2c2c2e"),
                ("themeText", "#e5e5ea"), ("themeMuted", "#8e8e93"),
                ("themeBorder", "#48484a"), ("themeDanger", "#ff453a"),
                ("themeAccent", "#0a84ff"),
            ):
                ctx.setContextProperty(name, QColor(fallback))
            ctx.setContextProperty("themePalette", [QColor(c) for c in (
                "#0a84ff", "#30d158", "#ffd60a", "#ff9f0a", "#ff375f", "#bf5af2")])

    def refresh(self) -> None:
        summary = self._svc.portfolio_summary()
        self._value_value.setText(fmt_currency(summary["total_value"]))
        self._cost_value.setText(fmt_currency(summary["total_cost"]))
        self._profit_value.setText(fmt_currency_signed(summary["total_profit"]))
        self._profit_negative = summary["total_profit"] < 0
        self._restyle_cards()
        self._analytics_bridge.refresh()
