"""Asystentka PIESEŁ - mała maskotka w rogu okna, która sama podpowiada ważne sprawy.

Zasady (żeby nie była „spinaczem z Worda”):
  * odzywa się tylko z konkretną, klikalną sprawą (np. faktury po terminie),
  * nie częściej niż raz na kilkadziesiąt minut i nigdy nad otwartym oknem dialogowym,
  * da się ją wyciszyć (na godzinę) albo całkiem wyłączyć (Ustawienia → Asystentka).

Wygląd: domyślna maskotka jest rysowana jako SVG w tym pliku. Żeby podmienić ją na własną
postać, wystarczy wrzucić pliki do folderu `assets/assistant/` (obok `ui_qt/`), nazwane
po stanie: idle, blink, talk, happy, worry  (obsługiwane .svg i .png).

Animacja (działa i dla wbudowanej maskotki, i dla własnych plików):
  * unoszenie się w bezruchu, skok i kołysanie przy radości, drżenie przy zmartwieniu,
  * ruch pyszczka podczas mówienia (naprzemiennie idle/talk albo arkusz klatek),
  * opcjonalne arkusze klatek PNG obok plików stanów (klatki 5:6 ułożone poziomo):
      blink_sheet.png - mrugnięcie, talk_sheet.png - mówienie,
      tail_sheet.png  - sam ogon (pełna kratka, reszta przezroczysta), machany przy radości.
  * wyłączenie: menu asystentki → „Animacje”.
  * po dłuższej bezczynności zasypia (stan `sleep`, a bez pliku: `blink`), a po powrocie wita.

Presety wyglądu: każdy podfolder `assets/assistant/presets/<nazwa>/` to osobna postać (te same
nazwy plików co wyżej, opcjonalnie `preset.json` z kluczem "name"). Wybór: menu asystentki →
„Wygląd”, tam też import presetu z folderu albo z pliku ZIP. Brakujący stan zastępuje `idle`."""
from __future__ import annotations

import json
import math
import random
import re
import shutil
import sys
import time
import zipfile
from datetime import date
from pathlib import Path
from typing import Callable

from PySide6.QtCore import QByteArray, QEvent, QUrl, QObject, QPoint, QRect, QSettings, QSize, Qt, QTimer
from PySide6.QtGui import QColor, QFont, QKeySequence, QPainter, QPixmap, QShortcut
from PySide6.QtSvg import QSvgRenderer
from .assistant_content import AssistantContent
from PySide6.QtWidgets import (QApplication, QHBoxLayout, QLabel, QMenu, QVBoxLayout, QWidget)
import logging

_log = logging.getLogger(__name__)

ASSET_DIR = Path(__file__).resolve().parent.parent / "assets" / "assistant"
AVATAR_PX = 112
MIN_GAP_SECONDS = 30 * 60          # minimalny odstęp między samodzielnymi odzywkami
STATES = ("idle", "blink", "talk", "happy", "worry", "sleep")
MILESTONES = {"sale": (5, 10, 20, 50), "production": (3, 5, 10, 20)}
_WHAT = {"sale": "sprzedaż", "production": "produkcja"}

# --------------------------------------------------------------------------- maskotka (SVG)

_SKIN, _HAIR, _HAIR_D, _EYE, _SUIT, _RIBBON = "#ffe3d3", "#5b3b8c", "#44286f", "#2b1d52", "#4f46e5", "#f59e0b"


def _eyes(state: str) -> str:
    if state in ("blink", "sleep"):
        return (f'<path d="M62 112 q10 8 20 0" stroke="{_EYE}" stroke-width="4" fill="none" stroke-linecap="round"/>'
                f'<path d="M118 112 q10 8 20 0" stroke="{_EYE}" stroke-width="4" fill="none" stroke-linecap="round"/>')
    if state == "happy":
        return (f'<path d="M60 116 q11 -14 22 0" stroke="{_EYE}" stroke-width="4.5" fill="none" stroke-linecap="round"/>'
                f'<path d="M116 116 q11 -14 22 0" stroke="{_EYE}" stroke-width="4.5" fill="none" stroke-linecap="round"/>')

    def eye(cx: int) -> str:
        return (f'<ellipse cx="{cx}" cy="112" rx="11" ry="14" fill="{_EYE}"/>'
                f'<ellipse cx="{cx}" cy="112" rx="8" ry="11" fill="#6d5bd0"/>'
                f'<ellipse cx="{cx}" cy="112" rx="5" ry="8" fill="{_EYE}"/>'
                f'<circle cx="{cx - 3}" cy="106" r="3.6" fill="#fff"/><circle cx="{cx + 3}" cy="118" r="1.6" fill="#fff"/>')
    brows = ""
    if state == "worry":
        brows = (f'<path d="M56 94 l22 -6" stroke="{_HAIR_D}" stroke-width="3.5" stroke-linecap="round"/>'
                 f'<path d="M144 94 l-22 -6" stroke="{_HAIR_D}" stroke-width="3.5" stroke-linecap="round"/>')
    return eye(72) + eye(128) + brows


def _mouth(state: str) -> str:
    if state == "talk":
        return f'<ellipse cx="100" cy="142" rx="7" ry="8" fill="#c2415a"/><ellipse cx="100" cy="146" rx="4" ry="3" fill="#f58aa0"/>'
    if state == "happy":
        return f'<path d="M88 138 q12 16 24 0 z" fill="#c2415a" stroke="#c2415a" stroke-width="2" stroke-linejoin="round"/>'
    if state == "worry":
        return f'<path d="M91 146 q4 -5 9 0 q5 5 9 0" stroke="#c2415a" stroke-width="3" fill="none" stroke-linecap="round"/>'
    return f'<path d="M91 140 q9 9 18 0" stroke="#c2415a" stroke-width="3.2" fill="none" stroke-linecap="round"/>'


