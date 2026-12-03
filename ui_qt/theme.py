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


_ARROW_SVG = {
    "up":   '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6">'
            '<path d="M1 5 L5 1 L9 5" fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
    "down": '<svg xmlns="http://www.w3.org/2000/svg" width="10" height="6" viewBox="0 0 10 6">'
            '<path d="M1 1 L5 5 L9 1" fill="none" stroke="{c}" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"/></svg>',
}


def _arrow_files(color: str, dim: str) -> dict[str, str]:
    """Strzalki do list rozwijanych i pol liczbowych w kolorze motywu. QSS przyjmuje tylko pliki,
    a po nadaniu polom wlasnej ramki Qt przestaje rysowac natywne strzalki - stad male SVG
    zapisywane do folderu tymczasowego. Zwraca sciezki (z ukosnikami) do uzycia w url(...)."""
    import tempfile
    out: dict[str, str] = {}
    folder = Path(tempfile.gettempdir()) / "piesel_ui"
    try:
        folder.mkdir(parents=True, exist_ok=True)
        for key, col in (("", color), ("_dim", dim)):
            for name, svg in _ARROW_SVG.items():
                f = folder / f"arrow_{name}_{''.join(ch for ch in col if ch.isalnum())}.svg"
                if not f.exists():
                    f.write_text(svg.replace("{c}", col), encoding="utf-8")
                out[name + key] = f.as_posix()
    except OSError:
        return {}
    return out


def build_stylesheet(theme: Theme) -> str:
    """Generuje arkusz QSS na podstawie kolorow motywu. Kafelki statystyk sa
    stylowane osobno bezposrednio na widzetach (rotacja kolorow), wiec nie
    ma ich tutaj."""
    return _base_stylesheet(theme) + _arrows_stylesheet(theme)


def _arrows_stylesheet(theme: Theme) -> str:
    a = _arrow_files(theme.muted_text, theme.border)
    if not a:
        return ""
    return f"""
QComboBox::down-arrow {{ image: url("{a['down']}"); width: 10px; height: 6px; }}
QComboBox::down-arrow:on {{ image: url("{a['up']}"); }}
QAbstractSpinBox::up-arrow {{ image: url("{a['up']}"); width: 9px; height: 5px; }}
QAbstractSpinBox::down-arrow {{ image: url("{a['down']}"); width: 9px; height: 5px; }}
QAbstractSpinBox::up-arrow:disabled, QAbstractSpinBox::up-arrow:off {{ image: url("{a['up_dim']}"); }}
QAbstractSpinBox::down-arrow:disabled, QAbstractSpinBox::down-arrow:off {{ image: url("{a['down_dim']}"); }}
"""


