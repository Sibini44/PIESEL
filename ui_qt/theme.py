from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path


@dataclass
class Theme:
    """Kazdy motyw to po prostu zestaw kolorow. built_in=True oznacza, ze
    motywu nie mozna usunac ani nadpisac (wbudowane domyslne motywy)."""

    name: str
    background: str
    panel_background: str
    text: str
    muted_text: str
    accent: str
    accent_hover: str
    accent_text: str
    header_background: str
    border: str
    danger: str
    danger_hover: str
    stat_palette: list[str] = field(default_factory=list)
    built_in: bool = False

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(data: dict) -> "Theme":
        known_fields = {f for f in Theme.__dataclass_fields__}
        cleaned = {k: v for k, v in data.items() if k in known_fields}
        return Theme(**cleaned)


# Domyslny motyw "Wyrazisty" jest celowo bardziej kontrastowy/kolorowy niz
# pierwotna wersja tkinter (przygaszony teal na szarym tle) - to byla wprost
BUILT_IN_THEMES: list[Theme] = [
    # --- Jasne ---
    Theme(
        name="Wyrazisty",
        background="#eef0fb", panel_background="#ffffff",
        text="#1b1f3b",       muted_text="#5b5f86",
        accent="#4f46e5",     accent_hover="#4338ca", accent_text="#ffffff",
        header_background="#dfe3fb", border="#c7cbf0",
        danger="#e0344c",     danger_hover="#c22a40",
        stat_palette=["#4f46e5","#0891b2","#d97706","#16a34a","#db2777","#7c3aed"],
        built_in=True,
    ),
    Theme(
        name="Klasyczny",
        background="#f4f6f8", panel_background="#ffffff",
        text="#1f2933",       muted_text="#627d98",
        accent="#0b7285",     accent_hover="#095d6b", accent_text="#ffffff",
        header_background="#d9e2ec", border="#cbd2d9",
        danger="#c0392b",     danger_hover="#992d22",
        stat_palette=["#0b7285","#2c7a7b","#285e61","#1d4044","#065666","#234e52"],
        built_in=True,
    ),
    Theme(
        name="Morski",
        background="#e8f4f8", panel_background="#ffffff",
        text="#0c3547",       muted_text="#4a7c8e",
        accent="#0284c7",     accent_hover="#0369a1", accent_text="#ffffff",
        header_background="#bae6fd", border="#7dd3fc",
        danger="#dc2626",     danger_hover="#b91c1c",
        stat_palette=["#0284c7","#0891b2","#06b6d4","#0e7490","#155e75","#164e63"],
        built_in=True,
    ),
    Theme(
        name="Leśny",
        background="#f0fdf4", panel_background="#ffffff",
        text="#14532d",       muted_text="#4d7c5f",
        accent="#16a34a",     accent_hover="#15803d", accent_text="#ffffff",
        header_background="#bbf7d0", border="#86efac",
        danger="#dc2626",     danger_hover="#b91c1c",
        stat_palette=["#16a34a","#15803d","#166534","#14532d","#065f46","#047857"],
        built_in=True,
    ),
    Theme(
        name="Piaskowy",
        background="#fef9f0", panel_background="#ffffff",
        text="#44290a",       muted_text="#92612b",
        accent="#c2692a",     accent_hover="#a85923", accent_text="#ffffff",
        header_background="#fde68a", border="#fcd34d",
        danger="#b91c1c",     danger_hover="#991b1b",
        stat_palette=["#c2692a","#b45309","#92400e","#d97706","#ca8a04","#a16207"],
        built_in=True,
    ),
    Theme(
        name="Korporacyjny",
        background="#f0f4f8", panel_background="#ffffff",
        text="#102a43",       muted_text="#486581",
        accent="#1e3a5f",     accent_hover="#162d4a", accent_text="#ffffff",
        header_background="#c9d8e8", border="#9fb3c8",
        danger="#c0392b",     danger_hover="#992d22",
        stat_palette=["#1e3a5f","#243b55","#2c4a6e","#1a3350","#162d4a","#0f2137"],
        built_in=True,
    ),
    # --- Ciemne ---
    Theme(
        name="Ciemny",
        background="#161a23", panel_background="#1f2430",
        text="#e6e9f0",       muted_text="#9098b0",
        accent="#7c83fd",     accent_hover="#6166e0", accent_text="#10121a",
        header_background="#262c3a", border="#323a4c",
        danger="#ef5868",     danger_hover="#d8404f",
        stat_palette=["#7c83fd","#36c6d9","#ffb454","#5fd68b","#ff7eb6","#b993ff"],
        built_in=True,
    ),
    Theme(
        name="Północny",
        background="#1a1d2e", panel_background="#242740",
        text="#c9d1f0",       muted_text="#7b83b0",
        accent="#5e81f4",     accent_hover="#4c6de0", accent_text="#ffffff",
        header_background="#2d3153", border="#3a3f6b",
        danger="#f07178",     danger_hover="#e05560",
        stat_palette=["#5e81f4","#89ddff","#c3e88d","#ffcb6b","#f07178","#c792ea"],
        built_in=True,
    ),
    Theme(
        name="Grafitowy",
        background="#1c1c1e", panel_background="#2c2c2e",
        text="#e5e5ea",       muted_text="#8e8e93",
        accent="#0a84ff",     accent_hover="#0071e3", accent_text="#ffffff",
        header_background="#3a3a3c", border="#48484a",
        danger="#ff453a",     danger_hover="#e03529",
        stat_palette=["#0a84ff","#30d158","#ffd60a","#ff9f0a","#ff375f","#bf5af2"],
        built_in=True,
    ),
]