def mascot_svg(state: str = "idle") -> str:
    """Oryginalna maskotka PIESEŁ (nie wzorowana na żadnej istniejącej postaci)."""
    extra = ""
    if state == "worry":
        extra = '<path d="M150 82 q6 10 0 16 q-6 -6 0 -16z" fill="#7dd3fc"/>'
    if state == "happy":
        extra = ('<path d="M34 70 l4 9 9 4 -9 4 -4 9 -4 -9 -9 -4 9 -4z" fill="#fbbf24"/>'
                 '<path d="M168 56 l3 6 6 3 -6 3 -3 6 -3 -6 -6 -3 6 -3z" fill="#fbbf24"/>')
    return f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 240">
  <path d="M40 110 Q34 40 100 30 Q166 40 160 110 L168 200 Q100 222 32 200 Z" fill="{_HAIR_D}"/>
  <path d="M52 232 Q56 188 100 184 Q144 188 148 232 Z" fill="{_SUIT}"/>
  <path d="M86 184 L100 206 L114 184 Z" fill="#fff"/>
  <path d="M100 198 l-14 8 4 12 10 -8 10 8 4 -12z" fill="{_RIBBON}"/>
  <rect x="90" y="166" width="20" height="24" rx="8" fill="{_SKIN}"/>
  <ellipse cx="100" cy="118" rx="52" ry="54" fill="{_SKIN}"/>
  <path d="M46 112 Q40 38 100 34 Q160 38 154 112 Q146 78 124 72 Q108 92 70 86 Q52 92 46 112Z" fill="{_HAIR}"/>
  <path d="M100 34 Q96 60 70 86" stroke="{_HAIR_D}" stroke-width="3" fill="none" opacity=".5"/>
  <circle cx="58" cy="132" r="9" fill="#ff9aa8" opacity=".45"/><circle cx="142" cy="132" r="9" fill="#ff9aa8" opacity=".45"/>
  {_eyes(state)}
  {_mouth(state)}
  <circle cx="40" cy="104" r="7" fill="{_RIBBON}"/><circle cx="160" cy="104" r="7" fill="{_RIBBON}"/>
  {extra}
