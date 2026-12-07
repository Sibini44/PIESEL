"""Mixin MainWindow: WarehouseMixin - metody wydzielone z main_window.py (bez zmian w dzialaniu)."""
from __future__ import annotations

from typing import Any
from PySide6.QtCore import Qt, QSettings
from PySide6.QtWidgets import (
    QDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QStackedWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)
from mini_erp.models import MATERIAL, PRODUCT
from mini_erp.production_service import ProductionError
from mini_erp.stock_count_service import StockCountError
from mini_erp.warehouse_service import MM, RW, WarehouseError
from mini_erp.quest_service import quest_events
from .constants import TAB_MAGAZYN
from .table_view import PieselTableView
from .stock_docs_tab import TAB_DOKUMENTY_MAG
from .formatters import fmt_currency, fmt_qty
from .dialogs import ItemDialog, ProductionOrderDialog, RecipeDialog, ask_number, ask_text, ask_yes_no
from .models import ListTableModel
from .stock_doc_dialog import StockDocDialog
from .warehouse_tile_view import WarehouseTileView
from .item_models import ItemsProxy, SERVICE, is_low_stock


class WarehouseMixin:

    def _open_item_edit(self) -> None:
        pass  # edycja inline — dwuklik juz dziala przez EditableListTableModel


    def _add_magazyn_tab(self, model: ListTableModel, empty_text: str = "Brak danych",
                          on_edit=None, on_delete=None) -> tuple:
        """
        Wariant _add_tab dla magazynu: to samo co _add_tab, ale dokłada
        QStackedWidget z drugim widokiem (kafelki) i przycisk przełączający.
        """
        proxy = ItemsProxy(self)
        proxy.setSourceModel(model)
        proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        proxy.setFilterKeyColumn(-1)
        proxy.number_keys = {
            6: lambda i: self._item_avg_cost.get(i.id, 0.0),
            7: lambda i: self._item_value(i) or 0.0,
            8: lambda i: self._reserved.get(i.id, 0.0),
            9: lambda i: self._on_order.get(i.id, 0.0),
            10: lambda i: self._fifo_value(i)[0] or 0.0,
        }

        table = PieselTableView(
            empty_text=empty_text,
            on_edit_request=on_edit,
            on_delete_request=on_delete,
        )
        table.setModel(proxy)
        from PySide6.QtWidgets import QAbstractItemView
        table.setEditTriggers(
            QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
        )

        self.items_tile_view = WarehouseTileView(on_image_change=self._on_item_image_changed,
                                                on_min_change=self._on_item_min_changed)

        stack = QStackedWidget()
        stack.addWidget(table)                  # index 0: tabela (domyślna)
        stack.addWidget(self.items_tile_view)    # index 1: kafelki

        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        top_row = QHBoxLayout()
        from PySide6.QtWidgets import QLineEdit
        search = QLineEdit()
        search.setPlaceholderText("Szukaj…")
        search.setClearButtonEnabled(True)
        search.setMaximumWidth(240)
        search.textChanged.connect(proxy.setFilterFixedString)
        search.textChanged.connect(self.items_tile_view.filter_text)
        top_row.addWidget(search)

        view_btn = QToolButton()
        view_btn.setText("Widok: Kafelki")
        view_btn.setCheckable(True)
        view_btn.clicked.connect(lambda: self._toggle_magazyn_view(stack, view_btn))
        top_row.addWidget(view_btn)

        self._low_btn = QToolButton()
        self._low_btn.setCheckable(True)
        self._low_btn.setText("Do uzupełnienia")
        self._low_btn.setToolTip("Pokaż tylko pozycje, których stan jest na progu minimum lub poniżej")
        self._low_btn.toggled.connect(lambda on: self._set_low_filter(proxy, on))
        top_row.addWidget(self._low_btn)
        top_row.addStretch(1)
        self._magazyn_value_label = QLabel("")
        self._magazyn_value_label.setStyleSheet("font-weight:600;")
        self._magazyn_value_label.setToolTip(
            "FIFO: stan wyceniony po cenach najnowszych partii (zakupy i produkcja).\n"
            "Średnia: stan × średnia cena zakupu ważona ilością. Pozycje bez historii zakupów nie są wliczane.")
        top_row.addWidget(self._magazyn_value_label)

        lay.addLayout(top_row)
        lay.addWidget(stack)
        self.tabs.addTab(container, TAB_MAGAZYN)

        # Przywroc zapamietany tryb widoku (tabela/kafelki) z poprzedniego
        # uruchomienia - ten sam QSettings co geometria okna.
        saved_mode = QSettings("PIESEL", "MainWindow").value("magazyn_view_mode", "table")
        if saved_mode == "tile":
            stack.setCurrentIndex(1)
            view_btn.setChecked(True)
            view_btn.setText("Widok: Lista")

        return table, stack, view_btn


    def _set_low_filter(self, proxy: ItemsProxy, on: bool) -> None:
        proxy.only_low = on
        proxy.invalidateFilter()
        self.items_tile_view.set_only_low(on)


    def _update_low_button(self, items) -> None:
        low = sum(1 for i in items if is_low_stock(i))
        self._low_btn.setText(f"Do uzupełnienia ({low})" if low else "Do uzupełnienia")
        self._low_btn.setStyleSheet("QToolButton{color:#dc2626;font-weight:600;}" if low else "")


    def _selected_magazyn_item(self):
        """Zaznaczona pozycja magazynu - w widoku listy albo kafelków."""
        if self._magazyn_stack.currentIndex() == 1:
            return self.items_tile_view.current_item_object()
        return self._selected_source_row(self.items_table)


    def order_selected_item(self) -> None:
        """Skrót „Zamów”: nowy zakup zaznaczonej pozycji z ilością uzupełnioną do minimum."""
        item = self._selected_magazyn_item()
        if item is None:
            self._notifications.notify(kind="info", title="Zaznacz pozycję",
                                       subtitle="Wskaż w magazynie, co chcesz zamówić.")
            return
        items = self.service.list_items()
        target = next((i for i in items if i.id == item.id), None)   # swieze dane, ta sama instancja co w combo
        if target is None:
            return
        missing = None
        if (target.min_quantity or 0) > 0 and target.stock_quantity < target.min_quantity - 1e-9:
            missing = target.min_quantity - target.stock_quantity
        self._open_purchase_dialog(items, target, missing)


    def _toggle_magazyn_view(self, stack: QStackedWidget, btn: QToolButton) -> None:
        if stack.currentIndex() == 0:
            stack.setCurrentIndex(1)
            btn.setText("Widok: Lista")
            mode = "tile"
        else:
            stack.setCurrentIndex(0)
            btn.setText("Widok: Kafelki")
            mode = "table"
        QSettings("PIESEL", "MainWindow").setValue("magazyn_view_mode", mode)


    def _on_item_min_changed(self, item, minimum: float) -> None:
        try:
            self.service.update_item(item.id, min_quantity=minimum)
            self.refresh()
            self._status(f"Minimalny zapas: {item.name} → {fmt_qty(minimum)}")
        except (AttributeError, ValueError, ProductionError) as e:
            self._notify_error(str(e))


    def _on_item_image_changed(self, item, image_path: str) -> None:
        try:
            self.service.update_item(item.id, image_path=image_path)
            self.refresh()
            self._status(f"Zaktualizowano zdjęcie: {item.name}")
            self._notify_ok(f"Zaktualizowano zdjęcie: {item.name}")
        except (AttributeError, ValueError, ProductionError) as e:
            self._notify_error(str(e))


    # --- wycena magazynu ---------------------------------------------

    def _update_item_valuation(self, items, purchases) -> None:
        """Srednia cena zakupu = suma kosztow / suma ilosci (z calej historii zakupow)."""
        cost: dict[int, float] = {}
        qty: dict[int, float] = {}
        for p in purchases:
            cost[p.item_id] = cost.get(p.item_id, 0.0) + float(p.total or 0)
            qty[p.item_id] = qty.get(p.item_id, 0.0) + float(p.quantity or 0)
        self._item_avg_cost = {iid: cost[iid] / q for iid, q in qty.items() if q > 0}
        valued = [(i, self._item_value(i)) for i in items]
        total = sum(v for _i, v in valued if v is not None)
        missing = sum(1 for i, v in valued if v is None and i.item_type != SERVICE)
        fifo_total = sum(v for v, _st in (self._fifo_value(i) for i in items) if v)
        text = f"Wartość magazynu (FIFO): {fmt_currency(fifo_total)}   ·   wg średniej ceny: {fmt_currency(total)}"
        if missing:
            text += f"   ·   bez ceny: {missing}"
        self._magazyn_value_label.setText(text)


    def _product_unit_cost(self, product_id: int) -> float | None:
        """Koszt jednostkowy produktu (Cennik): srednia cena zakupu, a gdy produkt nie byl kupowany -
        suma kosztow materialow z receptury. Jak w marzy FIFO: czego nie da sie wycenic (brak zakupu
        i receptury, skladnik bez ceny), liczy sie jako 0."""
        return self._component_cost(product_id, missing_zero=True) or 0.0


    def _component_cost(self, item_id: int, _seen: tuple = (), missing_zero: bool = False) -> float | None:
        """Koszt jednostkowy skladnika: srednia cena zakupu, a dla polproduktu - koszt jego receptury
        (rekurencyjnie, z odpadem %). None, gdy czegos brakuje w wycenie (missing_zero=True: brak = 0)."""
        avg = self._item_avg_cost.get(item_id)
        if avg is not None:
            return avg
        lines = self._recipes_by_product.get(item_id)
        if not lines or item_id in _seen:
            return None
        waste = getattr(self, "_recipe_waste", {})
        total = 0.0
        for line in lines:
            price = self._component_cost(line.material_id, _seen + (item_id,), missing_zero)
            if price is None:
                if not missing_zero:
                    return None
                price = 0.0
            total += price * line.quantity_per_unit * (1 + waste.get(line.id, 0.0) / 100)
        return total


    def _item_value(self, item) -> float | None:
        if item.item_type == SERVICE:
            return None   # usluga nie ma stanu, wiec nie ma wartosci magazynowej
        avg = self._item_avg_cost.get(item.id)
        return None if avg is None else item.stock_quantity * avg


    def _fmt_avg_cost(self, item) -> str:
        avg = self._item_avg_cost.get(item.id)
        return "—" if avg is None else fmt_currency(avg)


    def _fmt_reserved(self, item) -> str:
        qty = self._reserved.get(item.id)
        return "—" if not qty else fmt_qty(qty)


    def _fifo_value(self, item):
        """(wartosc stanu wg FIFO, status) albo (None, '') dla uslugi / braku danych."""
        if self._costing is None or item.item_type == SERVICE:
            return None, ""
        return self._costing.fifo_stock_value(item.id, item.stock_quantity)


    def _fmt_fifo(self, item) -> str:
        value, status = self._fifo_value(item)
        if value is None or status == "unknown":
            return "—"
        return ("~" if status == "est" else "") + fmt_currency(value)


    def _fmt_on_order(self, item) -> str:
        qty = self._on_order.get(item.id)
        return "—" if not qty else fmt_qty(qty)


    def _stock_of(self, product_id: int):
        """Aktualny stan pozycji (None dla uslugi albo nieznanej) - do karty zamowienia."""
        item = next((i for i in self._items_cache if i.id == product_id), None)
        return None if item is None or item.item_type == SERVICE else item.stock_quantity


    def _fmt_item_value(self, item) -> str:
        value = self._item_value(item)
        return "—" if value is None else fmt_currency(value)


    # ------------------------------------------------------------------
    # Akcje ERP
    # ------------------------------------------------------------------

    def add_item(self) -> None:
        dlg = ItemDialog(MATERIAL, PRODUCT, self, service=SERVICE)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.service.create_item(**dlg.result_data); self.refresh(); self._status(f"Dodano: {dlg.result_data['name']}.")
            self._notify_ok(f"Dodano: {dlg.result_data['name']}")
        except ValueError as e:
            self._notify_error(str(e))


    def _producible_items(self) -> tuple[list, list]:
        """(co mozna wyprodukowac, co mozna zuzyc): produkty i materialy (material tez moze powstac
        w produkcji, np. transformator ze zlomu); skladnikiem moze byc material albo polprodukt."""
        products, materials = self.service.list_items(PRODUCT), self.service.list_items(MATERIAL)
        return products + materials, materials + products

    def add_recipe_line(self) -> None:
        products, components = self._producible_items()
        if not products or len(components) < 2:
            self._notifications.notify(kind="info", title="Brakuje danych", subtitle="Dodaj produkt i materiał.")
            return
        dlg = RecipeDialog(products, components, self, product=self.recipes_view.selected_product())
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.service.add_recipe_line(**dlg.result_data); self.refresh(); self._status("Skladnik receptury dodany.")
            self._notify_ok("Skladnik receptury dodany")
        except ValueError as e:
            self._notify_error(str(e))


    def edit_recipe_line(self) -> None:
        """Zmiana ilosci i odpadu skladnika (dwuklik / Enter na liscie skladnikow). add_recipe_line
        robi upsert, wiec ten sam skladnik dostaje po prostu nowe wartosci."""
        line = self.recipes_view.selected_line()
        if line is None:
            return
        value, ok = ask_number(
            self, "Ilość w recepturze",
            f"{line.product_name} — {line.material_name}\nIlość na 1 szt.:",
            value=line.quantity_per_unit, minimum=0.001, maximum=1_000_000, decimals=3)
        if not ok:
            return
        old_waste = self._recipe_waste.get(line.id, 0.0)
        waste, ok = ask_number(
            self, "Odpad w recepturze",
            f"{line.product_name} — {line.material_name}\nOdpad / zapas (%), np. 5 = zużycie ×1,05:",
            value=old_waste, minimum=0, maximum=500, decimals=1)
        if not ok or (abs(value - line.quantity_per_unit) < 1e-12 and abs(waste - old_waste) < 1e-9):
            return
        try:
            self.service.add_recipe_line(product_id=line.product_id, material_id=line.material_id,
                                         quantity_per_unit=value, waste_percent=waste)
            self.refresh(); self._status("Zmieniono składnik receptury.")
            self._notify_ok(f"Zmieniono: {line.material_name}")
        except ValueError as e:
            self._notify_error(str(e))


    def _service_accepts_materials(self) -> bool:
        """Czy ProductionService.complete_order() przyjmuje materials= (wlasna
        lista zuzycia). Sprawdzane przed wywolaniem, zeby brak parametru dawal
        czytelny komunikat zamiast wyjatku TypeError."""
        import inspect
        try:
            params = inspect.signature(self.service.complete_order).parameters
        except (TypeError, ValueError):
            return True
        return "materials" in params or any(
            p.kind is inspect.Parameter.VAR_KEYWORD for p in params.values()
        )


    def complete_order(self) -> None:
        products, materials = self._producible_items()
        if len(materials) < 2:
            self._notifications.notify(kind="info", title="Brakuje pozycji",
                                       subtitle="Dodaj w Magazynie to, co produkujesz, i materiał, z którego powstaje.")
            return
        dlg = ProductionOrderDialog(products, materials, self, recipes=self.service.list_recipes(),
                                    waste=self._recipe_waste)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        if "materials" in dlg.result_data and not self._service_accepts_materials():
            self._notify_error(
                "ProductionService.complete_order() nie przyjmuje parametru materials= "
                "- dodaj go w production_service.py, aby zużywać własną listę materiałów.",
                title="Produkcja zatrzymana",
            )
            return
        try:
            self.service.complete_order(**dlg.result_data)
            quest_events.production_completed.emit(dlg.result_data["product_id"], dlg.result_data["quantity"])
            self.refresh(); self._status("Zlecenie produkcji zakonczone.")
            self._notify_ok("Zlecenie produkcji zakończone")
        except ProductionError as e:
            self._notify_error(str(e), title="Produkcja zatrzymana")


    def complete_batch(self) -> None:
        """Produkcja zbiorcza: kilka produktow z jednego zestawu materialow."""
        from .batch_production_dialog import BatchProductionDialog
        products, materials = self._producible_items()
        if len(materials) < 2:
            self._notifications.notify(kind="info", title="Brakuje pozycji",
                                       subtitle="Dodaj w Magazynie to, co produkujesz, i materiał, z którego powstaje.")
            return
        dlg = BatchProductionDialog(products, materials, self, cost_getter=self._component_cost)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self.service.complete_batch(**dlg.result_data)
            for o in dlg.result_data["outputs"]:
                quest_events.production_completed.emit(o["product_id"], o["quantity"])
            self.refresh(); self._status("Zakończono produkcję zbiorczą.")
            self._notify_ok("Produkcja zbiorcza zakończona")
        except ProductionError as e:
            self._notify_error(str(e), title="Produkcja zatrzymana")


    # ------------------------------------------------------------------
    # Edycja inline
    # ------------------------------------------------------------------

    def _edit_item(self, item, field: str, value: Any) -> bool:
        try:
            self.service.update_item(item.id, **{field: value})
        except AttributeError:
            QMessageBox.critical(self, "Brak metody", "Brak update_item w ProductionService.")
            return False
        except (ValueError, ProductionError) as e:
            self._notify_error(str(e))
            return False
        self.refresh(); return True


    # ---------------- Inwentaryzacja ----------------

    def _refresh_stock_counts(self) -> None:
        self.stock_counts_view.set_data(self.stock_count_service.list_counts())


    def new_stock_count(self) -> None:
        note, ok = ask_text(self, "Nowa inwentaryzacja", "Opis spisu (opcjonalnie):", ok_text="Utwórz")
        if not ok:
            return
        try:
            self.stock_count_service.create_count(note)
        except StockCountError as e:
            self._notify_error(str(e), title="Inwentaryzacja")
            return
        self.refresh()
        self._status("Utworzono spis — wpisz policzone ilości.")


    def _set_counted(self, line, value) -> bool:
        try:
            self.stock_count_service.set_counted(line.id, value)
        except StockCountError as e:
            self._notify_error(str(e), title="Inwentaryzacja")
            return False
        return True


    def fill_stock_count(self, count) -> None:
        try:
            n = self.stock_count_service.fill_uncounted_with_system(count.id)
        except StockCountError as e:
            self._notify_error(str(e), title="Inwentaryzacja")
            return
        self.refresh()
        self._status(f"Uzupełniono {n} niepoliczonych pozycji stanem z systemu.")


    def _stock_count_preview(self, count) -> str:
        """Podgląd skutków zatwierdzenia spisu: nadwyżki, niedobory, niepoliczone i największe różnice."""
        lines = self.stock_count_service.list_lines(count.id)
        counted = [l for l in lines if l.counted_qty is not None]
        diffs = [l for l in counted if abs(l.diff) > 1e-9]
        plus = [l for l in diffs if l.diff > 0]
        minus = [l for l in diffs if l.diff < 0]
        val = lambda ls: sum(l.diff_value for l in ls)
        out = [f"Zatwierdzić spis {count.number}?", "",
               f"Policzono {len(counted)} z {len(lines)} pozycji (niepoliczone zostają bez zmian: {len(lines) - len(counted)}).",
               f"Nadwyżki: {len(plus)} poz., wartość +{fmt_currency(val(plus))}",
               f"Niedobory: {len(minus)} poz., wartość −{fmt_currency(abs(val(minus)))}",
               f"Bilans: {'+' if val(diffs) >= 0 else '−'}{fmt_currency(abs(val(diffs)))}"]
        top = sorted(diffs, key=lambda l: abs(l.diff_value), reverse=True)[:5]
        if top:
            out += ["", "Największe różnice:"]
            out += [f"  {l.name}: {fmt_qty(l.system_qty)} → {fmt_qty(l.counted_qty)} {l.unit} "
                    f"({'+' if l.diff > 0 else '−'}{fmt_qty(abs(l.diff))})" for l in top]
        out += ["", "Tej operacji nie można cofnąć."]
        return "\n".join(out)

    def approve_stock_count(self, count) -> None:
        if ask_yes_no(self, "Zatwierdzenie inwentaryzacji", self._stock_count_preview(count)) != QMessageBox.Yes:
            return
        try:
            n = self.stock_count_service.approve(count.id)
        except StockCountError as e:
            self._notify_error(str(e), title="Inwentaryzacja")
            return
        self.refresh()
        self._status(f"Spis {count.number} zatwierdzony — skorygowano {n} pozycji.")


    def cancel_stock_count(self, count) -> None:
        if ask_yes_no(self, "Anulowanie spisu", f"Anulować spis {count.number}?") != QMessageBox.Yes:
            return
        try:
            self.stock_count_service.cancel(count.id)
        except StockCountError as e:
            self._notify_error(str(e), title="Inwentaryzacja")
            return
        self.refresh()


    def delete_stock_count(self, count) -> None:
        if ask_yes_no(self, "Usuwanie spisu", f"Usunąć spis {count.number}?") != QMessageBox.Yes:
            return
        try:
            self.stock_count_service.delete(count.id)
        except StockCountError as e:
            self._notify_error(str(e), title="Inwentaryzacja")
            return
        self.refresh()


    def delete_selected_stock_count(self) -> None:
        count = self.stock_counts_view.selected_count()
        if count is None:
            self._status("Zaznacz spis do usunięcia.")
        else:
            self.delete_stock_count(count)


    def _selected_count_or_hint(self):
        count = self.stock_counts_view.selected_count()
        if count is None:
            self._status("Zaznacz spis na liście.")
        return count


    def print_stock_count_sheet(self) -> None:
        """Arkusz do liczenia na półkach: opcjonalnie ze stanem systemowym, opcjonalnie tylko niepoliczone."""
        count = self._selected_count_or_hint()
        if count is None:
            return
        box = QMessageBox(self)
        box.setWindowTitle("Arkusz spisu")
        box.setText(f"Arkusz spisu {count.number}\n\nCzy pokazać na arkuszu stan wg systemu?\n"
                    "(Spis „w ciemno” bez stanu daje rzetelniejszy wynik liczenia.)")
        blind = box.addButton("Bez stanu (w ciemno)", QMessageBox.AcceptRole)
        shown = box.addButton("Ze stanem systemowym", QMessageBox.ActionRole)
        box.addButton("Anuluj", QMessageBox.RejectRole)
        box.exec()
        if box.clickedButton() not in (blind, shown):
            return
        lines = self.stock_count_service.list_lines(count.id)
        printer = self.stock_count_printer
        document = printer.build_document(printer.sheet_html, count, lines,
                                          show_system=box.clickedButton() is shown)
        printer.deliver(self, document, f"Arkusz spisu {count.number}",
                        "arkusz-" + count.number.replace("/", "-") + ".pdf")


    def print_stock_count_report(self) -> None:
        """Protokół z inwentaryzacji: podsumowanie, różnice i wynik finansowy (nadwyżki − niedobory)."""
        count = self._selected_count_or_hint()
        if count is None:
            return
        lines = self.stock_count_service.list_lines(count.id)
        if not any(l.counted_qty is not None for l in lines):
            self._notify_error("Spis nie ma jeszcze policzonych pozycji — wpisz ilości w kolumnie „Policzono”.",
                               title="Protokół")
            return
        printer = self.stock_count_printer
        document = printer.build_document(printer.report_html, count, lines)
        printer.deliver(self, document, f"Protokół z inwentaryzacji {count.number}",
                        "protokol-" + count.number.replace("/", "-") + ".pdf")


    # ---------------- Magazyny i dokumenty MM / RW ----------------

    def _refresh_warehouses(self) -> None:
        self.warehouses_view.set_data(self.warehouse_service.list_warehouses(), self.warehouse_service.stock_matrix())
        self.stock_docs_view.set_data(self._wz_documents() + self.warehouse_service.list_documents())


    def _wz_documents(self) -> list:
        """WZ nie jest osobnym zapisem w bazie — powstaje automatycznie z każdej faktury sprzedaży."""
        from types import SimpleNamespace
        from .sales_grouping import group_invoices
        main = next((w.name for w in self.warehouse_service.list_warehouses() if w.is_main), "Magazyn główny")
        costs = self._wz_line_costs()
        docs = []
        for inv in group_invoices(self.sales_service.list_sales()):
            docs.append(SimpleNamespace(
                id=-(len(docs) + 1), number=inv.invoice_number.replace("FV", "WZ", 1), doc_type="WZ",
                warehouse=main, to_warehouse="", reason=f"Odbiorca: {inv.client_name}",
                note=f"do faktury {inv.invoice_number}", created_at=str(inv.created_at or ""),
                lines_count=len(inv.lines), total_qty=sum(l.quantity for l in inv.lines),
                cost=sum(costs.get(l.id, 0.0) for l in inv.lines) if costs else None, invoice=inv))
        return docs


    def _wz_line_costs(self) -> dict:
        """{id sprzedazy: koszt FIFO} z ostatniego przeliczenia (pusty, gdy jeszcze nie liczone)."""
        costing = getattr(self, "_costing", None)
        return {s.sale_id: s.cost for s in costing.sales} if costing is not None else {}


    def _item_catalog(self) -> dict:
        return {r.item_id: (r.sku, r.unit) for r in self.warehouse_service.stock_matrix()}


    def _stock_doc_lines(self, doc_id: int) -> list:
        if doc_id >= 0:
            return self.warehouse_service.list_lines(doc_id)
        from types import SimpleNamespace
        doc = next((d for d in self._wz_documents() if d.id == doc_id), None)
        if doc is None:
            return []
        cat = self._item_catalog()
        costs = self._wz_line_costs()
        return [SimpleNamespace(sku=cat.get(l.product_id, ("", ""))[0], name=l.product_name,
                                unit=cat.get(l.product_id, ("", ""))[1], quantity=l.quantity,
                                cost=costs.get(l.id) if costs else None)
                for l in doc.invoice.lines]


    def edit_item_location(self, row, warehouse) -> None:
        text, ok = ask_text(self, "Lokalizacja", f"{row.sku} w „{warehouse.name}” — regał / półka:",
                            ok_text="Zapisz")
        if not ok:
            return
        try:
            self.warehouse_service.set_location(row.item_id, warehouse.id, text.strip())
        except WarehouseError as e:
            self._notify_error(str(e), title="Lokalizacja")
            return
        self._refresh_warehouses()


    def new_warehouse(self) -> None:
        name, ok = ask_text(self, "Nowy magazyn", "Nazwa magazynu:", ok_text="Utwórz")
        if not ok or not name.strip():
            return
        try:
            self.warehouse_service.create_warehouse(name.strip())
        except WarehouseError as e:
            self._notify_error(str(e), title="Magazyny")
            return
        self.refresh()
        self._status(f"Dodano magazyn „{name.strip()}”.")


    def delete_warehouse(self) -> None:
        warehouses = [w for w in self.warehouse_service.list_warehouses() if not w.is_main]
        if not warehouses:
            self._status("Jest tylko magazyn główny — nie można go usunąć.")
            return
        names = [w.name for w in warehouses]
        from PySide6.QtWidgets import QInputDialog
        name, ok = QInputDialog.getItem(self, "Usuń magazyn", "Który magazyn usunąć?", names, 0, False)
        if not ok:
            return
        w = warehouses[names.index(name)]
        if ask_yes_no(self, "Usuwanie magazynu", f"Usunąć magazyn „{w.name}”?") != QMessageBox.Yes:
            return
        try:
            self.warehouse_service.delete_warehouse(w.id)
        except WarehouseError as e:
            self._notify_error(str(e), title="Magazyny")
            return
        self.refresh()
        self._status(f"Usunięto magazyn „{w.name}”.")


    def _new_stock_doc(self, kind: str) -> None:
        if kind == MM and len(self.warehouse_service.list_warehouses()) < 2:
            self._notify_error("Do przesunięcia potrzebne są co najmniej dwa magazyny — dodaj nowy magazyn.",
                               title="Magazyny")
            return
        dlg = StockDocDialog(kind, self.warehouse_service, self)
        if dlg.exec() != QDialog.Accepted:
            return
        self.refresh()
        # od razu pokazujemy wystawiony dokument na liście Dokumentów magazynowych
        self._go_to_tab(TAB_DOKUMENTY_MAG)
        self.stock_docs_view.select_number(dlg.result_number)
        self._status(f"Wystawiono {dlg.result_number} — zaznaczony na liście (drukuj: przycisk „Drukuj…”).")


    def new_stock_move(self) -> None:
        self._new_stock_doc(MM)


    def new_stock_issue(self) -> None:
        self._new_stock_doc(RW)


    def delete_stock_document(self, doc) -> None:
        if doc.doc_type == "WZ":
            self._status("WZ powstaje automatycznie z faktury — usuniesz je, usuwając fakturę (lub wystaw zwrot).")
            return
        if ask_yes_no(self, "Usuwanie dokumentu",
                      f"Usunąć {doc.number}? Stany magazynowe zostaną cofnięte.") != QMessageBox.Yes:
            return
        try:
            self.warehouse_service.delete_document(doc.id)
        except WarehouseError as e:
            self._notify_error(str(e), title="Dokumenty magazynowe")
            return
        self.refresh()
        self._status(f"Usunięto dokument {doc.number}.")


    def delete_selected_stock_document(self) -> None:
        doc = self.stock_docs_view.selected_doc()
        if doc is None:
            self._status("Zaznacz dokument na liście.")
        else:
            self.delete_stock_document(doc)


    def print_selected_stock_document(self) -> None:
        doc = self.stock_docs_view.selected_doc()
        if doc is None:
            self._status("Zaznacz dokument na liście.")
            return
        printer = self.stock_doc_printer
        if doc.doc_type == "WZ":
            document = printer.build_document(printer.wz_html, doc.invoice, catalog=self._item_catalog())
        else:
            document = printer.build_document(printer.stock_doc_html, doc, self.warehouse_service.list_lines(doc.id))
        printer.deliver(self, document, f"Dokument {doc.number}", doc.number.replace("/", "-") + ".pdf")


    def open_copper_calculator(self) -> None:
        from .copper_calculator import CopperCalculatorDialog
        CopperCalculatorDialog(self).exec()
