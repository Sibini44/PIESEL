from __future__ import annotations

from PySide6.QtCore import QDate, Qt
from PySide6.QtWidgets import (
    QComboBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTabWidget,
    QTableView,
    QVBoxLayout,
    QWidget,
)

from mini_erp.fleet_service import FleetError, FleetService
from ui_qt.models import Column, EditableColumn, EditableListTableModel, ListTableModel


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
    Column("Litry",         lambda f: f"{f.liters:.2f} L"),
    Column("Cena/L",        lambda f: f"{f.cost_per_liter:.3f} zł"),
    Column("Koszt",         lambda f: f"{f.total_cost:.2f} zł"),
    Column("Km całk.",      lambda f: f"{f.km_total:.0f}"),
    Column("Km od ostat.",  lambda f: f"{f.km_since_last:.0f}"),
    Column("Notatka",       lambda f: f.note),
]

MAINT_COLS = [
    Column("Data",        lambda m: m.date),
    Column("Pojazd",      lambda m: m.vehicle_name),
    Column("Opis",        lambda m: m.description),
    Column("Koszt",       lambda m: f"{m.cost:.2f} zł"),
    Column("Nast. serwis (km)", lambda m: f"{m.next_service_km:.0f}" if m.next_service_km else "—"),
    Column("Notatka",     lambda m: m.note),
]


# ---------------------------------------------------------------------------
# Dialogi
# ---------------------------------------------------------------------------

def _save_cancel(on_save, on_cancel):
    bb = QDialogButtonBox(QDialogButtonBox.Save | QDialogButtonBox.Cancel)
    bb.button(QDialogButtonBox.Save).setText("Zapisz")
    bb.button(QDialogButtonBox.Save).setObjectName("primary")
    bb.button(QDialogButtonBox.Cancel).setText("Anuluj")
    bb.accepted.connect(on_save)
    bb.rejected.connect(on_cancel)
    return bb


class VehicleDialog(QDialog):
    def __init__(self, vehicle=None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Edytuj pojazd" if vehicle else "Nowy pojazd")
        self.setMinimumWidth(360)
        self.result_data = None

        self.name  = QLineEdit(vehicle.name  if vehicle else "")
        self.brand = QLineEdit(vehicle.brand if vehicle else "")
        self.model = QLineEdit(vehicle.model if vehicle else "")
        self.plate = QLineEdit(vehicle.plate if vehicle else "")
        self.year  = QSpinBox()
        self.year.setRange(1900, 2100)
        self.year.setValue(vehicle.year if vehicle else QDate.currentDate().year())
        self.note  = QLineEdit(vehicle.note  if vehicle else "")

        form = QFormLayout()
        for label, w in [("Nazwa*", self.name), ("Marka", self.brand),
                          ("Model", self.model), ("Nr rej.", self.plate),
                          ("Rok", self.year), ("Notatka", self.note)]:
            form.addRow(label, w)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_save_cancel(self._save, self.reject))

    def _save(self):
        if not self.name.text().strip():
            QMessageBox.warning(self, "Brakuje danych", "Nazwa jest wymagana.")
            return
        self.result_data = dict(
            name=self.name.text().strip(), brand=self.brand.text().strip(),
            model=self.model.text().strip(), plate=self.plate.text().strip(),
            year=self.year.value(), note=self.note.text().strip(),
        )
        self.accept()


class FuelDialog(QDialog):
    def __init__(self, vehicles, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Tankowanie")
        self.setMinimumWidth(380)
        self.result_data = None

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

        form = QFormLayout()
        form.addRow("Pojazd",      self.vehicle_combo)
        form.addRow("Data",        self.date_edit)
        form.addRow("Litry",       self.liters)
        form.addRow("Cena / litr", self.cost_per_liter)
        form.addRow("Km całkowite",self.km_total)
        form.addRow("Notatka",     self.note)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_save_cancel(self._save, self.reject))

    def _save(self):
        v = self.vehicle_combo.currentData()
        if v is None:
            QMessageBox.warning(self, "Brak pojazdu", "Wybierz pojazd.")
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


