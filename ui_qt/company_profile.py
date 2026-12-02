from __future__ import annotations

import json
import os
import re
from dataclasses import asdict, dataclass, fields
from html import escape
from pathlib import Path

from PySide6.QtCore import QSize, Qt
from PySide6.QtGui import QImage, QImageReader, QPixmap

LOGO_MAX_SIDE = 512          # większe logo jest zmniejszane przy zapisie
LOGO_FILE_NAME = "company_logo.png"
DATA_FILE_NAME = "company.json"
IMAGE_SUFFIXES = {".png", ".jpg", ".jpeg", ".bmp", ".svg", ".gif", ".webp"}
LOGO_POSITIONS = ("left", "right")
_HEX_COLOR = re.compile(r"^#[0-9a-fA-F]{6}$")


# ---------------------------------------------------------------------------
# Kolory dokumentów
# ---------------------------------------------------------------------------

def is_hex_color(value: str) -> bool:
    """'#4f46e5' -> True (tylko pełny zapis #RRGGBB)."""
    return bool(_HEX_COLOR.match(value or ""))


def color_luminance(value: str) -> float:
    """Jasność koloru 0..1 (0 = czarny, 1 = biały), wg wag percepcyjnych."""
    r, g, b = (int(value[i:i + 2], 16) / 255 for i in (1, 3, 5))
    return 0.299 * r + 0.587 * g + 0.114 * b


def contrast_text_color(background: str) -> str:
    """Biały albo ciemny tekst - czytelny na podanym tle."""
    return "#ffffff" if color_luminance(background) < 0.6 else "#111827"


# ---------------------------------------------------------------------------
# NIP
# ---------------------------------------------------------------------------

def normalize_nip(value: str) -> str:
    """'PL 525-252-52-52' -> '5252525252' (same cyfry)."""
    text = (value or "").strip().upper()
    if text.startswith("PL"):
        text = text[2:]
    return re.sub(r"\D", "", text)


def is_valid_nip(value: str) -> bool:
    """Polski NIP: 10 cyfr + suma kontrolna (wagi 6,5,7,2,3,4,5,6,7)."""
    digits = normalize_nip(value)
    if len(digits) != 10:
        return False
    weights = (6, 5, 7, 2, 3, 4, 5, 6, 7)
    checksum = sum(int(d) * w for d, w in zip(digits, weights)) % 11
    return checksum != 10 and checksum == int(digits[9])


def format_nip(value: str) -> str:
    """'5252525252' -> '525-252-52-52' (gdy to 10 cyfr; inaczej bez zmian)."""
    digits = normalize_nip(value)
    if len(digits) != 10:
        return (value or "").strip()
    return f"{digits[:3]}-{digits[3:6]}-{digits[6:8]}-{digits[8:]}"


# ---------------------------------------------------------------------------
# Logo
# ---------------------------------------------------------------------------

def load_logo_image(path: str | Path) -> QImage:
    """Wczytuje obraz logo (PNG/JPG/BMP/SVG/GIF/WebP) i w razie potrzeby
    zmniejsza go do LOGO_MAX_SIDE. Rzuca ValueError z czytelnym komunikatem."""
    reader = QImageReader(str(path))
    reader.setAutoTransform(True)
    if Path(path).suffix.lower() == ".svg":
        size = reader.size()
        if size.isValid() and size.width() > 0:
            scale = LOGO_MAX_SIDE / max(size.width(), size.height())
            reader.setScaledSize(QSize(max(1, round(size.width() * scale)),
                                       max(1, round(size.height() * scale))))
    image = reader.read()
    if image.isNull():
        raise ValueError(
            f"Nie udało się wczytać obrazu „{Path(path).name}”. "
            "Wybierz plik PNG, JPG, BMP lub SVG."
        )
    if max(image.width(), image.height()) > LOGO_MAX_SIDE:
        image = image.scaled(LOGO_MAX_SIDE, LOGO_MAX_SIDE, Qt.KeepAspectRatio, Qt.SmoothTransformation)
    return image


# ---------------------------------------------------------------------------
# Dane firmy
# ---------------------------------------------------------------------------

@dataclass
class CompanyData:
    name: str = ""
    tax_id: str = ""
    address: str = ""          # ulica i numer
    postal_city: str = ""      # kod pocztowy i miasto
    phone: str = ""
    email: str = ""
    website: str = ""
    bank_account: str = ""
    footer_note: str = ""      # stopka dokumentów, np. „Dziękujemy za zakupy”
    show_logo_on_documents: bool = True
    logo_position: str = "left"   # "left" / "right" - po której stronie nagłówka jest logo
    accent_color: str = ""        # #RRGGBB; puste = neutralny szary

    # --- nagłówek dokumentów (używany przez PDF, schowek i podgląd w oknie) ---

    def has_text(self) -> bool:
        return any((self.name, self.tax_id, self.address, self.postal_city, self.phone,
                    self.email, self.website, self.bank_account))

    def contact_lines(self) -> list[str]:
        """Linie pod nazwą firmy (adres, NIP, kontakt, konto) - tylko wypełnione."""
        lines: list[str] = []
        if self.address:
            lines.append(self.address)
        if self.postal_city:
            lines.append(self.postal_city)
        if self.tax_id:
            lines.append(f"NIP: {format_nip(self.tax_id)}")
        contact = "  ·  ".join(p for p in (self.phone and f"tel. {self.phone}", self.email, self.website) if p)
        if contact:
            lines.append(contact)
        if self.bank_account:
            lines.append(f"Konto: {self.bank_account}")
        return lines

    def header_lines(self) -> list[str]:
        """Cały blok sprzedawcy jako zwykły tekst (do kopiowania do schowka)."""
        return ([self.name] if self.name else []) + self.contact_lines()

    def header_html(self) -> str:
        """Blok sprzedawcy jako HTML (do PDF); nazwa pogrubiona."""
        parts = []
        if self.name:
            parts.append(f"<b style='font-size:12pt;'>{escape(self.name)}</b>")
        parts.extend(escape(line) for line in self.contact_lines())
        return "<br>".join(parts)


