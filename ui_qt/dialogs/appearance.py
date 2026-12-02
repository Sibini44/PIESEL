from __future__ import annotations

from typing import Callable
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QIcon, QPixmap, QPainter
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QDialog,
    QFormLayout,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QVBoxLayout,
    QWidget,
)
from ..theme import DEFAULT_VIVID_PALETTE, Theme, ThemeManager
from ._common import CollapsibleSection, ask_yes_no


# ---------------------------------------------------------------------------
# Panel administracyjny motywow
# ---------------------------------------------------------------------------
# Panel motywów — pogrupowane kolory, live preview, miniaturka
# ---------------------------------------------------------------------------

# Pola kolorów pogrupowane tematycznie
COLOR_GROUPS: list[tuple[str, list[tuple[str, str]]]] = [
    ("Tło", [
        ("background",       "Tło okna"),
        ("panel_background", "Tło paneli i tabel"),
        ("header_background","Tło nagłówków kolumn"),
    ]),
    ("Tekst", [
        ("text",        "Tekst główny"),
        ("muted_text",  "Tekst pomocniczy / wyszarzony"),
    ]),
    ("Akcent (przyciski główne)", [
        ("accent",       "Kolor akcentu"),
        ("accent_hover", "Akcent po najechaniu"),
        ("accent_text",  "Tekst na przycisku akcentu"),
    ]),
    ("Inne elementy", [
        ("border",        "Obramowania"),
        ("danger",        "Przycisk usuń / alert"),
        ("danger_hover",  "Przycisk usuń po najechaniu"),
    ]),
]
# Płaska lista do łatwego dostępu
COLOR_FIELDS: list[tuple[str, str]] = [
    (f, l) for _, fields in COLOR_GROUPS for f, l in fields
]


class ColorSwatchButton(QPushButton):
    """Kwadratowy przycisk pokazujący kolor — po kliknięciu otwiera QColorDialog."""
    color_changed = None  # sygnał ustawiany przez ThemeAdminDialog

    def __init__(self, color: str, parent=None) -> None:
        super().__init__(parent)
        self.color = color
        self.setFixedSize(52, 28)
        self.setCursor(Qt.PointingHandCursor)
        self._refresh()

    def _refresh(self) -> None:
        lum = QColor(self.color).lightness()
        border = "#555" if lum > 128 else "#aaa"
        self.setStyleSheet(
            f"background:{self.color};border:2px solid {border};border-radius:4px;"
        )

    def set_color(self, color: str) -> None:
        self.color = color
        self._refresh()
        if callable(self.color_changed):
            self.color_changed()


class _MiniPreview(QFrame):
    """Miniaturka podglądu motywu — pokazuje przykładowe kolory bez odpalania całego QSS."""
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(200, 80)
        self._colors: dict = {}

    def set_colors(self, colors: dict) -> None:
        self._colors = colors
        self.update()

    def paintEvent(self, event):
        from PySide6.QtGui import QPainter, QColor, QBrush, QPen, QFont
        p = QPainter(self)
        c = self._colors
        if not c:
            return
        p.fillRect(self.rect(), QColor(c.get("background","#fff")))
        # Panel
        p.fillRect(4, 4, 192, 52, QColor(c.get("panel_background","#fff")))
        # Nagłówek
        p.fillRect(4, 4, 192, 16, QColor(c.get("header_background","#eee")))
        # Tekst
        p.setPen(QColor(c.get("text","#000")))
        f = QFont(); f.setPixelSize(9); p.setFont(f)
        p.drawText(8, 15, "Nagłówek")
        p.setPen(QColor(c.get("muted_text","#888")))
        p.drawText(8, 30, "Tekst pomocniczy")
        # Przycisk akcentu
        p.fillRect(8, 38, 56, 14, QColor(c.get("accent","#4f46e5")))
        p.setPen(QColor(c.get("accent_text","#fff")))
        p.drawText(12, 49, "Zapisz")
        # Przycisk danger
        p.fillRect(70, 38, 44, 14, QColor(c.get("danger","#dc2626")))
        p.setPen(QColor(c.get("accent_text","#fff")))
        p.drawText(74, 49, "Usuń")
        # Border
        p.setPen(QPen(QColor(c.get("border","#ccc")), 1))
        p.drawRect(3, 3, 193, 53)
        p.end()


