from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import QSize, Qt, Signal
from PySide6.QtGui import QColor, QImage, QPixmap
from PySide6.QtWidgets import (
    QCheckBox,
    QColorDialog,
    QComboBox,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QPushButton,
    QVBoxLayout,
    QWidget,
)

from .company_profile import (
    IMAGE_SUFFIXES,
    CompanyData,
    CompanyProfile,
    contrast_text_color,
    format_nip,
    is_hex_color,
    is_valid_nip,
    load_logo_image,
)
from .dialogs import BaseDialog, _save_cancel_buttons

LOGO_BOX = 170


class LogoDropLabel(QLabel):
    """Pole logo: kliknij, aby wybrać plik, albo przeciągnij tu obraz z Eksploratora."""

    fileDropped = Signal(str)
    clicked = Signal()

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName("logoDrop")
        self.setFixedSize(LOGO_BOX, LOGO_BOX)
        self.setAlignment(Qt.AlignCenter)
        self.setAcceptDrops(True)
        self.setCursor(Qt.PointingHandCursor)
        self.setWordWrap(True)
        self._hover = False
        self._apply_style()
        self.show_placeholder()

    def _apply_style(self) -> None:
        border = "2px solid palette(highlight)" if self._hover else "2px dashed palette(mid)"
        self.setStyleSheet(f"QLabel#logoDrop{{border:{border};border-radius:10px;}}")

    def show_placeholder(self) -> None:
        self.setPixmap(QPixmap())
        self.setText("Przeciągnij tu logo\nlub kliknij,\naby wybrać plik")

    def show_image(self, image: QImage) -> None:
        pixmap = QPixmap.fromImage(image).scaled(
            QSize(LOGO_BOX - 16, LOGO_BOX - 16), Qt.KeepAspectRatio, Qt.SmoothTransformation
        )
        self.setText("")
        self.setPixmap(pixmap)

    # --- zdarzenia ---------------------------------------------------------

    @staticmethod
    def _image_path_from(event) -> str | None:
        mime = event.mimeData()
        if not mime.hasUrls():
            return None
        for url in mime.urls():
            if url.isLocalFile() and Path(url.toLocalFile()).suffix.lower() in IMAGE_SUFFIXES:
                return url.toLocalFile()
        return None

    def dragEnterEvent(self, event) -> None:
        if self._image_path_from(event):
            self._hover = True
            self._apply_style()
            event.acceptProposedAction()
        else:
            event.ignore()

    def dragLeaveEvent(self, event) -> None:
        self._hover = False
        self._apply_style()

    def dropEvent(self, event) -> None:
        self._hover = False
        self._apply_style()
        path = self._image_path_from(event)
        if path:
            event.acceptProposedAction()
            self.fileDropped.emit(path)

    def mousePressEvent(self, event) -> None:
        if event.button() == Qt.LeftButton:
            self.clicked.emit()
        super().mousePressEvent(event)