DEFAULT_THEME_NAME = BUILT_IN_THEMES[0].name
DEFAULT_VIVID_PALETTE = ["#4f46e5", "#0891b2", "#d97706", "#16a34a", "#db2777", "#7c3aed"]


class ThemeManager:
    """Wczytuje/zapisuje wlasne motywy oraz nazwe aktywnego motywu do pliku
    JSON OBOK pliku .exe (tryb przenosny — patrz mini_erp/paths.py). Motywy
    wbudowane (BUILT_IN_THEMES) nigdy nie sa zapisywane na dysku."""

    def __init__(self, storage_path: Path | None = None) -> None:
        if storage_path is None:
            from mini_erp.paths import get_app_dir
            storage_path = get_app_dir() / "themes.json"
        self.storage_path = storage_path
        self.custom_themes: dict[str, Theme] = {}
        self.active_theme_name: str = DEFAULT_THEME_NAME
        self._load()

    def all_themes(self) -> list[Theme]:
        return [*BUILT_IN_THEMES, *self.custom_themes.values()]

    def built_in_names(self) -> set[str]:
        return {theme.name for theme in BUILT_IN_THEMES}

    def get(self, name: str) -> Theme:
        for theme in self.all_themes():
            if theme.name == name:
                return theme
        return BUILT_IN_THEMES[0]

    @property
    def active_theme(self) -> Theme:
        return self.get(self.active_theme_name)

    def save_custom_theme(self, theme: Theme) -> None:
        if theme.name in self.built_in_names():
            raise ValueError(f"Nazwa '{theme.name}' jest zarezerwowana dla motywu wbudowanego.")
        if not theme.name.strip():
            raise ValueError("Motyw musi miec nazwe.")
        theme.built_in = False
        self.custom_themes[theme.name] = theme
        self._persist()

    def delete_custom_theme(self, name: str) -> None:
        if name in self.built_in_names():
            raise ValueError("Nie mozna usunac motywu wbudowanego.")
        self.custom_themes.pop(name, None)
        if self.active_theme_name == name:
            self.active_theme_name = DEFAULT_THEME_NAME
        self._persist()

    def set_active(self, name: str) -> None:
        self.active_theme_name = name
        self._persist()

    def _load(self) -> None:
        if not self.storage_path.exists():
            return
        try:
            data = json.loads(self.storage_path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return
        for theme_data in data.get("custom_themes", []):
            try:
                theme = Theme.from_dict(theme_data)
            except TypeError:
                continue
            theme.built_in = False
            self.custom_themes[theme.name] = theme
        active = data.get("active_theme_name")
        if active and (active in self.built_in_names() or active in self.custom_themes):
            self.active_theme_name = active

    def _persist(self) -> None:
        self.storage_path.parent.mkdir(parents=True, exist_ok=True)
        data = {
            "active_theme_name": self.active_theme_name,
            "custom_themes": [theme.to_dict() for theme in self.custom_themes.values()],
        }
        self.storage_path.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")


# ----------------------------------------------------------------------
# Kolory pochodne. Motyw ma 12 kolorow; odcienie potrzebne w interfejsie (najechanie,
# zaznaczenie, delikatna siatka tabel, tlo nieaktywnych pol, podpowiedzi...) liczymy z nich,
# wiec kazdy motyw - takze wlasny, z edytora wygladu - wyglada spojnie bez nowych pol w Theme.
# ----------------------------------------------------------------------

def _rgb(color: str) -> tuple[int, int, int]:
    c = (color or "").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    try:
        return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)
    except (ValueError, IndexError):
        return 128, 128, 128


