"""Mixin MainWindow: SalesMixin - metody wydzielone z main_window.py (bez zmian w dzialaniu)."""
from __future__ import annotations

import difflib
from typing import Any
from PySide6.QtWidgets import QDialog, QMessageBox
from mini_erp.models import MATERIAL, PRODUCT
from mini_erp.sales_service import SalesError
from mini_erp.receivables_service import ReceivablesError
from mini_erp.customer_order_service import OrderError
from mini_erp.price_service import PriceError
from mini_erp.returns_service import ReturnsError
from .credit_note_dialog import CreditNoteDialog
from mini_erp.quest_service import quest_events
from .formatters import fmt_currency
from .dialogs import (
    ClientDialog,
    PriceDialog,
    SaleDialog,
    PaymentDialog,
    RealizeOrderDialog,
    DueDateDialog,
    ask_yes_no,
)
from .item_models import SERVICE


class SalesMixin:

    def _sellable_items(self) -> list:
        """Co mozna sprzedac / zamowic / wycenic: produkty, materialy (np. surowiec, zlom, odzyskane
        czesci) i uslugi. Material schodzi z magazynu przy sprzedazy tak samo jak produkt."""
        return (self.service.list_items(PRODUCT) + self.service.list_items(MATERIAL)
                + self.service.list_items(SERVICE))

    def add_client(self) -> None:
        dlg = ClientDialog(self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return

        duplicate = self._find_duplicate_client(dlg.result_data)
        if duplicate is not None:
            if ask_yes_no(
                self, "Możliwy duplikat",
                f"Podobny klient już istnieje:\n\n"
                f"„{duplicate.name}” (NIP: {duplicate.tax_id or '—'})\n\n"
                f"Dodać mimo to nowego klienta?",
            ) != QMessageBox.Yes:
                return

        try:
            self.sales_service.create_client(**dlg.result_data); self.refresh(); self._status(f"Dodano klienta: {dlg.result_data['name']}.")
            self._notify_ok(f"Dodano klienta: {dlg.result_data['name']}")
        except ValueError as e:
            self._notify_error(str(e))


    def edit_client(self) -> None:
        client = self.clients_view.selected_client()
        if client is None:
            return
        dlg = ClientDialog(self, client=client)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return

        duplicate = self._find_duplicate_client(dlg.result_data, exclude_id=client.id)
        if duplicate is not None:
            if ask_yes_no(
                self, "Możliwy duplikat",
                f"Podobny klient już istnieje:\n\n"
                f"„{duplicate.name}” (NIP: {duplicate.tax_id or '—'})\n\n"
                f"Zapisać zmiany mimo to?",
            ) != QMessageBox.Yes:
                return

        try:
            self.sales_service.update_client(client.id, **dlg.result_data)
            self.refresh(); self._status(f"Zapisano klienta: {dlg.result_data['name']}.")
            self._notify_ok(f"Zapisano klienta: {dlg.result_data['name']}")
        except (ValueError, SalesError) as e:
            self._notify_error(str(e))


    def _find_duplicate_client(self, new_data: dict, exclude_id: int | None = None) -> Any:
        """Ten sam NIP (jesli podany) albo nazwa podobna >= 85% (literowki,
        wielkosc liter, spacje) - zwraca istniejacego klienta albo None."""
        new_tax_id = (new_data.get("tax_id") or "").strip()
        new_name = (new_data.get("name") or "").strip().lower()
        if not new_name:
            return None

        for existing in self.sales_service.list_clients():
            if exclude_id is not None and existing.id == exclude_id:
                continue
            existing_tax_id = (existing.tax_id or "").strip()
            if new_tax_id and existing_tax_id and new_tax_id == existing_tax_id:
                return existing
            similarity = difflib.SequenceMatcher(None, new_name, existing.name.strip().lower()).ratio()
            if similarity >= 0.85:
                return existing
        return None


    def record_sale(self, client=None) -> None:
        clients  = self.sales_service.list_clients()
        products = self._sellable_items()
        if not clients:
            self._notifications.notify(kind="info", title="Brak klientów", subtitle="Dodaj najpierw klienta.")
            return
        if not products:
            self._notifications.notify(kind="info", title="Brak produktów", subtitle="Dodaj produkt albo materiał w Magazynie.")
            return
        dlg = SaleDialog(clients, products, self,
                         price_service=self._price_service)
        if client is not None and hasattr(client, "id"):
            match = next((c for c in clients if c.id == client.id), None)
            if match is not None:
                dlg.client_combo.select_object(match)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.sales_service.record_sale(**dlg.result_data)
            for line in dlg.result_data["lines"]:
                quest_events.sale_completed.emit(line["product_id"], line["quantity"])
            self.refresh(); self._status("Sprzedaz zapisana.")
            self._notify_ok("Sprzedaż zapisana")
        except SalesError as e:
            self._notify_error(str(e), title="Sprzedaż zatrzymana")


    # --- Zwroty i korekty ------------------------------------------------

    def new_credit_note(self, preselect: str | None = None) -> None:
        invoices = [(i.invoice_number, f"{i.invoice_number} — {i.client_name} — {fmt_currency(i.total)}")
                    for i in self.receivables_service.list_invoices()]
        if not invoices:
            self._notifications.notify(kind="info", title="Brak faktur", subtitle="Najpierw wystaw sprzedaż.")
            return
        dlg = CreditNoteDialog(invoices, preselect, self.returns_service, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.refresh()
        self._notify_ok(f"Wystawiono {dlg.result_number}")
        if dlg.overpaid > 0.005:
            QMessageBox.information(self, "Nadpłata",
                                    f"Faktura była już opłacona — do zwrotu klientowi: {fmt_currency(dlg.overpaid)}.")


    def credit_note_for_selected_invoice(self) -> None:
        inv = self.sales_view.selected_invoice()
        self.new_credit_note(getattr(inv, "invoice_number", None))


    def print_wz_for_selected_invoice(self) -> None:
        inv = self.sales_view.selected_invoice()
        if inv is None:
            self._status("Zaznacz fakturę, do której ma powstać WZ.")
            return
        printer = self.stock_doc_printer
        document = printer.build_document(printer.wz_html, inv, catalog=self._item_catalog())
        printer.deliver(self, document, f"WZ do {inv.invoice_number}",
                        inv.invoice_number.replace("FV", "WZ", 1).replace("/", "-") + ".pdf")


    def delete_credit_note(self, note) -> None:
        if ask_yes_no(self, "Usuwanie korekty", f"Usunąć {note.number}? Faktura wróci do poprzedniej wartości.") != QMessageBox.Yes:
            return
        try:
            self.returns_service.delete_note(note.id)
        except ReturnsError as e:
            self._notify_error(str(e), title="Korekty")
            return
        self.refresh()


    def delete_selected_credit_note(self) -> None:
        note = self.returns_view.selected_note()
        if note is None:
            self._status("Zaznacz korektę do usunięcia.")
        else:
            self.delete_credit_note(note)


    # --- Zamowienia klientow ---------------------------------------------

    def new_customer_order(self) -> None:
        clients  = self.sales_service.list_clients()
        products = self._sellable_items()
        if not clients:
            self._notifications.notify(kind="info", title="Brak klientów", subtitle="Dodaj najpierw klienta.")
            return
        if not products:
            self._notifications.notify(kind="info", title="Brak produktów", subtitle="Dodaj produkt albo materiał w Magazynie.")
            return
        dlg = SaleDialog(clients, products, self, price_service=self._price_service, order_mode=True)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            number = self.customer_order_service.create_order(**dlg.result_data)
            self.refresh()
            self._notify_ok("Zamówienie zapisane", number)
        except OrderError as e:
            self._notify_error(str(e), title="Zamówienie nie zapisane")


    def _order_action(self, action, ok_title: str, error_title: str, order) -> None:
        try:
            action()
            self.refresh()
            self._notify_ok(ok_title, order.number)
        except OrderError as e:
            self._notify_error(str(e), title=error_title)


    def confirm_customer_order(self, order) -> None:
        self._order_action(lambda: self.customer_order_service.set_status(order.id, "potwierdzone"),
                           "Zamówienie potwierdzone", "Nie można potwierdzić", order)


    def reopen_customer_order(self, order) -> None:
        self._order_action(lambda: self.customer_order_service.set_status(order.id, "nowe"),
                           "Zamówienie przywrócone", "Nie można przywrócić", order)


    def cancel_customer_order(self, order) -> None:
        if ask_yes_no(self, "Anulowanie zamówienia", f"Anulować zamówienie {order.number}?\n"
                      "Zarezerwowany towar wróci do puli dostępnych.", "Anuluj zamówienie", "Wróć") != QMessageBox.Yes:
            return
        self._order_action(lambda: self.customer_order_service.set_status(order.id, "anulowane"),
                           "Zamówienie anulowane", "Nie można anulować", order)


    def realize_customer_order(self, order) -> None:
        dlg = RealizeOrderDialog(order.number, order.total, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            invoice = self.customer_order_service.realize_order(order.id, **dlg.result_data)
        except OrderError as e:
            self._notify_error(str(e), title="Nie można zrealizować")
            return
        for line in self.customer_order_service.list_lines(order.id):
            quest_events.sale_completed.emit(line.product_id, line.quantity)
        self.refresh()
        self._notify_ok(f"Wystawiono fakturę {invoice}", order.number)


    def delete_customer_order(self, order) -> None:
        if ask_yes_no(self, "Usuwanie zamówienia", f"Usunąć zamówienie {order.number}?") != QMessageBox.Yes:
            return
        self._order_action(lambda: self.customer_order_service.delete_order(order.id),
                           "Zamówienie usunięte", "Nie można usunąć", order)


    def delete_selected_customer_order(self) -> None:
        order = self.customer_orders_view.selected_order()
        if order is None:
            self._status("Zaznacz zamówienie do usunięcia.")
        else:
            self.delete_customer_order(order)


    # --- Naleznosci ---------------------------------------------------

    def pay_selected_invoice(self) -> None:
        inv = self.receivables_view.selected_invoice()
        if inv is None:
            self._status("Zaznacz fakturę, do której chcesz dodać wpłatę.")
        elif inv.balance <= 0.005:
            self._notifications.notify(kind="info", title="Faktura opłacona", subtitle=inv.invoice_number)
        else:
            self.pay_invoice(inv)


    def pay_invoice(self, inv) -> None:
        dlg = PaymentDialog(inv.invoice_number, inv.balance, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.receivables_service.add_payment(inv.invoice_number, **dlg.result_data)
            self.refresh()
            self._notify_ok(f"Zapisano wpłatę: {fmt_currency(dlg.result_data['amount'])}", inv.invoice_number)
        except ReceivablesError as e:
            self._notify_error(str(e), title="Wpłata odrzucona")


    def mark_invoice_paid(self, inv) -> None:
        if ask_yes_no(self, "Rozliczenie faktury",
                      f"Oznaczyć fakturę {inv.invoice_number} jako opłaconą?\n"
                      f"Zostanie dopisana wpłata na {fmt_currency(inv.balance)}.",
                      "Oznacz jako opłaconą", "Anuluj") != QMessageBox.Yes:
            return
        try:
            self.receivables_service.mark_paid(inv.invoice_number)
            self.refresh()
            self._notify_ok("Faktura opłacona", inv.invoice_number)
        except ReceivablesError as e:
            self._notify_error(str(e), title="Nie można rozliczyć")


    def edit_due_date(self, inv) -> None:
        dlg = DueDateDialog(inv.invoice_number, inv.due_date, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.receivables_service.set_due_date(inv.invoice_number, **dlg.result_data)
            self.refresh()
            self._notify_ok("Zmieniono termin płatności", inv.invoice_number)
        except ReceivablesError as e:
            self._notify_error(str(e), title="Nie można zmienić terminu")


    def delete_payment(self, payment) -> None:
        if ask_yes_no(self, "Usuwanie wpłaty",
                      f"Usunąć wpłatę {fmt_currency(payment.amount)} z faktury {payment.invoice_number}?") != QMessageBox.Yes:
            return
        self.receivables_service.delete_payment(payment.id)
        self.refresh()
        self._notify_ok("Usunięto wpłatę", payment.invoice_number)


    # ------------------------------------------------------------------
    # Kontakty
    # ------------------------------------------------------------------

    def add_price(self) -> None:
        products = self._sellable_items()
        clients  = self.sales_service.list_clients()
        if not products:
            self._notifications.notify(kind="info", title="Brak produktów", subtitle="Dodaj najpierw produkt albo materiał w Magazynie.")
            return
        # Jesli zaznaczona cena na liscie - preselect
        sel = self._prices_table.selectionModel().selectedRows()
        pre_prod = pre_cli = None
        if sel:
            proxy = self._prices_table.model()
            rec = proxy.sourceModel().row_object(
                proxy.mapToSource(sel[0]).row()
            )
            for p in products:
                if p.id == rec.product_id:
                    pre_prod = p; break
            if rec.client_id:
                for c in clients:
                    if c.id == rec.client_id:
                        pre_cli = c; break

        dlg = PriceDialog(products, clients, self,
                          preselect_product=pre_prod,
                          preselect_client=pre_cli)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._price_service.set_price(**dlg.result_data)
            self.refresh()
            self._status("Cena zapisana w cenniku.")
            self._notify_ok("Cena zapisana w cenniku")
        except PriceError as e:
            self._notify_error(str(e))


    def delete_price(self) -> None:
        sel = self._prices_table.selectionModel().selectedRows()
        if not sel:
            self._notifications.notify(kind="info", title="Brak wyboru", subtitle="Zaznacz cenę do usunięcia.")
            return
        proxy = self._prices_table.model()
        rec = proxy.sourceModel().row_object(proxy.mapToSource(sel[0]).row())
        if ask_yes_no(
            self, "Potwierdz",
            f"Usunac cene {fmt_currency(rec.unit_price)} dla '{rec.product_name}' "
            f"({rec.client_name})?"
        ) != QMessageBox.Yes:
            return
        self._price_service.delete_price(rec.id)
        self.refresh()
        self._notify_ok(f"Usunięto cenę: {rec.product_name}")
