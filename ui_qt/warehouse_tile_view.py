"""
Widok kafelkowy magazynu (materiały/produkty) — uzupełnienie widoku
tabelarycznego na zakładce Magazyn (TAB_MAGAZYN).

Wymaga pola `image_path` na obiekcie pozycji magazynu (Item) — patrz
notatka w main_window.py przy integracji.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any, Callable

from PySide6.QtCore import QRect, QSize, Qt
from PySide6.QtGui import QColor, QIcon, QPainter, QPixmap, QPixmapCache
from PySide6.QtWidgets import (
    QApplication,
    QFileDialog,
    QInputDialog,
    QListWidget,
    QListWidgetItem,
    QMenu,
    QMessageBox,
    QStyle,
    QStyledItemDelegate,
)

from mini_erp.models import MATERIAL, PRODUCT
from mini_erp.paths import get_app_dir, resolve_data_path

from .formatters import fmt_qty_short

EMPTY_ROLE = Qt.UserRole + 1      # kafelek pozycji z zerowym stanem (rysowany przygaszony)

# Katalog na kopie zdjęć produktów, trzymany obok bazy/aplikacji
# (portable build — nie odwołujemy się do oryginalnej ścieżki użytkownika).
# Katalog na kopie zdjęć produktów - obok bazy danych (get_app_dir(), tryb
# przenosny), a NIE relatywnie do biezacego katalogu roboczego. Wczesniej
# byla to Path("product_images") wzgledna do CWD, co gubilo zdjecia, gdy
# aplikacje odpalano z innego miejsca (skrot na pulpicie, inny uzytkownik).
IMAGES_DIR = get_app_dir() / "product_images"

# Ikony domyślne wg typu pozycji (klucze muszą zgadzać się z wartościami
# MATERIAL/PRODUCT z mini_erp.models — PRODUCT to "produkt", nie "product").
# To sa TYLKO opcjonalne pliki - jesli ich nie ma na dysku, _resolve_icon
# spada dalej na wygenerowany placeholder (patrz nizej), wiec kafelki
# zawsze cos pokazuja, nawet bez zadnych plikow graficznych w projekcie.
CATEGORY_ICONS = {
    MATERIAL: "icons/category_material.png",
    PRODUCT: "icons/category_product.png",
}
DEFAULT_ICON = "icons/category_default.png"

# Kolor placeholdera wg typu pozycji - uzywany tylko gdy nie ma ani zdjecia
# produktu, ani pliku ikony kategorii na dysku.
PLACEHOLDER_COLORS = {
    MATERIAL: QColor("#0891b2"),
    PRODUCT: QColor("#4f46e5"),
    "usluga": QColor("#d97706"),
}
PLACEHOLDER_FALLBACK_COLOR = QColor("#6b7280")


def _make_placeholder_pixmap(item_type: str, label: str, size: QSize) -> QPixmap:
    """Rysuje prosty kolorowy kafelek z pierwszą literą nazwy - używany, gdy
    nie ma ani zdjęcia produktu, ani pliku ikony kategorii na dysku. Dzięki
    temu widok kafelkowy zawsze coś pokazuje, niezależnie od tego, czy
    ktokolwiek dorzucił pliki icons/*.png do projektu."""
    pixmap = QPixmap(size)
    pixmap.fill(Qt.transparent)

    painter = QPainter(pixmap)
    painter.setRenderHint(QPainter.Antialiasing)

    color = PLACEHOLDER_COLORS.get(item_type, PLACEHOLDER_FALLBACK_COLOR)
    painter.setBrush(color)
    painter.setPen(Qt.NoPen)
    painter.drawRoundedRect(pixmap.rect().adjusted(2, 2, -2, -2), 14, 14)

    letter = (label.strip()[:1] or "?").upper()
    painter.setPen(Qt.white)
    font = painter.font()
    font.setPointSize(int(size.height() * 0.4))
    font.setBold(True)
    painter.setFont(font)
    painter.drawText(pixmap.rect(), Qt.AlignCenter, letter)

    painter.end()
    return pixmap


class _TileDelegate(QStyledItemDelegate):
    """
    Rysuje kafelek ręcznie: ikona u góry, tekst pod spodem, z wyraźnym
    odstępem między nimi.

    Powód: domyślny layout QListWidget w IconMode korzysta z globalnego
    stylesheetu aplikacji (theme.py / build_stylesheet), a niestandardowe
    reguły dla QAbstractItemView::item (padding/margin pod tabele) potrafią
    nadpisać wewnętrzny układ ikona+tekst w trybie kafelkowym, przez co
    obrazek i napis lądują na sobie. Własny delegat maluje oba elementy
    jawnie, więc jest odporny na to, co robi arkusz stylów.
    """

    ICON_SIZE = QSize(128, 128)
    TILE_SIZE = QSize(160, 210)
    TOP_PADDING = 8
    ICON_TEXT_GAP = 6
    SIDE_PADDING = 6

    def paint(self, painter, option, index) -> None:
        painter.save()

        # Tło / zaznaczenie rysujemy standardowym stylem, żeby zachować motyw
        # aplikacji (podświetlenie zaznaczonego kafelka itd.).
        style = option.widget.style() if option.widget else QApplication.style()
        style.drawPrimitive(QStyle.PE_PanelItemViewItem, option, painter, option.widget)

        rect = option.rect
        icon = index.data(Qt.DecorationRole)

        icon_area = QRect(rect.x(), rect.y() + self.TOP_PADDING,
                           rect.width(), self.ICON_SIZE.height())
        if icon and not icon.isNull():
            pixmap = icon.pixmap(self.ICON_SIZE)
            px_rect = pixmap.rect()
            px_rect.moveCenter(icon_area.center())
            if index.data(EMPTY_ROLE):
                painter.setOpacity(0.35)          # pozycja z zerowym stanem - przygaszona
            painter.drawPixmap(px_rect, pixmap)
            painter.setOpacity(1.0)

        text_top = icon_area.bottom() + self.ICON_TEXT_GAP
        text_rect = QRect(
            rect.x() + self.SIDE_PADDING,
            text_top,
            rect.width() - 2 * self.SIDE_PADDING,
            rect.bottom() - text_top,
        )

        brush = index.data(Qt.ForegroundRole)
        painter.setPen(brush.color() if brush else option.palette.text().color())
        painter.drawText(text_rect, Qt.AlignHCenter | Qt.AlignTop | Qt.TextWordWrap,
                          index.data(Qt.DisplayRole) or "")

        painter.restore()

    def sizeHint(self, option, index):
        # KLUCZOWE: bez tego Qt liczy własny (dużo mniejszy) rozmiar dla
        # trybu ikon, przez co option.rect w paint() jest mikroskopijny —
        # tekst wtedy w ogóle się nie mieści (ujemna wysokość), a ikona
        # wygląda na ucinaną. Zwracamy rozmiar zgodny z gridSize listy.
        return self.TILE_SIZE


class WarehouseTileView(QListWidget):
    """Kafelkowy widok pozycji magazynu z ikoną wg typu i opcjonalnym zdjęciem."""

    def __init__(self, on_image_change: Callable[[Any, str], None] | None = None,
                 on_min_change: Callable[[Any, float], None] | None = None, parent=None):
        super().__init__(parent)
        self._on_image_change = on_image_change
        self._on_min_change = on_min_change
        self._items_by_row: list[Any] = []
        self._text = ""
        self._only_low = False

        self.setViewMode(QListWidget.IconMode)
        self.setResizeMode(QListWidget.Adjust)
        self.setMovement(QListWidget.Static)
        self.setIconSize(_TileDelegate.ICON_SIZE)
        self.setGridSize(_TileDelegate.TILE_SIZE)
        self.setSpacing(8)
        self.setWordWrap(True)
        self.setUniformItemSizes(True)
        self.setItemDelegate(_TileDelegate(self))

        self.itemDoubleClicked.connect(self._handle_double_click)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_context_menu)

    def load_items(self, items: list) -> None:
        """items: lista obiektów Item z ProductionService.list_items()."""
        self.clear()
        self._items_by_row = list(items)
        for item in items:
            icon = self._resolve_icon(item)
            qty = getattr(item, "stock_quantity", 0)
            unit = getattr(item, "unit", "") or ""
            is_service = getattr(item, "item_type", "") == "usluga"
            min_qty = getattr(item, "min_quantity", None) or 0
            if is_service:
                label = f"{item.name}\nusługa"
            else:
                label = f"{item.name}\n{fmt_qty_short(qty)} {unit}".strip()
                label += f"\nmin. {fmt_qty_short(min_qty)}" if min_qty > 0 else ""
            widget_item = QListWidgetItem(icon, label)
            widget_item.setData(Qt.UserRole, item.id)
            widget_item.setToolTip(f"{item.sku} — dwuklik: zmień zdjęcie · prawy przycisk lub F2: minimalny zapas")

            # spójne z resztą UI: niski stan na czerwono (jeśli obiekt ma próg)
            if not is_service and min_qty > 0 and qty <= min_qty:
                widget_item.setForeground(Qt.red)
            elif not is_service and qty <= 0:
                widget_item.setForeground(QColor(140, 140, 150))     # pusto - wyszarzone, nie wygląda jak towar na stanie
            widget_item.setData(EMPTY_ROLE, not is_service and qty <= 0)

            self.addItem(widget_item)
        self._apply_filter()

    def filter_text(self, text: str) -> None:
        """Podpięte pod to samo pole wyszukiwania co widok tabelaryczny."""
        self._text = text.lower()
        self._apply_filter()

    def set_only_low(self, only_low: bool) -> None:
        """Pokazuje tylko pozycje do uzupełnienia (stan <= próg, próg > 0)."""
        self._only_low = only_low
        self._apply_filter()

    def current_item_object(self):
        """Obiekt zaznaczonej pozycji (albo None)."""
        row = self.currentRow()
        return self._items_by_row[row] if 0 <= row < len(self._items_by_row) else None

    def keyPressEvent(self, event) -> None:
        if event.key() == Qt.Key_F2 and self.current_item_object() is not None:
            self.edit_min_quantity(self.current_item_object())
            return
        super().keyPressEvent(event)

    def _show_context_menu(self, pos) -> None:
        list_item = self.itemAt(pos)
        if list_item is None:
            return
        self.setCurrentItem(list_item)
        obj = self._items_by_row[self.row(list_item)]
        menu = QMenu(self)
        if getattr(obj, "item_type", "") != "usluga":
            menu.addAction("Zmień minimalny zapas…\tF2", lambda: self.edit_min_quantity(obj))
        menu.addAction("Zmień zdjęcie…", lambda: self._handle_double_click(list_item))
        menu.exec(self.viewport().mapToGlobal(pos))

    def edit_min_quantity(self, item) -> None:
        """Pyta o nowy minimalny zapas pozycji (0 = bez progu) i przekazuje go przez on_min_change."""
        if getattr(item, "item_type", "") == "usluga":
            return
        current = float(getattr(item, "min_quantity", 0) or 0)
        value, ok = QInputDialog.getDouble(
            self, "Minimalny zapas",
            f"{item.name}\nMinimalny zapas ({getattr(item, 'unit', '') or 'szt.'}), 0 = bez progu:",
            current, 0.0, 1_000_000_000.0, 3)
        if ok and self._on_min_change and abs(value - current) > 1e-9:
            self._on_min_change(item, value)

    def _apply_filter(self) -> None:
        for row in range(self.count()):
            list_item = self.item(row)
            obj = self._items_by_row[row]
            hidden = self._text not in list_item.text().lower()
            if self._only_low and not (
                getattr(obj, "item_type", "") != "usluga"
                and (getattr(obj, "min_quantity", 0) or 0) > 0
                and obj.stock_quantity <= obj.min_quantity
            ):
                hidden = True
            list_item.setHidden(hidden)

    def _resolve_icon(self, item) -> QIcon:
        item_type = getattr(item, "item_type", "")
        name = getattr(item, "name", "")

        # 1) wlasne zdjecie produktu, jesli ustawione i istnieje na dysku
        path = resolve_data_path(getattr(item, "image_path", None))
        if path:
            return QIcon(self._cached_pixmap(f"warehouse_thumb_{path}", path))

        # 2) plik ikony kategorii, jesli ktos go dorzucil do projektu
        category_path = CATEGORY_ICONS.get(item_type, DEFAULT_ICON)
        if os.path.exists(category_path):
            return QIcon(self._cached_pixmap(f"warehouse_thumb_{category_path}", category_path))

        # 3) ostateczny fallback: wygenerowany kolorowy placeholder z litera -
        #    dziala zawsze, niezaleznie od plikow graficznych w projekcie
        cache_key = f"warehouse_placeholder_{item_type}_{name[:1]}_{self.iconSize().width()}"
        pixmap = QPixmap()
        if not QPixmapCache.find(cache_key, pixmap):
            pixmap = _make_placeholder_pixmap(item_type, name, self.iconSize())
            QPixmapCache.insert(cache_key, pixmap)
        return QIcon(pixmap)

    def _cached_pixmap(self, cache_key: str, path: str) -> QPixmap:
        cache_key = f"{cache_key}_{self.iconSize().width()}"
        pixmap = QPixmap()
        if not QPixmapCache.find(cache_key, pixmap):
            pixmap = QPixmap(path).scaled(
                self.iconSize(), Qt.KeepAspectRatio, Qt.SmoothTransformation
            )
            QPixmapCache.insert(cache_key, pixmap)
        return pixmap

    def _handle_double_click(self, list_item: QListWidgetItem) -> None:
        row = self.row(list_item)
        source_item = self._items_by_row[row]

        path, _ = QFileDialog.getOpenFileName(
            self, "Wybierz zdjęcie produktu", "", "Obrazy (*.png *.jpg *.jpeg *.webp)"
        )
        if not path:
            return

        try:
            IMAGES_DIR.mkdir(exist_ok=True)
            dest = IMAGES_DIR / f"{source_item.id}{Path(path).suffix.lower()}"
            shutil.copy(path, dest)
        except OSError as e:
            QMessageBox.warning(self, "Błąd", f"Nie udało się skopiować pliku: {e}")
            return

        if self._on_image_change:
            self._on_image_change(source_item, str(dest))
        else:
            # Plik skopiowany, ale nikt nie zapisze sciezki do bazy - to
            # oznacza, ze WarehouseTileView(...) zostal utworzony bez
            # on_image_change=... w main_window.py. Zamiast cichej ciszy
            # (jak dotad), pokazujemy to wprost.
            QMessageBox.warning(
                self, "Brak obsługi zapisu",
                "Zdjęcie zostało skopiowane do product_images/, ale nie jest "
                "podpięta obsługa zapisu ścieżki do bazy.\n\n"
                "Sprawdź w main_window.py, czy WarehouseTileView jest tworzony "
                "z argumentem on_image_change=self._on_item_image_changed."
            )