def mix(a: str, b: str, t: float) -> str:
    """Kolor posredni miedzy a i b: t=0 daje a, t=1 daje b."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    return "#{:02x}{:02x}{:02x}".format(round(ra + (rb - ra) * t), round(ga + (gb - ga) * t),
                                        round(ba + (bb - ba) * t))


def _luminance(color: str) -> float:
    def channel(v: int) -> float:
        v = v / 255
        return v / 12.92 if v <= 0.03928 else ((v + 0.055) / 1.055) ** 2.4
    r, g, b = _rgb(color)
    return 0.2126 * channel(r) + 0.7152 * channel(g) + 0.0722 * channel(b)


def contrast(a: str, b: str) -> float:
    """Kontrast WCAG (1-21) miedzy dwoma kolorami."""
    hi, lo = sorted((_luminance(a), _luminance(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


def is_dark(theme: Theme) -> bool:
    return _luminance(theme.panel_background) < 0.2


def readable(color: str, background: str, toward: str, min_ratio: float = 3.0) -> str:
    """`color` przesuwany w strone `toward` (zwykle kolor tekstu), az bedzie czytelny na `background`
    - np. zolty tytul kafelka na jasnym tle robi sie ciemnozloty."""
    for step in range(11):
        out = mix(color, toward, step / 10)
        if contrast(out, background) >= min_ratio:
            return out
    return toward


def tokens(theme: Theme) -> dict[str, str]:
    dark = is_dark(theme)
    panel, bg, text, muted = theme.panel_background, theme.background, theme.text, theme.muted_text
    accent, border = theme.accent, theme.border
    return {
        "alt": mix(panel, bg, 0.55 if dark else 0.45),          # co drugi wiersz tabeli
        "grid": mix(border, panel, 0.45),                        # delikatne linie i separatory
        "hover": mix(panel, accent, 0.12 if dark else 0.07),
        "pressed": mix(panel, accent, 0.22 if dark else 0.14),
        "selection": mix(panel, accent, 0.36 if dark else 0.18),
        "header": mix(panel, theme.header_background, 0.55),    # naglowki tabel
        "input": mix(panel, bg, 0.35) if dark else panel,         # pola: lekko "wpuszczone" w ciemnym motywie
        "input_border": mix(border, muted, 0.15),
        "input_hover": mix(border, accent, 0.45),
        "check_border": mix(border, muted, 0.45),
        "disabled_bg": mix(panel, bg, 0.5),
        "disabled_text": mix(muted, panel, 0.45),
        "placeholder": mix(muted, panel, 0.2),
        "handle": mix(panel, muted, 0.35 if dark else 0.3),       # suwaki przewijania
        "handle_hover": mix(panel, muted, 0.6),
        "tip_bg": theme.header_background if dark else mix(text, "#000000", 0.1),
        "tip_fg": text if dark else panel,
        "accent_strong": readable(accent, panel, text, 4.5),      # akcent jako tekst (linki)
    }


def build_palette(theme: Theme):
    """QPalette z kolorow motywu. Arkusz QSS nie siega wszedzie (paski przewijania stylu Fusion,
    pola tekstowe bez wlasnej reguly, kalendarz, okna komunikatow, palette(mid) w stylach widzetow) -
    bez palety ciemny motyw mial tam jasne, systemowe elementy."""
    from PySide6.QtGui import QColor, QPalette

    t = tokens(theme)
    dark = is_dark(theme)
    role, group = QPalette.ColorRole, QPalette.ColorGroup
    pal = QPalette()

    def put(r, color: str, g=None) -> None:
        if g is None:
            pal.setColor(r, QColor(color))
        else:
            pal.setColor(g, r, QColor(color))

    put(role.Window, theme.background)
    put(role.WindowText, theme.text)
    put(role.Base, theme.panel_background)
    put(role.AlternateBase, t["alt"])
    put(role.Text, theme.text)
    put(role.Button, theme.panel_background)
    put(role.ButtonText, theme.text)
    put(role.BrightText, theme.danger)
    put(role.Highlight, theme.accent)
    put(role.HighlightedText, theme.accent_text)
    put(role.ToolTipBase, t["tip_bg"])
    put(role.ToolTipText, t["tip_fg"])
    put(role.PlaceholderText, t["placeholder"])
    put(role.Link, t["accent_strong"])
    put(role.LinkVisited, theme.accent_hover)
    put(role.Light, mix(theme.panel_background, "#ffffff", 0.08 if dark else 0.6))
    put(role.Midlight, mix(theme.panel_background, theme.border, 0.5))
    put(role.Mid, theme.border)
    put(role.Dark, mix(theme.border, theme.text, 0.3))
    put(role.Shadow, mix(theme.border, "#000000", 0.6))
    for r in (role.Text, role.WindowText, role.ButtonText):
        put(r, t["disabled_text"], group.Disabled)
    put(role.Base, t["disabled_bg"], group.Disabled)
    put(role.Button, t["disabled_bg"], group.Disabled)
    put(role.Highlight, mix(theme.accent, theme.panel_background, 0.5), group.Disabled)
    return pal


def kpi_card_styles(theme: Theme, color: str, name: str = "kpiCard") -> dict[str, str]:
    """Wspolny wyglad kafelkow KPI (Pulpit, Portfel osobisty, Konta firmowe): karta delikatnie
    zabarwiona kolorem kafelka, z paskiem w tym kolorze po lewej, tytul w kolorze kafelka
    (przyciemniony/rozjasniony do czytelnosci) i duza liczba w kolorze tekstu.
    Zwraca arkusze: 'card' (dla QFrame o objectName=name), 'title', 'value', 'detail'."""
    panel = theme.panel_background
    dark = is_dark(theme)
    bg = mix(panel, color, 0.15 if dark else 0.08)
    edge = mix(panel, color, 0.40 if dark else 0.28)
    title = readable(color, bg, theme.text, 4.0)
    return {
        "card": (f"QFrame#{name} {{ background: {bg}; border: 1px solid {edge}; "
                 f"border-left: 4px solid {color}; border-radius: 12px; }}"),
        "title": f"color: {title}; font-size: 12px; font-weight: 600; background: transparent; border: none;",
        "value": f"color: {theme.text}; font-size: 24px; font-weight: 700; background: transparent; border: none;",
        "detail": f"color: {theme.muted_text}; font-size: 11px; background: transparent; border: none;",
    }


# ----------------------------------------------------------------------
# Ikonki do arkusza (strzalki pol, ptaszek pol wyboru). QSS przyjmuje tylko pliki, a po nadaniu
# polom wlasnej ramki Qt przestaje rysowac natywne strzalki - stad male SVG w folderze tymczasowym.
# ----------------------------------------------------------------------

_ICON_SVG = {
    "up":    '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6">'
             '<path d="M1 5 L5 1 L9 5" fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" '
             'stroke-linejoin="round"/></svg>',
    "down":  '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6">'
             '<path d="M1 1 L5 5 L9 1" fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" '
             'stroke-linejoin="round"/></svg>',
    "check": '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
             '<path d="M2.6 6.3 L5 8.6 L9.4 3.6" fill="none" stroke="{c}" stroke-width="1.9" '
             'stroke-linecap="round" stroke-linejoin="round"/></svg>',
    "dash":  '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
             '<path d="M3 6 H9" stroke="{c}" stroke-width="1.9" stroke-linecap="round"/></svg>',
    "dot":   '<svg xmlns="http://www.w3.org/2000/svg" width="12" height="12" viewBox="0 0 12 12">'
             '<circle cx="6" cy="6" r="2.7" fill="{c}"/></svg>',
}


def _icon_file(name: str, color: str) -> str | None:
    """Sciezka (z ukosnikami, do url(...)) do ikonki `name` w kolorze `color`; None, gdy nie da sie zapisac."""
    import tempfile
    folder = Path(tempfile.gettempdir()) / "piesel_ui"
    f = folder / f"{name}_{''.join(ch for ch in color if ch.isalnum())}.svg"
    try:
        if not f.exists():
            folder.mkdir(parents=True, exist_ok=True)
            f.write_text(_ICON_SVG[name].replace("{c}", color), encoding="utf-8")
    except OSError:
        return None
    return f.as_posix()


def build_stylesheet(theme: Theme) -> str:
    """Arkusz QSS calej aplikacji z kolorow motywu (patrz tokens). Kafelki KPI maja wlasny,
    wspolny wyglad z kpi_card_styles - ustawiany na widzetach, bo kazdy ma inny kolor."""
    return _base_stylesheet(theme) + _icons_stylesheet(theme)


def _icons_stylesheet(theme: Theme) -> str:
    t = tokens(theme)
    up, down = _icon_file("up", theme.muted_text), _icon_file("down", theme.muted_text)
    up_dim, down_dim = _icon_file("up", t["disabled_text"]), _icon_file("down", t["disabled_text"])
    check, dash, dot = (_icon_file(n, theme.accent_text) for n in ("check", "dash", "dot"))
    css = ""
    if up and down and up_dim and down_dim:
        css += f"""