class CompanyProfile:
    """Dane własnej firmy + logo, zapisywane obok pliku .exe (tryb przenośny,
    jak motywy): company.json i company_logo.png w katalogu aplikacji.

    Tworzone w MainWindow raz; dialog (CompanyDialog) zmienia dane, a
    zestawienia sprzedaży czytają z niego nagłówek i stopkę."""

    def __init__(self, storage_dir: Path | None = None) -> None:
        if storage_dir is None:
            from mini_erp.paths import get_app_dir
            storage_dir = Path(get_app_dir())
        self.storage_dir = Path(storage_dir)
        self.data_path = self.storage_dir / DATA_FILE_NAME
        self.logo_file = self.storage_dir / LOGO_FILE_NAME
        self.is_new = not self.data_path.exists()   # pierwszy start: można zaimportować stare logo
        self.data = CompanyData()
        self._load()

    # --- zapis / odczyt ---------------------------------------------------

    def _load(self) -> None:
        try:
            raw = json.loads(self.data_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict):
            return
        known = {f.name for f in fields(CompanyData)}
        clean = {k: v for k, v in raw.items() if k in known}
        for key in ("name", "tax_id", "address", "postal_city", "phone", "email",
                    "website", "bank_account", "footer_note", "logo_position", "accent_color"):
            if key in clean:
                clean[key] = str(clean[key])
        # Ręcznie zmieniony plik nie może zepsuć dokumentów: nieznane wartości -> domyślne.
        if clean.get("logo_position") not in LOGO_POSITIONS:
            clean.pop("logo_position", None)
        if clean.get("accent_color") and not is_hex_color(clean["accent_color"]):
            clean.pop("accent_color", None)
        if "show_logo_on_documents" in clean:
            clean["show_logo_on_documents"] = bool(clean["show_logo_on_documents"])
        self.data = CompanyData(**clean)

    def save(self) -> None:
        """Zapis atomowy (plik tymczasowy + podmiana), żeby awaria w trakcie
        zapisu nie zostawiła uszkodzonego pliku. Rzuca OSError."""
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        tmp = self.data_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(asdict(self.data), ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(tmp, self.data_path)
        self.is_new = False

    def update(self, **changes) -> None:
        for key, value in changes.items():
            if not hasattr(self.data, key):
                raise AttributeError(key)
            setattr(self.data, key, value)
        self.save()

    # --- logo -------------------------------------------------------------

    def logo_path(self) -> Path | None:
        return self.logo_file if self.logo_file.exists() else None

    def set_logo_image(self, image: QImage) -> None:
        """Zapisuje obraz jako company_logo.png (rzuca ValueError/OSError)."""
        if image.isNull():
            raise ValueError("Pusty obraz logo.")
        self.storage_dir.mkdir(parents=True, exist_ok=True)
        if not image.save(str(self.logo_file), "PNG"):
            raise OSError(f"Nie udało się zapisać logo w {self.logo_file}.")

    def set_logo_from_file(self, path: str | Path) -> None:
        self.set_logo_image(load_logo_image(path))

    def clear_logo(self) -> None:
        try:
            self.logo_file.unlink()
        except FileNotFoundError:
            pass

    def logo_pixmap(self, max_height: int | None = None) -> QPixmap | None:
        path = self.logo_path()
        if path is None:
            return None
        pixmap = QPixmap(str(path))
        if pixmap.isNull():
            return None
        if max_height and pixmap.height() > max_height:
            pixmap = pixmap.scaledToHeight(max_height, Qt.SmoothTransformation)
        return pixmap

    def logo_image_for_documents(self) -> QImage | None:
        """Logo do PDF - tylko gdy użytkownik nie wyłączył go na dokumentach."""
        if not self.data.show_logo_on_documents or self.logo_path() is None:
            return None
        image = QImage(str(self.logo_file))
        return None if image.isNull() else image

    # --- nagłówek dokumentów (szczegóły w CompanyData) ------------------------

    def is_empty(self) -> bool:
        return not self.data.has_text() and self.logo_path() is None

    def contact_lines(self) -> list[str]:
        return self.data.contact_lines()

    def header_lines(self) -> list[str]:
        return self.data.header_lines()

    def header_html(self) -> str:
        return self.data.header_html()