def _base_stylesheet(theme: Theme) -> str:
    return f"""
QMainWindow, QDialog {{
    background: {theme.background};
}}
QWidget {{
    color: {theme.text};
    font-size: 13px;
}}
QLabel#title {{
    font-size: 26px;
    font-weight: 700;
    color: {theme.text};
}}
QLabel#subtitle {{
    color: {theme.muted_text};
}}
QPushButton {{
    padding: 7px 14px;
    border-radius: 5px;
    border: 1px solid {theme.border};
    background: {theme.panel_background};
    color: {theme.text};
}}
QPushButton:hover {{
    background: {theme.header_background};
}}
QPushButton#primary {{
    background: {theme.accent};
    color: {theme.accent_text};
    border: none;
    font-weight: 600;
}}
QPushButton#primary:hover {{
    background: {theme.accent_hover};
}}
QPushButton#danger {{
    background: {theme.danger};
    color: {theme.accent_text};
    border: none;
}}
QPushButton#danger:hover {{
    background: {theme.danger_hover};
}}
QTableView {{
    background: {theme.panel_background};
    alternate-background-color: {theme.background};
    gridline-color: {theme.border};
    selection-background-color: {theme.accent};
    selection-color: {theme.accent_text};
    border: 1px solid {theme.border};
    border-radius: 6px;
}}
QHeaderView::section {{
    background: {theme.header_background};
    color: {theme.text};
    padding: 6px;
    border: none;
    font-weight: 600;
}}
QTabWidget::pane {{
    border: 1px solid {theme.border};
    border-radius: 6px;
    background: {theme.panel_background};
}}
QTabBar::tab {{
    background: {theme.background};
    color: {theme.muted_text};
    padding: 8px 16px;
    border-top-left-radius: 6px;
    border-top-right-radius: 6px;
}}
QTabBar::tab:selected {{
    background: {theme.panel_background};
    color: {theme.text};
    font-weight: 600;
}}
QLineEdit, QComboBox, QDoubleSpinBox, QSpinBox {{
    padding: 5px 7px;
    border: 1px solid {theme.border};
    border-radius: 4px;
    background: {theme.panel_background};
    color: {theme.text};
}}
QComboBox::drop-down {{
    border: none;
    width: 20px;
}}
QDoubleSpinBox, QSpinBox {{
    padding-right: 22px;
}}
QAbstractSpinBox::up-button, QAbstractSpinBox::down-button {{
    subcontrol-origin: border;
    width: 18px;
    border: none;
    border-left: 1px solid {theme.border};
    background: transparent;
}}
QAbstractSpinBox::up-button {{
    subcontrol-position: top right;
    border-top-right-radius: 4px;
}}
QAbstractSpinBox::down-button {{
    subcontrol-position: bottom right;
    border-bottom-right-radius: 4px;
}}
QAbstractSpinBox::up-button:hover, QAbstractSpinBox::down-button:hover {{
    background: {theme.header_background};
}}
QComboBox QAbstractItemView {{
    background: {theme.panel_background};
    color: {theme.text};
    selection-background-color: {theme.accent};
    selection-color: {theme.accent_text};
    border: 1px solid {theme.border};
    outline: none;
}}
QListWidget {{
    background: {theme.panel_background};
    border: 1px solid {theme.border};
    border-radius: 6px;
}}

QToolButton {{
    padding: 6px 10px;
    border: 1px solid {theme.border};
    border-radius: 5px;
    background: {theme.panel_background};
    color: {theme.text};
}}
QToolButton:hover, QToolButton:checked {{
    background: {theme.header_background};
}}
QToolButton::menu-indicator {{
    image: none;
}}

/* --- Panel boczny / gorny pasek / paleta polecen --- */
QFrame#sidebar {{
    background: {theme.panel_background};
    border: none;
    border-right: 1px solid {theme.border};
}}
QLabel#brand {{
    font-size: 17px;
    font-weight: 700;
    color: {theme.text};
    letter-spacing: 1px;
}}
QLabel#navGroup {{
    color: {theme.muted_text};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
    padding: 12px 10px 4px 10px;
}}
QPushButton#navItem {{
    text-align: left;
    padding: 9px 12px;
    border: none;
    border-radius: 6px;
    background: transparent;
    color: {theme.text};
}}
QPushButton#navItem:hover {{
    background: {theme.header_background};
}}
QPushButton#navItem:checked {{
    background: {theme.accent};
    color: {theme.accent_text};
    font-weight: 600;
}}
QPushButton#navCollapse {{
    text-align: left;
    padding: 8px 12px;
    border: none;
    background: transparent;
    color: {theme.muted_text};
}}
QPushButton#navCollapse:hover {{
    background: {theme.header_background};
    color: {theme.text};
}}
/* --- Nawigacja w stylu gry (game_nav.py) --- */
QFrame#gameDock {{
    background: {theme.panel_background};
    border: none;
    border-right: 1px solid {theme.border};
}}
QFrame#dockSep {{
    background: {theme.border};
    border: none;
    margin: 2px 8px;
}}
QPushButton#dockBtn, QPushButton#dockStart {{
    font-size: 24px;
    padding: 0;
    border: 1px solid transparent;
    border-radius: 12px;
    background: {theme.header_background};
    color: {theme.text};
}}
QPushButton#dockStart {{
    background: {theme.accent};
    color: {theme.accent_text};
    font-size: 26px;
    font-weight: 700;
}}
QPushButton#dockStart:hover {{
    border: 1px solid {theme.text};
}}
QPushButton#dockBtn:hover {{
    border: 1px solid {theme.accent};
}}
QPushButton#dockBtn QLabel, QPushButton#dockStart QLabel {{
    background: transparent;
    border: none;
    color: {theme.text};
}}
QPushButton#dockBtn QLabel#dockBtnIcon, QPushButton#dockStart QLabel#dockBtnIcon {{
    font-size: 22px;
}}
QPushButton#dockBtn QLabel#dockBtnText, QPushButton#dockStart QLabel#dockBtnText {{
    font-size: 11px;
    font-weight: 600;
}}
QPushButton#dockStart QLabel {{
    color: {theme.accent_text};
}}
QPushButton#dockBtn QLabel[on="true"] {{
    color: {theme.accent_text};
}}
QPushButton#dockBtn:checked {{
    background: {theme.accent};
    border: 1px solid {theme.accent};
}}
QPushButton#dockBrand {{
    font-size: 18px;
    border: none;
    background: transparent;
    color: {theme.muted_text};
    padding: 6px;
}}
QPushButton#dockBrand:hover {{
    color: {theme.text};
}}
QWidget#hubOverlay {{
    background: transparent;
}}
QFrame#hubPanel {{
    background: {theme.panel_background};
    border: 1px solid {theme.accent};
    border-radius: 18px;
}}
QLabel#hubTitle {{
    font-size: 24px;
    font-weight: 800;
    letter-spacing: 3px;
    color: {theme.text};
    background: transparent;
}}
QLabel#hubGroup {{
    color: {theme.accent};
    font-size: 11px;
    font-weight: 800;
    letter-spacing: 2px;
    padding: 4px 2px 0px 2px;
    background: transparent;
}}
QPushButton#hubTile {{
    text-align: left;
    border: 1px solid {theme.border};
    border-radius: 12px;
    background: {theme.header_background};
}}
QPushButton#hubTile:hover, QPushButton#hubTile:focus {{
    border: 2px solid {theme.accent};
}}
QPushButton#hubTile:checked {{
    border: 2px solid {theme.accent};
    background: {theme.panel_background};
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
    color: {theme.text};
    background: transparent;
}}
QLabel#hubTileInfo {{
    font-size: 11px;
    color: {theme.muted_text};
    background: transparent;
}}

/* --- Nawigacja pozioma (top_nav.py) --- */
QFrame#topNav {{
    background: {theme.panel_background};
    border: none;
    border-bottom: 1px solid {theme.border};
}}
QPushButton#navGroupBtn {{
    padding: 7px 16px;
    border: none;
    border-radius: 15px;
    background: transparent;
    color: {theme.text};
    font-weight: 600;
}}
QPushButton#navGroupBtn:hover {{
    background: {theme.header_background};
}}
QPushButton#navGroupBtn:checked {{
    background: {theme.accent};
    color: {theme.accent_text};
}}
QPushButton#navTab {{
    padding: 8px 14px 7px 14px;
    border: none;
    border-bottom: 3px solid transparent;
    border-radius: 0;
    background: transparent;
    color: {theme.muted_text};
}}
QPushButton#navTab:hover {{
    color: {theme.text};
    background: {theme.header_background};
}}
QPushButton#navTab:checked {{
    color: {theme.text};
    font-weight: 600;
    border-bottom: 3px solid {theme.accent};
}}
QLabel#pageTitle {{
    font-size: 22px;
    font-weight: 700;
    color: {theme.text};
}}
QPushButton#searchBox {{
    text-align: left;
    min-width: 200px;
    padding: 8px 14px;
    border-radius: 16px;
    border: 1px solid {theme.border};
    background: {theme.panel_background};
    color: {theme.muted_text};
}}
QPushButton#searchBox:hover {{
    border-color: {theme.accent};
    background: {theme.panel_background};
}}
QDialog#palette {{
    background: {theme.panel_background};
    border: 1px solid {theme.accent};
    border-radius: 10px;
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
    background: {theme.accent};
    color: {theme.accent_text};
}}
"""