QComboBox::down-arrow {{ image: url("{down}"); width: 10px; height: 6px; }}
QComboBox::down-arrow:on {{ image: url("{up}"); }}
QComboBox::down-arrow:disabled {{ image: url("{down_dim}"); }}
QAbstractSpinBox::up-arrow {{ image: url("{up}"); width: 9px; height: 5px; }}
QAbstractSpinBox::down-arrow {{ image: url("{down}"); width: 9px; height: 5px; }}
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off {{ image: url("{up_dim}"); }}
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off {{ image: url("{down_dim}"); }}
"""
    if check and dash and dot:
        css += f"""
QCheckBox::indicator:checked, QGroupBox::indicator:checked, QAbstractItemView::indicator:checked {{ image: url("{check}"); }}
QCheckBox::indicator:indeterminate, QAbstractItemView::indicator:indeterminate {{ image: url("{dash}"); }}
QRadioButton::indicator:checked {{ image: url("{dot}"); }}
"""
    return css


def _base_stylesheet(theme: Theme) -> str:
    t = tokens(theme)
    bg, panel, text, muted = theme.background, theme.panel_background, theme.text, theme.muted_text
    accent, accent_hover, accent_text = theme.accent, theme.accent_hover, theme.accent_text
    border, danger, danger_hover = theme.border, theme.danger, theme.danger_hover
    accent_off = mix(accent, panel, 0.55)
    return f"""
