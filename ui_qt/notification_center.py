from __future__ import annotations

import logging
from datetime import datetime
from pathlib import Path

from PySide6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve, QPoint
from PySide6.QtGui import QPainter, QColor, QBrush, QPen, QPixmap, QPainterPath, QCursor
from PySide6.QtWidgets import QWidget, QLabel, QHBoxLayout, QVBoxLayout, QGraphicsOpacityEffect

_log = logging.getLogger(__name__)

HISTORY_LIMIT = 50

TOAST_WIDTH = 340
TOAST_HEIGHT = 86
TOAST_MARGIN = 16
TOAST_GAP = 10
FADE_IN_MS = 220
FADE_OUT_MS = 380

# Styl per rodzaj powiadomienia - domyslna ikona (emoji, uzywana gdy notify()
# nie dostanie icon_path), naglowek, czas wyswietlania. Kolor "color" ponizej
# to FALLBACK gdy nie ma motywu (np. przy testach bez main_window) - w
# praktyce "achievement" i "error" nadpisujemy kolorami z Theme (accent/danger),
# zeby appka miala jeden spojny czerwony/akcent, a nie dwa rozne odcienie.
# "warning"/"info"/"success" nie maja odpowiednika w Theme, wiec zostaja stale.
KIND_STYLES = {
    "achievement": {"color": "#ffc83c", "icon": "🏆", "header": "QUEST UKOŃCZONY", "stay_ms": 4500},
    "warning":     {"color": "#ff8a4a", "icon": "⚠️", "header": "UWAGA",           "stay_ms": 6000},
    "info":        {"color": "#4ea1ff", "icon": "ℹ️", "header": "INFO",            "stay_ms": 3500},
    "success":     {"color": "#4ade80", "icon": "✅", "header": "GOTOWE",          "stay_ms": 3000},
    "error":       {"color": "#f87171", "icon": "❌", "header": "BŁĄD",            "stay_ms": 6000},
}
# Ktore kindy maja odpowiednik w Theme, i jakie pole Theme uzyc jako koloru.
KIND_THEME_COLOR_FIELD = {"achievement": "accent", "error": "danger"}

# Priorytet pozycji w stosie - im nizsza liczba, tym blizej rogu ekranu
# (najbardziej widoczne miejsce). Bledy/ostrzezenia nie moga zniknac pod
# stosem samych "sukcesow", gdy kilka rzeczy odpali sie naraz.
KIND_PRIORITY = {"error": 0, "warning": 1, "achievement": 2, "info": 3, "success": 4}