</svg>"""


def _render_svg(svg: str | bytes, px: int) -> QPixmap:
    data = svg if isinstance(svg, (bytes, bytearray)) else svg.encode("utf-8")
    renderer = QSvgRenderer(QByteArray(data))
    pm = QPixmap(px, int(px * 1.2))
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    renderer.render(p)
    p.end()
    return pm


BUILTIN = "builtin"          # wbudowana maskotka
PRESET_DIR = ASSET_DIR / "presets"
_IMG_EXT = (".svg", ".png")


def _preset_dir(preset: str) -> Path | None:
    """Folder presetu; "" = pliki leżące bezpośrednio w assets/assistant/ (kompatybilność wstecz)."""
    if preset == BUILTIN:
        return None
    if preset in ("", "auto"):
        return ASSET_DIR
    return PRESET_DIR / preset


def _find_image(folder: Path | None, state: str) -> Path | None:
    if folder is None:
        return None
    for ext in _IMG_EXT:
        f = folder / f"{state}{ext}"
        if f.exists():
            return f
    return None


def list_presets() -> list[tuple[str, str]]:
    """[(id, nazwa)] - wbudowana, ewentualne własne pliki z głównego folderu i podfoldery presets/."""
    out = [(BUILTIN, "Wbudowana maskotka")]
    if _find_image(ASSET_DIR, "idle"):
        out.append(("auto", "Własna (assets/assistant)"))
    if PRESET_DIR.is_dir():
        for d in sorted(PRESET_DIR.iterdir(), key=lambda p: p.name.lower()):
            if d.is_dir() and _find_image(d, "idle"):
                name = d.name
                try:
                    name = str(json.loads((d / "preset.json").read_text(encoding="utf-8")).get("name") or name)
                except Exception:
                    _log.warning("Zignorowany blad", exc_info=True)
                out.append((d.name, name))
    return out


def default_preset() -> str:
    return "auto" if _find_image(ASSET_DIR, "idle") else BUILTIN


_META_CACHE: dict = {}


def preset_meta(preset: str) -> dict:
    """Zawartość `preset.json` (nazwa, "width" - szerokość awatara w px, "frames" - liczba klatek arkuszy)."""
    folder = _preset_dir(preset)
    if folder is None:
        return {}
    f = folder / "preset.json"
    try:
        stamp = f.stat().st_mtime
    except OSError:
        return {}
    cached = _META_CACHE.get(str(f))
    if cached and cached[0] == stamp:
        return cached[1]
    try:
        meta = json.loads(f.read_text(encoding="utf-8"))
        meta = meta if isinstance(meta, dict) else {}
    except (OSError, ValueError):
        meta = {}
    _META_CACHE[str(f)] = (stamp, meta)
    return meta


_DOG_HINTS = ("pies", "psiak", "piesel", "piesek", "dog", "szczeniak", "kundel")


def preset_persona(preset: str) -> str:
    """Kto mowi przy danym wygladzie: "piesel" (pies) albo "asystentka".
    Najpierw klucz "persona" z preset.json, a bez niego zgadujemy: arkusz ogona (tail_sheet)
    albo "pies"/"dog" w nazwie presetu = pies; wszystko inne (tez wbudowana postac) = asystentka."""
    from mini_erp.assistant_brain import ASSISTANT, DOG, PERSONA_KINDS
    meta = preset_meta(preset)
    kind = str(meta.get("persona", "")).strip().lower().replace("ł", "l")
    if kind in PERSONA_KINDS:
        return kind
    if kind in ("pies", "dog"):
        return DOG
    if kind in ("assistant", "asystent"):
        return ASSISTANT
    folder = _preset_dir(preset)
    if folder is not None and _find_image(folder, "tail_sheet"):
        return DOG
    label = f"{preset} {meta.get('name', '')}".lower().replace("ł", "l")
    return DOG if any(h in label for h in _DOG_HINTS) else ASSISTANT


def preset_width(preset: str) -> int:
    try:
        return max(48, min(320, int(preset_meta(preset).get("width", AVATAR_PX))))
    except (TypeError, ValueError):
        return AVATAR_PX


def load_avatar(state: str, px: int | None = None, preset: str | None = None) -> QPixmap:
    """Obrazek stanu z wybranego presetu; brakujący stan -> `idle` tego presetu; brak presetu ->
    wbudowana maskotka."""
    preset = default_preset() if preset is None else preset
    px = preset_width(preset) if px is None else px
    folder = _preset_dir(preset)
    f = _find_image(folder, state) or _find_image(folder, "idle")
    if f is not None:
        try:
            if f.suffix == ".png":
                pm = QPixmap(str(f))
                if not pm.isNull():
                    return pm.scaledToWidth(px, Qt.SmoothTransformation)
            else:
                return _render_svg(f.read_bytes(), px)
        except Exception:
            _log.warning("Zignorowany blad", exc_info=True)
    return _render_svg(mascot_svg(state), px)


def import_preset(source: str | Path, name: str | None = None) -> str:
    """Kopiuje preset z folderu albo ZIP-a do assets/assistant/presets/. Zwraca id presetu.
    Rzuca ValueError, gdy w źródle nie ma pliku idle.png/svg."""
    source = Path(source)
    base = re.sub(r"[^\w\- ]", "", name or source.stem, flags=re.UNICODE).strip() or "preset"
    target = PRESET_DIR / base
    n = 2
    while target.exists():
        target = PRESET_DIR / f"{base} {n}"
        n += 1
    tmp = PRESET_DIR / f".import_{int(time.time() * 1000)}"
    try:
        tmp.mkdir(parents=True)
        if source.is_dir():
            files = [f for f in source.iterdir() if f.is_file()]
            for f in files:
                if f.suffix.lower() in _IMG_EXT + (".json",):
                    shutil.copy2(f, tmp / f.name.lower())
        else:
            with zipfile.ZipFile(source) as z:
                for info in z.infolist():
                    leaf = Path(info.filename).name.lower()
                    if info.is_dir() or not leaf or Path(leaf).suffix not in _IMG_EXT + (".json",):
                        continue
                    if info.file_size > 20 * 1024 * 1024:
                        continue
                    (tmp / leaf).write_bytes(z.read(info))
        if _find_image(tmp, "idle") is None:
            raise ValueError("W paczce brakuje pliku idle.png lub idle.svg.")
        tmp.rename(target)
    finally:
        if tmp.exists():
            shutil.rmtree(tmp, ignore_errors=True)
    return target.name


def load_sheet(name: str, px: int | None = None, preset: str | None = None) -> list[QPixmap]:
    """Arkusz klatek `<name>_sheet.png` (klatki 5:6 obok siebie) -> lista klatek; pusta, gdy brak pliku."""
    preset = default_preset() if preset is None else preset
    px = preset_width(preset) if px is None else px
    folder = _preset_dir(preset)
    f = (folder / f"{name}_sheet.png") if folder is not None else None
    if f is None or not f.exists():
        return []
    sheet = QPixmap(str(f))
    if sheet.isNull() or sheet.height() <= 0:
        return []
    try:                                    # liczba klatek: preset.json -> proporcje stanu idle -> 5:6
        n = int(preset_meta(preset).get("frames", {}).get(name, 0))
    except (TypeError, ValueError, AttributeError):
        n = 0
    if n <= 0:
        idle = _find_image(folder, "idle")
        ref = QPixmap(str(idle)) if idle is not None and idle.suffix == ".png" else QPixmap()
        aspect = ref.width() / ref.height() if not ref.isNull() and ref.height() else 5 / 6
        n = max(1, round(sheet.width() / (sheet.height() * aspect)))
    w = sheet.width() // n
    frames = []
    for i in range(n):
        part = sheet.copy(QRect(i * w, 0, w, sheet.height()))
        frames.append(part.scaledToWidth(px, Qt.SmoothTransformation))
    return frames


class _AvatarView(QWidget):
    """Rysuje klatkę awatara z przesunięciem i przechyłem (animacja bez zmiany układu okna)."""
    PAD = 9

    def __init__(self) -> None:
        super().__init__()
        self._pm: QPixmap | None = None
        self._overlay: QPixmap | None = None
        self._dx = self._dy = self._rot = 0.0
        self._zzz: float | None = None          # faza „z-z-z” (None = bez)

    def set_size_for(self, pm: QPixmap) -> None:
        self.setFixedSize(pm.width() + 2 * self.PAD, pm.height() + 2 * self.PAD)

    def set_frame(self, pm, overlay=None, dx: float = 0.0, dy: float = 0.0, rot: float = 0.0,
                  zzz: float | None = None) -> None:
        key = (id(pm), id(overlay), round(dx, 1), round(dy, 1), round(rot, 1),
               None if zzz is None else round(zzz, 1))
        if key == getattr(self, "_key", None):
            return
        self._key = key
        self._pm, self._overlay, self._dx, self._dy, self._rot = pm, overlay, dx, dy, rot
        self._zzz = zzz
        self.update()

    def paintEvent(self, _event) -> None:
        if self._pm is None:
            return
        p = QPainter(self)
        p.setRenderHints(QPainter.SmoothPixmapTransform | QPainter.Antialiasing)
        w, h = self.width(), self.height()
        p.translate(w / 2 + self._dx, h - self.PAD + self._dy)
        p.rotate(self._rot)                       # obrót wokół dolnego środka (łapki na „podłodze”)
        for pm in (self._pm, self._overlay):
            if pm is not None:
                p.drawPixmap(-pm.width() // 2, -pm.height(), pm)
        if self._zzz is not None:                  # unoszące się „z” nad głową
            p.resetTransform()
            for i in range(3):
                ph = (self._zzz + i / 3) % 1.0
                f = QFont("Segoe UI", 8 + i * 3, QFont.Bold)
                p.setFont(f)
                c = QColor("#6d5bd0")
                c.setAlphaF(max(0.0, 1 - ph))
                p.setPen(c)
                p.drawText(int(w * 0.62 + ph * 14), int(h * 0.30 - ph * 26), "z" if i == 0 else "Z")
        p.end()


# --------------------------------------------------------------------------- widżet

class _Bubble(QLabel):
    def __init__(self, parent: QWidget) -> None:
        super().__init__(parent)
        self.setWordWrap(True)
        self.setFixedWidth(250)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet("QLabel{background:#ffffff;color:#1f2547;border:1px solid #c7cbe8;"
                           "border-radius:12px;padding:9px 12px;font-size:13px;}")
        self.hide()


class AssistantWidget(QWidget):
    """Pływająca asystentka w prawym dolnym rogu okna-rodzica."""

    def __init__(self, parent: QWidget, on_open_todo: Callable | None = None,
                 on_edit_texts: Callable | None = None, content=None, on_ask: Callable | None = None,
                 on_card_questions: Callable | None = None) -> None:
        super().__init__(parent)
        self._settings = QSettings("PIESEL", "assistant")
        self.content = content if content is not None else AssistantContent()
        self._on_edit_texts = on_edit_texts
        self._on_ask = on_ask
        self._on_card_questions = on_card_questions       # () -> [(pytanie, () -> (tekst, akcja))]
        self._player = None
        self._on_open_todo = on_open_todo
        self._bubble_action: Callable | None = None
        self._last_spoken = 0.0
        self._last_key = ""
        self._state = "idle"
        self._pixmaps: dict[str, QPixmap] = {}
        self._preset = self._settings.value("preset", "", type=str) or default_preset()
        if self._preset not in {pid for pid, _ in list_presets()}:
            self._preset = default_preset()
        self._persona_listeners: list[Callable[[str], None]] = []
        self.content.persona = self.persona_kind()
        self._sheets: dict[str, list[QPixmap]] = {}
        self._blink_until = 0.0
        self._last_activity = time.monotonic()
        self._sleeping = False
        self._todo_count = 0
        self._state_since = time.monotonic()
        self._speak_until = 0.0
        self._reaction_times: dict[str, float] = {}

        self._avatar = _AvatarView()
        self._avatar.setCursor(Qt.PointingHandCursor)
        self._avatar.setToolTip("Asystentka PIESEŁ — kliknij: opcje, przeciągnij: przesuń")
        self._bubble = _Bubble(self)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(4)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(self._bubble)
        lay.addLayout(row)
        row2 = QHBoxLayout()
        row2.addStretch(1)
        row2.addWidget(self._avatar)
        lay.addLayout(row2)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setMinimumWidth(300)          # miejsce na dymek obok awatara

        self._hide_timer = QTimer(self, singleShot=True, timeout=self._hide_bubble)
        self._blink_timer = QTimer(self, timeout=self._blink)
        self._blink_timer.start(4500)
        self._anim_timer = QTimer(self, timeout=self._tick)      # ~30 kl./s, tylko gdy widoczna
        self._anim_timer.setInterval(33)
        self._minute_timer = QTimer(self, timeout=self._minute_tick)      # bezczynność, podsumowanie dnia
        self._minute_timer.start(15_000)
        self._activity = _ActivityFilter(self)
        QApplication.instance().installEventFilter(self._activity)
        self._focus_shortcut = QShortcut(QKeySequence("Ctrl+Alt+F"), parent, activated=self.toggle_focus)
        self._ambient_timer = QTimer(self, singleShot=True, timeout=self._ambient)
        self.restart_ambient()
        self._set_state("idle")

        self._reposition_filter = _ResizeFilter(self)
        parent.installEventFilter(self._reposition_filter)
        self._avatar.mousePressEvent = self._avatar_press
        self._avatar.mouseMoveEvent = self._avatar_move
        self._avatar.mouseReleaseEvent = self._avatar_release
        self._drag_origin: QPoint | None = None
        self._drag_moved = False
        self._bubble.mousePressEvent = self._bubble_clicked
        self.apply_enabled()

    # ---------------------------------------------------------------- ustawienia

    def is_enabled(self) -> bool:
        return self._settings.value("enabled", True, type=bool)

    def set_enabled(self, value: bool) -> None:
        self._settings.setValue("enabled", bool(value))
        self.apply_enabled()

    def apply_enabled(self) -> None:
        self.setVisible(self.is_enabled())
        if self.is_enabled():
            self.reposition()

    def mute_for(self, seconds: int) -> None:
        self._settings.setValue("muted_until", time.time() + seconds)
        self._hide_bubble()

    def _muted(self) -> bool:
        return self.focus_on() or time.time() < float(self._settings.value("muted_until", 0.0, type=float))

    def focus_on(self) -> bool:
        return self._settings.value("focus", False, type=bool)

    def toggle_focus(self) -> None:
        """Tryb skupienia: asystentka milczy (nawet o ważnych sprawach), dopóki go nie wyłączysz."""
        on = not self.focus_on()
        if on:
            self.say("Tryb skupienia włączony. Ani słowa. 🎯 (Ctrl+Alt+F wyłącza)", "talk", seconds=4)
            self._settings.setValue("focus", True)
        else:
            self._settings.setValue("focus", False)
            self.say("Koniec skupienia — jestem znowu do dyspozycji." + (" 🐾" if self.persona_kind() == "piesel" else ""),
                     "happy", seconds=5)

    def _min_gap(self) -> float:
        return float(self.content.settings.get("min_gap_minutes", MIN_GAP_SECONDS // 60)) * 60

    # ---------------------------------------------------------------- wygląd / stany

    COMPACT_SCALE = 0.6

    # Klucz "compact_v2" (zamiast "compact"): domyslnie mniejsza postac takze u osob,
    # ktore maja juz zapisane stare ustawienie - mozna to wylaczyc w menu asystentki.
    def compact_on(self) -> bool:
        return self._settings.value("compact_v2", True, type=bool)

    def set_compact(self, value: bool) -> None:
        """Mniejsza postac - mniej zaslania tresc programu."""
        self._settings.setValue("compact_v2", bool(value))
        self._pixmaps.clear()
        self._sheets.clear()
        self._set_state(self._state)
        self.reposition()

    def _px(self) -> int:
        base = preset_width(self._preset)
        return max(48, int(base * self.COMPACT_SCALE)) if self.compact_on() else base

    def _pixmap(self, state: str) -> QPixmap:
        if state not in self._pixmaps:
            self._pixmaps[state] = load_avatar(state, self._px(), preset=self._preset)
        return self._pixmaps[state]

    def _sheet(self, name: str) -> list[QPixmap]:
        if name not in self._sheets:
            self._sheets[name] = load_sheet(name, self._px(), preset=self._preset)
        return self._sheets[name]

    # ---------------------------------------------------------------- presety wyglądu

    def preset(self) -> str:
        return self._preset

    def persona_kind(self) -> str:
        """"asystentka" albo "piesel" - zalezy od wybranego wygladu (preset_persona)."""
        return preset_persona(self._preset)

    def on_persona_changed(self, callback: Callable[[str], None]) -> None:
        """Rejestruje funkcje wolana po zmianie postaci (np. okno rozmowy zmienia sposob mowienia)."""
        self._persona_listeners.append(callback)

    def set_preset(self, preset: str, announce: bool = True) -> None:
        if preset not in {pid for pid, _ in list_presets()}:
            return
        before = self.persona_kind()
        self._preset = preset
        self._settings.setValue("preset", preset)
        self._pixmaps.clear()
        self._sheets.clear()
        self._set_state("idle")
        kind = self.persona_kind()
        self.content.persona = kind
        if kind != before:
            for cb in list(self._persona_listeners):
                try:
                    cb(kind)
                except Exception:
                    _log.warning("Zignorowany blad", exc_info=True)
        if announce:
            self.say("Nowy wygląd! Jak wypadam? 😄" if kind != "piesel" else "Nowa sierść! Jak wypadam? 🐕", "happy", seconds=5)

    def import_preset_dialog(self, as_zip: bool) -> None:
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        if as_zip:
            src, _ = QFileDialog.getOpenFileName(self, "Import presetu asystentki (ZIP)", "", "Paczka ZIP (*.zip)")
        else:
            src = QFileDialog.getExistingDirectory(self, "Wybierz folder z plikami idle/blink/talk/happy/worry")
        if not src:
            return
        try:
            new_id = import_preset(src)
        except Exception as exc:
            QMessageBox.warning(self, "Import presetu", f"Nie udało się zaimportować presetu:\n{exc}")
            return
        self.set_preset(new_id)

    def open_presets_folder(self) -> None:
        from PySide6.QtGui import QDesktopServices
        PRESET_DIR.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(PRESET_DIR)))

    def animations_on(self) -> bool:
        return self._settings.value("animations", True, type=bool)

    def set_animations(self, value: bool) -> None:
        self._settings.setValue("animations", bool(value))
        self._sync_timer()
        self._tick()

    def _sync_timer(self) -> None:
        if self.isVisible() and self.animations_on():
            if not self._anim_timer.isActive():
                self._anim_timer.start()
        else:
            self._anim_timer.stop()

    def showEvent(self, event) -> None:
        super().showEvent(event)
        self._sync_timer()

    def hideEvent(self, event) -> None:
        super().hideEvent(event)
        self._anim_timer.stop()

    def _sleep_frame(self) -> QPixmap:
        """Klatka snu: plik `sleep`, w razie braku `blink` (oczy zamknięte), wbudowana maskotka ma własną."""
        folder = _preset_dir(self._preset)
        if folder is None:
            return self._pixmap("sleep")
        for name in ("sleep", "blink"):
            if _find_image(folder, name):
                return self._pixmap(name)
        return self._pixmap("idle")

    def _set_state(self, state: str) -> None:
        if state != "sleep":
            self._sleeping = False
        self._state = state
        self._state_since = time.monotonic()
        pm = self._pixmap(state)
        self._avatar.set_size_for(pm)
        self._tick()
        self.adjustSize()
        self.reposition()

    def _blink(self) -> None:
        if self._state == "idle" and self.isVisible() and self.animations_on():
            self._blink_until = time.monotonic() + 0.22
        elif self._state == "idle" and self.isVisible():
            self._blink_until = time.monotonic() + 0.14
            QTimer.singleShot(160, self._tick)

    def _tick(self) -> None:
        """Wybiera klatkę i ruch dla bieżącego stanu (wywoływane przez timer i przy zmianie stanu)."""
        now = time.monotonic()
        anim = self.animations_on()
        state, dx, dy, rot, overlay, zzz = self._state, 0.0, 0.0, 0.0, None, None
        frame = self._pixmap(state)
        if state == "idle":
            if now < self._blink_until:
                sheet = self._sheet("blink")
                if sheet and anim:
                    k = 1 - (self._blink_until - now) / 0.22
                    frame = sheet[min(len(sheet) - 1, max(0, int(k * len(sheet))))]
                else:
                    frame = self._pixmap("blink")
            if anim:
                dy = -(1 - math.cos(2 * math.pi * now / 3.0)) / 2 * 3.0         # unoszenie 3 px / 3 s
        elif state == "talk" and anim:
            sheet = self._sheet("talk")
            if sheet:
                frame = sheet[int(now * 7) % len(sheet)]
            else:
                frame = self._pixmap("talk" if int(now * 6) % 2 == 0 else "idle")
            dy = -abs(math.sin(2 * math.pi * now * 1.5)) * 2.0
        elif state == "happy" and anim:
            dy = -abs(math.sin(2 * math.pi * now * 2.0)) * 7.0                  # podskoki
            rot = math.sin(2 * math.pi * now * 3.0) * 3.0
            tail = self._sheet("tail")
            if tail:
                overlay = tail[int(now * 8) % len(tail)]
        elif state == "sleep":
            frame = self._sleep_frame()
            dy = -(1 - math.cos(2 * math.pi * now / 4.0)) / 2 * 2.0 if anim else 0.0      # oddech
            zzz = (now / 3.0) % 1.0 if anim else 0.3
        elif state == "worry" and anim:
            age = now - self._state_since
            dx = math.sin(age * 38) * 3.0 * max(0.0, 1 - age / 0.8)             # krótkie drżenie
            dy = -(1 - math.cos(2 * math.pi * now / 4.0)) / 2 * 1.5
        self._avatar.set_frame(frame, overlay, dx, dy, rot, zzz)

    def _margins(self) -> tuple[int, int]:
        """Odstęp awatara od prawej i dolnej krawędzi okna (zapamiętywany po przeciągnięciu)."""
        return (int(self._settings.value("margin_right", 18)), int(self._settings.value("margin_bottom", 30)))

    def reposition(self) -> None:
        parent = self.parentWidget()
        if parent is None:
            return
        self.adjustSize()
        right, bottom = self._margins()
        x = min(max(0, parent.width() - self.width() - right), max(0, parent.width() - self.width()))
        y = min(max(0, parent.height() - self.height() - bottom), max(0, parent.height() - self.height()))
        self.move(x, y)
        self.raise_()
        QTimer.singleShot(0, self._update_mask)

    def _update_mask(self) -> None:
        """Widzet jest prostokatem wiekszym niz postac (miejsce na dymek). Bez maski jego
        przezroczysta czesc przechwytywala klikniecia - przyciski pod nia nie dzialaly.
        Maska = tylko awatar i (gdy widoczny) dymek."""
        from PySide6.QtGui import QRegion
        region = QRegion(self._avatar.geometry())
        if self._bubble.isVisible():
            region = region.united(QRegion(self._bubble.geometry()))
        self.setMask(region)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._update_mask()

    def reset_position(self) -> None:
        self._settings.remove("margin_right")
        self._settings.remove("margin_bottom")
        self.reposition()

    # --- przeciąganie myszą (klik bez ruchu otwiera menu) ---

    def _avatar_press(self, event) -> None:
        if event.button() == Qt.RightButton:
            self._drag_origin, self._drag_moved = None, False
        if event.button() == Qt.LeftButton:
            self._drag_origin = event.globalPosition().toPoint()
            self._drag_moved = False
            self._avatar.setCursor(Qt.ClosedHandCursor)

    def _avatar_move(self, event) -> None:
        if self._drag_origin is None:
            return
        pos = event.globalPosition().toPoint()
        if not self._drag_moved and (pos - self._drag_origin).manhattanLength() < 6:
            return
        self._drag_moved = True
        parent = self.parentWidget()
        local = parent.mapFromGlobal(pos)
        # awatar ma podążać za kursorem: kotwiczymy go prawym-dolnym rogiem widżetu
        right = parent.width() - local.x() - self._avatar.width() // 2
        bottom = parent.height() - local.y() - self._avatar.height() // 2
        right = min(max(0, right), max(0, parent.width() - self.width()))
        bottom = min(max(0, bottom), max(0, parent.height() - self.height()))
        self._settings.setValue("margin_right", int(right))
        self._settings.setValue("margin_bottom", int(bottom))
        self.reposition()

    def _avatar_release(self, event) -> None:
        moved, self._drag_origin = self._drag_moved, None
        self._avatar.setCursor(Qt.PointingHandCursor)
        if not moved and event.button() == Qt.LeftButton:
            self._avatar_clicked(event)
        elif not moved and event.button() == Qt.RightButton:
            self.ask_card_menu()

    # ---------------------------------------------------------------- mówienie

    def say(self, text: str, mood: str = "talk", action: Callable | None = None, seconds: int = 14,
            audio=None) -> None:
        """Pokazuje dymek (klik w dymek wykonuje `action`); `audio` - ścieżka nagrania do odtworzenia."""
        if not self.is_enabled():
            return
        if audio:
            self.play_audio(audio)
        self._bubble_action = action
        self._bubble.setText(text + ("\n▸ kliknij, aby przejść" if action else ""))
        self._bubble.show()
        self.reposition()                       # dymek zmienia rozmiar widzetu - przelicz polozenie i maske
        self._set_state(mood if mood in STATES else "talk")
        self._hide_timer.start(seconds * 1000)
        self._last_spoken = time.time()
        if mood == "talk":
            ms = int(min(6000, max(1500, len(text) * 55)))          # mówi tak długo, jak długi jest tekst
            QTimer.singleShot(ms, lambda: self._state == "talk" and self._set_state("idle"))
        elif mood == "happy":
            QTimer.singleShot(4000, lambda: self._state == "happy" and self._set_state("idle"))

    def suggest(self, key: str, text: str, mood: str = "worry", action: Callable | None = None) -> bool:
        """Samodzielna podpowiedź - z ograniczeniami (wyciszenie, odstęp, brak okna dialogowego,
        ta sama sprawa tylko raz na sesję). Zwraca True, gdy się odezwała."""
        if not self.is_enabled() or self._muted() or key == self._last_key:
            return False
        if QApplication.activeModalWidget() is not None:
            return False
        if time.time() - self._last_spoken < self._min_gap() and self._last_spoken:
            return False
        self._last_key = key
        self.say(text, mood, action)
        return True

    def _can_interrupt(self) -> bool:
        """Dymek sprzed chwili (np. powitanie) nie blokuje reakcji na to, co użytkownik właśnie robi:
        wolno go zastąpić, gdy wisi już ponad 4 s."""
        return (not self._bubble.isVisible()) or time.time() - self._last_spoken > 4

    def contextual(self, key: str, text: str, mood: str = "worry", action: Callable | None = None,
                   cooldown_min: int | None = None) -> bool:
        """Podpowiedź z aktualnymi danymi (np. po wejściu do zakładki). Własny odstęp na klucz,
        brak nad oknem dialogowym i nad trwającym dymkiem, respektuje wyciszenie."""
        if not self.is_enabled() or self._muted() or not self._can_interrupt():
            return False
        if QApplication.activeModalWidget() is not None:
            return False
        now = time.time()
        if cooldown_min is None:
            cooldown_min = float(self.content.settings.get("context_cooldown_minutes", 15))
        if now - float(self._reaction_times.get("ctx:" + key, 0.0)) < cooldown_min * 60:
            return False
        self._reaction_times["ctx:" + key] = now
        self.say(text, mood, action, seconds=8)
        return True

    def react(self, key: str, text: str, mood: str = "happy", action: Callable | None = None) -> bool:
        """Krótka reakcja na to, co użytkownik właśnie zrobił (sprzedaż, produkcja). Nie podlega
        30-minutowemu odstępowi, ale respektuje wyciszenie i ma własny 20-sekundowy bezpiecznik."""
        if not self.is_enabled() or self._muted():
            return False
        now = time.time()
        if now - float(self._reaction_times.get(key, 0.0)) < 20:
            return False
        self._reaction_times[key] = now
        self.say(text, mood, action, seconds=9)
        return True

    def event(self, kind: str, mood: str = "happy", action: Callable | None = None, polite: bool = False,
              fmt: dict | None = None) -> bool:
        """Reakcja na zdarzenie z edytowalnego zestawu tekstów (np. event:sale, tab:<zakładka>).
        polite=True stosuje te same ograniczenia co samodzielne podpowiedzi (odstęp, brak okna dialogowego)."""
        if isinstance(kind, QEvent):                  # zdarzenia Qt (show/hide/resize...) idą do QWidget
            return super().event(kind)
        entry = self.content.for_kind(kind)
        if entry is None or not self.is_enabled() or self._muted():
            return False
        if polite:
            if QApplication.activeModalWidget() is not None or kind == self._last_key:
                return False
            if self._last_spoken and time.time() - self._last_spoken < self._min_gap():
                return False
            self._last_key = kind
        else:
            now = time.time()
            if now - float(self._reaction_times.get(kind, 0.0)) < 20:
                return False
            self._reaction_times[kind] = now
        text = entry["text"]
        if fmt:
            try:
                text = text.format_map(_SafeDict(fmt))
            except (ValueError, IndexError, KeyError):
                pass
        self.say(text, mood, action, seconds=9 if not polite else 14, audio=self.content.audio_path(entry))
        return True

    # ---------------------------------------------------------------- bezczynność, licznik dnia, podsumowanie

    def note_activity(self) -> None:
        """Wywoływane przy każdym ruchu myszy/klawiszu w aplikacji (filtr zdarzeń)."""
        now = time.monotonic()
        idle_for = now - self._last_activity
        self._last_activity = now
        if self._sleeping:
            self._sleeping = False
            self._set_state("idle")
            limit = float(self.content.settings.get("idle_minutes", 10)) * 60
            if idle_for >= limit * 1.5 and not self._bubble.isVisible():
                self.event("event:welcome_back", "happy", self._on_open_todo)

    def set_todo_count(self, n: int) -> None:
        self._todo_count = int(n)

    def _today_counts(self) -> dict:
        try:
            data = json.loads(self._settings.value("counts", "{}", type=str))
        except ValueError:
            data = {}
        return data.get("kinds", {}) if data.get("day") == date.today().isoformat() else {}

    def count(self, kind: str) -> None:
        """Zlicza zdarzenie z dzisiejszego dnia (sprzedaż, produkcja) i chwali za okrągłe liczby."""
        kinds = self._today_counts()
        kinds[kind] = int(kinds.get(kind, 0)) + 1
        self._settings.setValue("counts", json.dumps({"day": date.today().isoformat(), "kinds": kinds}))
        n = kinds[kind]
        if n in MILESTONES.get(kind, ()):
            QTimer.singleShot(1800, lambda: self.event("event:milestone", "happy", fmt={"n": n, "what": _WHAT.get(kind, kind)}))

    def _minute_tick(self) -> None:
        if not self.is_enabled():
            return
        now = time.monotonic()
        limit = float(self.content.settings.get("idle_minutes", 10)) * 60
        if (limit > 0 and not self._sleeping and self._state == "idle" and not self._bubble.isVisible()
                and now - self._last_activity >= limit):
            self._sleeping = True
            self._set_state("sleep")
        self._maybe_summary()

    def _maybe_summary(self) -> None:
        hour = int(self.content.settings.get("summary_hour", 16))
        today = date.today().isoformat()
        if hour >= 24 or time.localtime().tm_hour < hour or self._settings.value("summary_day", "", type=str) == today:
            return
        if self._muted() or self._sleeping or QApplication.activeModalWidget() is not None:
            return
        kinds = self._today_counts()
        sales, prod = int(kinds.get("sale", 0)), int(kinds.get("production", 0))
        if not (sales or prod or self._todo_count):
            self._settings.setValue("summary_day", today)
            return
        if self.event("event:summary", "talk", self._on_open_todo,
                      fmt={"sales": sales, "production": prod, "todo": self._todo_count}):
            self._settings.setValue("summary_day", today)

    def whats_new(self, key: str, text: str, action: Callable | None = None) -> bool:
        """Jednorazowa wiadomość „co nowego” po aktualizacji (pokazuje się raz na klucz)."""
        seen = set(str(self._settings.value("whatsnew_seen", "", type=str)).split("|")) - {""}
        if key in seen or not self.is_enabled() or QApplication.activeModalWidget() is not None:
            return False
        seen.add(key)
        self._settings.setValue("whatsnew_seen", "|".join(sorted(seen)))
        self.say("🆕 " + text, "happy", action, seconds=18)
        return True

    # ---------------------------------------------------------------- teksty cykliczne

    def restart_ambient(self) -> None:
        """Planuje następną cykliczną odzywkę (interwał z ustawień ±20%, żeby nie było to „co do sekundy”)."""
        minutes = max(2, int(self.content.settings.get("interval_minutes", 25)))
        ms = int(minutes * 60_000 * random.uniform(0.8, 1.2))
        self._ambient_timer.start(ms)

    def _ambient(self) -> None:
        try:
            busy = (not self.is_enabled() or self._muted() or self._bubble.isVisible()
                    or QApplication.activeModalWidget() is not None
                    or (self._last_spoken and time.time() - self._last_spoken < 120))
            if not busy:
                entry = self.content.pick(("tip", "fun"))
                if entry is not None:
                    self.say(("💡 " if entry["kind"] == "tip" else "💬 ") + entry["text"], "talk", seconds=14,
                             audio=self.content.audio_path(entry))
        finally:
            self.restart_ambient()

    # ---------------------------------------------------------------- głos

    def voice_enabled(self) -> bool:
        return bool(self.content.settings.get("voice_enabled", True))

    def play_audio(self, path, force: bool = False, volume: int | None = None) -> None:
        """Odtwarza nagranie. Nigdy nie przerywa pracy: każdy błąd odtwarzania jest po cichu pomijany."""
        if not (force or self.voice_enabled()):
            return
        path = Path(path)
        if not path.exists():
            return
        vol = int(volume if volume is not None else self.content.settings.get("volume", 70))
        try:
            from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer
            if self._player is None:
                self._audio_out = QAudioOutput(self)
                self._player = QMediaPlayer(self)
                self._player.setAudioOutput(self._audio_out)
            self._audio_out.setVolume(max(0, min(100, vol)) / 100.0)
            self._player.stop()
            self._player.setSource(QUrl.fromLocalFile(str(path)))
            self._player.play()
            return
        except Exception:
            self._player = None
        if sys.platform == "win32" and path.suffix.lower() == ".wav":
            try:
                import winsound
                winsound.PlaySound(str(path), winsound.SND_FILENAME | winsound.SND_ASYNC)
            except Exception:
                _log.warning("Zignorowany blad", exc_info=True)

    def tips_enabled(self) -> bool:
        return self._settings.value("tips", True, type=bool)

    def _set_voice(self, value: bool) -> None:
        self.content.settings["voice_enabled"] = bool(value)
        self.content.save()

    def set_tips_enabled(self, value: bool) -> None:
        self._settings.setValue("tips", bool(value))

    def tab_tip(self, tab: str) -> bool:
        """Wskazówka zakładki (edytowalna) - raz, przy pierwszym wejściu."""
        entry = self.content.for_kind(f"tab:{tab}")
        return bool(entry) and self.tip(f"tab:{tab}", entry["text"], self.content.audio_path(entry))

    def tip(self, key: str, text: str, audio=None) -> bool:
        """Wskazówka pokazywana tylko raz (na zakładkę/funkcję) i tylko gdy asystentka jest „wolna”."""
        seen = set(str(self._settings.value("tips_seen", "", type=str)).split("|")) - {""}
        if not (self.is_enabled() and self.tips_enabled()) or self._muted() or key in seen:
            return False
        if QApplication.activeModalWidget() is not None or not self._can_interrupt():
            return False
        seen.add(key)
        self._settings.setValue("tips_seen", "|".join(sorted(seen)))
        self.say("💡 " + text, "talk", seconds=12, audio=audio)
        return True

    def _hide_bubble(self) -> None:
        self._bubble.hide()
        self._bubble_action = None
        self._set_state("idle")
        self._update_mask()

    def dismiss_stale(self, min_age: float = 1.5) -> None:
        """Przejście do innego modułu: dymek dotyczący poprzedniego ekranu znika, żeby nie zasłaniał nowej treści."""
        if self._bubble.isVisible() and time.time() - self._last_spoken >= min_age:
            self._hide_bubble()

    def hide_greeting(self) -> None:
        """Chowa powitanie po kilku sekundach - chyba że w międzyczasie powiedziała coś nowego."""
        if self._bubble.isVisible() and time.time() - self._last_spoken >= 5.5:
            self._hide_bubble()

    # ---------------------------------------------------------------- klik

    def _bubble_clicked(self, _event) -> None:
        action, self._bubble_action = self._bubble_action, None
        self._hide_bubble()
        if action:
            action()

    # ---------------------------------------------------------------- pytania o bieżącą kartę

    def _card_entries(self) -> list:
        if not self._on_card_questions:
            return []
        try:
            return list(self._on_card_questions())
        except Exception:
            return []

    def answer(self, result) -> None:
        """Wypowiada odpowiedź (tekst, akcja) w dymku; czas wyświetlania rośnie z długością tekstu."""
        text, action = result
        self.say(text, "talk", action, seconds=int(min(40, max(10, 5 + len(text) / 12))))

    def show_choices(self, entries: list, title: str | None = None) -> None:
        """Podręczna lista wyborów [(etykieta, wywołanie)] przy kursorze."""
        from PySide6.QtGui import QCursor
        menu = QMenu(self)
        if title:
            head = menu.addAction(title)
            head.setEnabled(False)
            menu.addSeparator()
        for label, handler in entries:
            menu.addAction(label).triggered.connect(lambda _=False, h=handler: h())
        menu.exec(QCursor.pos())

    def ask_card_menu(self) -> None:
        """Prawy klik na asystentce: pytania dopasowane do bieżącej karty."""
        entries = self._card_entries()
        if not entries:
            self.say("Na tej karcie nie mam żadnych pytań. Kliknij mnie lewym przyciskiem po resztę opcji.", "worry", seconds=6)
            return
        self.show_choices([(q, (lambda f=fn: self.answer(f()))) for q, fn in entries], "❓ Zapytaj o tę kartę")

    def _avatar_clicked(self, event) -> None:
        menu = QMenu(self)
        entries = self._card_entries()
        if entries:
            ask = menu.addMenu("❓  Zapytaj o tę kartę   (prawy klik)")
            for q, fn in entries:
                ask.addAction(q).triggered.connect(lambda _=False, f=fn: self.answer(f()))
        if self._on_ask:
            who = "pieseła" if self.persona_kind() == "piesel" else "asystentkę"
            menu.addAction(f"🔎  Zapytaj {who}…").triggered.connect(self._on_ask)
        if self._on_open_todo:
            menu.addAction("📋  Co dziś do zrobienia?").triggered.connect(self._on_open_todo)
        menu.addAction("🤫  Wycisz na godzinę").triggered.connect(lambda: self.mute_for(3600))
        focus = menu.addAction("🎯  Tryb skupienia (cisza)   Ctrl+Alt+F")
        focus.setCheckable(True)
        focus.setChecked(self.focus_on())
        focus.triggered.connect(lambda _=False: self.toggle_focus())
        menu.addAction("😴  Wycisz do końca dnia").triggered.connect(lambda: self.mute_for(8 * 3600))
        menu.addSeparator()
        if self._on_edit_texts:
            menu.addAction("✎  Edytuj teksty i głosy…").triggered.connect(self._on_edit_texts)
        voice = menu.addAction("🔊  Odtwarzaj głos")
        voice.setCheckable(True)
        voice.setChecked(self.voice_enabled())
        voice.toggled.connect(self._set_voice)
        look = menu.addMenu("🎭  Wygląd")
        from PySide6.QtGui import QActionGroup, QIcon
        group = QActionGroup(look)
        group.setExclusive(True)
        for pid, label in list_presets():
            act = look.addAction(QIcon(load_avatar("idle", 40, pid)), label)
            act.setCheckable(True)
            act.setChecked(pid == self._preset)
            group.addAction(act)
            act.triggered.connect(lambda _=False, p=pid: self.set_preset(p))
        look.addSeparator()
        look.addAction("＋  Importuj preset z pliku ZIP…").triggered.connect(lambda: self.import_preset_dialog(True))
        look.addAction("＋  Importuj preset z folderu…").triggered.connect(lambda: self.import_preset_dialog(False))
        look.addAction("📂  Otwórz folder presetów").triggered.connect(self.open_presets_folder)
        anim = menu.addAction("🎞  Animacje")
        anim.setCheckable(True)
        anim.setChecked(self.animations_on())
        anim.toggled.connect(self.set_animations)
        tips = menu.addAction("💡  Wskazówki przy pierwszym użyciu")
        tips.setCheckable(True)
        tips.setChecked(self.tips_enabled())
        tips.toggled.connect(self.set_tips_enabled)
        compact = menu.addAction("🔍  Mniejsza postać (mniej zasłania)")
        compact.setCheckable(True)
        compact.setChecked(self.compact_on())
        compact.toggled.connect(self.set_compact)
        menu.addAction("↺  Przywróć położenie").triggered.connect(self.reset_position)
        menu.addAction("Ukryj asystentkę").triggered.connect(lambda: self.set_enabled(False))
        menu.exec(self._avatar.mapToGlobal(QPoint(0, self._avatar.height())))


class _SafeDict(dict):
    def __missing__(self, key):
        return "{" + key + "}"


class _ActivityFilter(QObject):
    """Podsłuchuje aktywność użytkownika w całej aplikacji (do usypiania i „witaj z powrotem”)."""
    _TYPES = (QEvent.MouseMove, QEvent.MouseButtonPress, QEvent.KeyPress, QEvent.Wheel)

    def __init__(self, widget: AssistantWidget) -> None:
        super().__init__(widget)
        self._w = widget

    def eventFilter(self, obj, event):
        if event.type() in self._TYPES:
            self._w.note_activity()
        return False


class _ResizeFilter(QObject):
    def __init__(self, widget: AssistantWidget) -> None:
        super().__init__(widget)
        self._w = widget

    def eventFilter(self, obj, event):
        if event.type() in (QEvent.Resize, QEvent.Show):
            self._w.reposition()
        return False


def greeting() -> str:
    hour = time.localtime().tm_hour
    if hour < 11:
        return "Dzień dobry! Miłego dnia w PIESEŁ 🌞"
    if hour < 18:
        return "Cześć! Gdybyś czegoś szukał, kliknij mnie."
    return "Dobry wieczór! Pamiętaj o kopii zapasowej 💾"