/* ===================== Podstawa ===================== */
QMainWindow, QDialog {{
    background: {bg};
}}
QWidget {{
    color: {text};
    font-size: 13px;
}}
QLabel#title {{
    font-size: 26px;
    font-weight: 700;
    color: {text};
}}
QLabel#subtitle {{
    color: {muted};
}}
QLabel#sectionTitle {{
    font-size: 14px;
    font-weight: 700;
    color: {text};
}}

/* ===================== Menu, podpowiedzi, pasek stanu ===================== */
QMenuBar {{
    background: {bg};
    color: {text};
    border-bottom: 1px solid {t['grid']};
    padding: 2px 6px;
}}
QMenuBar::item {{
    background: transparent;
    padding: 5px 10px;
    border-radius: 6px;
}}
QMenuBar::item:selected {{
    background: {t['hover']};
}}
QMenuBar::item:pressed {{
    background: {t['selection']};
}}
QMenu {{
    background: {panel};
    color: {text};
    border: 1px solid {border};
    padding: 6px;
}}
QMenu::item {{
    padding: 6px 26px 6px 26px;
    border-radius: 6px;
    background: transparent;
}}
QMenu::item:selected {{
    background: {t['selection']};
    color: {text};
}}
QMenu::item:disabled {{
    color: {t['disabled_text']};
}}
QMenu::separator {{
    height: 1px;
    background: {t['grid']};
    margin: 5px 8px;
}}
QToolTip {{
    background: {t['tip_bg']};
    color: {t['tip_fg']};
    border: 1px solid {t['tip_bg']};
    border-radius: 6px;
    padding: 6px 8px;
}}
QStatusBar {{
    background: {bg};
    color: {muted};
    border-top: 1px solid {t['grid']};
}}
QStatusBar::item {{
    border: none;
}}

/* ===================== Przyciski ===================== */
QPushButton {{
    padding: 7px 14px;
    border-radius: 8px;
    border: 1px solid {t['input_border']};
    background: {panel};
    color: {text};
}}
QPushButton:default {{
    border-color: {accent};
}}
QPushButton:hover {{
    background: {t['hover']};
    border-color: {t['input_hover']};
}}
QPushButton:pressed {{
    background: {t['pressed']};
}}
QPushButton:checked {{
    background: {t['selection']};
    border-color: {accent};
}}
QPushButton:disabled {{
    background: {t['disabled_bg']};
    color: {t['disabled_text']};
    border-color: {t['grid']};
}}
QPushButton#primary {{
    background: {accent};
    color: {accent_text};
    border: 1px solid {accent};
    font-weight: 600;
}}
QPushButton#primary:hover {{
    background: {accent_hover};
    border-color: {accent_hover};
}}
QPushButton#primary:pressed {{
    background: {mix(accent_hover, '#000000', 0.12)};
}}
QPushButton#primary:disabled {{
    background: {accent_off};
    border-color: {accent_off};
    color: {mix(accent_text, panel, 0.25)};
}}
QPushButton#danger {{
    background: {danger};
    color: #ffffff;
    border: 1px solid {danger};
    font-weight: 600;
}}
QPushButton#danger:hover {{
    background: {danger_hover};
    border-color: {danger_hover};
}}
QDialogButtonBox QPushButton {{
    min-width: 76px;
}}
QToolButton {{
    padding: 6px 10px;
    border: 1px solid {t['input_border']};
    border-radius: 8px;
    background: {panel};
    color: {text};
}}
QToolButton:hover {{
    background: {t['hover']};
    border-color: {t['input_hover']};
}}
QToolButton:checked, QToolButton:pressed {{
    background: {t['selection']};
    border-color: {accent};
}}
QToolButton:disabled {{
    background: {t['disabled_bg']};
    color: {t['disabled_text']};
    border-color: {t['grid']};
}}
QToolButton::menu-indicator {{
    image: none;
}}
QLineEdit QToolButton, QTabBar QToolButton {{
    padding: 1px;
    border: none;
    background: transparent;
}}

/* Chipy szybkich filtrow nad listami (filter_chips.py) */
QPushButton#chip {{
    border: 1px solid {t['input_border']};
    border-radius: 11px;
    padding: 3px 12px;
    background: transparent;
    color: {muted};
    font-weight: 600;
}}
QPushButton#chip:hover {{
    background: {t['hover']};
    color: {text};
}}
QPushButton#chip:checked {{
    background: {t['selection']};
    border-color: {accent};
    color: {text};
}}

