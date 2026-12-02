"""Ikony pozycji (materiał / produkt / usługa) do wydruków i raportów HTML.

Wygląd jest taki sam jak na kafelkach magazynu (warehouse_tile_view.py): zdjęcie
pozycji, a gdy go brak - kolorowy kafelek z pierwszą literą nazwy. Kolor zależy od
rodzaju pozycji. Ikony trafiają do HTML-a jako obrazki data: (PNG), więc działają
w podglądzie, w druku, w PDF i w zapisanym pliku HTML."""
from __future__ import annotations

import base64
import os

from PySide6.QtCore import QBuffer, QByteArray, QIODevice, QRectF, Qt
from PySide6.QtGui import QColor, QFont, QImage, QPainter, QPainterPath

TYPE_COLORS = {
    "material": "#0891b2",
    "produkt": "#4f46e5",
    "usluga": "#d97706",
}
FALLBACK_COLOR = "#6b7280"
RENDER_PX = 56          # rozdzielczosc zrodlowa (ostre takze w druku)
_cache: dict[tuple, str] = {}


def _render(item_type: str, name: str, image_path: str | None) -> QImage:
    img = QImage(RENDER_PX, RENDER_PX, QImage.Format_ARGB32)
    img.fill(Qt.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.Antialiasing)
    p.setRenderHint(QPainter.SmoothPixmapTransform)
    rect = QRectF(1, 1, RENDER_PX - 2, RENDER_PX - 2)
    radius = RENDER_PX * 0.2
    from mini_erp.paths import resolve_data_path
    image_path = resolve_data_path(image_path)
    photo = QImage(image_path) if image_path else QImage()
    if not photo.isNull():
        clip = QPainterPath()
        clip.addRoundedRect(rect, radius, radius)
        p.setClipPath(clip)
        scaled = photo.scaled(RENDER_PX, RENDER_PX, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        p.drawImage((RENDER_PX - scaled.width()) // 2, (RENDER_PX - scaled.height()) // 2, scaled)
    else:
        p.setBrush(QColor(TYPE_COLORS.get(item_type, FALLBACK_COLOR)))
        p.setPen(Qt.NoPen)
        p.drawRoundedRect(rect, radius, radius)
        p.setPen(Qt.white)
        font = QFont()
        font.setPixelSize(int(RENDER_PX * 0.5))
        font.setBold(True)
        p.setFont(font)
        p.drawText(img.rect(), Qt.AlignCenter, (name.strip()[:1] or "?").upper())
    p.end()
    return img


def icon_img_tag(item_type: str, name: str, image_path: str | None = None, size: int = 22) -> str:
    """<img> z ikona pozycji, do wstawienia przed nazwa w komorce tabeli HTML.
    Zwraca "" gdy nie da sie narysowac ikony (raport i tak sie wygeneruje)."""
    try:
        key = (item_type, image_path or (name.strip()[:1].upper()), size)
        tag = _cache.get(key)
        if tag is None:
            data = QByteArray()
            buf = QBuffer(data)
            buf.open(QIODevice.WriteOnly)
            _render(item_type, name, image_path).save(buf, "PNG")
            b64 = base64.b64encode(bytes(data)).decode("ascii")
            tag = (f'<img src="data:image/png;base64,{b64}" width="{size}" height="{size}" '
                   f'style="vertical-align:middle"> ')
            _cache[key] = tag
        return tag
    except Exception:
        return ""