class CompanyDialog(BaseDialog):
    """Dane firmy i logo. Zmiany zapisują się dopiero po „Zapisz”.

    Po zapisie dane trafiają do CompanyProfile (company.json + company_logo.png
    obok aplikacji) i są używane w nagłówku oraz stopce zestawień sprzedaży.
    Na dole jest podgląd, jak nagłówek będzie wyglądał na dokumencie."""

    def __init__(self, profile: CompanyProfile, parent: QWidget | None = None,
                 theme_accent: str | None = None) -> None:
        """theme_accent: kolor akcentu aktywnego motywu aplikacji (#RRGGBB) -
        jeśli podany, pojawia się przycisk „Kolor motywu”."""
        super().__init__(parent)
        self._profile = profile
        self._accent = profile.data.accent_color if is_hex_color(profile.data.accent_color) else ""
        self._theme_accent = theme_accent if theme_accent and is_hex_color(theme_accent) else None
        self.setWindowTitle("Dane firmy i logo")
        self.setMinimumWidth(680)
        self._pending_image: QImage | None = None   # nowe logo wybrane, jeszcze niezapisane
        self._logo_removed = False

        data = profile.data

        # --- Lewa kolumna: logo ---
        self.logo_box = LogoDropLabel()
        self.logo_box.clicked.connect(self._choose_logo)
        self.logo_box.fileDropped.connect(self._load_logo_file)

        choose_btn = QPushButton("Wybierz plik…")
        choose_btn.clicked.connect(self._choose_logo)
        self.remove_btn = QPushButton("Usuń logo")
        self.remove_btn.clicked.connect(self._remove_logo)
        logo_hint = QLabel("PNG, JPG lub SVG.\nNajlepiej na przezroczystym tle.")
        logo_hint.setObjectName("subtitle")
        logo_hint.setWordWrap(True)

        left = QVBoxLayout()
        left.setSpacing(6)
        left.addWidget(self.logo_box)
        left.addWidget(choose_btn)
        left.addWidget(self.remove_btn)
        left.addWidget(logo_hint)
        left.addStretch(1)

        # --- Prawa kolumna: dane ---
        self.name_edit = QLineEdit(data.name)
        self.name_edit.setPlaceholderText("Pełna nazwa firmy")
        self.tax_id_edit = QLineEdit(format_nip(data.tax_id) if data.tax_id else "")
        self.tax_id_edit.setPlaceholderText("np. 525-252-52-52")
        self.address_edit = QLineEdit(data.address)
        self.address_edit.setPlaceholderText("Ulica i numer")
        self.city_edit = QLineEdit(data.postal_city)
        self.city_edit.setPlaceholderText("Kod pocztowy i miasto, np. 80-001 Gdańsk")
        self.phone_edit = QLineEdit(data.phone)
        self.email_edit = QLineEdit(data.email)
        self.website_edit = QLineEdit(data.website)
        self.bank_edit = QLineEdit(data.bank_account)
        self.bank_edit.setPlaceholderText("Numer konta do wpłat (opcjonalnie)")
        self.footer_edit = QLineEdit(data.footer_note)
        self.footer_edit.setPlaceholderText("np. Dziękujemy za zakupy!")
        self.show_logo_check = QCheckBox("Pokazuj logo na zestawieniach (PDF)")
        self.show_logo_check.setChecked(data.show_logo_on_documents)

        # --- Układ dokumentu ---
        self.logo_position_combo = QComboBox()
        self.logo_position_combo.addItem("Po lewej stronie nagłówka", "left")
        self.logo_position_combo.addItem("Po prawej stronie nagłówka", "right")
        index = self.logo_position_combo.findData(data.logo_position)
        self.logo_position_combo.setCurrentIndex(max(index, 0))

        self.accent_btn = QPushButton()
        self.accent_btn.setToolTip("Kolor nagłówka tabeli, linii i sumy na dokumencie")
        self.accent_btn.clicked.connect(self._choose_accent)
        self.theme_accent_btn = QPushButton("Kolor motywu")
        self.theme_accent_btn.setToolTip("Użyj koloru akcentu aktualnego motywu aplikacji")
        self.theme_accent_btn.clicked.connect(lambda: self._set_accent(self._theme_accent or ""))
        self.theme_accent_btn.setVisible(self._theme_accent is not None)
        self.reset_accent_btn = QPushButton("Domyślny")
        self.reset_accent_btn.setToolTip("Neutralny szary, bez koloru")
        self.reset_accent_btn.clicked.connect(lambda: self._set_accent(""))
        accent_row = QHBoxLayout()
        accent_row.setSpacing(6)
        accent_row.addWidget(self.accent_btn, 1)
        accent_row.addWidget(self.theme_accent_btn)
        accent_row.addWidget(self.reset_accent_btn)

        form = QFormLayout()
        form.setLabelAlignment(Qt.AlignRight)
        form.addRow("Nazwa firmy", self.name_edit)
        form.addRow("NIP", self.tax_id_edit)
        form.addRow("Adres", self.address_edit)
        form.addRow("Kod i miasto", self.city_edit)
        form.addRow("Telefon", self.phone_edit)
        form.addRow("E-mail", self.email_edit)
        form.addRow("Strona WWW", self.website_edit)
        form.addRow("Numer konta", self.bank_edit)
        form.addRow("Stopka dokumentów", self.footer_edit)
        form.addRow("", self.show_logo_check)
        form.addRow("Logo na dokumencie", self.logo_position_combo)
        form.addRow("Kolor akcentu", accent_row)

        top = QHBoxLayout()
        top.setSpacing(18)
        top.addLayout(left)
        top.addLayout(form, 1)

        # --- Podgląd nagłówka ---
        preview_title = QLabel("Tak będzie wyglądał nagłówek zestawień")
        preview_title.setObjectName("subtitle")
        self._preview_logo = QLabel()
        self._preview_logo.setFixedSize(64, 64)
        self._preview_logo.setAlignment(Qt.AlignCenter)
        self._preview_text = QLabel()
        self._preview_text.setTextFormat(Qt.RichText)
        self._preview_text.setWordWrap(True)
        self._preview_footer = QLabel()
        self._preview_footer.setObjectName("subtitle")
        self._preview_footer.setAlignment(Qt.AlignCenter)

        self._preview_row = QHBoxLayout()
        self._preview_row.setSpacing(12)
        self._preview_rule = QFrame()
        self._preview_rule.setFixedHeight(3)

        card = QFrame()
        card.setObjectName("companyPreview")
        card.setStyleSheet("QFrame#companyPreview{border:1px solid palette(mid);border-radius:8px;}")
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(12, 10, 12, 10)
        card_lay.addLayout(self._preview_row)
        card_lay.addWidget(self._preview_rule)
        card_lay.addWidget(self._preview_footer)

        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addLayout(top)
        layout.addWidget(preview_title)
        layout.addWidget(card)
        layout.addWidget(_save_cancel_buttons(self._save, self.reject))

        # Obraz aktualnego logo (z dysku) do pola i podglądu
        self._current_image = QImage(str(profile.logo_path())) if profile.logo_path() else None
        if self._current_image is not None and self._current_image.isNull():
            self._current_image = None

        for edit in (self.name_edit, self.address_edit, self.city_edit, self.phone_edit,
                     self.email_edit, self.website_edit, self.bank_edit, self.footer_edit,
                     self.tax_id_edit):
            edit.textChanged.connect(self._update_preview)
        self.show_logo_check.toggled.connect(self._update_preview)
        self.logo_position_combo.currentIndexChanged.connect(self._update_preview)

        self._refresh_accent_button()
        self._refresh_logo_box()
        self._update_preview()
        self.name_edit.setFocus()

    # ------------------------------------------------------------------
    # Logo
    # ------------------------------------------------------------------

    def _effective_image(self) -> QImage | None:
        if self._pending_image is not None:
            return self._pending_image
        return None if self._logo_removed else self._current_image

    def _refresh_logo_box(self) -> None:
        image = self._effective_image()
        if image is None:
            self.logo_box.show_placeholder()
        else:
            self.logo_box.show_image(image)
        self.remove_btn.setEnabled(image is not None)

    def _choose_logo(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Wybierz logo", "", "Obrazy (*.png *.jpg *.jpeg *.svg *.bmp *.gif *.webp)"
        )
        if path:
            self._load_logo_file(path)

    def _load_logo_file(self, path: str) -> None:
        try:
            image = load_logo_image(path)
        except ValueError as exc:
            self.show_error(str(exc))
            return
        self.clear_error()
        self._pending_image = image
        self._logo_removed = False
        self._refresh_logo_box()
        self._update_preview()

    def _remove_logo(self) -> None:
        self._pending_image = None
        self._logo_removed = True
        self._refresh_logo_box()
        self._update_preview()

    # ------------------------------------------------------------------
    # Kolor akcentu
    # ------------------------------------------------------------------

    def _refresh_accent_button(self) -> None:
        if self._accent:
            fg = contrast_text_color(self._accent)
            self.accent_btn.setText(self._accent.upper())
            self.accent_btn.setStyleSheet(
                f"QPushButton{{background:{self._accent};color:{fg};border:1px solid palette(mid);}}"
            )
        else:
            self.accent_btn.setText("Domyślny (szary) — kliknij, aby wybrać")
            self.accent_btn.setStyleSheet("")
        self.reset_accent_btn.setEnabled(bool(self._accent))

    def _set_accent(self, color: str) -> None:
        self._accent = color if is_hex_color(color) else ""
        self._refresh_accent_button()
        self._update_preview()

    def _choose_accent(self) -> None:
        start = QColor(self._accent) if self._accent else QColor("#4f46e5")
        chosen = QColorDialog.getColor(start, self, "Kolor akcentu dokumentów")
        if chosen.isValid():
            self._set_accent(chosen.name())   # .name() -> "#rrggbb"

    # ------------------------------------------------------------------
    # Podgląd
    # ------------------------------------------------------------------

    def _collect(self) -> dict:
        return {
            "name": self.name_edit.text().strip(),
            "tax_id": self.tax_id_edit.text().strip(),
            "address": self.address_edit.text().strip(),
            "postal_city": self.city_edit.text().strip(),
            "phone": self.phone_edit.text().strip(),
            "email": self.email_edit.text().strip(),
            "website": self.website_edit.text().strip(),
            "bank_account": " ".join(self.bank_edit.text().split()),
            "footer_note": self.footer_edit.text().strip(),
            "show_logo_on_documents": self.show_logo_check.isChecked(),
            "logo_position": self.logo_position_combo.currentData(),
            "accent_color": self._accent,
        }

    def _update_preview(self, *_args) -> None:
        values = self._collect()
        # Ten sam kod, który buduje nagłówek w PDF - podgląd nie rozjedzie się z dokumentem.
        html = CompanyData(**values).header_html()
        self._preview_text.setText(html or "<i>Wpisz dane firmy, aby zobaczyć nagłówek.</i>")
        self._preview_footer.setText(values["footer_note"])
        self._preview_footer.setVisible(bool(values["footer_note"]))

        # Linia pod nagłówkiem w kolorze akcentu (jak na dokumencie)
        self._preview_rule.setStyleSheet(f"background:{values['accent_color'] or '#9ca3af'};border:none;")

        # Kolejność logo / tekst zależna od wybranej strony
        for widget in (self._preview_logo, self._preview_text):
            self._preview_row.removeWidget(widget)
        if values["logo_position"] == "right":
            self._preview_row.addWidget(self._preview_text, 1)
            self._preview_row.addWidget(self._preview_logo)
        else:
            self._preview_row.addWidget(self._preview_logo)
            self._preview_row.addWidget(self._preview_text, 1)

        image = self._effective_image()
        show_logo = image is not None and values["show_logo_on_documents"]
        self._preview_logo.setVisible(show_logo)
        if show_logo:
            self._preview_logo.setPixmap(
                QPixmap.fromImage(image).scaled(64, 64, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            )

    # ------------------------------------------------------------------
    # Zapis
    # ------------------------------------------------------------------

    def _save(self) -> None:
        values = self._collect()
        text_fields = ("tax_id", "address", "postal_city", "phone", "email", "website", "bank_account")
        if not values["name"] and any(values[k] for k in text_fields):
            self.show_error("Podaj nazwę firmy — pojawi się w nagłówku zestawień.", self.name_edit)
            return
        if values["tax_id"] and not is_valid_nip(values["tax_id"]):
            self.show_error("NIP wygląda na nieprawidłowy — sprawdź, czy ma 10 cyfr i poprawną sumę kontrolną.",
                            self.tax_id_edit)
            return
        if values["email"] and ("@" not in values["email"] or " " in values["email"]):
            self.show_error("Adres e-mail wygląda na nieprawidłowy.", self.email_edit)
            return
        if values["tax_id"]:
            values["tax_id"] = format_nip(values["tax_id"])

        try:
            if self._pending_image is not None:
                self._profile.set_logo_image(self._pending_image)
            elif self._logo_removed:
                self._profile.clear_logo()
            self._profile.update(**values)
        except (OSError, ValueError) as exc:
            self.show_error(f"Nie udało się zapisać danych firmy: {exc}")
            return
        self.accept()