/* ===================== Pola ===================== */
QLineEdit, QComboBox, QAbstractSpinBox {{
    padding: 5px 8px;
    border: 1px solid {t['input_border']};
    border-radius: 7px;
    background: {t['input']};
    color: {text};
    selection-background-color: {t['selection']};
    selection-color: {text};
}}
QTextEdit, QPlainTextEdit {{
    padding: 4px;
    border: 1px solid {t['input_border']};
    border-radius: 8px;
    background: {t['input']};
    color: {text};
    selection-background-color: {t['selection']};
    selection-color: {text};
}}
QLineEdit:hover, QComboBox:hover, QAbstractSpinBox:hover, QTextEdit:hover, QPlainTextEdit:hover {{
    border-color: {t['input_hover']};
}}
QLineEdit:focus, QComboBox:focus, QAbstractSpinBox:focus, QTextEdit:focus, QPlainTextEdit:focus {{
    border-color: {accent};
}}
QLineEdit:disabled, QComboBox:disabled, QAbstractSpinBox:disabled, QTextEdit:disabled, QPlainTextEdit:disabled {{
    background: {t['disabled_bg']};
    color: {t['disabled_text']};
    border-color: {t['grid']};
}}
QLineEdit[readOnly="true"], QTextEdit[readOnly="true"], QPlainTextEdit[readOnly="true"] {{
    background: {t['alt']};
}}
/* pole tekstowe wewnatrz listy rozwijanej / pola liczbowego - ramke ma juz rodzic */
QComboBox QLineEdit, QComboBox QLineEdit:hover, QComboBox QLineEdit:focus, QComboBox QLineEdit:disabled,
QAbstractSpinBox QLineEdit, QAbstractSpinBox QLineEdit:hover, QAbstractSpinBox QLineEdit:focus,
QAbstractSpinBox QLineEdit:disabled {{
    border: none;
    padding: 0px;
    margin: 0px;
    border-radius: 0px;
    background: transparent;
}}
/* edycja w komorce tabeli - bez duzych marginesow */
QAbstractItemView QLineEdit, QAbstractItemView QComboBox, QAbstractItemView QAbstractSpinBox {{
    padding: 1px 4px;
    border-radius: 4px;
}}
QComboBox {{
    padding-right: 26px;
}}
QComboBox::drop-down {{
    border: none;
    width: 24px;
    subcontrol-origin: padding;
    subcontrol-position: center right;
}}
QComboBox QAbstractItemView {{
    background: {panel};
    color: {text};
    border: 1px solid {border};
    border-radius: 0px;
    selection-background-color: {t['selection']};
    selection-color: {text};
    outline: none;
}}
QAbstractSpinBox {{
    padding-right: 22px;
}}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: border;
    width: 18px;
    border: none;
    border-left: 1px solid {t['grid']};
    background: transparent;
}}
QAbstractSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 7px;
}}
QAbstractSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 7px;
}}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{
    background: {t['hover']};
}}

/* ===================== Pola wyboru ===================== */
QCheckBox, QRadioButton {{
    spacing: 8px;
    background: transparent;
}}
QCheckBox:disabled, QRadioButton:disabled {{
    color: {t['disabled_text']};
}}
QCheckBox::indicator, QRadioButton::indicator, QGroupBox::indicator, QAbstractItemView::indicator {{
    width: 16px;
    height: 16px;
}}
QCheckBox::indicator, QGroupBox::indicator, QAbstractItemView::indicator {{
    border: 1px solid {t['check_border']};
    border-radius: 4px;
    background: {t['input']};
}}
QRadioButton::indicator {{
    border: 1px solid {t['check_border']};
    border-radius: 9px;
    background: {t['input']};
}}
QCheckBox::indicator:hover, QRadioButton::indicator:hover, QGroupBox::indicator:hover {{
    border-color: {accent};
}}
QCheckBox::indicator:checked, QCheckBox::indicator:indeterminate, QRadioButton::indicator:checked,
QGroupBox::indicator:checked, QAbstractItemView::indicator:checked, QAbstractItemView::indicator:indeterminate {{
    background: {accent};
    border-color: {accent};
}}
QCheckBox::indicator:disabled, QRadioButton::indicator:disabled {{
    background: {t['disabled_bg']};
    border-color: {t['grid']};
}}
QCheckBox::indicator:checked:disabled, QRadioButton::indicator:checked:disabled {{
    background: {accent_off};
    border-color: {accent_off};
}}
QGroupBox {{
    border: 1px solid {border};
    border-radius: 10px;
    margin-top: 20px;
    background: transparent;
}}
QGroupBox::title {{
    subcontrol-origin: margin;
    subcontrol-position: top left;
    left: 10px;
    padding: 0px 4px;
    color: {muted};
    font-weight: 600;
}}

