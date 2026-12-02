from __future__ import annotations

from PySide6.QtCore import QDate, QSortFilterProxyModel, Qt
from PySide6.QtWidgets import (
    QAbstractItemView,
    QComboBox,
    QDateEdit,
    QDialog,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QSpinBox,
    QTabWidget,
    QVBoxLayout,
    QWidget,
)

from mini_erp.fleet_service import FleetError, FleetService
from ui_qt.dialogs import BaseDialog, ask_yes_no, _save_cancel_buttons as save_cancel_buttons
from ui_qt.formatters import fmt_currency, fmt_qty
from ui_qt.models import Column, EditableColumn, EditableListTableModel, ListTableModel
from ui_qt.tab_helpers import (
    add_button,
    add_more_menu,
    enable_on_selection,
    selected_object,
)
from ui_qt.table_view import PieselTableView


def _per_liter(value: float) -> str:
    return f"{value:.3f}".replace(".", ",") + " zł"


# ---------------------------------------------------------------------------
# Definicje kolumn
# ---------------------------------------------------------------------------

VEHICLE_COLS = [
    EditableColumn("Nazwa",   lambda v: v.name,  field="name",  parser=str),
    EditableColumn("Marka",   lambda v: v.brand, field="brand", parser=str),
    EditableColumn("Model",   lambda v: v.model, field="model", parser=str),
    EditableColumn("Nr rej.", lambda v: v.plate, field="plate", parser=str),
    EditableColumn("Rok",     lambda v: v.year,  field="year",  parser=int),
    EditableColumn("Notatka", lambda v: v.note,  field="note",  parser=str),
]

FUEL_COLS = [
    Column("Data",          lambda f: f.date),
    Column("Pojazd",        lambda f: f.vehicle_name),
    Column("Litry",         lambda f: f"{fmt_qty(f.liters, 2)} L"),
    Column("Cena/L",        lambda f: _per_liter(f.cost_per_liter)),
    Column("Koszt",         lambda f: fmt_currency(f.total_cost)),
    Column("Km całk.",      lambda f: f"{fmt_qty(f.km_total, 0)} km"),
    Column("Km od ostat.",  lambda f: f"{fmt_qty(f.km_since_last, 0)} km"),
    Column("Notatka",       lambda f: f.note),
]

MAINT_COLS = [
    Column("Data",        lambda m: m.date),
    Column("Pojazd",      lambda m: m.vehicle_name),
    Column("Opis",        lambda m: m.description),
    Column("Koszt",       lambda m: fmt_currency(m.cost)),
    Column("Nast. serwis", lambda m: f"{fmt_qty(m.next_service_km, 0)} km" if m.next_service_km else "—"),
    Column("Notatka",     lambda m: m.note),
]

SUMMARY_COLS = [
    Column("Pojazd",         lambda r: r["name"]),
    Column("Tankowań",       lambda r: str(r["count"])),
    Column("Razem litrów",   lambda r: f"{fmt_qty(r['total_liters'], 1)} L"),
    Column("Razem koszt",    lambda r: fmt_currency(r["total_cost"])),
    Column("Km (z logów)",   lambda r: f"{fmt_qty(r['total_km'], 0)} km"),
    Column("Śr. spalanie",   lambda r: f"{fmt_qty(r['avg_burn'], 1)} L/100 km" if r["avg_burn"] else "—"),
]


# ---------------------------------------------------------------------------
# Dialogi
# ---------------------------------------------------------------------------