class MaintenanceDialog(QDialog):
    def __init__(self, vehicles, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Serwis / naprawa")
        self.setMinimumWidth(380)
        self.result_data = None

        self.vehicle_combo = QComboBox()
        for v in vehicles:
            self.vehicle_combo.addItem(v.display, v)

        self.date_edit = QDateEdit(QDate.currentDate())
        self.date_edit.setCalendarPopup(True)
        self.date_edit.setDisplayFormat("dd.MM.yyyy")

        self.description = QLineEdit()
        self.cost = QDoubleSpinBox()
        self.cost.setRange(0, 1_000_000)
        self.cost.setDecimals(2)
        self.cost.setSuffix(" zł")

        self.next_km = QDoubleSpinBox()
        self.next_km.setRange(0, 10_000_000)
        self.next_km.setDecimals(0)
        self.next_km.setSuffix(" km")

        self.note = QLineEdit()

        form = QFormLayout()
        form.addRow("Pojazd",         self.vehicle_combo)
        form.addRow("Data",           self.date_edit)
        form.addRow("Opis*",          self.description)
        form.addRow("Koszt",          self.cost)
        form.addRow("Nast. serwis km",self.next_km)
        form.addRow("Notatka",        self.note)

        lay = QVBoxLayout(self)
        lay.addLayout(form)
        lay.addWidget(_save_cancel(self._save, self.reject))

    def _save(self):
        v = self.vehicle_combo.currentData()
        if v is None:
            QMessageBox.warning(self, "Brak pojazdu", "Wybierz pojazd.")
            return
        if not self.description.text().strip():
            QMessageBox.warning(self, "Brakuje danych", "Opis serwisu jest wymagany.")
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
    Samodzielny widget żeby nie zaśmiecać main_window.py."""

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
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6,6,6,6)
        bar = QHBoxLayout()
        self._add_btn(bar, "Nowy pojazd", self._add_vehicle, primary=True)
        self._add_btn(bar, "Usuń",        self._del_vehicle, danger=True)
        bar.addStretch(1)
        lay.addLayout(bar)

        self._vehicles_model = EditableListTableModel(VEHICLE_COLS, on_edit=self._edit_vehicle)
        self._vehicles_table = self._make_table(self._vehicles_model, editable=True)
        lay.addWidget(self._vehicles_table)

        self._stats_label = QLabel("")
        self._stats_label.setObjectName("subtitle")
        lay.addWidget(self._stats_label)
        return w

    # --- paliwo ---
    def _build_fuel_tab(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6,6,6,6)
        bar = QHBoxLayout()
        self._add_btn(bar, "Dodaj tankowanie", self._add_fuel, primary=True)
        self._add_btn(bar, "Usun",             self._del_fuel, danger=True)
        bar.addStretch(1)
        self._fuel_stats_label = QLabel("")
        self._fuel_stats_label.setObjectName("subtitle")
        bar.addWidget(self._fuel_stats_label)
        lay.addLayout(bar)

        self._fuel_model = ListTableModel(FUEL_COLS)
        self._fuel_table = self._make_table(self._fuel_model)
        lay.addWidget(self._fuel_table)

        # Tabela sumaryczna per-pojazd
        from PySide6.QtWidgets import QGroupBox
        grp = QGroupBox("Podsumowanie per pojazd")
        grp_lay = QVBoxLayout(grp)
        self._vehicle_summary_model = ListTableModel([
            Column("Pojazd",           lambda r: r["name"]),
            Column("Tankowan",         lambda r: str(r["count"])),
            Column("Razem litrow",     lambda r: f"{r['total_liters']:.1f} L"),
            Column("Razem koszt",      lambda r: f"{r['total_cost']:.2f} zl"),
            Column("Km (z logow)",     lambda r: f"{r['total_km']:.0f} km"),
            Column("Sr. spalanie",     lambda r: f"{r['avg_burn']:.1f} L/100km" if r['avg_burn'] else "—"),
        ])
        self._vehicle_summary_table = self._make_table(self._vehicle_summary_model)
        self._vehicle_summary_table.setMaximumHeight(160)
        grp_lay.addWidget(self._vehicle_summary_table)
        lay.addWidget(grp)
        return w

    # --- serwis ---
    def _build_maint_tab(self) -> QWidget:
        w = QWidget(); lay = QVBoxLayout(w); lay.setContentsMargins(6,6,6,6)
        bar = QHBoxLayout()
        self._add_btn(bar, "Dodaj serwis", self._add_maint, primary=True)
        self._add_btn(bar, "Usuń",         self._del_maint, danger=True)
        bar.addStretch(1)
        lay.addLayout(bar)

        self._maint_model = ListTableModel(MAINT_COLS)
        self._maint_table = self._make_table(self._maint_model)
        lay.addWidget(self._maint_table)
        return w

    # ------------------------------------------------------------------
    # Pomocnicze
    # ------------------------------------------------------------------

    def _make_table(self, model, editable=False) -> QTableView:
        from PySide6.QtCore import QSortFilterProxyModel
        proxy = QSortFilterProxyModel(self)
        proxy.setSourceModel(model)
        t = QTableView()
        t.setModel(proxy)
        t.setSortingEnabled(True)
        t.setSelectionBehavior(QTableView.SelectRows)
        t.setSelectionMode(QTableView.SingleSelection)
        t.setAlternatingRowColors(True)
        t.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        t.setEditTriggers(
            QTableView.DoubleClicked | QTableView.EditKeyPressed
            if editable else QTableView.NoEditTriggers
        )
        return t

    def _add_btn(self, layout, text, slot, primary=False, danger=False) -> QPushButton:
        b = QPushButton(text)
        if primary: b.setObjectName("primary")
        if danger:  b.setObjectName("danger")
        b.clicked.connect(slot)
        layout.addWidget(b)
        return b

    def _selected(self, table: QTableView):
        sel = table.selectionModel().selectedRows()
        if not sel:
            return None
        proxy = table.model()
        return proxy.sourceModel().row_object(proxy.mapToSource(sel[0]).row())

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
            f"Łączny koszt floty: {totals['total']:.2f} zł  "
            f"(paliwo {totals['fuel']:.2f} zł + serwis {totals['maintenance']:.2f} zł)"
        )
        total_km = sum(f.km_since_last for f in fuel_logs)
        total_l  = sum(f.liters for f in fuel_logs)
        avg = (total_l / total_km * 100) if total_km else 0
        self._fuel_stats_label.setText(
            f"Razem: {total_l:.1f} L | {total_km:.0f} km | "
            f"Sr. spalanie: {avg:.1f} L/100km"
        )

        # Per-vehicle summary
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
        v = self._selected(self._vehicles_table)
        if not v:
            QMessageBox.information(self, "Brak wyboru", "Zaznacz pojazd.")
            return
        if QMessageBox.question(self, "Potwierdź",
                                f"Usunąć pojazd '{v.name}'?\n(Usuwa też całą historię paliwa i serwisów)") != QMessageBox.Yes:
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
        vehicles = self._svc.list_vehicles()
        if not vehicles:
            QMessageBox.information(self, "Brak pojazdów", "Dodaj najpierw pojazd.")
            return
        dlg = FuelDialog(vehicles, self)
        if dlg.exec() != QDialog.Accepted or not dlg.result_data:
            return
        try:
            self._svc.add_fuel_log(**dlg.result_data)
            self.refresh()
        except FleetError as e:
            QMessageBox.warning(self, "Błąd", str(e))

    def _del_fuel(self) -> None:
        f = self._selected(self._fuel_table)
        if not f:
            QMessageBox.information(self, "Brak wyboru", "Zaznacz wpis.")
            return
        if QMessageBox.question(self, "Potwierdź", "Usunąć ten wpis?") != QMessageBox.Yes:
            return
        self._svc.delete_fuel_log(f.id)
        self.refresh()

    # --- serwis ---
    def _add_maint(self) -> None:
        vehicles = self._svc.list_vehicles()
        if not vehicles:
            QMessageBox.information(self, "Brak pojazdów", "Dodaj najpierw pojazd.")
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
        m = self._selected(self._maint_table)
        if not m:
            QMessageBox.information(self, "Brak wyboru", "Zaznacz wpis.")
            return
        if QMessageBox.question(self, "Potwierdź", "Usunąć ten wpis?") != QMessageBox.Yes:
            return
        self._svc.delete_maintenance(m.id)
        self.refresh()
