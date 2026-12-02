"""Mixin MainWindow: PurchasingMixin - metody wydzielone z main_window.py (bez zmian w dzialaniu)."""
from __future__ import annotations

from PySide6.QtWidgets import QDialog, QMessageBox
from mini_erp.purchase_service import PurchaseError
from mini_erp.receivables_service import ReceivablesError
from mini_erp.supplier_order_service import SupplierOrderError
from .supplier_orders_tab import TAB_ZAMOWIENIA_DOSTAWCOM
from .formatters import fmt_currency
from .dialogs import (
    PurchaseDialog,
    PaymentDialog,
    RealizeOrderDialog,
    RestockDialog,
    DueDateDialog,
    ask_yes_no,
)


class PurchasingMixin:

    def add_purchase(self) -> None:
        items   = self.service.list_items()
        if not items:
            self._notifications.notify(kind="info", title="Brak pozycji", subtitle="Dodaj materiał lub produkt.")
            return
        self._open_purchase_dialog(items)


    def _open_purchase_dialog(self, items, prefill_item=None, prefill_quantity: float | None = None) -> None:
        clients = self.sales_service.list_clients()
        dlg = PurchaseDialog(items, clients, self, prefill_item=prefill_item, prefill_quantity=prefill_quantity)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.purchase_service.create_purchase(**dlg.result_data); self.refresh(); self._status("Zakup zapisany.")
            self._notify_ok("Zakup zapisany")
        except PurchaseError as e:
            self._notify_error(str(e), title="Zakup zatrzymany")


    # --- Zamowienia u dostawcow i zobowiazania ------------------------------

    def restock_orders(self) -> None:
        suggestions = self.supplier_order_service.restock_suggestions()
        if not suggestions:
            self._notifications.notify(kind="info", title="Nic do zamówienia",
                                       subtitle="Żadna pozycja nie jest poniżej minimum.")
            return
        dlg = RestockDialog(suggestions, self, clients=self.sales_service.list_clients())
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            numbers = self.supplier_order_service.create_orders(dlg.result_data["lines"])
            self.refresh()
            self._notify_ok(f"Utworzono zamówień: {len(numbers)}", ", ".join(numbers[:3]))
            self._go_to_tab(TAB_ZAMOWIENIA_DOSTAWCOM)
        except SupplierOrderError as e:
            self._notify_error(str(e), title="Zamówienia nie zapisane")


    def _supplier_action(self, action, ok_title: str, error_title: str, order) -> None:
        try:
            action()
            self.refresh()
            self._notify_ok(ok_title, order.number)
        except SupplierOrderError as e:
            self._notify_error(str(e), title=error_title)


    def receive_supplier_order(self, order) -> None:
        dlg = RealizeOrderDialog(
            order.number, order.total, self, title="Przyjęcie dostawy", button="Przyjmij dostawę",
            value_label="Wartość dostawy",
            hint="Pozycje zamówienia zostaną zapisane jako zakupy: wzrośnie stan magazynowy "
                 "i powstanie zobowiązanie wobec dostawcy.")
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        self._supplier_action(lambda: self.supplier_order_service.receive_order(order.id, **dlg.result_data),
                              "Dostawa przyjęta", "Nie można przyjąć dostawy", order)


    def cancel_supplier_order(self, order) -> None:
        if ask_yes_no(self, "Anulowanie zamówienia", f"Anulować zamówienie {order.number}?",
                      "Anuluj zamówienie", "Wróć") != QMessageBox.Yes:
            return
        self._supplier_action(lambda: self.supplier_order_service.set_status(order.id, "anulowane"),
                              "Zamówienie anulowane", "Nie można anulować", order)


    def reopen_supplier_order(self, order) -> None:
        self._supplier_action(lambda: self.supplier_order_service.set_status(order.id, "zlozone"),
                              "Zamówienie przywrócone", "Nie można przywrócić", order)


    def delete_supplier_order(self, order) -> None:
        if ask_yes_no(self, "Usuwanie zamówienia", f"Usunąć zamówienie {order.number}?") != QMessageBox.Yes:
            return
        self._supplier_action(lambda: self.supplier_order_service.delete_order(order.id),
                              "Zamówienie usunięte", "Nie można usunąć", order)


    def delete_selected_supplier_order(self) -> None:
        order = self.supplier_orders_view.selected_order()
        if order is None:
            self._status("Zaznacz zamówienie do usunięcia.")
        else:
            self.delete_supplier_order(order)


    def pay_selected_purchase(self) -> None:
        doc = self.payables_view.selected_invoice()
        if doc is None:
            self._status("Zaznacz zakup, do którego chcesz dodać płatność.")
        elif doc.balance <= 0.005:
            self._notifications.notify(kind="info", title="Zakup opłacony", subtitle=doc.invoice_number)
        else:
            self.pay_purchase(doc)


    def pay_purchase(self, doc) -> None:
        dlg = PaymentDialog(doc.invoice_number, doc.balance, self, title="Płatność do zakupu")
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.payables_service.add_payment(doc.invoice_number, **dlg.result_data)
            self.refresh()
            self._notify_ok(f"Zapisano płatność: {fmt_currency(dlg.result_data['amount'])}", doc.invoice_number)
        except ReceivablesError as e:
            self._notify_error(str(e), title="Płatność odrzucona")


    def mark_purchase_paid(self, doc) -> None:
        if ask_yes_no(self, "Rozliczenie zakupu",
                      f"Oznaczyć {doc.invoice_number} jako opłacony?\n"
                      f"Zostanie dopisana płatność na {fmt_currency(doc.balance)}.",
                      "Oznacz jako opłacony", "Anuluj") != QMessageBox.Yes:
            return
        try:
            self.payables_service.mark_paid(doc.invoice_number)
            self.refresh()
            self._notify_ok("Zakup opłacony", doc.invoice_number)
        except ReceivablesError as e:
            self._notify_error(str(e), title="Nie można rozliczyć")


    def edit_purchase_due_date(self, doc) -> None:
        dlg = DueDateDialog(doc.invoice_number, doc.due_date, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.payables_service.set_due_date(doc.invoice_number, **dlg.result_data)
            self.refresh()
            self._notify_ok("Zmieniono termin płatności", doc.invoice_number)
        except ReceivablesError as e:
            self._notify_error(str(e), title="Nie można zmienić terminu")


    def delete_purchase_payment(self, payment) -> None:
        if ask_yes_no(self, "Usuwanie płatności",
                      f"Usunąć płatność {fmt_currency(payment.amount)} z {payment.invoice_number}?") != QMessageBox.Yes:
            return
        self.payables_service.delete_payment(payment.id)
        self.refresh()
        self._notify_ok("Usunięto płatność", payment.invoice_number)