class VehicleDialog(BaseDialog):
    def __init__(self, vehicle=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edytuj pojazd" if vehicle else "Nowy pojazd")
        self.setMinimumWidth(380)
        self.result_data = None

        self.name  = QLineEdit(vehicle.name  if vehicle else "")
        self.name.setPlaceholderText("np. Ford Transit (dostawczy)")
        self.brand = QLineEdit(vehicle.brand if vehicle else "")
        self.model = QLineEdit(vehicle.model if vehicle else "")
        self.plate = QLineEdit(vehicle.plate if vehicle else "")
        self.year  = QSpinBox()
        self.year.setRange(1900, 2100)
        self.year.setValue(vehicle.year if vehicle else QDate.currentDate().year())
        self.note  = QLineEdit(vehicle.note  if vehicle else "")

        form = QFormLayout()
        for label, w in [("Nazwa*", self.name), ("Marka", self.brand),
                         ("Model", self.model), ("Nr rejestracyjny", self.plate),
                         ("Rok produkcji", self.year), ("Notatka", self.note)]:
            form.addRow(label, w)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(save_cancel_buttons(self._save, self.reject))
        self.name.setFocus()

    def _save(self):
        if not self.name.text().strip():
            self.show_error("Podaj nazwę pojazdu.", self.name)
            return
        self.result_data = dict(
            name=self.name.text().strip(), brand=self.brand.text().strip(),
            model=self.model.text().strip(), plate=self.plate.text().strip().upper(),
            year=self.year.value(), note=self.note.text().strip(),
        )
        self.accept()


class FuelDialog(BaseDialog):
    """Tankowanie. Po wyborze pojazdu licznik podpowiada ostatni znany przebieg,
    a pod formularzem na biezaco widac koszt tankowania."""

    def __init__(self, vehicles, last_km: dict | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tankowanie")
        self.setMinimumWidth(400)
        self.result_data = None
        self._last_km = last_km or {}

        self.vehicle_combo = QComboBox()
        for v in vehicles:
            self.vehicle_combo.addItem(v.display, v)

        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")

        self.liters = QDoubleSpinBox()
        self.liters.setRange(0.01, 10_000)
        self.liters.setDecimals(2)
        self.liters.setSuffix(" L")

        self.cost_per_liter = QDoubleSpinBox()
        self.cost_per_liter.setRange(0, 100)
        self.cost_per_liter.setDecimals(3)
        self.cost_per_liter.setSuffix(" zł/L")
        self.cost_per_liter.setValue(6.5)

        self.km_total = QDoubleSpinBox()
        self.km_total.setRange(0, 10_000_000)
        self.km_total.setDecimals(0)
        self.km_total.setSuffix(" km")

        self.note = QLineEdit()

        self._km_hint = QLabel("")
        self._km_hint.setObjectName("subtitle")
        self._total_label = QLabel("")
        self._total_label.setStyleSheet("font-weight:700;")

        form = QFormLayout()
        form.addRow("Pojazd",        self.vehicle_combo)
        form.addRow("Data",          self.date_edit)
        form.addRow("Litry",         self.liters)
        form.addRow("Cena / litr",   self.cost_per_liter)
        form.addRow("Stan licznika", self.km_total)
        form.addRow("",              self._km_hint)
        form.addRow("Notatka",       self.note)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(self._total_label, 0, Qt.AlignRight)
        lay.addWidget(save_cancel_buttons(self._save, self.reject))

        self.vehicle_combo.currentIndexChanged.connect(self._on_vehicle_changed)
        self.liters.valueChanged.connect(self._update_total)
        self.cost_per_liter.valueChanged.connect(self._update_total)
        self._on_vehicle_changed()
        self._update_total()
        self.liters.setFocus()
        self.liters.selectAll()

    def _on_vehicle_changed(self, *_args) -> None:
        v = self.vehicle_combo.currentData()
        last = self._last_km.get(v.id) if v is not None else None
        if last:
            self.km_total.setValue(last)
            self._km_hint.setText(f"Poprzedni odczyt: {fmt_qty(last, 0)} km — wpisz aktualny stan licznika")
        else:
            self._km_hint.setText("")

    def _update_total(self, *_args) -> None:
        self._total_label.setText(
            f"Koszt tankowania: {fmt_currency(self.liters.value() * self.cost_per_liter.value())}"
        )

    def _save(self):
        v = self.vehicle_combo.currentData()
        if v is None:
            self.show_error("Wybierz pojazd.", self.vehicle_combo)
            return
        self.result_data = dict(
            vehicle_id=v.id,
            date=self.date_edit.date().toString("yyyy-MM-dd"),
            liters=self.liters.value(),
            cost_per_liter=self.cost_per_liter.value(),
            km_total=self.km_total.value(),
            note=self.note.text().strip(),
        )
        self.accept()


class MaintenanceDialog(BaseDialog):
    def __init__(self, vehicles, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Serwis / naprawa")
        self.setMinimumWidth(400)
        self.result_data = None

        self.vehicle_combo = QComboBox()
        for v in vehicles:
            self.vehicle_combo.addItem(v.display, v)

        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")

        self.description = QLineEdit()
        self.description.setPlaceholderText("np. wymiana oleju i filtrów")
        self.cost = QDoubleSpinBox()
        self.cost.setRange(0, 1_000_000)
        self.cost.setDecimals(2)
        self.cost.setSuffix(" zł")

        self.next_km = QDoubleSpinBox()
        self.next_km.setRange(0, 10_000_000)
        self.next_km.setDecimals(0)
        self.next_km.setSuffix(" km")
        self.next_km.setSpecialValueText("brak")

        self.note = QLineEdit()

        form = QFormLayout()
        form.addRow("Pojazd",            self.vehicle_combo)
        form.addRow("Data",              self.date_edit)
        form.addRow("Opis*",             self.description)
        form.addRow("Koszt",             self.cost)
        form.addRow("Następny serwis przy", self.next_km)
        form.addRow("Notatka",           self.note)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(save_cancel_buttons(self._save, self.reject))
        self.description.setFocus()

    def _save(self):
        v = self.vehicle_combo.currentData()
        if v is None:
            self.show_error("Wybierz pojazd.", self.vehicle_combo)
            return
        if not self.description.text().strip():
            self.show_error("Podaj opis serwisu.", self.description)
            return
        self.result_data = dict(
            vehicle_id=v.id,
            date=self.date_edit.date().toString("yyyy-MM-dd"),
            description=self.description.text().strip(),
            cost=self.cost.value(),
            next_service_km=self.next_km.value(),
            note=self.note.text().strip(),
        )
        self.accept()


# ---------------------------------------------------------------------------
# Główny widget zakładki Flota
# ---------------------------------------------------------------------------

class FleetTab(QWidget):
    """Zakładka Flota — pojazdy, paliwo, serwis w osobnych pod-zakładkach.
    Samodzielny widget żeby nie zaśmiecać main_window.py.

    Na każdej pod-zakładce jest jeden główny przycisk (+ dodaj) i menu „⋯”
    z usuwaniem; usuwać można też klawiszem Delete lub prawym przyciskiem."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self._svc = FleetService()
        self._build()
        self.refresh()

    # ------------------------------------------------------------------
    def _build(self) -> None:
        root = QVBoxLayout(self)
        root.setContentsMargins(8, 8, 8, 8)

        self._tabs = QTabWidget()
        root.addWidget(self._tabs)

        self._tabs.addTab(self._build_vehicles_tab(), "Pojazdy")
        self._tabs.addTab(self._build_fuel_tab(), "Paliwo")
        self._tabs.addTab(self._build_maint_tab(), "Serwis / naprawy")

        self._tabs.currentChanged.connect(self.refresh)

    # --- pojazdy ---
    def _build_vehicles_tab(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        add_button(bar, "Nowy pojazd", self._add_vehicle, primary=True, plus=True)
        _, actions = add_more_menu(bar, [("🗑  Usuń zaznaczony pojazd", self._del_vehicle)])
        bar.addStretch(1)
        self._stats_label = QLabel("")
        self._stats_label.setObjectName("subtitle")
        bar.addWidget(self._stats_label)
        lay.addLayout(bar)

        self._vehicles_model = EditableListTableModel(VEHICLE_COLS, on_edit=self._edit_vehicle)
        self._vehicles_table = self._make_table(
            self._vehicles_model, "Brak pojazdów — dodaj pierwszy",
            editable=True, on_delete=self._del_vehicle)
        enable_on_selection(self._vehicles_table, actions)
        lay.addWidget(self._vehicles_table)

        hint = QLabel("Dwuklik na komórce = szybka edycja.")
        hint.setObjectName("subtitle")
        lay.addWidget(hint)
        return w

    # --- paliwo ---
    def _build_fuel_tab(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        add_button(bar, "Dodaj tankowanie", self._add_fuel, primary=True, plus=True)
        _, actions = add_more_menu(bar, [("🗑  Usuń zaznaczony wpis", self._del_fuel)])
        bar.addStretch(1)
        self._fuel_stats_label = QLabel("")
        self._fuel_stats_label.setObjectName("subtitle")
        bar.addWidget(self._fuel_stats_label)
        lay.addLayout(bar)

        self._fuel_model = ListTableModel(FUEL_COLS)
        self._fuel_table = self._make_table(
            self._fuel_model, "Brak tankowań — dodaj pierwsze", on_delete=self._del_fuel)
        enable_on_selection(self._fuel_table, actions)
        lay.addWidget(self._fuel_table, 1)

        title = QLabel("Podsumowanie per pojazd")
        title.setStyleSheet("font-weight:700;")
        lay.addWidget(title)
        self._vehicle_summary_model = ListTableModel(SUMMARY_COLS)
        self._vehicle_summary_table = self._make_table(
            self._vehicle_summary_model, "Brak danych")
        self._vehicle_summary_table.setMaximumHeight(160)
        lay.addWidget(self._vehicle_summary_table)
        return w

    # --- serwis ---
    def _build_maint_tab(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6, 6, 6, 6)
        bar = QHBoxLayout()
        add_button(bar, "Dodaj serwis", self._add_maint, primary=True, plus=True)
        _, actions = add_more_menu(bar, [("🗑  Usuń zaznaczony wpis", self._del_maint)])
        bar.addStretch(1)
        lay.addLayout(bar)

        self._maint_model = ListTableModel(MAINT_COLS)
        self._maint_table = self._make_table(
            self._maint_model, "Brak wpisów serwisowych", on_delete=self._del_maint)
        enable_on_selection(self._maint_table, actions)
        lay.addWidget(self._maint_table)
        return w

    # ------------------------------------------------------------------
    # Pomocnicze
    # ------------------------------------------------------------------

    def _make_table(self, model, empty_text: str, editable: bool = False,
                    on_delete=None) -> PieselTableView:
        proxy = QSortFilterProxyModel(self)
        proxy.setSourceModel(model)
        t = PieselTableView(empty_text=empty_text, on_delete_request=on_delete)
        t.setModel(proxy)
        if editable:
            t.setEditTriggers(QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed)
        return t

    def _ensure_vehicles(self):
        """Lista pojazdow; gdy pusta, proponuje dodanie pierwszego pojazdu."""
        vehicles = self._svc.list_vehicles()
        if vehicles:
            return vehicles
        if ask_yes_no(self, "Brak pojazdów",
                      "Najpierw trzeba dodać pojazd. Dodać go teraz?") != QMessageBox.Yes:
            return None
        self._add_vehicle()
        return self._svc.list_vehicles() or None

    def refresh(self, *_) -> None:
        vehicles  = self._svc.list_vehicles()
        fuel_logs = self._svc.list_fuel_logs()
        maint     = self._svc.list_maintenance()
        totals    = self._svc.total_fleet_cost()

        self._vehicles_model.set_rows(vehicles)
        self._fuel_model.set_rows(fuel_logs)
        self._maint_model.set_rows(maint)

        self._stats_label.setText(
            f"Pojazdów: {len(vehicles)}  |  "
            f"Koszt floty: {fmt_currency(totals['total'])}  "
            f"(paliwo {fmt_currency(totals['fuel'])} + serwis {fmt_currency(totals['maintenance'])})"
        )
        total_km = sum(f.km_since_last for f in fuel_logs)
        total_l  = sum(f.liters for f in fuel_logs)
        avg = (total_l / total_km * 100) if total_km else 0
        self._fuel_stats_label.setText(
            f"Razem: {fmt_qty(total_l, 1)} L  |  {fmt_qty(total_km, 0)} km  |  "
            f"Śr. spalanie: {fmt_qty(avg, 1)} L/100 km"
        )

        summary_rows = []
        for v in vehicles:
            s = self._svc.fuel_stats(v.id)
            km = s["total_km"]
            liters = s["total_liters"]
            burn = (liters / km * 100) if km > 0 else 0
            summary_rows.append({
                "name":         v.name,
                "count":        s["count"],
                "total_liters": s["total_liters"],
                "total_cost":   s["total_cost"],
                "total_km":     km,
                "avg_burn":     round(burn, 1) if km > 0 else 0,
            })
        self._vehicle_summary_model.set_rows(summary_rows)

    def _last_km_by_vehicle(self) -> dict:
        """Najwyzszy znany przebieg per pojazd - podpowiedz do licznika."""
        name_to_id = {v.name: v.id for v in self._svc.list_vehicles()}
        result: dict = {}
        for f in self._svc.list_fuel_logs():
            vid = getattr(f, "vehicle_id", None)
            if vid is None:
                vid = name_to_id.get(f.vehicle_name)
            if vid is not None:
                result[vid] = max(result.get(vid, 0), f.km_total)
        return result

    # ------------------------------------------------------------------
    # Akcje — pojazdy
    # ------------------------------------------------------------------

    def _add_vehicle(self) -> None:
        dlg = VehicleDialog(parent=self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.create_vehicle(**dlg.result_data)
            self.refresh()
        except FleetError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_vehicle(self) -> None:
        v = selected_object(self._vehicles_table)
        if not v:
            return
        if ask_yes_no(self, "Potwierdź",
                      f"Usunąć pojazd „{v.name}”?\n(Usuwa też całą historię paliwa i serwisów)") != QMessageBox.Yes:
            return
        self._svc.delete_vehicle(v.id)
        self.refresh()

    def _edit_vehicle(self, vehicle, field: str, value) -> bool:
        try:
            self._svc.update_vehicle(vehicle.id, **{field: value})
            self.refresh()
            return True
        except FleetError as e:
            QMessageBox.warning(self, "Błąd", str(e))
            return False

    # --- paliwo ---
    def _add_fuel(self) -> None:
        vehicles = self._ensure_vehicles()
        if not vehicles:
            return
        dlg = FuelDialog(vehicles, self._last_km_by_vehicle(), self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.add_fuel_log(**dlg.result_data)
            self.refresh()
        except FleetError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_fuel(self) -> None:
        f = selected_object(self._fuel_table)
        if not f:
            return
        if ask_yes_no(self, "Potwierdź", "Usunąć ten wpis tankowania?") != QMessageBox.Yes:
            return
        self._svc.delete_fuel_log(f.id)
        self.refresh()

    # --- serwis ---
    def _add_maint(self) -> None:
        vehicles = self._ensure_vehicles()
        if not vehicles:
            return
        dlg = MaintenanceDialog(vehicles, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.add_maintenance(**dlg.result_data)
            self.refresh()
        except FleetError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_maint(self) -> None:
        m = selected_object(self._maint_table)
        if not m:
            return
        if ask_yes_no(self, "Potwierdź", "Usunąć ten wpis serwisowy?") != QMessageBox.Yes:
            return
        self._svc.delete_maintenance(m.id)
        self.refresh()
