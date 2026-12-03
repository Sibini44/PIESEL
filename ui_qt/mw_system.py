"""Mixin MainWindow: SystemMixin - metody wydzielone z main_window.py (bez zmian w dzialaniu)."""
from __future__ import annotations

from pathlib import Path
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QDialog, QFileDialog, QMessageBox
from mini_erp.excel_export import export_production_workbook
from mini_erp.contact_service import ContactError
from .dialogs import (
    BackupDialog,
    ContactDialog,
    ExportDialog,
    NotificationHistoryDialog,
    AboutDialog,
    ReportDialog,
    ThemeAdminDialog,
    ask_yes_no,
)
from .csv_dialogs import CsvExportDialog, CsvImportDialog
from .company_dialog import CompanyDialog
from .command_palette import CommandPalette, PaletteCommand
import logging

_log = logging.getLogger(__name__)


class SystemMixin:
    def _update_nav_badges(self, items, invoices_debt) -> None:
        """Alerty na pasku nawigacji i kafelkach menu glownego: zalegle faktury i platnosci, niskie stany,
        spoznione zamowienia, dostawy w drodze."""
        from datetime import date as _date
        from mini_erp.database import connect
        from mini_erp.receivables_service import OVERDUE
        from mini_erp.supplier_order_service import PLACED
        from .customer_orders_tab import TAB_ZAMOWIENIA
        from .item_models import is_low_stock
        from .receivables_tab import TAB_NALEZNOSCI
        from .supplier_orders_tab import TAB_ZAMOWIENIA_DOSTAWCOM
        from .constants import TAB_MAGAZYN
        red, amber, blue = "#dc2626", "#d97706", "#2563eb"
        badges: dict[int, tuple[str, str, str]] = {}

        def put(name: str, count: int, color: str, text: str, dot: bool = True) -> None:
            index = getattr(self, "_tab_index", {}).get(name)
            if index is not None and count > 0:
                badges[index] = (str(count) if dot else "", color, text)

        overdue = sum(1 for d in invoices_debt if d.status == OVERDUE)
        put(TAB_NALEZNOSCI, overdue, red, f"{overdue} po terminie")
        payables = sum(1 for d in self.payables_service.list_invoices() if d.status == OVERDUE)
        put("Zobowiazania", payables, red, f"{payables} po terminie")
        low = sum(1 for i in items if is_low_stock(i))
        put(TAB_MAGAZYN, low, amber, f"{low} do uzupełnienia")
        with connect() as conn:
            late = conn.execute(
                "SELECT COUNT(*) FROM customer_orders WHERE status IN ('nowe', 'potwierdzone') "
                "AND due_date != '' AND due_date < ?", (_date.today().isoformat(),)).fetchone()[0]
        put(TAB_ZAMOWIENIA, late, red, f"{late} po terminie")
        placed = sum(1 for o in self.supplier_order_service.list_orders() if o.status == PLACED)
        put(TAB_ZAMOWIENIA_DOSTAWCOM, placed, blue, f"{placed} w drodze", dot=False)
        self._game_nav.set_badges(badges)


    def open_command_palette(self) -> None:
        from . import ux_state

        def tracked(key: str, callback):
            def run():
                ux_state.push_recent(key)
                callback()
            return run

        cmds: list[PaletteCommand] = []
        for group_title, entries in self._nav_groups:
            for idx, label, _icon in entries:
                cmds.append(PaletteCommand(
                    f"Przejdź do: {label}",
                    tracked(f"tab:{label}", lambda i=idx: self.tabs.setCurrentIndex(i)),
                    group=group_title, keywords=label, key=f"tab:{label}",
                ))
        actions = [
            ("Nowa sprzedaż",            self.record_sale,     "Ctrl+N", "faktura"),
            ("Nowy zakup",               self.add_purchase,    "Ctrl+Shift+N", "dostawca"),
            ("Dodaj klienta",            self.add_client,      "Ctrl+K", "kontrahent"),
            ("Dodaj materiał / produkt", self.add_item,        "Ctrl+M", "magazyn pozycja"),
            ("Dodaj składnik receptury", self.add_recipe_line, "",       "receptura"),
            ("Utwórz produkcję",         self.complete_order,  "Ctrl+P", "zlecenie"),
            ("Produkcja zbiorcza",       self.complete_batch,  "Ctrl+Alt+P", "kilka produktów partia"),
            ("Przesunięcie MM między magazynami", self.new_stock_move, "", "magazyn mm przesuń"),
            ("Rozchód wewnętrzny RW",    self.new_stock_issue, "",       "magazyn rw strata"),
            ("Nowy magazyn",             self.new_warehouse,   "",       "lokalizacja"),
            ("Kalkulator odzysku miedzi", self.open_copper_calculator, "Ctrl+Shift+M", "kable miedź złom"),
            ("Cofnij ostatnie usunięcie", self.undo_last_delete, "Ctrl+Z", "przywróć"),
            ("Eksportuj bieżący widok do CSV", self.export_current_view_csv, "Ctrl+Shift+E", "excel tabela"),
            ("Raporty",                  self.open_reports,    "Ctrl+R", ""),
            ("Kopia zapasowa",           self.open_backup,     "Ctrl+B", "backup"),
            ("Eksport do Excela",        self.export_excel,    "",       "xlsx"),
            ("Dane firmy i logo",        self.open_company_dialog, "",   "nip adres nazwa firmy"),
            ("Wygląd i motywy",          self.open_theme_admin, "",      "kolory"),
            ("Odśwież dane",             self.refresh,         "F5",     ""),
        ]
        for title, cb, shortcut, kw in actions:
            cmds.append(PaletteCommand(title, tracked(f"act:{title}", cb), group="Akcja",
                                       shortcut=shortcut, keywords=kw, key=f"act:{title}"))

        self._palette = CommandPalette(cmds, self, provider=self._palette_records(),
                                       recents=ux_state.load_recents())
        self._palette.show_centered()

    def _palette_records(self):
        """Wyszukiwarka rekordow w palecie: klienci, pozycje magazynowe i faktury (po wpisaniu 2+ znaków)."""
        from .command_palette import _fold
        from .constants import TAB_KLIENCI, TAB_MAGAZYN, TAB_SPRZEDAZ
        from .sales_grouping import group_invoices
        cache: dict = {}

        def load() -> list:
            if cache:
                return cache["rows"]
            rows = []
            try:
                for c in self.sales_service.list_clients():
                    rows.append((f"Klient: {c.name}", f"{c.name} {c.tax_id} {c.email} {c.phone}", TAB_KLIENCI, c.name))
                for i in self.service.list_items():
                    rows.append((f"Pozycja: {i.name} ({i.sku})", f"{i.name} {i.sku}", TAB_MAGAZYN, i.name))
                for inv in group_invoices(self.sales_service.list_sales()):
                    rows.append((f"Faktura: {inv.invoice_number} — {inv.client_name}",
                                 f"{inv.invoice_number} {inv.client_name}", TAB_SPRZEDAZ, inv.invoice_number))
            except Exception:
                _log.warning("Zignorowany blad", exc_info=True)
            cache["rows"] = rows
            return rows

        def provider(query: str) -> list[PaletteCommand]:
            tokens = _fold(query).split()
            out = []
            for title, hay, tab, needle in load():
                if all(t in _fold(hay) for t in tokens):
                    out.append(PaletteCommand(title, lambda t=tab, n=needle: self._goto_record(t, n), group="Rekord"))
                    if len(out) >= 15:
                        break
            return out

        return provider

    def _goto_record(self, tab_name: str, text: str) -> None:
        """Przechodzi do zakładki i wpisuje szukaną frazę w jej polu wyszukiwania."""
        from PySide6.QtWidgets import QLineEdit
        self._go_to_tab(tab_name)
        widget = self.tabs.currentWidget()
        if widget is None:
            return
        for edit in widget.findChildren(QLineEdit):
            if edit.isVisibleTo(widget) and "szukaj" in (edit.placeholderText() or "").lower():
                edit.setText(text)
                edit.setFocus()
                return

    def export_current_view_csv(self) -> None:
        """Eksport głównej tabeli bieżącej zakładki do CSV (z filtrami, sortowaniem i kolejnością kolumn)."""
        from .table_view import PieselTableView
        widget = self.tabs.currentWidget()
        tables = widget.findChildren(PieselTableView) if widget is not None else []
        tables = [t for t in tables if t.isVisibleTo(widget) and t.model() is not None]
        if not tables:
            self._notify_error("Ta zakładka nie ma tabeli do wyeksportowania.", title="Eksport CSV")
            return
        table = max(tables, key=lambda t: t.model().rowCount() * max(t.width(), 1))
        path = table.export_csv()
        if path:
            self._status(f"Wyeksportowano widok: {path}")
            self._notify_ok("Wyeksportowano do CSV", path)

    def _fill_recent_menu(self) -> None:
        from . import ux_state
        self._m_recent.clear()
        keys = ux_state.load_recents()
        if not keys:
            self._m_recent.addAction("(brak)").setEnabled(False)
            return
        for key in keys:
            kind, _, name = key.partition(":")
            if kind == "tab":
                act = self._m_recent.addAction(f"Przejdź do: {name}")
                act.triggered.connect(lambda _=False, n=name: self._go_to_tab(n))


    # ------------------------------------------------------------------
    # Logo
    # ------------------------------------------------------------------

    def _migrate_legacy_logo(self) -> None:
        """Pierwszy start z nowymi danymi firmy: przejmuje logo wybrane dawniej
        przez „Zmień logo…” (ścieżka z BackupService), żeby nie zniknęło."""
        if not self.company.is_new or self.company.logo_path() is not None:
            return
        try:
            legacy = self._backup_svc.get_logo_path()
            if legacy and Path(legacy).exists():
                self.company.set_logo_from_file(legacy)
                self.company.save()
        except Exception:   # brak starego logo albo nieczytelny plik - nic nie tracimy
            _log.warning("Zignorowany blad", exc_info=True)


    def _reload_logo(self) -> None:
        """Logo i nazwa firmy w panelu bocznym."""
        pixmap = self.company.logo_pixmap()
        if pixmap is not None:
            pixmap = pixmap.scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            pixmap.setDevicePixelRatio(2.0)    # 72 px fizycznych = 36 px w panelu, ostre na HiDPI
            for lbl in self._logo_labels:
                lbl.setPixmap(pixmap)
                lbl.setVisible(True)
        else:
            for lbl in self._logo_labels:
                lbl.setVisible(False)
        name = self.company.data.name
        for nav in self._navs:
            nav.set_brand(name or "PIESEL", name)
        self._apply_app_icon()


    def _apply_app_icon(self) -> None:
        """Ikona okna aplikacji i wszystkich okienek dialogowych = logo firmy (albo litera P, gdy brak logo)."""
        from PySide6.QtGui import QIcon, QPainter, QPixmap
        from PySide6.QtWidgets import QApplication
        logo = self.company.logo_pixmap()
        side = 256
        canvas = QPixmap(side, side)
        canvas.fill(Qt.transparent)
        painter = QPainter(canvas)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setRenderHint(QPainter.SmoothPixmapTransform)
        if logo is not None:
            scaled = logo.scaled(side, side, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            painter.drawPixmap((side - scaled.width()) // 2, (side - scaled.height()) // 2, scaled)
        else:
            accent = getattr(getattr(self, "_current_theme", None), "accent", None) or "#4f46e5"
            painter.setBrush(QColor(accent))
            painter.setPen(Qt.NoPen)
            painter.drawRoundedRect(canvas.rect().adjusted(8, 8, -8, -8), 48, 48)
            painter.setPen(Qt.white)
            font = painter.font()
            font.setPixelSize(150)
            font.setBold(True)
            painter.setFont(font)
            painter.drawText(canvas.rect(), Qt.AlignCenter, "P")
        painter.end()
        icon = QIcon(canvas)
        self.setWindowIcon(icon)
        app = QApplication.instance()
        if app is not None:
            app.setWindowIcon(icon)     # dziedzicza je okienka dialogowe i komunikaty


    def open_company_dialog(self) -> None:
        accent = getattr(getattr(self, "_current_theme", None), "accent", None)
        if CompanyDialog(self.company, self, theme_accent=accent).exec() != QDialog.Accepted:
            return
        self._reload_logo()
        # Zachowujemy zgodność ze starym ustawieniem logo (np. dla kopii zapasowej).
        try:
            path = self.company.logo_path()
            self._backup_svc.set_logo_path(str(path) if path else "")
        except Exception:
            _log.warning("Zignorowany blad", exc_info=True)
        self._status("Dane firmy zapisane.")


    def _change_logo(self) -> None:
        self.open_company_dialog()


    def open_theme_admin(self) -> None:
        ThemeAdminDialog(self.theme_manager, self.apply_theme, self).exec()


    def open_backup(self) -> None:
        BackupDialog(self).exec()


    def open_reports(self) -> None:
        ReportDialog(self).exec()


    def _show_notification_history(self) -> None:
        NotificationHistoryDialog(self._notifications.get_history(), self).exec()


    def _about(self) -> None:
        try:
            from mini_erp._version import __version__
        except ImportError:
            __version__ = "?"
        AboutDialog(__version__, self).exec()


    def _refresh_contacts(self, search: str = "") -> None:
        # Szukanie dziala lokalnie w widoku (contacts_tab.py), wiec zawsze ladujemy wszystkie kontakty.
        self.contacts_view.set_data(self.contact_service.list_contacts())


    def open_csv_export(self) -> None:
        CsvExportDialog(self).exec()


    def open_csv_import(self) -> None:
        CsvImportDialog(self, on_done=self.refresh).exec()


    def export_excel(self) -> None:
        active_tab = self.tabs.tabText(self.tabs.currentIndex())
        dlg = ExportDialog(active_tab, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_sheets:
            return
        sheets = dlg.result_sheets
        default = f"{sheets[0].lower()}.xlsx" if len(sheets) == 1 else "eksport.xlsx"
        path, _ = QFileDialog.getSaveFileName(self, "Zapisz plik Excel", default, "Excel (*.xlsx)")
        if not path:
            return
        try:
            export_production_workbook(Path(path), sheet_names=sheets)
        except (OSError, ValueError) as e:
            QMessageBox.critical(self, "Błąd eksportu", str(e))
            return
        self._status(f"Eksport gotowy: {path}")


    def add_contact(self) -> None:
        dlg = ContactDialog(parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.contact_service.create_contact(**dlg.result_data)
            self._refresh_contacts(self._contact_search.text())
            self._notify_ok("Dodano kontakt")
        except (ValueError, ContactError) as e:
            self._notify_error(str(e))


    def edit_contact(self) -> None:
        contact = self._selected_source_row(self.contacts_table)
        if not contact:
            self._notifications.notify(kind="info", title="Brak wyboru", subtitle="Zaznacz kontakt.")
            return
        dlg = ContactDialog(contact=contact, parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.contact_service.update_contact(contact.id, **dlg.result_data)
            self._refresh_contacts(self._contact_search.text())
            self._notify_ok("Zaktualizowano kontakt")
        except (ValueError, ContactError) as e:
            self._notify_error(str(e))


    def delete_contact(self) -> None:
        contact = self._selected_source_row(self.contacts_table)
        if not contact:
            self._notifications.notify(kind="info", title="Brak wyboru", subtitle="Zaznacz kontakt.")
            return
        if ask_yes_no(self, "Potwierdź", f"Usunąć: {contact.full_name}?") != QMessageBox.Yes:
            return
        try:
            self.contact_service.delete_contact(contact.id)
            self._refresh_contacts(self._contact_search.text())
            self._notify_ok(f"Usunięto kontakt: {contact.full_name}")
        except ContactError as e:
            self._notify_error(str(e))