/* ===================== Tabele i listy ===================== */
QTableView, QTreeView, QListView {{
    background: {panel};
    alternate-background-color: {t['alt']};
    border: 1px solid {border};
    border-radius: 8px;
    gridline-color: {t['grid']};
    selection-background-color: {t['selection']};
    selection-color: {text};
    outline: none;
}}
QTableView::item:hover, QTreeView::item:hover, QListView::item:hover {{
    background: {t['hover']};
}}
QTableView::item:selected, QTreeView::item:selected, QListView::item:selected {{
    background: {t['selection']};
    color: {text};
}}
QHeaderView {{
    background: {t['header']};
    border: none;
}}
QHeaderView::section {{
    background: {t['header']};
    color: {text};
    padding: 6px 8px;
    border: none;
    border-bottom: 1px solid {border};
    border-right: 1px solid {t['grid']};
    font-weight: 600;
}}
QHeaderView::section:last, QHeaderView::section:only-one {{
    border-right: none;
}}
QHeaderView::section:hover {{
    background: {t['hover']};
}}
QTableCornerButton::section {{
    background: {t['header']};
    border: none;
    border-bottom: 1px solid {border};
}}
QListWidget {{
    border-radius: 8px;
}}

/* ===================== Paski przewijania ===================== */
QScrollBar:vertical {{
    background: transparent;
    width: 12px;
    margin: 0px;
    border: none;
}}
QScrollBar:horizontal {{
    background: transparent;
    height: 12px;
    margin: 0px;
    border: none;
}}
QScrollBar::handle:vertical {{
    background: {t['handle']};
    min-height: 32px;
    border-radius: 3px;
    margin: 2px 3px;
}}
QScrollBar::handle:horizontal {{
    background: {t['handle']};
    min-width: 32px;
    border-radius: 3px;
    margin: 3px 2px;
}}
QScrollBar::handle:hover {{
    background: {t['handle_hover']};
}}
QScrollBar::handle:pressed {{
    background: {muted};
}}
QScrollBar::add-line, QScrollBar::sub-line {{
    width: 0px;
    height: 0px;
    border: none;
    background: none;
}}
QScrollBar::add-page, QScrollBar::sub-page {{
    background: none;
}}
QAbstractScrollArea::corner {{
    background: transparent;
    border: none;
}}

/* ===================== Zakladki ===================== */
QTabWidget::pane {{
    border: 1px solid {border};
    border-radius: 12px;
    background: {panel};
    top: -1px;
}}
QTabBar::tab {{
    background: transparent;
    color: {muted};
    padding: 8px 16px;
    margin-right: 4px;
    border: none;
    border-bottom: 2px solid transparent;
}}
QTabBar::tab:hover {{
    color: {text};
    background: {t['hover']};
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}
QTabBar::tab:selected {{
    color: {text};
    border-bottom: 2px solid {accent};
}}
QTabBar::tab:disabled {{
    color: {t['disabled_text']};
}}

/* ===================== Postep, suwak, kalendarz ===================== */
QProgressBar {{
    border: none;
    background: {t['grid']};
    border-radius: 6px;
    text-align: center;
    color: {text};
    min-height: 12px;
}}
QProgressBar::chunk {{
    background: {accent};
    border-radius: 6px;
}}
QSlider::groove:horizontal {{
    height: 4px;
    background: {t['grid']};
    border-radius: 2px;
}}
QSlider::sub-page:horizontal {{
    background: {accent};
    border-radius: 2px;
}}
QSlider::handle:horizontal {{
    background: {panel};
    border: 2px solid {accent};
    width: 14px;
    height: 14px;
    margin: -7px 0px;
    border-radius: 9px;
}}
QCalendarWidget QWidget#qt_calendar_navigationbar {{
    background: {panel};
    border-bottom: 1px solid {t['grid']};
}}
QCalendarWidget QToolButton {{
    background: transparent;
    border: none;
    color: {text};
    font-weight: 600;
    padding: 4px 10px;
    border-radius: 6px;
}}
QCalendarWidget QToolButton:hover {{
    background: {t['hover']};
}}
QCalendarWidget QAbstractItemView {{
    background: {panel};
    color: {text};
    border: none;
    border-radius: 0px;
    selection-background-color: {accent};
    selection-color: {accent_text};
    outline: none;
}}