class NotificationToast(QWidget):
    """Pojedyncza kartka - nie modalna, nie kradnie fokusu, nie blokuje appki
    (uzywamy show(), nigdy exec())."""

    def __init__(self, kind: str, title: str, subtitle: str, icon_path: str | None = None,
                 on_click=None, theme=None) -> None:
        super().__init__(None, Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint)
        style = KIND_STYLES.get(kind, KIND_STYLES["info"])
        theme_field = KIND_THEME_COLOR_FIELD.get(kind)
        if theme and theme_field:
            self._accent = QColor(getattr(theme, theme_field))
        else:
            self._accent = QColor(style["color"])
        accent_hex = self._accent.name()
        self._stay_ms = style["stay_ms"]
        self.priority = KIND_PRIORITY.get(kind, 9)
        self._on_click = on_click
        if on_click is not None:
            self.setCursor(QCursor(Qt.PointingHandCursor))

        # Kolory karty (tlo/tekst/ramka) ida z aktywnego motywu appki - kolor
        # akcentu per kind (gold/orange/blue/green/red) zostaje osobny, bo to
        # sygnal typu powiadomienia, nie kwestia jasny/ciemny motyw.
        panel_bg = QColor(theme.panel_background) if theme else QColor(28, 30, 34)
        text_color = theme.text if theme else "#ffffff"
        muted_color = theme.muted_text if theme else "#9aa0a6"
        self._panel_bg = panel_bg
        self._border_color = QColor(theme.border) if theme else self._accent

        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setAttribute(Qt.WA_DeleteOnClose)
        self.setFixedSize(TOAST_WIDTH, TOAST_HEIGHT)

        self._opacity_effect = QGraphicsOpacityEffect(self)
        self._opacity_effect.setOpacity(0.0)
        self.setGraphicsEffect(self._opacity_effect)

        row = QHBoxLayout(self)
        row.setContentsMargins(14, 12, 14, 12)
        row.setSpacing(12)

        icon = QLabel()
        icon.setFixedSize(46, 46)
        icon.setAlignment(Qt.AlignCenter)
        icon.setStyleSheet(
            f"background-color: rgba({self._accent.red()}, {self._accent.green()}, {self._accent.blue()}, 0.18);"
            "border-radius: 23px; font-size: 22px;"
        )
        if icon_path and Path(icon_path).exists():
            icon.setPixmap(self._circular_pixmap(icon_path, 46))
        else:
            icon.setText(style["icon"])
        row.addWidget(icon)

        text_col = QVBoxLayout()
        text_col.setSpacing(2)

        head = QLabel(style["header"])
        head.setStyleSheet(f"color: {accent_hex}; font-size: 10px; font-weight: 700; letter-spacing: 1px;")
        text_col.addWidget(head)

        name = QLabel(title)
        name.setWordWrap(True)
        name.setStyleSheet(f"color: {text_color}; font-size: 13px; font-weight: 600;")
        text_col.addWidget(name)

        if subtitle:
            sub = QLabel(subtitle)
            sub.setWordWrap(True)
            sub.setStyleSheet(f"color: {muted_color}; font-size: 11px;")
            text_col.addWidget(sub)

        row.addLayout(text_col, 1)

        if on_click is not None:
            chevron = QLabel("›")
            chevron.setStyleSheet(f"color: {accent_hex}; font-size: 20px; font-weight: 700;")
            chevron.setAlignment(Qt.AlignCenter)
            row.addWidget(chevron)

        self._fade_in = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_in.setDuration(FADE_IN_MS)
        self._fade_in.setStartValue(0.0)
        self._fade_in.setEndValue(1.0)
        self._fade_in.setEasingCurve(QEasingCurve.OutCubic)

        self._fade_out = QPropertyAnimation(self._opacity_effect, b"opacity", self)
        self._fade_out.setDuration(FADE_OUT_MS)
        self._fade_out.setStartValue(1.0)
        self._fade_out.setEndValue(0.0)
        self._fade_out.setEasingCurve(QEasingCurve.InCubic)
        self._fade_out.finished.connect(self.close)

    @staticmethod
    def _circular_pixmap(path: str, size: int) -> QPixmap:
        source = QPixmap(path).scaled(size, size, Qt.KeepAspectRatioByExpanding, Qt.SmoothTransformation)
        target = QPixmap(size, size)
        target.fill(Qt.transparent)
        painter = QPainter(target)
        painter.setRenderHint(QPainter.Antialiasing)
        clip_path = QPainterPath()
        clip_path.addEllipse(0, 0, size, size)
        painter.setClipPath(clip_path)
        painter.drawPixmap(0, 0, source)
        painter.end()
        return target

    def mousePressEvent(self, event) -> None:
        if self._on_click is not None and event.button() == Qt.LeftButton:
            self._on_click()
            self._fade_out.start()
        super().mousePressEvent(event)

    def paintEvent(self, event) -> None:
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        bg = QColor(self._panel_bg)
        bg.setAlpha(240)
        painter.setBrush(QBrush(bg))
        # Ramka: lekko zabarwiona kolorem typu powiadomienia na wierzchu koloru
        # motywu, zeby karta nadal byla odrozniana od zwyklych paneli appki.
        border = QColor(self._accent)
        border.setAlpha(110)
        painter.setPen(QPen(border, 1))
        painter.drawRoundedRect(self.rect().adjusted(1, 1, -1, -1), 10, 10)

    def play(self, pos: QPoint) -> None:
        self.move(pos)
        self.show()
        self._fade_in.start()
        QTimer.singleShot(self._stay_ms, self._fade_out.start)