class ThemeAdminDialog(QDialog):
    """Panel ustawień wyglądu — lista motywów po lewej, edytor po prawej.

    Funkcje:
    • Kliknięcie na liście → natychmiastowy podgląd na żywo w aplikacji
    • Zmiana koloru → live miniaturka + opcjonalny auto-podgląd
    • Zastosuj — aktywuje zaznaczony motyw z listy (bez edycji)
    • Zapisz jako nowy — zapisuje bieżące kolory jako własny motyw
    • Usuń — tylko własne motywy (wbudowane chronione)
    """

    def __init__(self, theme_manager: ThemeManager,
                 apply_callback: Callable[[Theme], None],
                 parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Ustawienia wyglądu")
        self.setMinimumSize(640, 420)
        self.resize(720, 460)
        self.theme_manager   = theme_manager
        self._apply_callback = apply_callback
        self._original_name  = theme_manager.active_theme_name
        self._swatches: dict[str, ColorSwatchButton] = {}
        self._unsaved_applied = False
        self._live_preview = True
        self._current_stat_palette: list[str] = list(DEFAULT_VIVID_PALETTE)
        self._build_ui()
        self._reload_list()

    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        root = QHBoxLayout(self)
        root.setSpacing(12)

        # --- LEWA: lista motywów ---
        left = QVBoxLayout()
        left.setSpacing(4)
        lbl = QLabel("Motywy")
        lbl.setStyleSheet("font-weight:700;")
        left.addWidget(lbl)

        self.theme_list = QListWidget()
        self.theme_list.setMinimumWidth(190)
        self.theme_list.currentItemChanged.connect(self._on_theme_selected)
        left.addWidget(self.theme_list)

        apply_btn = QPushButton("✓  Użyj tego motywu")
        apply_btn.setObjectName("primary")
        apply_btn.clicked.connect(self._activate)
        left.addWidget(apply_btn)

        del_btn = QPushButton("✕  Usuń własny motyw")
        del_btn.setObjectName("danger")
        del_btn.clicked.connect(self._delete)
        left.addWidget(del_btn)

        root.addLayout(left, 0)

        # --- PRAWA: edytor ---
        right = QVBoxLayout()
        right.setSpacing(8)

        # Nazwa + miniaturka
        name_row = QHBoxLayout()
        name_row.addWidget(QLabel("Nazwa:"))
        self.name_edit = QLineEdit()
        self.name_edit.setPlaceholderText("Nazwa własnego motywu…")
        name_row.addWidget(self.name_edit, 1)
        right.addLayout(name_row)

        # Miniaturka podglądu
        preview_row = QHBoxLayout()
        self._mini = _MiniPreview()
        preview_row.addWidget(self._mini)

        preview_col = QVBoxLayout()
        self._live_chk = QCheckBox("Live podgląd przy zmianie koloru")
        self._live_chk.setChecked(True)
        self._live_chk.toggled.connect(lambda v: setattr(self, '_live_preview', v))
        preview_col.addWidget(self._live_chk)
        preview_col.addStretch(1)
        preview_row.addLayout(preview_col)
        preview_row.addStretch(1)
        right.addLayout(preview_row)

        # Scroll z pogrupowanymi kolorami
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        colors_container = QWidget()
        colors_layout = QVBoxLayout(colors_container)
        colors_layout.setSpacing(8)

        for group_name, fields in COLOR_GROUPS:
            grp = QGroupBox(group_name)
            grp_form = QFormLayout(grp)
            grp_form.setHorizontalSpacing(12)
            for field_name, label in fields:
                swatch = ColorSwatchButton("#ffffff")
                swatch.color_changed = self._on_color_changed
                swatch.clicked.connect(lambda _=False, f=field_name: self._pick_color(f))
                self._swatches[field_name] = swatch
                grp_form.addRow(label, swatch)
            colors_layout.addWidget(grp)

        # Kafelki statystyk
        grp_stats = QGroupBox("Kafelki statystyk")
        stats_lay = QVBoxLayout(grp_stats)
        self.uniform_stats_chk = QCheckBox("Jednolity kolor (jeden kolor dla wszystkich)")
        self.uniform_stats_chk.toggled.connect(self._on_color_changed)
        stats_lay.addWidget(self.uniform_stats_chk)
        colors_layout.addWidget(grp_stats)

        scroll.setWidget(colors_container)
        scroll.setMinimumHeight(300)
        # Edycja kolorow jest zwinieta - wiekszosc osob wybiera gotowy motyw z listy.
        right.addWidget(CollapsibleSection("Edytuj kolory…", scroll, expanded=False))
        right.addStretch(1)

        # Przyciski zapisu
        save_row = QHBoxLayout()
        save_btn = QPushButton("💾  Zapisz jako nowy motyw")
        save_btn.setObjectName("primary")
        save_btn.clicked.connect(self._save)
        close_btn = QPushButton("Zamknij")
        close_btn.clicked.connect(self.reject)
        self._status_label = QLabel("")
        self._status_label.setObjectName("subtitle")
        save_row.addWidget(save_btn)
        save_row.addWidget(self._status_label, 1)
        save_row.addWidget(close_btn)
        right.addLayout(save_row)

        root.addLayout(right, 1)

    # ------------------------------------------------------------------
    @staticmethod
    def _accent_icon(color: str) -> QIcon:
        pm = QPixmap(14, 14)
        pm.fill(Qt.transparent)
        painter = QPainter(pm)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setBrush(QColor(color))
        painter.setPen(Qt.NoPen)
        painter.drawEllipse(0, 0, 14, 14)
        painter.end()
        return QIcon(pm)

    def _reload_list(self, select_name: str | None = None) -> None:
        self.theme_list.blockSignals(True)
        self.theme_list.clear()
        target = select_name or self.theme_manager.active_theme_name
        for theme in self.theme_manager.all_themes():
            item = QListWidgetItem(theme.name if theme.built_in else f"{theme.name}  (własny)")
            item.setIcon(self._accent_icon(theme.accent))
            item.setData(Qt.UserRole, theme.name)
            self.theme_list.addItem(item)
            if theme.name == target:
                self.theme_list.setCurrentItem(item)
        self.theme_list.blockSignals(False)
        cur = self.theme_list.currentItem()
        if cur:
            self._load_into_form(self.theme_manager.get(cur.data(Qt.UserRole)))

    def _on_theme_selected(self, current, _prev) -> None:
        if not current:
            return
        theme = self.theme_manager.get(current.data(Qt.UserRole))
        self._load_into_form(theme)
        # Kliknięcie na liście = natychmiastowy podgląd
        self._apply_callback(theme)
        self._unsaved_applied = True
        self._original_name = theme.name  # nie cofaj po zamknięciu jeśli celowo wybrałeś

    def _load_into_form(self, theme: Theme) -> None:
        self.name_edit.setText(theme.name)
        for f, _ in COLOR_FIELDS:
            self._swatches[f].set_color(getattr(theme, f))
        self._current_stat_palette = list(theme.stat_palette or DEFAULT_VIVID_PALETTE)
        self.uniform_stats_chk.setChecked(len(set(self._current_stat_palette)) <= 1)
        self._update_mini()

    def _pick_color(self, field: str) -> None:
        swatch = self._swatches[field]
        color = QColorDialog.getColor(QColor(swatch.color), self, "Wybierz kolor")
        if color.isValid():
            swatch.set_color(color.name())

    def _on_color_changed(self) -> None:
        self._update_mini()
        if self._live_preview:
            self._apply_callback(self._form_theme())
            self._unsaved_applied = True

    def _update_mini(self) -> None:
        self._mini.set_colors({f: self._swatches[f].color for f, _ in COLOR_FIELDS})

    def _form_theme(self) -> Theme:
        if self.uniform_stats_chk.isChecked():
            palette = [self._swatches["accent"].color] * 6
        elif len(set(self._current_stat_palette)) > 1:
            palette = self._current_stat_palette
        else:
            palette = list(DEFAULT_VIVID_PALETTE)
        return Theme(
            name=self.name_edit.text().strip() or "Bez nazwy",
            built_in=False,
            stat_palette=palette,
            **{f: self._swatches[f].color for f, _ in COLOR_FIELDS},
        )

    def _activate(self) -> None:
        cur = self.theme_list.currentItem()
        if not cur:
            QMessageBox.information(self, "Brak wyboru", "Wybierz motyw z listy.")
            return
        name  = cur.data(Qt.UserRole)
        theme = self.theme_manager.get(name)
        self.theme_manager.set_active(name)
        self._apply_callback(theme)
        self._unsaved_applied = False
        self._original_name = name
        self._status_label.setText(f"Aktywny motyw: {name}")

    def _save(self) -> None:
        theme = self._form_theme()
        if theme.name in self.theme_manager.built_in_names():
            QMessageBox.warning(self, "Zarezerwowana nazwa",
                "Ta nazwa należy do motywu wbudowanego. Zmień nazwę, żeby zapisać jako własny motyw.")
            return
        try:
            self.theme_manager.save_custom_theme(theme)
        except ValueError as e:
            QMessageBox.warning(self, "Nie można zapisać", str(e))
            return
        self.theme_manager.set_active(theme.name)
        self._apply_callback(theme)
        self._unsaved_applied = False
        self._original_name = theme.name
        self._reload_list(select_name=theme.name)
        self._status_label.setText(f"Motyw „{theme.name}” zapisany i aktywny.")

    def _delete(self) -> None:
        cur = self.theme_list.currentItem()
        if not cur:
            return
        name = cur.data(Qt.UserRole)
        if name in self.theme_manager.built_in_names():
            QMessageBox.warning(self, "Nie można usunąć", "Motywów wbudowanych nie można usuwać.")
            return
        if ask_yes_no(self, "Potwierdź", f"Usunac motyw '{name}'?") != QMessageBox.Yes:
            return
        self.theme_manager.delete_custom_theme(name)
        self._unsaved_applied = False
        self._original_name = self.theme_manager.active_theme_name
        self._apply_callback(self.theme_manager.active_theme)
        self._reload_list()

    def reject(self) -> None:
        # Zamknięcie bez zapisu = cofnij tylko jeśli był niezapisany podgląd
        if self._unsaved_applied:
            self._apply_callback(self.theme_manager.get(self._original_name))
        super().reject()