/* ===================== Panel boczny / gorny pasek / paleta polecen ===================== */
QFrame#sidebar {{
    background: {panel};
    border: none;
    border-right: 1px solid {border};
}}
QLabel#brand {{
    font-size: 17px;
    font-weight: 700;
    color: {text};
    letter-spacing: 1px;
}}
QLabel#navGroup {{
    color: {muted};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
    padding: 12px 10px 4px 10px;
}}
QPushButton#navItem {{
    text-align: left;
    padding: 9px 12px;
    border: none;
    border-radius: 8px;
    background: transparent;
    color: {text};
}}
QPushButton#navItem:hover {{
    background: {t['hover']};
}}
QPushButton#navItem:checked {{
    background: {accent};
    color: {accent_text};
    font-weight: 600;
}}
QPushButton#navCollapse {{
    text-align: left;
    padding: 8px 12px;
    border: none;
    background: transparent;
    color: {muted};
}}
QPushButton#navCollapse:hover {{
    background: {t['hover']};
    color: {text};
}}
/* --- Nawigacja w stylu gry (game_nav.py) --- */
QFrame#gameDock {{
    background: {panel};
    border: none;
    border-right: 1px solid {border};
}}
QFrame#dockSep {{
    background: {border};
    border: none;
    margin: 2px 8px;
}}
QPushButton#dockBtn, QPushButton#dockStart {{
    font-size: 24px;
    padding: 0;
    border: 1px solid transparent;
    border-radius: 12px;
    background: {t['header']};
    color: {text};
}}
QPushButton#dockStart {{
    background: {accent};
    color: {accent_text};
    font-size: 26px;
    font-weight: 700;
}}
QPushButton#dockStart:hover {{
    background: {accent_hover};
    border: 1px solid {accent_hover};
}}
QPushButton#dockBtn:hover {{
    border: 1px solid {accent};
    background: {t['hover']};
}}
QPushButton#dockBtn QLabel, QPushButton#dockStart QLabel {{
    background: transparent;
    border: none;
    color: {text};
}}
QPushButton#dockBtn QLabel#dockBtnIcon, QPushButton#dockStart QLabel#dockBtnIcon {{
    font-size: 22px;
}}
QPushButton#dockBtn QLabel#dockBtnText, QPushButton#dockStart QLabel#dockBtnText {{
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#dockStart QLabel {{
    color: {accent_text};
}}
QPushButton#dockBtn QLabel[on="true"] {{
    color: {accent_text};
}}
QPushButton#dockBtn:checked {{
    background: {accent};
    border: 1px solid {accent};
}}
QPushButton#dockBrand {{
    font-size: 18px;
    border: none;
    background: transparent;
    color: {muted};
    padding: 6px;
}}
QPushButton#dockBrand:hover {{
    color: {text};
}}
QWidget#hubOverlay {{
    background: transparent;
}}
QFrame#hubPanel {{
    background: {panel};
    border: 1px solid {border};
    border-radius: 18px;
}}
QLabel#hubTitle {{
    font-size: 24px;
    font-weight: 800;
    letter-spacing: 3px;
    color: {text};
    background: transparent;
}}
QLabel#hubGroup {{
    color: {t['accent_strong']};
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 2px;
    padding: 4px 2px 0px 2px;
    background: transparent;
}}
QPushButton#hubTile {{
    text-align: left;
    border: 1px solid {t['grid']};
    border-radius: 12px;
    background: {t['header']};
}}
QPushButton#hubTile:hover, QPushButton#hubTile:focus {{
    border: 2px solid {accent};
    background: {t['hover']};
}}
QPushButton#hubTile:checked {{
    border: 2px solid {accent};
    background: {t['selection']};
}}
QLabel#hubTileIcon {{
    font-size: 22px;
    background: transparent;
}}
QLabel#hubTilePin {{
    font-size: 12px;
    background: transparent;
}}
QLabel#hubTileTitle {{
    font-size: 13px;
    font-weight: 700;
    color: {text};
    background: transparent;
}}
QLabel#hubTileInfo {{
    font-size: 11px;
    color: {muted};
    background: transparent;
}}

/* --- Nawigacja pozioma (top_nav.py) --- */
QFrame#topNav {{
    background: {panel};
    border: none;
    border-bottom: 1px solid {border};
}}
QPushButton#navGroupBtn {{
    padding: 7px 16px;
    border: none;
    border-radius: 15px;
    background: transparent;
    color: {text};
    font-weight: 600;
}}
QPushButton#navGroupBtn:hover {{
    background: {t['hover']};
}}
QPushButton#navGroupBtn:checked {{
    background: {accent};
    color: {accent_text};
}}
QPushButton#navTab {{
    padding: 8px 14px 7px 14px;
    border: none;
    border-bottom: 3px solid transparent;
    border-radius: 0;
    background: transparent;
    color: {muted};
}}
QPushButton#navTab:hover {{
    color: {text};
    background: {t['hover']};
}}
QPushButton#navTab:checked {{
    color: {text};
    border-bottom: 3px solid {accent};
}}
QLabel#pageTitle {{
    font-size: 22px;
    font-weight: 700;
    color: {text};
}}
QPushButton#searchBox {{
    text-align: left;
    min-width: 200px;
    padding: 8px 14px;
    border-radius: 16px;
    border: 1px solid {t['input_border']};
    background: {t['input']};
    color: {muted};
}}
QPushButton#searchBox:hover {{
    border-color: {accent};
    background: {t['input']};
}}
QDialog#palette {{
    background: {panel};
    border: 1px solid {accent};
    border-radius: 12px;
}}
QDialog#palette QLineEdit {{
    padding: 10px 12px;
    font-size: 15px;
}}
QListWidget#paletteList {{
    border: none;
    background: transparent;
    outline: none;
}}
QListWidget#paletteList::item {{
    padding: 8px 10px;
    border-radius: 6px;
}}
QListWidget#paletteList::item:selected {{
    background: {accent};
    color: {accent_text};
}}
"""