class NotificationCenter:
    """Jedno miejsce do wywolywania powiadomien z calego ERP:

        self._notifications = NotificationCenter(self)
        ...
        self._notifications.notify("warning", "Niski stan magazynowy",
                                    "Śruba M6 - zostało 3 szt.")

    Wszystkie powiadomienia (questy, magazyn, flota, cokolwiek przyjdzie
    pozniej) dzielą ten sam stack w rogu ekranu, tak zeby sie nie nakladaly."""

    def __init__(self, main_window, sound_path: str | Path | None = None) -> None:
        self._main_window = main_window
        self._active_toasts: list[NotificationToast] = []
        self._sound = self._load_sound(sound_path)
        self._history: list[dict] = []

    def _load_sound(self, sound_path):
        if not sound_path:
            return None
        path = Path(sound_path)
        _log.debug("Dzwiek powiadomien: %s", path.resolve())
        if not path.exists():
            _log.info("Brak pliku dzwieku %s - powiadomienia beda bez dzwieku", path)
            return None
        try:
            from PySide6.QtMultimedia import QSoundEffect
            from PySide6.QtCore import QUrl
            effect = QSoundEffect()
            effect.setSource(QUrl.fromLocalFile(str(path.resolve())))
            effect.setVolume(0.6)
            effect.statusChanged.connect(lambda: self._on_sound_status_changed(effect))
            return effect
        except Exception as exc:
            _log.info("Dzwiek wylaczony - QtMultimedia niedostepne (%s)", exc)
            return None

    def _on_sound_status_changed(self, effect) -> None:
        from PySide6.QtMultimedia import QSoundEffect
        status = effect.status()
        if status == QSoundEffect.Error:
            _log.warning("Blad wczytywania dzwieku powiadomien - zly format albo brak backendu audio")
        elif status == QSoundEffect.Ready:
            _log.debug("Dzwiek powiadomien zaladowany")

    def notify(self, kind: str, title: str, subtitle: str = "",
               icon_path: str | None = None, play_sound: bool = False, on_click=None) -> None:
        """kind: 'achievement' | 'warning' | 'info' | 'success' | 'error'.
        on_click: opcjonalny callback - jesli podany, toast jest klikalny
        (kursor-wskaznik + strzalka), klikniecie aktywuje glowne okno i woli callback."""
        toast = NotificationToast(
            kind, title, subtitle, icon_path,
            on_click=self._wrap_click(on_click),
            theme=self._current_theme(),
        )
        toast.destroyed.connect(lambda: self._on_toast_closed(toast))
        self._active_toasts.append(toast)
        # Sortowanie po priorytecie - bledy/ostrzezenia zawsze blizej rogu
        # ekranu niz sukcesy/info, nawet jesli te drugie przyszly pozniej.
        self._active_toasts.sort(key=lambda t: t.priority)

        positions = self._positions(len(self._active_toasts))
        for pos, existing in zip(positions, self._active_toasts):
            if existing is not toast:
                existing.move(pos)
        toast.play(positions[self._active_toasts.index(toast)])

        if play_sound and self._sound is not None:
            self._sound.play()

        self._history.append({
            "kind": kind, "title": title, "subtitle": subtitle,
            "time": datetime.now().strftime("%H:%M"),
        })
        if len(self._history) > HISTORY_LIMIT:
            self._history = self._history[-HISTORY_LIMIT:]

    def get_history(self) -> list[dict]:
        """Najnowsze najpierw."""
        return list(reversed(self._history))

    def _current_theme(self):
        return getattr(self._main_window, "_current_theme", None)

    def _wrap_click(self, on_click):
        if on_click is None:
            return None

        def handler():
            self._main_window.raise_()
            self._main_window.activateWindow()
            on_click()

        return handler

    def _positions(self, count: int) -> list[QPoint]:
        screen = self._main_window.screen() if hasattr(self._main_window, "screen") else None
        geo = screen.availableGeometry() if screen else self._main_window.geometry()
        x = geo.right() - TOAST_WIDTH - TOAST_MARGIN
        y = geo.bottom() - TOAST_MARGIN - TOAST_HEIGHT
        result = []
        for _ in range(count):
            result.append(QPoint(x, y))
            y -= (TOAST_HEIGHT + TOAST_GAP)
        return result

    def _on_toast_closed(self, toast: NotificationToast) -> None:
        if toast in self._active_toasts:
            self._active_toasts.remove(toast)
        positions = self._positions(len(self._active_toasts))
        for pos, existing in zip(positions, self._active_toasts):
            existing.move(pos)
