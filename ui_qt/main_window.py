from __future__ import annotations

import json
import zlib

from datetime import datetime
from PySide6.QtWidgets import QDialog
from PySide6.QtCore import QSortFilterProxyModel, Qt, QSettings, QTimer, QObject, Signal
from PySide6.QtGui import QAction, QKeySequence, QShortcut
from PySide6.QtWidgets import (
    QApplication,
    QComboBox,
    QStatusBar,
    QFrame,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMenu,
    QMessageBox,
    QPushButton,
    QSizePolicy,
    QTableView,
    QTabWidget,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from mini_erp.models import MATERIAL, PRODUCT

from mini_erp.production_service import ProductionError, ProductionService
from mini_erp.purchase_service import PurchaseError, PurchaseService
from mini_erp.sales_service import SalesError, SalesService
from mini_erp.receivables_service import ReceivablesService
from mini_erp.customer_order_service import CustomerOrderService
from mini_erp.payables_service import PayablesService
from mini_erp.costing_service import CostingService
from mini_erp.supplier_order_service import SupplierOrderService
from mini_erp.stock_count_service import StockCountService
from mini_erp.warehouse_service import WarehouseService
from mini_erp.returns_service import ReturnsService
from mini_erp.goals_service import GoalsService
from mini_erp.contact_service import ContactService
from mini_erp.price_service import PriceService
from mini_erp.backup_service import BackupService
from mini_erp.logistics_service import LogisticsService
from mini_erp.receipt_service import ReceiptService
from mini_erp.quest_service import QuestService
from mini_erp.treasury_service import TreasuryService
from mini_erp.portfolio_service import PortfolioService
from .achievement_toast import AchievementToastManager
from .notification_center import NotificationCenter
from .erp_checks import find_low_stock_items, find_vehicles_due_service
from mini_erp.database import connect

from mini_erp.undo_service import UndoService, current_signature
from .undo_toast import UndoToast
from . import ux_state
from .mw_warehouse import WarehouseMixin
from .mw_sales import SalesMixin
from .mw_purchasing import PurchasingMixin
from .mw_system import SystemMixin
from .constants import (
    TAB_CENNIK,
    TAB_LOGISTYKA,
    TAB_PRZYJECIA,
    TAB_QUESTY,
    TAB_TREASURY,
    TAB_PORTFEL,
    TAB_DASHBOARD,
    TAB_FLOTA,
    TAB_HISTORIA_PRODUKCJI,
    TAB_KLIENCI,
    TAB_KSIAZKA,
    TAB_MAGAZYN,
    TAB_RECEPTURY,
    TAB_SPRZEDAZ,
    TAB_ZAKUPY,
)
from .date_filter import DateFilterBar, DateRangeProxyModel
import logging

_log = logging.getLogger(__name__)
from .table_view import PieselTableView
from .sales_grouping import group_invoices
from .clients_tab import ClientsView
from .production_tab import ProductionView
from .purchases_tab import PurchasesView
from .recipes_tab import RecipesView
from .prices_tab import PricesView
from .contacts_tab import ContactsView
from .sales_tab import SalesView
from .dialog_shortcuts import install as install_dialog_shortcuts
from .receivables_tab import PAYABLE_LABELS, TAB_NALEZNOSCI, ReceivablesView

TAB_ZOBOWIAZANIA = "Zobowiazania"
TAB_OGLOSZENIA = "Ogloszenia"   # generator ogloszen (listings_tab.py)
TAB_OFERTY = "Oferty"           # oferty / wyceny PDF (offers_tab.py)
TAB_ETYKIETY = "Etykiety"       # etykiety z kodami kreskowymi (labels_tab.py)
TAB_WYCENA = "Wycena"           # kalkulator wyceny produktu (pricing_tab.py)
TAB_PROGNOZA = "Prognoza"       # prognoza zapasu (forecast_tab.py)
TAB_ZDROWIE = "Zdrowie"         # kontrole spojnosci danych (health_tab.py)
TAB_KALENDARZ = "Kalendarz"     # terminy platnosci, zamowien, ofert + wlasne (calendar_tab.py)
from .customer_orders_tab import TAB_ZAMOWIENIA, CustomerOrdersView
from .supplier_orders_tab import TAB_ZAMOWIENIA_DOSTAWCOM, SupplierOrdersView
from .stock_counts_tab import TAB_INWENTARYZACJA, StockCountsView
from .stock_count_print import StockCountPrinter
from .stock_doc_print import StockDocPrinter
from .stock_docs_tab import TAB_DOKUMENTY_MAG, StockDocsView
from .warehouses_tab import TAB_MAGAZYNY, WarehousesView
from .returns_tab import TAB_KOREKTY, ReturnsView
from .goals_panel import GoalsPanel
from .profitability_tab import TAB_RENTOWNOSC, ProfitabilityView
from .formatters import fmt_currency, fmt_qty, trend_text
from .dialogs import QuestTab, TreasuryTab, PortfolioTab, ask_yes_no
from .models import Column, ComboBoxDelegate, ListTableModel
from .theme import Theme, ThemeManager, build_palette, build_stylesheet, kpi_card_styles
from .sidebar import SidebarNav
from .top_nav import TopNav
from .game_nav import GameNav
from .company_profile import CompanyProfile
from .item_models import ITEM_COLUMNS, ItemsModel, SERVICE



# ---------------------------------------------------------------------------
# Główne okno
# ---------------------------------------------------------------------------

class MainWindow(WarehouseMixin, SalesMixin, PurchasingMixin, SystemMixin, QMainWindow):
    def __init__(self) -> None:
        super().__init__()
        self.setWindowTitle("PIESEL")
        self.resize(1280, 820)

        # Cofanie usuwania (migawka bazy + toast „Cofnij”) - wrappery musza powstac PRZED budowa widokow,
        # bo widoki dostaja referencje do metod delete_* w konstruktorach.
        self._undo = UndoService()
        self._undo_toast = UndoToast(self)
        self._undo_depth = 0
        self._last_status = ""
        self._install_undo_wrappers()

        self.service          = ProductionService()
        self.sales_service    = SalesService()
        self.receivables_service = ReceivablesService()
        install_dialog_shortcuts()
        self.customer_order_service = CustomerOrderService()
        self.payables_service = PayablesService()
        self.costing_service = CostingService()
        self.supplier_order_service = SupplierOrderService()
        self.stock_count_service = StockCountService()
        self.returns_service = ReturnsService()
        self.stock_count_printer = StockCountPrinter(lambda: self.company)
        self.stock_doc_printer = StockDocPrinter(lambda: self.company)
        self.warehouse_service = WarehouseService()
        self.purchase_service = PurchaseService()
        self.contact_service  = ContactService()
        self._backup_svc      = BackupService()
        self.company          = CompanyProfile()
        self._migrate_legacy_logo()
        self._logistics_svc   = LogisticsService()
        self._receipt_svc     = ReceiptService()
        self._price_service   = PriceService()
        self.quest_service    = QuestService()  # podpina subskrypcje do quest_events w konstruktorze
        self.treasury_service  = TreasuryService()
        self.portfolio_service = PortfolioService()

        from mini_erp.paths import get_app_dir
        sound_path = get_app_dir() / "assets" / "achievement.wav"
        self._notifications = NotificationCenter(self, sound_path=sound_path)
        self._achievements = AchievementToastManager(self._notifications, self.quest_service, self)
        self._notified_problem_ids: set[tuple[str, int]] = set()
        QTimer.singleShot(3000, self._run_erp_checks)
        self._erp_checks_timer = QTimer(self)
        self._erp_checks_timer.timeout.connect(self._run_erp_checks)
        self._erp_checks_timer.start(10 * 60 * 1000)  # co 10 minut

        from .update_ui import UpdateManager
        self._updates = UpdateManager(self, self._notifications)

        self.theme_manager  = ThemeManager()
        self._current_theme = self.theme_manager.active_theme
        self._pending_theme = None
        self._selected_year: int | None = None   # None = wszystkie lata
        self._theme_timer = QTimer(self)
        self._theme_timer.setSingleShot(True)
        self._theme_timer.setInterval(180)        # 180ms debounce
        self._theme_timer.timeout.connect(self._apply_theme_now)

        self._build_ui()
        self._ui_ready = True   # od teraz wszystkie zakladki i serwisy istnieja
        # Przy starcie motyw od razu (bez opoznienia z apply_theme) - inaczej okno mignie
        # przez chwile systemowymi, jasnymi kolorami.
        self._pending_theme = self._current_theme
        self._apply_theme_now()
        self._restore_geometry()
        self._wire_links()
        self._install_lazy_views()
        self._setup_assistant()
        for table, text, handler in (
                (self.sales_view.sales_table, "+ Nowa sprzedaż", self.record_sale),
                (self.clients_view.table, "+ Dodaj klienta", self.add_client),
                (self.purchases_view.table, "+ Nowy zakup", self.add_purchase),
                (self.customer_orders_view.table, "+ Nowe zamówienie", self.new_customer_order),
                (self.stock_docs_view.table, "+ Nowe MM", self.new_stock_move)):
            table.set_empty_action(text, handler)
        self.refresh()

        if self._backup_svc.get_auto_backup():
            try:
                self._backup_svc.create_backup()
            except Exception as exc:
                _log.exception("Automatyczna kopia zapasowa nieudana")
                QTimer.singleShot(2000, lambda e=exc: self._notifications.notify(
                    kind="error", title="Automatyczna kopia zapasowa nie powiodła się",
                    subtitle=f"{e} — sprawdź folder kopii w Plik → Kopia zapasowa"))

    # ------------------------------------------------------------------
    # Budowa UI
    # ------------------------------------------------------------------

    def _build_ui(self) -> None:
        self._build_menu()
        self._build_shortcuts()

        # Pasek stanu na dole okna
        self._status_bar = QStatusBar()
        self.setStatusBar(self._status_bar)

        central = QWidget()
        self.setCentralWidget(central)
        outer = QHBoxLayout(central)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)

        # Nawigacja po modulach: panel boczny (sidebar.py) albo pasek gorny (top_nav.py) - do wyboru
        # w menu Widok; oba maja to samo API, tylko jeden jest widoczny.
        self._sidebar = SidebarNav()
        self._top_nav = TopNav()
        self._game_nav = GameNav()
        outer.addWidget(self._sidebar)
        outer.addWidget(self._game_nav)
        right = QWidget()
        right_col = QVBoxLayout(right)
        right_col.setContentsMargins(0, 0, 0, 0)
        right_col.setSpacing(0)
        right_col.addWidget(self._top_nav)
        outer.addWidget(right, 1)

        content = QWidget()
        right_col.addWidget(content, 1)
        root = QVBoxLayout(content)
        root.setContentsMargins(18, 12, 18, 10)
        root.setSpacing(10)

        # Logo mieszka teraz w panelu bocznym (te same _reload_logo/_change_logo)
        self._navs = [self._sidebar, self._top_nav, self._game_nav]
        self._logo_labels = [nav.logo_label for nav in self._navs]
        self._logo_label = self._sidebar.logo_label
        for lbl in self._logo_labels:
            lbl.setCursor(Qt.PointingHandCursor)
            lbl.setToolTip("Kliknij, aby zmienić dane firmy i logo")
            lbl.mousePressEvent = lambda _: self.open_company_dialog()
        for nav in self._navs:
            nav.brandClicked.connect(self.open_company_dialog)
        self._reload_logo()

        # Gorny pasek: tytul biezacego modulu + wyszukiwarka + dzwonek
        topbar = QHBoxLayout()
        topbar.setSpacing(10)
        self._title_label = QLabel("")
        self._title_label.setObjectName("pageTitle")
        # tytul i przyciski akcji nigdy sie nie sciskaja - to pole wyszukiwania oddaje miejsce
        self._title_label.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Preferred)
        topbar.addWidget(self._title_label)

        # Akcje biezacego modulu: glowny przycisk obok tytulu + menu "⋯"
        # (zamiast osobnego paska przyciskow pod spodem)
        self._action_bar_widget = QWidget()
        self._action_bar = QHBoxLayout(self._action_bar_widget)
        self._action_bar.setContentsMargins(0, 0, 0, 0)
        self._action_bar.setSpacing(6)
        topbar.addSpacing(8)
        topbar.addWidget(self._action_bar_widget)
        topbar.addStretch(1)

        self._search_btn = QPushButton("🔍  Szukaj…")
        self._search_btn.setObjectName("searchBox")
        self._search_btn.setToolTip("Szukaj modułu lub akcji (Ctrl+Shift+P)")
        self._search_btn.setCursor(Qt.PointingHandCursor)
        self._search_btn.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Fixed)
        self._search_btn.setStyleSheet("QPushButton#searchBox { min-width: 90px; }")
        self._search_btn.clicked.connect(self.open_command_palette)
        topbar.addWidget(self._search_btn)

        self._notification_bell = QToolButton()
        self._notification_bell.setText("🔔")
        self._notification_bell.setToolTip("Historia powiadomień z tej sesji")
        self._notification_bell.clicked.connect(self._show_notification_history)
        topbar.addWidget(self._notification_bell)
        root.addLayout(topbar)

        # Pasek KPI (filtr roku + kafelki) - widoczny tylko na Dashboardzie
        self._kpi_strip = QWidget()
        kpi_col = QVBoxLayout(self._kpi_strip)
        kpi_col.setContentsMargins(0, 0, 0, 0)
        kpi_col.setSpacing(6)

        year_row = QHBoxLayout()
        year_row.setSpacing(6)
        year_lbl = QLabel("Kafelki KPI:")
        year_lbl.setObjectName("subtitle")
        year_row.addWidget(year_lbl)
        self._year_combo = QComboBox()
        self._year_combo.setMinimumWidth(120)
        self._year_combo.currentIndexChanged.connect(self._on_year_changed)
        year_row.addWidget(self._year_combo)
        year_row.addStretch(1)
        kpi_col.addLayout(year_row)

        header = QHBoxLayout()
        header.setSpacing(8)
        self._stat_cards: list[tuple[QFrame, QLabel, QLabel]] = []
        for t in ["Materiały", "Produkty", "Zlecenia", "Klienci", "Przychód", "Wynik"]:
            self._stat_card(header, t)
        for card_tuple in self._stat_cards:
            card_tuple[0].setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Fixed)
        self.materials_value = self._stat_cards[0][2]
        self.products_value  = self._stat_cards[1][2]
        self.orders_value    = self._stat_cards[2][2]
        self.clients_value   = self._stat_cards[3][2]
        self.revenue_value   = self._stat_cards[4][2]
        self.profit_value    = self._stat_cards[5][2]
        kpi_col.addLayout(header)
        root.addWidget(self._kpi_strip)
        self._kpi_strip.hide()  # KPI sa teraz tylko na Dashboardzie (dashboard_widget.py)

        # Główny notebook
        self.tabs = QTabWidget()
        self.tabs.currentChanged.connect(self._on_tab_changed)
        from .tab_hints import HintBanner
        self._hint_banner = HintBanner()
        self._hint_banner.alias = {TAB_DASHBOARD: "Dashboard", TAB_OFERTY: "Oferty", TAB_OGLOSZENIA: "Ogloszenia", TAB_KALENDARZ: "Kalendarz",
                                   TAB_PROGNOZA: "Prognoza", TAB_WYCENA: "Wycena", TAB_ETYKIETY: "Etykiety", TAB_ZDROWIE: "Zdrowie"}
        root.addWidget(self._hint_banner)
        root.addWidget(self.tabs)

        # Kolejnosc zakładek: Dashboard → dane operacyjne → pomocnicze
        self._build_dashboard_tab()

        # Srednia cena zakupu (wazona iloscia) liczona w refresh() z historii zakupow
        self._item_avg_cost: dict[int, float] = {}
        self._reserved: dict[int, float] = {}
        self._on_order: dict[int, float] = {}
        self._costing = None          # wynik CostingService.compute() z ostatniego refresh()
        self._items_cache: list = []
        self._recipes_by_product: dict[int, list] = {}
        item_columns = ITEM_COLUMNS + [
            Column("Śr. cena zakupu", lambda i: self._fmt_avg_cost(i)),
            Column("Wartość",         lambda i: self._fmt_item_value(i)),
            Column("Zarezerwowane",   lambda i: self._fmt_reserved(i)),
            Column("W drodze",        lambda i: self._fmt_on_order(i)),
            Column("Wartość FIFO",    lambda i: self._fmt_fifo(i)),
        ]
        self.items_model = ItemsModel(item_columns, on_edit=self._edit_item)
        self.items_table, self._magazyn_stack, self._magazyn_view_btn = self._add_magazyn_tab(
            self.items_model,
            empty_text="Brak pozycji w magazynie — dodaj pierwsza",
            on_edit=self._open_item_edit,
            on_delete=self.delete_selected,
        )
        self.items_table.setItemDelegateForColumn(2, ComboBoxDelegate([MATERIAL, PRODUCT, SERVICE], self.items_table))

        # Klienci: osobny widget (clients_tab.py) - filtr, kolorowy wynik i karta klienta
        self.clients_view = ClientsView(on_edit=self.edit_client,
                                        on_delete=self.delete_selected,
                                        on_sale=self.record_sale)
        self.clients_model = self.clients_view.model
        self.clients_table = self.clients_view.table
        self.tabs.addTab(self.clients_view, TAB_KLIENCI)

        # Sprzedaz: osobny widget (sales_tab.py) - filtr, podsumowanie, faktury i pozycje
        self.sales_view = SalesView(on_delete=self.delete_selected,
                                    clients_getter=lambda: self.sales_service.list_clients(),
                                    company_getter=lambda: self.company)
        self.sales_model       = self.sales_view.sales_model
        self.sales_table       = self.sales_view.sales_table
        self._sales_proxy      = self.sales_view.sales_proxy
        self.sale_lines_model  = self.sales_view.sale_lines_model
        self.sale_lines_table  = self.sales_view.sale_lines_table
        self.tabs.addTab(self.sales_view, TAB_SPRZEDAZ)

        # Naleznosci: osobny widget (receivables_tab.py) - terminy, wplaty, statusy, kto ile winien
        self.receivables_view = ReceivablesView(
            on_pay=self.pay_invoice, on_mark_paid=self.mark_invoice_paid,
            on_due_date=self.edit_due_date, on_delete_payment=self.delete_payment,
            payments_getter=self.receivables_service.list_payments)
        self.tabs.addTab(self.receivables_view, TAB_NALEZNOSCI)

        # Zamowienia klientow: osobny widget (customer_orders_tab.py) - rezerwuja towar, realizacja -> faktura
        self.customer_orders_view = CustomerOrdersView(
            on_confirm=self.confirm_customer_order, on_realize=self.realize_customer_order,
            on_cancel=self.cancel_customer_order, on_reopen=self.reopen_customer_order,
            on_delete=self.delete_customer_order,
            lines_getter=self.customer_order_service.list_lines,
            stock_getter=self._stock_of)
        self.tabs.addTab(self.customer_orders_view, TAB_ZAMOWIENIA)

        # Zamowienia u dostawcow (supplier_orders_tab.py) i Zobowiazania (ten sam widok co Naleznosci,
        # z innymi etykietami - dokumentem jest zakup, "klientem" dostawca)
        self.supplier_orders_view = SupplierOrdersView(
            on_receive=self.receive_supplier_order, on_cancel=self.cancel_supplier_order,
            on_reopen=self.reopen_supplier_order, on_delete=self.delete_supplier_order,
            lines_getter=self.supplier_order_service.list_lines)
        self.tabs.addTab(self.supplier_orders_view, TAB_ZAMOWIENIA_DOSTAWCOM)
        # Inwentaryzacja (stock_counts_tab.py)
        self.stock_counts_view = StockCountsView(
            on_approve=self.approve_stock_count, on_cancel=self.cancel_stock_count,
            on_delete=self.delete_stock_count, on_fill=self.fill_stock_count,
            on_set_counted=self._set_counted, lines_getter=self.stock_count_service.list_lines,
            on_changed=self._refresh_stock_counts)
        self.tabs.addTab(self.stock_counts_view, TAB_INWENTARYZACJA)
        # Magazyny i dokumenty MM/RW (warehouses_tab.py, stock_docs_tab.py)
        self.warehouses_view = WarehousesView(on_edit_location=self.edit_item_location)
        self.tabs.addTab(self.warehouses_view, TAB_MAGAZYNY)
        self.stock_docs_view = StockDocsView(on_delete=self.delete_stock_document,
                                             lines_getter=self._stock_doc_lines)
        self.tabs.addTab(self.stock_docs_view, TAB_DOKUMENTY_MAG)
        # Zwroty i korekty faktur (returns_tab.py)
        self.returns_view = ReturnsView(on_delete=self.delete_credit_note, lines_getter=self.returns_service.list_lines)
        self.tabs.addTab(self.returns_view, TAB_KOREKTY)
        self.payables_view = ReceivablesView(
            on_pay=self.pay_purchase, on_mark_paid=self.mark_purchase_paid,
            on_due_date=self.edit_purchase_due_date, on_delete_payment=self.delete_purchase_payment,
            payments_getter=self.payables_service.list_payments, labels=PAYABLE_LABELS)
        self.tabs.addTab(self.payables_view, TAB_ZOBOWIAZANIA)

        # Rentownosc: przychod, koszt wg FIFO i marza (profitability_tab.py)
        self.profitability_view = ProfitabilityView()
        self.tabs.addTab(self.profitability_view, TAB_RENTOWNOSC)

        self._build_cennik_tab()

        # Zakupy: osobny widget (purchases_tab.py) - filtr, podsumowanie, karta zakupu z historia cen
        self.purchases_view = PurchasesView(on_delete=self.delete_selected)
        self.purchases_model  = self.purchases_view.model
        self.purchases_table  = self.purchases_view.table
        self._purchases_proxy = self.purchases_view.proxy
        self.tabs.addTab(self.purchases_view, TAB_ZAKUPY)

        # Historia produkcji: osobny widget (production_tab.py) - lista zlecen i karta
        # zaznaczonego zlecenia ze zuzytymi materialami i kosztem
        self.orders_view = ProductionView(on_delete=self.delete_selected,
                                          cost_getter=lambda item_id: self._component_cost(item_id))
        self.orders_model  = self.orders_view.model
        self.orders_table  = self.orders_view.table
        self._orders_proxy = self.orders_view.proxy
        self.tabs.addTab(self.orders_view, TAB_HISTORIA_PRODUKCJI)

        self._recipe_waste: dict = {}
        # Receptury: osobny widget (recipes_tab.py) - produkty po lewej, skladniki z kosztem po prawej
        self.recipes_view = RecipesView(on_delete=self.delete_selected,
                                        on_edit=self.edit_recipe_line,
                                        cost_getter=lambda item_id: self._component_cost(item_id),
                                        waste_getter=lambda line_id: self._recipe_waste.get(line_id, 0.0),
                                        producible_getter=self.service.max_producible)
        self.recipes_model = self.recipes_view.lines_model     # Delete/"Usun zaznaczone" dzialaja na skladnikach
        self.recipes_table = self.recipes_view.lines_table
        self.tabs.addTab(self.recipes_view, TAB_RECEPTURY)

        self._build_fleet_tab()
        self._build_logistics_tab()
        self._build_listings_tab()
        self._build_offers_tab()
        self._build_calendar_tab()
        self._build_forecast_tab()
        self._build_pricing_tab()
        self._build_labels_tab()
        self._build_health_tab()
        self._build_receipts_tab()

        self._build_contacts_tab()

        self.goals_service = GoalsService()
        self._goals_panel = GoalsPanel(self.goals_service, on_done=lambda g: self._notify_ok(f"Cel osiągnięty: {g.title}"))
        self._quest_tab = QuestTab(self.quest_service, self.service.list_items(PRODUCT), theme=self._current_theme,
                                   products_getter=lambda: self.service.list_items(PRODUCT), goals_panel=self._goals_panel)
        self.tabs.addTab(self._quest_tab, TAB_QUESTY)

        self._treasury_tab = TreasuryTab(self.treasury_service, theme=self._current_theme)
        self.tabs.addTab(self._treasury_tab, TAB_TREASURY)

        self._portfolio_tab = PortfolioTab(self.portfolio_service, theme=self._current_theme)
        self.tabs.addTab(self._portfolio_tab, TAB_PORTFEL)

        self.tables_by_tab: dict[str, tuple] = {
            TAB_MAGAZYN:            (self.items_table,     self.items_model),
            TAB_KLIENCI:            (self.clients_table,   self.clients_model),
            TAB_SPRZEDAZ:           (self.sales_table,     self.sales_model),
            TAB_ZAKUPY:             (self.purchases_table, self.purchases_model),
            TAB_RECEPTURY:          (self.recipes_table,   self.recipes_model),
            TAB_HISTORIA_PRODUKCJI: (self.orders_table,    self.orders_model),
            TAB_KSIAZKA:            (self.contacts_table,  self.contacts_model),
        }

        # Ikony emoji na zakładkach
        TAB_ICONS = {
            TAB_DASHBOARD:          "📊",
            TAB_MAGAZYN:            "📦",
            TAB_KLIENCI:            "👥",
            TAB_SPRZEDAZ:           "💰",
            TAB_NALEZNOSCI:         "💳",
            TAB_ZAMOWIENIA:         "📝",
            TAB_ZAMOWIENIA_DOSTAWCOM: "📥",
            TAB_INWENTARYZACJA:     "🧮",
            TAB_MAGAZYNY:           "🏬",
            TAB_DOKUMENTY_MAG:      "📑",
            TAB_KOREKTY:            "↩️",
            TAB_ZOBOWIAZANIA:       "🧾",
            TAB_RENTOWNOSC:         "💹",
            TAB_CENNIK:             "🏷️",
            TAB_ZAKUPY:             "🛒",
            TAB_HISTORIA_PRODUKCJI: "🏭",
            TAB_RECEPTURY:          "📋",
            TAB_FLOTA:              "🚛",
            TAB_KSIAZKA:            "📒",
            TAB_LOGISTYKA:          "🧰",
            TAB_OGLOSZENIA:         "📣",
            TAB_OFERTY:             "📄",
            TAB_KALENDARZ:          "🗓️",
            TAB_PROGNOZA:           "📉",
            TAB_WYCENA:             "🧮",
            TAB_ETYKIETY:           "🏷️",
            TAB_ZDROWIE:            "🩺",
            TAB_PRZYJECIA:          "🚚",
            TAB_QUESTY:             "⚔️",
            TAB_TREASURY:           "🏦",
            TAB_PORTFEL:            "📈",
        }
        for i in range(self.tabs.count()):
            name = self.tabs.tabText(i)
            icon = TAB_ICONS.get(name, "")
            if icon:
                self.tabs.setTabText(i, f"{icon} {name}")

        self._setup_navigation(TAB_ICONS)
        self._rebuild_action_bar(self.tabs.tabText(0))

    # ------------------------------------------------------------------
    # Nawigacja: panel boczny + paleta polecen
    # ------------------------------------------------------------------

    # Kolejnosc i grupy modulow w panelu bocznym. Nazwy musza byc zgodne z
    # constants.py; zakladki spoza listy trafiaja do grupy "Pozostałe".
    _NAV_GROUPS: list[tuple[str, list[str]]] = [
        ("Przegląd",             [TAB_DASHBOARD, TAB_KALENDARZ, TAB_ZDROWIE]),
        ("Sprzedaż",             [TAB_SPRZEDAZ, TAB_ZAMOWIENIA, TAB_OFERTY, TAB_KOREKTY, TAB_NALEZNOSCI, TAB_KLIENCI, TAB_CENNIK, TAB_WYCENA, TAB_OGLOSZENIA]),
        ("Zakupy",               [TAB_ZAKUPY, TAB_ZAMOWIENIA_DOSTAWCOM, TAB_PRZYJECIA, TAB_ZOBOWIAZANIA]),
        ("Magazyn i produkcja",  [TAB_MAGAZYN, TAB_MAGAZYNY, TAB_DOKUMENTY_MAG, TAB_INWENTARYZACJA, TAB_PROGNOZA, TAB_RECEPTURY, TAB_HISTORIA_PRODUKCJI, TAB_ETYKIETY]),
        ("Finanse",              [TAB_RENTOWNOSC, TAB_TREASURY]),
        ("Logistyka i kontakty", [TAB_FLOTA, TAB_LOGISTYKA, TAB_KSIAZKA]),
        ("Osobiste",             [TAB_PORTFEL, TAB_QUESTY]),
    ]

    # Ladniejsze etykiety (z polskimi znakami) - same stale w constants.py
    # zostaja bez zmian, bo sluza jako klucze.
    _NAV_LABELS: dict[str, str] = {
        TAB_DASHBOARD: "Pulpit",
        TAB_TREASURY:  "Konta firmowe",
        TAB_SPRZEDAZ:  "Sprzedaż",
        TAB_NALEZNOSCI: "Należności",
        TAB_ZAMOWIENIA: "Zamówienia",
        TAB_ZAMOWIENIA_DOSTAWCOM: "Zamówienia u dostawców",
        TAB_KOREKTY:   "Zwroty i korekty",
        TAB_ZOBOWIAZANIA: "Zobowiązania",
        TAB_RENTOWNOSC: "Rentowność",
        TAB_KSIAZKA:   "Książka adresowa",
        TAB_PRZYJECIA: "Przyjęcia zewnętrzne",
        TAB_OGLOSZENIA: "Ogłoszenia",
        TAB_OFERTY: "Oferty",
        TAB_KALENDARZ: "Kalendarz",
        TAB_PROGNOZA: "Prognoza zapasu",
        TAB_WYCENA: "Kalkulator wyceny",
        TAB_ETYKIETY: "Etykiety i kody",
        TAB_ZDROWIE: "Zdrowie bazy",
    }

    def _nav_label(self, raw: str) -> str:
        return self._NAV_LABELS.get(raw, raw)

    def _setup_navigation(self, icons: dict[str, str]) -> None:
        self.tabs.tabBar().hide()  # stronami steruje teraz panel boczny

        index_by_name: dict[str, int] = {}
        for i in range(self.tabs.count()):
            text = self.tabs.tabText(i)
            parts = text.split(" ", 1)
            index_by_name[parts[1] if len(parts) == 2 else text] = i

        groups: list[tuple[str, list[tuple[int, str, str]]]] = []
        used: set[str] = set()
        for title, names in self._NAV_GROUPS:
            entries = []
            for n in names:
                if n in index_by_name:
                    entries.append((index_by_name[n], self._nav_label(n), icons.get(n, "")))
                    used.add(n)
            groups.append((title, entries))
        rest = [(idx, self._nav_label(n), icons.get(n, ""))
                for n, idx in index_by_name.items() if n not in used]
        if rest:
            groups.append(("Pozostałe", rest))

        self._nav_groups = groups
        for nav in self._navs:
            nav.set_groups(groups)
            nav.navigate.connect(self.tabs.setCurrentIndex)
        self._tab_index = dict(index_by_name)                     # klucz zakladki -> indeks
        self._game_nav.set_names(
            {i: n for n, i in index_by_name.items()},
            defaults=[index_by_name[n] for n in (TAB_DASHBOARD, TAB_SPRZEDAZ, TAB_NALEZNOSCI, TAB_MAGAZYN, TAB_ZAKUPY, TAB_KLIENCI)
                      if n in index_by_name])
        self._game_nav.attach_overlay(self.centralWidget())
        self.tabs.currentChanged.connect(self._on_nav_tab_changed)
        self._sidebar.collapsedChanged.connect(
            lambda c: QSettings("PIESEL", "MainWindow").setValue("sidebar_collapsed", c)
        )
        try:                                                       # wlasna kolejnosc kafelkow (przeciaganie w panelu bocznym)
            raw = QSettings("PIESEL", "MainWindow").value("sidebar_order", "")
            if raw:
                self._sidebar.set_order(json.loads(raw))
        except Exception:
            _log.warning("Zignorowany blad", exc_info=True)
        self._sidebar.orderChanged.connect(
            lambda o: QSettings("PIESEL", "MainWindow").setValue("sidebar_order", json.dumps(o, ensure_ascii=False) if o else ""))
        saved = QSettings("PIESEL", "MainWindow").value("sidebar_collapsed", False, type=bool)
        self._sidebar.set_collapsed(bool(saved))
        style = QSettings("PIESEL", "MainWindow").value("nav_style", "game")
        self._set_nav_style(style if style in ("game", "sidebar", "top") else "game", save=False)

        # Menu Widok: przejscia do modulow w jednym podmenu, pogrupowane jak w nawigacji
        # (30 pozycji wprost w Widoku rozlewalo menu na dwie kolumny).
        go_menu = self._m_view.addMenu("Przejdź do modułu")
        for title, entries in groups:
            if not entries:
                continue
            go_menu.addSection(title)
            for idx, label, icon in entries:
                self._act(go_menu, f"{icon}  {label}".strip(),
                          lambda _=False, i=idx: self.tabs.setCurrentIndex(i))

        self._build_quick_nav(index_by_name)
        self._on_nav_tab_changed(self.tabs.currentIndex())

    # ------------------------------------------------------------------
    # Szybka nawigacja: Ctrl+1..9 = przypiete moduly, Alt+←/→ = historia zakladek
    # ------------------------------------------------------------------

    def _quick_targets(self) -> list[int]:
        """Kolejnosc jak na doku: przypiete moduly; gdy nic nie przypieto - domyslny zestaw doku."""
        pinned = [i for i in getattr(self._game_nav, "_pinned", []) if 0 <= i < self.tabs.count()]
        if pinned:
            return pinned[:9]
        return [i for i in getattr(self._game_nav, "_defaults", []) if 0 <= i < self.tabs.count()][:9]

    def _build_quick_nav(self, index_by_name: dict[str, int]) -> None:
        menu = self._m_view.addMenu("Przypięte moduły (Ctrl+1…9)")
        self._quick_actions = []
        for n in range(9):
            act = QAction(menu)
            act.setShortcut(QKeySequence(f"Ctrl+{n + 1}"))
            act.triggered.connect(lambda _=False, k=n: self._goto_quick(k))
            menu.addAction(act); self._quick_actions.append(act)
        menu.aboutToShow.connect(self._refresh_quick_menu)
        self._refresh_quick_menu()
        self._m_view.addSeparator()
        # historia: Alt+Wstecz / Alt+Dalej
        self._hist: list[int] = [self.tabs.currentIndex()]
        self._hist_pos = 0
        self._hist_skip = False
        self._act(self._m_view, "Wstecz (poprzednia zakładka)", lambda: self._hist_go(-1), "Alt+Left")
        self._act(self._m_view, "Dalej (następna w historii)", lambda: self._hist_go(1), "Alt+Right")
        self.tabs.currentChanged.connect(self._hist_changed)

    def _refresh_quick_menu(self) -> None:
        targets = self._quick_targets()
        labels = {i: l for _t, es in self._nav_groups for i, l, _ic in es}
        icons = {i: ic for _t, es in self._nav_groups for i, _l, ic in es}
        for n, act in enumerate(self._quick_actions):
            if n < len(targets):
                act.setText(f"{icons.get(targets[n], '')}  {labels.get(targets[n], '?')}".strip()); act.setEnabled(True)
            else:
                act.setText("(wolny — przypnij moduł prawym klikiem w menu głównym)"); act.setEnabled(False)

    def _goto_quick(self, n: int) -> None:
        t = self._quick_targets()
        if n < len(t):
            self.tabs.setCurrentIndex(t[n])

    def _hist_changed(self, index: int) -> None:
        if self._hist_skip or index == self._hist[self._hist_pos]:
            return
        del self._hist[self._hist_pos + 1:]
        self._hist.append(index); self._hist_pos += 1
        if len(self._hist) > 50:
            self._hist.pop(0); self._hist_pos -= 1

    def _hist_go(self, step: int) -> None:
        pos = self._hist_pos + step
        if 0 <= pos < len(self._hist):
            self._hist_pos = pos
            self._hist_skip = True
            try:
                self.tabs.setCurrentIndex(self._hist[pos])
            finally:
                self._hist_skip = False

    def _on_nav_tab_changed(self, index: int) -> None:
        if getattr(self, "assistant", None) is not None:
            self.assistant.dismiss_stale()
        raw = self._raw_tab_name()
        for nav in self._navs:
            nav.set_current(index)
        self._title_label.setText(self._nav_label(raw))
        self._hint_banner.show_for(raw)

    def _set_nav_style(self, style: str, save: bool = True) -> None:
        """'top' = pasek gorny z grupami i zakladkami, 'sidebar' = panel boczny."""
        self._nav_style = style
        self._sidebar.setVisible(style == "sidebar")
        self._top_nav.setVisible(style == "top")
        self._game_nav.setVisible(style == "game")
        for key, action in getattr(self, "_nav_actions", {}).items():
            action.setChecked(key == style)
        if save:
            QSettings("PIESEL", "MainWindow").setValue("nav_style", style)

    def toggle_sidebar(self) -> None:
        """Przelacza kolejno uklady nawigacji: pasek ikon (gra) -> panel boczny -> pasek gorny."""
        order = ["game", "sidebar", "top"]
        self._set_nav_style(order[(order.index(self._nav_style) + 1) % len(order)])

    def _build_menu(self) -> None:
        mb = self.menuBar()

        m_file = mb.addMenu("Plik")
        self._act(m_file, "Kopia zapasowa…",    self.open_backup, "Ctrl+B")
        self._act(m_file, "Cofnij ostatnie usunięcie", self.undo_last_delete, "Ctrl+Z")
        m_file.addSeparator()
        self._act(m_file, "Eksport do Excela…", self.export_excel)
        self._act(m_file, "Eksport do CSV (księgowa, listy)…", self.open_csv_export)
        self._act(m_file, "Import z CSV (klienci, cennik)…", self.open_csv_import)
        m_file.addSeparator()
        self._act(m_file, "Zakończ", self.close)

        m_act = mb.addMenu("Działania")
        self._act(m_act, "Dodaj materiał/produkt",   self.add_item, "Ctrl+M")
        self._act(m_act, "Dodaj składnik receptury", self.add_recipe_line)
        self._act(m_act, "Utwórz produkcję",         self.complete_order, "Ctrl+P")
        self._act(m_act, "Produkcja zbiorcza…",      self.complete_batch, "Ctrl+Alt+P")
        self._act(m_act, "Kalkulator odzysku miedzi…", self.open_copper_calculator, "Ctrl+Shift+M")
        m_act.addSeparator()
        self._act(m_act, "Dodaj klienta", self.add_client, "Ctrl+K")
        self._act(m_act, "Nowa sprzedaż", self.record_sale, "Ctrl+N")
        self._act(m_act, "Nowy zakup",    self.add_purchase, "Ctrl+Shift+N")

        m_rep = mb.addMenu("Raporty")
        self._act(m_rep, "Otwórz raporty…", self.open_reports, "Ctrl+R")
        self._act(m_rep, "Eksportuj bieżący widok do CSV…", self.export_current_view_csv, "Ctrl+Shift+E")

        self._m_view = mb.addMenu("Widok")
        self._act(self._m_view, "Paleta poleceń…", self.open_command_palette, "Ctrl+Shift+P")
        self._chat_menu_action = self._act(self._m_view, self._chat_menu_label(), self.open_assistant_chat, "Ctrl+Alt+A")
        self._m_recent = self._m_view.addMenu("Ostatnio używane")
        self._m_recent.aboutToShow.connect(self._fill_recent_menu)
        self._act(self._m_view, "Menu główne (wszystkie moduły)", lambda: self._game_nav.open_hub(), "Ctrl+Space")
        self._act(self._m_view, "Przełącz układ nawigacji", self.toggle_sidebar, "Ctrl+Shift+B")
        nav_menu = self._m_view.addMenu("Układ nawigacji")
        self._nav_actions = {}
        for key, text in (("game", "Pasek ikon + menu główne"), ("sidebar", "Panel boczny"), ("top", "Pasek górny")):
            action = QAction(text, self, checkable=True)
            action.triggered.connect(lambda _=False, k=key: self._set_nav_style(k))
            nav_menu.addAction(action)
            self._nav_actions[key] = action
        self._m_view.addSeparator()  # pozycje modulow dopisuje _setup_navigation

        m_set = mb.addMenu("Ustawienia")
        self._act(m_set, "Wygląd i motywy…", self.open_theme_admin)
        self._act(m_set, "Rozmiar i gęstość…", self.open_display_prefs)
        self._act(m_set, "Dane firmy i logo…", self.open_company_dialog)
        self._assistant_action = self._act(m_set, "Asystentka", self._toggle_assistant)
        self._assistant_action.setCheckable(True)
        self._act(m_set, "Asystentka — teksty i głosy…", self.open_assistant_editor)
        m_set.addSeparator()
        self._act(m_set, "Sprawdź aktualizacje…", lambda: self._updates.check(manual=True))
        self._act(m_set, "Ustawienia aktualizacji…", lambda: self._updates.open_settings())
        self._act(m_set, "Przywróć wersję wbudowaną…", lambda: self._updates.revert_to_bundled())

        m_help = mb.addMenu("Pomoc")
        self._act(m_help, "Pokaż podpowiedzi ponownie", self._reset_hints)
        self._act(m_help, "O programie", self._about)

        # Przycisk aktualizacji w prawym gornym rogu - widoczny w kazdym ukladzie nawigacji (tylko w PIESEL.exe).
        update_btn = self._updates.button()
        if update_btn is not None:
            mb.setCornerWidget(update_btn, Qt.TopRightCorner)

    def _act(self, menu, text: str, slot, shortcut: str | None = None) -> QAction:
        a = QAction(text, self)
        a.triggered.connect(slot)
        if shortcut:
            a.setShortcut(QKeySequence(shortcut))
        menu.addAction(a)
        return a

    # ------------------------------------------------------------------
    # Zakładki specjalne
    # ------------------------------------------------------------------

    def _build_cennik_tab(self) -> None:
        # Cennik: osobny widget (prices_tab.py) - filtr, porownanie z cena ogolna i marza
        self.prices_view = PricesView(on_edit=self.add_price, on_delete=self.delete_price,
                                      cost_getter=self._product_unit_cost)
        self.prices_model = self.prices_view.model
        self._prices_table = self.prices_view.table
        self.tabs.addTab(self.prices_view, TAB_CENNIK)

    def _build_logistics_tab(self) -> None:
        from ui_qt.logistics_tab import LogisticsTab
        self._logistics_tab = LogisticsTab()
        self.tabs.addTab(self._logistics_tab, TAB_LOGISTYKA)

    def payment_reminder(self) -> None:
        """Okno przypomnien o platnosciach (teksty maila/SMS dla dluznikow); wybrana faktura wskazuje klienta."""
        from mini_erp.reminder_service import ReminderService
        from ui_qt.reminders_dialog import RemindersDialog
        if not hasattr(self, "_reminder_service"):
            self._reminder_service = ReminderService(self.receivables_service)
        inv = self.receivables_view.selected_invoice()
        RemindersDialog(self._reminder_service, lambda: self.company, inv.client_id if inv else None, self).exec()
        self._refresh_todo()

    def _build_labels_tab(self) -> None:
        # Etykiety z kodami kreskowymi Code 128 (labels_tab.py): arkusze A4 i rolki; tylko odczyt danych magazynu
        from ui_qt.labels_tab import LabelsTab
        self._labels_tab = LabelsTab(on_notify=self._notify_ok)
        self.tabs.addTab(self._labels_tab, TAB_ETYKIETY)

    def _build_pricing_tab(self) -> None:
        # Kalkulator wyceny (pricing_tab.py): receptura + robocizna + koszty stale + prowizje -> cena minimalna i docelowa
        from mini_erp.pricing_service import PricingService
        from ui_qt.pricing_tab import PricingTab
        self._pricing_tab = PricingTab(PricingService(), cost_getter=lambda item_id: self._component_cost(item_id),
                                       on_notify=self._notify_ok, on_price_saved=self.refresh)
        self.tabs.addTab(self._pricing_tab, TAB_WYCENA)

    def open_assistant_chat(self, question: str = "") -> None:
        # Rozmowa z asystentka (assistant_chat.py + mini_erp/assistant_brain.py): lokalne 'AI' z osobowoscia, tylko odczyt danych
        if getattr(self, "_chat", None) is None:
            from .assistant_chat import AssistantChat
            self._chat = AssistantChat(self._chat_action,
                                       todo_provider=lambda: [(ic, t, d) for ic, t, d, _a in (getattr(self, "_todo_items", []) or [])],
                                       fmt=fmt_currency, parent=self, persona_kind=self._persona_kind())
        self._chat.show(); self._chat.raise_(); self._chat.activateWindow()
        if isinstance(question, str) and question.strip():
            self._chat.ask(question)

    def _persona_kind(self) -> str:
        """Kto mówi w programie: "asystentka" albo "piesel" - zależy od wybranego wyglądu asystentki."""
        a = getattr(self, "assistant", None)
        return a.persona_kind() if a is not None else "asystentka"

    def _chat_menu_label(self) -> str:
        return "Rozmowa z Piesełem…" if self._persona_kind() == "piesel" else "Rozmowa z asystentką…"

    def _on_persona_changed(self, kind: str) -> None:
        action = getattr(self, "_chat_menu_action", None)
        if action is not None:
            action.setText(self._chat_menu_label())
        if getattr(self, "_chat", None) is not None:
            self._chat.set_persona(kind)

    def _chat_action(self, action: tuple) -> None:
        tabs = {"naleznosci": TAB_NALEZNOSCI, "sprzedaz": TAB_SPRZEDAZ, "magazyn": TAB_MAGAZYN, "zakupy": TAB_ZAKUPY,
                "klienci": TAB_KLIENCI, "oferty": TAB_OFERTY, "ogloszenia": TAB_OGLOSZENIA, "kalendarz": TAB_KALENDARZ,
                "prognoza": TAB_PROGNOZA, "wycena": TAB_WYCENA, "etykiety": TAB_ETYKIETY, "zdrowie": TAB_ZDROWIE,
                "pulpit": TAB_DASHBOARD, "produkcja": TAB_HISTORIA_PRODUKCJI, "receptury": TAB_RECEPTURY, "cennik": TAB_CENNIK,
                "zamowienia": TAB_ZAMOWIENIA, "zobowiazania": TAB_ZOBOWIAZANIA, "flota": TAB_FLOTA,
                "inwentaryzacja": TAB_INWENTARYZACJA, "korekty": TAB_KOREKTY, "rentownosc": TAB_RENTOWNOSC,
                "konta": TAB_TREASURY}
        if action[0] == "tab" and action[1] in tabs:
            self._go_to_tab(tabs[action[1]])
        elif action[0] == "record" and action[1] in tabs:
            self._goto_record(tabs[action[1]], action[2])
        elif action[0] == "cmd":
            self._chat_command(action[1], *action[2:])

    def _chat_command(self, cmd: str, *args) -> None:
        """Polecenia z rozmowy z asystentka - otwieraja te same okna co menu Dzialania."""
        if cmd == "remind":
            from mini_erp.calendar_service import CalendarService
            day, title = args[0], args[1]
            try:
                CalendarService().add_event(title, day)
            except Exception as exc:
                self._notifications.notify(kind="warning", title="Nie dodano przypomnienia", subtitle=str(exc))
                return
            self._notifications.notify(kind="info", title="Dodano do kalendarza", subtitle=f"{day}: {title}")
            self.refresh()
            return
        if cmd == "new_sale":
            from types import SimpleNamespace
            client_id = args[0] if args else None
            self.record_sale(SimpleNamespace(id=client_id) if client_id else None)
            return
        handlers = {"new_purchase": self.add_purchase, "new_client": self.add_client, "new_item": self.add_item,
                    "new_production": self.complete_order, "backup": self.open_backup, "restock": self.restock_orders}
        if cmd in handlers:
            handlers[cmd]()

    def _reset_hints(self) -> None:
        self._hint_banner.reset()
        self._hint_banner.show_for(self._raw_tab_name())

    def open_display_prefs(self) -> None:
        # Rozmiar tekstu i gestosc tabel (display_prefs.py): podglad na zywo, zapis w QSettings
        from .display_prefs import DisplayDialog
        DisplayDialog(lambda: self.apply_theme(self._current_theme), self).exec()

    def _build_health_tab(self) -> None:
        # Zdrowie bazy (health_tab.py): tylko odczyt; kontrole spojnosci danych z podpowiedzia, co poprawic
        from mini_erp.health_service import HealthService
        from ui_qt.health_tab import HealthTab
        targets = {"items": TAB_MAGAZYN, "prices": TAB_CENNIK, "clients": TAB_KLIENCI, "receivables": TAB_NALEZNOSCI,
                   "purchases": TAB_ZAKUPY, "orders": TAB_ZAMOWIENIA}
        self._health_service = HealthService()
        self._health_tab = HealthTab(self._health_service, on_open=lambda k: self._go_to_tab(targets[k]), on_notify=self._notify_ok)
        self.tabs.addTab(self._health_tab, TAB_ZDROWIE)

    def _build_forecast_tab(self) -> None:
        # Prognoza zapasu (forecast_tab.py): zuzycie z produkcji i sprzedazy -> "starczy na X dni" -> zamowienia u dostawcow
        from mini_erp.forecast_service import ForecastService
        from ui_qt.forecast_tab import ForecastTab
        self._forecast_tab = ForecastTab(ForecastService(), on_notify=self._notify_ok, on_orders_created=self.refresh)
        self.tabs.addTab(self._forecast_tab, TAB_PROGNOZA)

    def _build_calendar_tab(self) -> None:
        # Kalendarz terminow (calendar_tab.py): czyta naleznosci, zobowiazania, zamowienia, oferty + wlasne wydarzenia
        from mini_erp.calendar_service import CalendarService
        from ui_qt.calendar_tab import CalendarTab
        targets = {"receivables": TAB_NALEZNOSCI, "payables": TAB_ZOBOWIAZANIA, "orders": TAB_ZAMOWIENIA, "offers": TAB_OFERTY}
        self._calendar_service = CalendarService(self.receivables_service, self.payables_service,
                                                 self.customer_order_service, self._offers_tab._svc)
        self._calendar_tab = CalendarTab(self._calendar_service, on_open=lambda k: self._go_to_tab(targets[k]),
                                         on_notify=self._notify_ok)
        self.tabs.addTab(self._calendar_tab, TAB_KALENDARZ)

    def _build_offers_tab(self) -> None:
        # Oferty / wyceny (offers_tab.py): cennik -> PDF -> zamowienie klienta
        from mini_erp.offer_service import OfferService
        from ui_qt.offers_tab import OffersTab
        self._offers_tab = OffersTab(OfferService(), printer=self.stock_doc_printer, on_notify=self._notify_ok,
                                     on_order_created=self.refresh)
        self.tabs.addTab(self._offers_tab, TAB_OFERTY)

    def _build_listings_tab(self) -> None:
        # Generator ogloszen do serwisow sprzedazowych (listings_tab.py) - tylko czyta dane magazynu i cennika
        from mini_erp.listing_service import ListingService
        from ui_qt.listings_tab import ListingsTab
        self._listings_tab = ListingsTab(ListingService(), cost_getter=lambda item_id: self._component_cost(item_id),
                                         on_notify=self._notify_ok)
        self.tabs.addTab(self._listings_tab, TAB_OGLOSZENIA)

    def _build_receipts_tab(self) -> None:
        from ui_qt.receipts_tab import ReceiptsTab
        self._receipts_tab = ReceiptsTab(
            items_getter=lambda: self.service.list_items(),
            clients_getter=lambda: self.sales_service.list_clients(),
            on_stock_changed=self.refresh,
        )
        self.tabs.addTab(self._receipts_tab, TAB_PRZYJECIA)

    def _build_contacts_tab(self) -> None:
        # Ksiazka adresowa: osobny widget (contacts_tab.py) - szukanie lokalne i karta kontaktu
        self.contacts_view = ContactsView(on_edit=self.edit_contact, on_delete=self.delete_contact,
                                          on_notify=self._notify_ok)
        self.contacts_model = self.contacts_view.model
        self.contacts_table = self.contacts_view.table
        self._contact_search = self.contacts_view.search_edit
        self.tabs.addTab(self.contacts_view, TAB_KSIAZKA)

    def _build_dashboard_tab(self) -> None:
        from .dashboard_widget import DashboardWidget
        self._dashboard = DashboardWidget()
        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(8, 8, 8, 8)
        from .todo_panel import TodoPanel
        self._todo_panel = TodoPanel()
        lay.addWidget(self._todo_panel)
        lay.addWidget(self._dashboard, 1)
        self.tabs.addTab(container, TAB_DASHBOARD)

    def _build_fleet_tab(self) -> None:
        from .fleet_tab import FleetTab
        self._fleet_tab = FleetTab()
        self.tabs.addTab(self._fleet_tab, TAB_FLOTA)

    # ------------------------------------------------------------------
    # Kontekstowy pasek akcji
    # ------------------------------------------------------------------

    _TAB_ACTIONS: dict[str, list[tuple]] = {
        TAB_MAGAZYN:            [("Dodaj pozycję",        "add_item",        True,  False),
                                 ("Zamów",                "order_selected_item", False, False),
                                 ("Zamów braki…",         "restock_orders",  False, False),
                                 ("Usuń zaznaczone",      "delete_selected", False, True)],
        TAB_KLIENCI:            [("Dodaj klienta",        "add_client",      True,  False),
                                 ("Usuń zaznaczone",      "delete_selected", False, True)],
        TAB_SPRZEDAZ:           [("Nowa sprzedaż",        "record_sale",     True,  False),
                                 ("Zwrot / korekta…",     "credit_note_for_selected_invoice", False, False),
                                 ("WZ…",                  "print_wz_for_selected_invoice", False, False),
                                 ("Usuń zaznaczone",      "delete_selected", False, True)],
        TAB_ZAMOWIENIA_DOSTAWCOM: [("Zamów braki…",       "restock_orders",   True,  False),
                                 ("Usuń zaznaczone",      "delete_selected_supplier_order", False, True)],
        TAB_KOREKTY:            [("Nowy zwrot / korekta", "new_credit_note", True,  False),
                                 ("Usuń zaznaczone",      "delete_selected_credit_note", False, True)],
        TAB_MAGAZYNY:           [("Przesuń (MM)…",        "new_stock_move", True,  False),
                                 ("Rozchód (RW)…",        "new_stock_issue", False, False),
                                 ("+ Nowy magazyn",       "new_warehouse", False, False),
                                 ("Usuń magazyn…",        "delete_warehouse", False, True)],
        TAB_DOKUMENTY_MAG:      [("Nowe MM",              "new_stock_move", True,  False),
                                 ("Nowy RW",              "new_stock_issue", False, False),
                                 ("Drukuj…",              "print_selected_stock_document", False, False),
                                 ("Usuń zaznaczony",      "delete_selected_stock_document", False, True)],
        TAB_INWENTARYZACJA:     [("Nowa inwentaryzacja",  "new_stock_count", True,  False),
                                 ("Arkusz spisu…",        "print_stock_count_sheet", False, False),
                                 ("Protokół…",            "print_stock_count_report", False, False),
                                 ("Usuń zaznaczone",      "delete_selected_stock_count", False, True)],
        TAB_ZOBOWIAZANIA:       [("Dodaj płatność",       "pay_selected_purchase", True, False)],
        TAB_ZAMOWIENIA:         [("Nowe zamówienie",      "new_customer_order", True, False),
                                 ("Usuń zaznaczone",      "delete_selected_customer_order", False, True)],
        TAB_NALEZNOSCI:         [("Dodaj wpłatę",         "pay_selected_invoice", True, False),
                                 ("Przypomnij o płatności…", "payment_reminder", False, False)],
        TAB_ZAKUPY:             [("Nowy zakup",           "add_purchase",    True,  False),
                                 ("Usuń zaznaczone",      "delete_selected", False, True)],
        TAB_RECEPTURY:          [("Dodaj składnik",       "add_recipe_line", True,  False),
                                 ("Usuń zaznaczone",      "delete_selected", False, True)],
        TAB_HISTORIA_PRODUKCJI: [("Utwórz produkcję",    "complete_order",  True,  False),
                                 ("Produkcja zbiorcza…",  "complete_batch",  False, False),
                                 ("Usuń zaznaczone",      "delete_selected", False, True)],
        TAB_KSIAZKA:            [("Nowy kontakt",         "add_contact",     True,  False),
                                 ("Edytuj",               "edit_contact",    False, False),
                                 ("Usuń",                 "delete_contact",  False, True)],
        TAB_CENNIK:             [("Dodaj / edytuj cene", "add_price",    True,  False),
                                 ("Usun cene",           "delete_price", False, True)],
        TAB_LOGISTYKA:          [],
        TAB_OGLOSZENIA:         [],
        TAB_OFERTY:             [],
        TAB_KALENDARZ:          [],
        TAB_PROGNOZA:           [],
        TAB_WYCENA:             [],
        TAB_ETYKIETY:           [],
        TAB_ZDROWIE:            [],
        TAB_PRZYJECIA:          [],
        TAB_DASHBOARD:          [],
        TAB_FLOTA:              [],
    }

    def _rebuild_action_bar(self, tab_name: str) -> None:
        # Usun emoji prefix jesli obecny (np. "📦 Magazyn" -> "Magazyn")
        parts = tab_name.split(" ", 1)
        clean = parts[1] if len(parts) == 2 and not parts[0].isascii() else tab_name

        while self._action_bar.count():
            item = self._action_bar.takeAt(0)
            if item.widget():
                item.widget().hide()          # od razu znika (deleteLater dopiero w petli zdarzen)
                item.widget().deleteLater()

        # Akcje "niebezpieczne" (usuwanie) chowamy do menu "⋯" - zostaje
        # czytelny pasek z jednym glownym przyciskiem. Usuwanie nadal dziala
        # tez z klawisza Delete i z menu prawego przycisku w tabeli.
        more_actions = []
        for text, method, primary, danger in self._TAB_ACTIONS.get(clean, []):
            if danger:
                more_actions.append((text, method))
                continue
            btn = QPushButton(("+  " if primary else "") + text)
            btn.setSizePolicy(QSizePolicy.Fixed, QSizePolicy.Fixed)
            if primary:
                btn.setObjectName("primary")
            btn.clicked.connect(getattr(self, method))
            self._action_bar.addWidget(btn)
            btn.ensurePolished()      # rozmiar liczony po zastosowaniu stylu (pogrubienie/padding)
            btn.setFixedWidth(max(btn.sizeHint().width(),
                                  btn.fontMetrics().horizontalAdvance(btn.text()) + 44))

        if more_actions:
            more = QToolButton()
            more.setText("⋯")
            more.setToolTip("Więcej")
            more.setPopupMode(QToolButton.InstantPopup)
            menu = QMenu(more)
            for text, method in more_actions:
                act = menu.addAction("🗑  " + text)
                act.triggered.connect(getattr(self, method))
            more.setMenu(menu)
            self._action_bar.addWidget(more)

        self._action_bar_widget.setVisible(self._action_bar.count() > 0)

    # ------------------------------------------------------------------
    # Stat karty
    # ------------------------------------------------------------------

    def _stat_card(self, layout: QHBoxLayout, title: str) -> None:
        card = QFrame()
        card.setFixedHeight(76)
        card_lay = QVBoxLayout(card)
        card_lay.setContentsMargins(10, 6, 10, 6)
        card_lay.setSpacing(1)
        tl = QLabel(title)
        vl = QLabel("0")
        trend_l = QLabel("")   # trend: "▲ 12,3%" lub ""
        trend_l.setStyleSheet("font-size:10px;background:transparent;")
        card_lay.addWidget(tl)
        card_lay.addWidget(vl)
        card_lay.addWidget(trend_l)
        layout.addWidget(card)
        self._stat_cards.append((card, tl, vl, trend_l))

    # ------------------------------------------------------------------
    # Motywy
    # ------------------------------------------------------------------

    def apply_theme(self, theme: Theme) -> None:
        # Buforuje motyw i ustawia po 180ms - eliminuje zamulanie
        # przy szybkich zmianach kolorow w panelu motywow.
        self._pending_theme = theme
        self._theme_timer.start()

    def _apply_theme_now(self) -> None:
        theme = self._pending_theme
        if theme is None:
            return
        self._current_theme = theme
        app = QApplication.instance()
        if app:
            from .display_prefs import transform
            app.setPalette(build_palette(theme))
            app.setStyleSheet(transform(build_stylesheet(theme)))
            from . import display_prefs
            display_prefs.install(app)
            display_prefs.refresh_all(app)
        self._restyle_stat_cards()
        self._game_nav.set_accent(theme.accent)
        if hasattr(self, "_dashboard"):
            self._dashboard.apply_theme(theme)
        if hasattr(self, "_quest_tab"):
            self._quest_tab.apply_theme(theme)
        if hasattr(self, "_treasury_tab"):
            self._treasury_tab.apply_theme(theme)
        if hasattr(self, "_portfolio_tab"):
            self._portfolio_tab.apply_theme(theme)

    def _restyle_stat_cards(self) -> None:
        palette = self._current_theme.stat_palette or [self._current_theme.accent]
        for i, card_tuple in enumerate(self._stat_cards):
            card, tl, vl = card_tuple[0], card_tuple[1], card_tuple[2]
            trend_l = card_tuple[3] if len(card_tuple) > 3 else None
            css = kpi_card_styles(self._current_theme, palette[i % len(palette)], "statCard")
            card.setObjectName("statCard")
            card.setStyleSheet(css["card"])
            tl.setStyleSheet(css["title"].replace("font-size: 12px", "font-size: 10px"))
            vl.setStyleSheet(css["value"].replace("font-size: 24px", "font-size: 18px"))
            if trend_l:
                trend_l.setStyleSheet(css["detail"].replace("font-size: 11px", "font-size: 10px"))

    # ------------------------------------------------------------------
    # Pomocnicze
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # Filtr roku KPI
    # ------------------------------------------------------------------

    def _populate_year_combo(self) -> None:
        self._year_combo.blockSignals(True)
        self._year_combo.clear()
        self._year_combo.addItem("Wszystkie lata", None)
        with connect() as conn:
            ys = [r[0] for r in conn.execute(
                "SELECT DISTINCT strftime('%Y',created_at) FROM sales ORDER BY 1 DESC"
            ).fetchall()]
            yp = [r[0] for r in conn.execute(
                "SELECT DISTINCT strftime('%Y',created_at) FROM purchases ORDER BY 1 DESC"
            ).fetchall()]
        for y in sorted(set(ys + yp), reverse=True):
            self._year_combo.addItem(y, int(y))
        for i in range(self._year_combo.count()):
            if self._year_combo.itemData(i) == self._selected_year:
                self._year_combo.setCurrentIndex(i)
                break
        self._year_combo.blockSignals(False)

    def _on_year_changed(self, _index: int) -> None:
        self._selected_year = self._year_combo.currentData()
        self._refresh_kpi()

    def _refresh_kpi(self) -> None:
        year = self._selected_year
        cond = f"strftime('%Y',created_at)='{year}'" if year else "1=1"
        items   = self.service.list_items()
        orders  = self.service.list_orders()
        clients = self.sales_service.list_clients()
        with connect() as conn:
            revenue = float(conn.execute(
                f"SELECT COALESCE(SUM(total),0) FROM sales_net WHERE {cond}"
            ).fetchone()[0])
            costs = float(conn.execute(
                f"SELECT COALESCE(SUM(total),0) FROM purchases WHERE {cond}"
            ).fetchone()[0])
        profit = revenue - costs

        self.materials_value.setText(str(sum(1 for i in items if i.item_type == "material")))
        self.products_value.setText( str(sum(1 for i in items if i.item_type == "produkt")))
        self.orders_value.setText(   str(len(orders)))
        self.clients_value.setText(  str(len(clients)))
        self.revenue_value.setText(  f"{fmt_currency(revenue)}")
        self.profit_value.setText(   f"{fmt_currency(profit)}")

        KPI_TITLES = ["Materialy","Produkty","Zlecenia","Klienci","Przychod","Wynik"]

        # Trend: poprzedni rok lub poprzednie 365 dni
        if year:
            prev_cond = f"strftime('%Y',created_at)='{year-1}'"
        else:
            prev_cond = "created_at < date('now','-365 days') AND created_at >= date('now','-730 days')"
        with connect() as conn:
            prev_rev = float(conn.execute(
                f"SELECT COALESCE(SUM(total),0) FROM sales_net WHERE {prev_cond}"
            ).fetchone()[0])
            prev_cost = float(conn.execute(
                f"SELECT COALESCE(SUM(total),0) FROM purchases WHERE {prev_cond}"
            ).fetchone()[0])
        prev_profit = prev_rev - prev_cost

        for i, card_tuple in enumerate(self._stat_cards):
            tl = card_tuple[1]
            trend_l = card_tuple[3] if len(card_tuple) > 3 else None
            base = KPI_TITLES[i]
            tl.setText(f"{base} ({year})" if year and i >= 4 else base)
            if trend_l and i == 4:
                txt, col = trend_text(revenue, prev_rev)
                trend_l.setText(txt)
                if col: trend_l.setStyleSheet(f"color:{col};font-size:10px;background:transparent;")
            elif trend_l and i == 5:
                txt, col = trend_text(profit, prev_profit)
                trend_l.setText(txt)
                if col: trend_l.setStyleSheet(f"color:{col};font-size:10px;background:transparent;")
            elif trend_l:
                trend_l.setText("")

    # ------------------------------------------------------------------
    # Skróty klawiszowe
    # ------------------------------------------------------------------

    def _build_shortcuts(self) -> None:
        def sc(key, slot):
            QShortcut(QKeySequence(key), self).activated.connect(slot)
        # Ctrl+N/K/M/Z/P/B/R zyja teraz jako QAction.setShortcut() w menu
        # (patrz _build_ui/_act) - dzieki temu sa widoczne w menu, a nie tylko
        # dzialaja "w ciemno". Zostaje tu tylko to, co nie ma odpowiednika w menu.
        sc("F5",     self.refresh)

    # ------------------------------------------------------------------
    # Pasek stanu — zamiast popupów dla sukcesów
    # ------------------------------------------------------------------

    def _status(self, msg: str, ms: int = 4000) -> None:
        self._last_status = msg
        self._status_bar.showMessage(msg, ms)

    # ------------------------------------------------------------------
    # Cofnij po usunięciu
    # ------------------------------------------------------------------

    _UNDOABLE = ("delete_selected", "delete_contact", "delete_selected_supplier_order", "delete_supplier_order",
                 "delete_purchase_payment", "delete_credit_note", "delete_selected_credit_note",
                 "delete_customer_order", "delete_selected_customer_order", "delete_payment", "delete_price",
                 "delete_stock_count", "delete_selected_stock_count", "delete_warehouse",
                 "delete_stock_document", "delete_selected_stock_document")

    def _install_undo_wrappers(self) -> None:
        for name in self._UNDOABLE:
            original = getattr(self, name, None)
            if original is not None:
                setattr(self, name, self._make_undoable(original))

    def _make_undoable(self, original):
        def wrapper(*args, **kwargs):
            if self._undo_depth > 0:               # zagniezdzone wywolanie (delete_selected_x -> delete_x)
                return original(*args, **kwargs)
            self._undo_depth += 1
            self._last_status = ""
            before = current_signature()
            try:
                snapshot = self._undo.take()
            except Exception:                      # brak mozliwosci migawki nie moze blokowac usuwania
                snapshot = None
            try:
                result = original(*args, **kwargs)
            finally:
                self._undo_depth -= 1
            if snapshot is not None:
                if current_signature() != before:
                    self._undo.commit(snapshot)
                    text = self._last_status if self._last_status.lower().startswith("usuni") else "Usunięto rekord"
                    self._undo_toast.show_undo(text, self.undo_last_delete)
                else:
                    self._undo.abandon(snapshot)
            return result
        return wrapper

    def undo_last_delete(self) -> None:
        self._undo_toast.dismiss()
        if not self._undo.can_restore():
            self._notify_error("Dane zmieniły się od czasu usunięcia, więc cofnięcie nie jest już bezpieczne.",
                               title="Nie można cofnąć")
            return
        try:
            self._undo.restore()
        except Exception as exc:
            self._notify_error(str(exc), title="Cofnięcie nie powiodło się")
            return
        self.refresh()
        self._status("Przywrócono usunięte dane.")
        self._notify_ok("Przywrócono usunięte dane")

    def _notify_ok(self, title: str, subtitle: str = "") -> None:
        """Toast sukcesu - uzywany obok (nie zamiast) paska statusu przy
        udanych akcjach: dodaniu, zapisie, produkcji, sprzedazy itd."""
        self._notifications.notify(kind="success", title=title, subtitle=subtitle)

    def _notify_error(self, message: str, title: str = "Błąd") -> None:
        """Toast bledu - zastepuje modalny QMessageBox.warning tam, gdzie
        blad nie wymaga decyzji uzytkownika, tylko informacji co poszlo nie tak."""
        self._notifications.notify(kind="error", title=title, subtitle=message)

    # ------------------------------------------------------------------
    # Geometria okna
    # ------------------------------------------------------------------

    def _restore_geometry(self) -> None:
        s = QSettings("PIESEL", "MainWindow")
        geom = s.value("geometry")
        if geom:
            self.restoreGeometry(geom)

    def closeEvent(self, event) -> None:
        QSettings("PIESEL", "MainWindow").setValue("geometry", self.saveGeometry())
        super().closeEvent(event)

    # ------------------------------------------------------------------
    # Pomocnicze
    # ------------------------------------------------------------------

    def _raw_tab_name(self) -> str:
        text = self.tabs.tabText(self.tabs.currentIndex())
        # Usun prefix emoji (np. "📦 Magazyn" -> "Magazyn")
        parts = text.split(" ", 1)
        return parts[1] if len(parts) == 2 else text

    # ------------------------------------------------------------------
    # Asystentka (assistant.py)
    # ------------------------------------------------------------------

    def _setup_assistant(self) -> None:
        from .assistant import AssistantWidget
        self.assistant = AssistantWidget(self, on_open_todo=self._assistant_briefing,
                                         on_card_questions=self._assistant_card_questions,
                                         on_edit_texts=self.open_assistant_editor,
                                         on_ask=self.open_assistant_chat)
        self.assistant.content.merge_missing_defaults(self._ASSISTANT_TIPS)
        self.assistant.on_persona_changed(self._on_persona_changed)
        self._assistant_action.setChecked(self.assistant.is_enabled())
        hour = datetime.now().hour
        greet_kind = "event:greeting_morning" if hour < 11 else "event:greeting_day" if hour < 18 else "event:greeting_evening"
        QTimer.singleShot(1500, lambda: self.assistant.event(greet_kind, "happy"))
        QTimer.singleShot(1500 + 6000, self.assistant.hide_greeting)     # powitanie nie wisi 14 s nad trescia
        QTimer.singleShot(12000, self._assistant_backup_check)
        QTimer.singleShot(7000, lambda: self.assistant.whats_new(
            "2026-11-rozszerzenia", "Nowości: kliknij mnie → „Wygląd” (własne postacie), „Zapytaj…” "
            "i tryb skupienia (Ctrl+Alt+F)."))
        self._assistant_tip_timer = QTimer(self, singleShot=True, timeout=self._assistant_tab_tip)
        # reakcje na to, co użytkownik właśnie zrobił (zdarzenia z quest_events)
        try:
            from mini_erp.quest_service import quest_events
            self._sale_react = QTimer(self, singleShot=True, interval=700, timeout=lambda: self.assistant.event(
                "event:sale", "happy", lambda: self.show_filtered("unpaid")))
            self._prod_react = QTimer(self, singleShot=True, interval=700, timeout=lambda: self.assistant.event(
                "event:production", "happy", lambda: self._go_to_tab(TAB_HISTORIA_PRODUKCJI)))
            quest_events.sale_completed.connect(lambda *_: (self.assistant.count("sale"), self._sale_react.start()))
            quest_events.production_completed.connect(lambda *_: (self.assistant.count("production"), self._prod_react.start()))
        except Exception:
            _log.warning("Zignorowany blad", exc_info=True)

    _ASSISTANT_TIPS = {
        TAB_SPRZEDAZ:        "Chipy nad listą filtrują jednym kliknięciem, a prawy przycisk na fakturze pozwala „przejść do klienta”.",
        TAB_MAGAZYN:         "Filtr „Do uzupełnienia” pokazuje braki. Ctrl+Shift+E zapisuje bieżący widok do CSV.",
        TAB_MAGAZYNY:        "Zakładki u góry przełączają magazyny. MM przesuwa towar między nimi, RW go rozchoduje.",
        TAB_DOKUMENTY_MAG:   "WZ powstaje sam z faktury, a MM i RW wystawisz przyciskami u góry. „Drukuj…” robi wydruk.",
        TAB_INWENTARYZACJA:  "Przed zatwierdzeniem spisu zobaczysz podsumowanie: nadwyżki, niedobory i największe różnice.",
        TAB_RECEPTURY:       "Składnikiem receptury może być półprodukt — zlecenie samo rozpisze produkcję niższego poziomu.",
        TAB_HISTORIA_PRODUKCJI: "Ctrl+Alt+P otwiera produkcję zbiorczą: kilka produktów z kilku materiałów naraz.",
        TAB_NALEZNOSCI:      "„Dodaj wpłatę” rozlicza fakturę, a w oknach Ctrl+Enter zatwierdza bez sięgania po mysz.",
        TAB_KLIENCI:         "Prawy przycisk w tabeli otwiera „Przejdź do…”, a Ctrl+Shift+P — paletę poleceń z wyszukiwaniem wszystkiego.",
        TAB_ZAKUPY:          "Skrót Ctrl+Shift+N dodaje nowy zakup. Ctrl+Z cofa ostatnie usunięcie.",
        TAB_ZAMOWIENIA:      "Zamówienie klienta przechodzi przyciskami: „Potwierdź”, potem „Realizuj → faktura…”. Pomyłkę cofnie „Przywróć”.",
        TAB_ZAMOWIENIA_DOSTAWCOM: "Gdy towar dotrze, kliknij „Przyjmij dostawę…” przy zamówieniu — nie wpisuj go drugi raz ręcznie.",
        TAB_KOREKTY:         "Tu wystawisz korektę do istniejącej faktury, np. przy zwrocie towaru albo obniżce ceny.",
        TAB_ZOBOWIAZANIA:    "To faktury, które Ty masz zapłacić. Gdy miną terminy, trafią do „Co dziś do zrobienia”.",
        TAB_RENTOWNOSC:      "Sprawdź, co naprawdę zarabia, a co tylko się kręci. Pole „Szukaj…” zawęża listę do jednego produktu.",
        TAB_CENNIK:          "Cennik zbiera ceny produktów. Szukaj po produkcie albo kliencie, żeby szybko sprawdzić, ile komu policzyłeś.",
        TAB_LOGISTYKA:       "Drobne materiały eksploatacyjne (BHP, opakowania) grupuj w kategorie, a „Eksport do CSV…” wyśle listę do zamówienia.",
        TAB_ZDROWIE:         "Kontrole spójności danych: ujemne stany, nadpłaty, duplikaty, brakujące ceny. Dwukrotne kliknięcie otwiera moduł, w którym to poprawisz.",
        TAB_ETYKIETY:        "Ustaw w kolumnie „Etykiet” ilość naklejek, wybierz układ (arkusz A4 lub rolka) i kliknij „Podgląd i druk…”. Kod kreskowy czyta każdy skaner.",
        TAB_WYCENA:          "Wybierz produkt, wpisz stawkę robocizny i czas pracy — zobaczysz koszt oraz cenę minimalną i docelową (też po prowizji Allegro/OLX).",
        TAB_PROGNOZA:        "Zobacz, na ile dni starczy każdej pozycji. „Zaznacz pilne” i „Zamów zaznaczone…” tworzą zamówienia u dostawców z sugerowaną ilością.",
        TAB_KALENDARZ:       "Kropki pod dniami to terminy: płatności, zamówienia i oferty liczą się same, a OC, przeglądy czy urlopy dodasz przyciskiem „Dodaj wydarzenie” (także cyklicznie).",
        TAB_OFERTY:          "Wybierz klienta i produkty — ceny wezmę z cennika. „Drukuj / PDF…” da gotową ofertę, a „Zamień na zamówienie” zrobi z niej zamówienie klienta.",
        TAB_OGLOSZENIA:      "Zaznacz pozycje i kliknij „Generuj ogłoszenia” — dostaniesz tytuł, opis, cenę i sugerowaną paczkę. W „Gdzie wystawione…” odhaczysz serwisy.",
        TAB_PRZYJECIA:       "Przyjęcia PZ numerują się same (PZ/rok/numer). Znajdziesz je po numerze albo nazwie dostawcy.",
        TAB_KSIAZKA:         "Książka adresowa pozwala od razu napisać e-mail albo skopiować telefon. Szukaj po imieniu, firmie lub numerze.",
        TAB_FLOTA:           "Wpisuj przeglądy i wymiany oleju, a ja przypomnę, gdy któryś pojazd będzie ich potrzebował.",
        TAB_DASHBOARD:       "To Twój pulpit. W „Co dziś do zrobienia” kliknięcie pozycji otwiera listę już z odpowiednim filtrem.",
        TAB_QUESTY:          "Sprzedaż i produkcja popychają Twoje zadania do przodu. Zajrzyj, co jest jeszcze do odhaczenia.",
        TAB_TREASURY:        "Podsumowanie finansów firmy w jednym miejscu — zajrzyj tu przed ważną decyzją o zakupach.",
        TAB_PORTFEL:         "Podsumowanie portfela w jednym miejscu. Jeśli czegoś brakuje, odśwież widok i zajrzyj tu ponownie.",
    }

    _TODO_ADVICE = {
        "💸": "Zadzwoń do najstarszych dłużników albo wyślij im przypomnienie o płatności.",
        "🩺": "Otwórz „Zdrowie bazy”, zrób kopię zapasową i popraw błędy od góry listy — najczęściej to ujemny stan lub nadpłata.",
        "📅": "Przypomnij klientom o zbliżających się terminach, zanim staną się zaległością.",
        "🧾": "Zapłać najpierw najstarsze faktury, żeby zaległości nie rosły.",
        "📦": "Uzupełnij zapasy albo zrób produkcję — braki prędzej czy później zatrzymają sprzedaż.",
        "🚚": "Odezwij się do klienta i ustal nowy termin albo zrealizuj zamówienie.",
        "✉️": "Otwórz „Przypomnij o płatności…” w Należnościach: dostaniesz gotowy mail i SMS, a program zapamięta, że klient już dostał przypomnienie.",
        "📉": "Pozycjom z listy zapas skończy się szybciej, niż dojdzie dostawa. Otwórz Prognozę i kliknij „Zaznacz pilne”, potem „Zamów…”.",
        "🗓️": "Zajrzyj do Kalendarza — masz własne wydarzenie na dziś albo przeterminowane. Odhacz „Zrobione”, gdy załatwisz.",
        "📄": "Zapytaj klienta, czy oferta nadal aktualna — po terminie trzeba ją odnowić (Duplikuj) albo zamknąć.",
        "📣": "Zdejmij ogłoszenia towaru, którego już nie masz — inaczej sprzedasz coś, czego nie ma na półce.",
        "🛍️": "Wygeneruj ogłoszenia dla towaru ze stanem — leży, a mógłby się już sprzedawać.",
        "🔧": "Umów przegląd, zanim pojazd stanie w najgorszym momencie.",
    }

    def _assistant_briefing(self) -> None:
        """Klik w „Co dziś do zrobienia”: asystentka mówi, od czego zacząć, a klik w dymek pozwala wybrać sprawę."""
        items = list(getattr(self, "_todo_items", []) or [])
        if not items:
            self.assistant.say("Na dziś czysto! ✨ Nic nie pali się ani nie spóźnia. Może czas na porządki w magazynie albo kopię zapasową?",
                               "happy", lambda: self._go_to_tab(TAB_DASHBOARD), seconds=12)
            return
        icon, title, detail, action = items[0]
        lines = [f"Na dziś masz {len(items)} " + ("sprawę" if len(items) == 1 else "spraw" if len(items) > 4 else "sprawy") + ":"]
        lines += [f"{ic} {t} — {d}" for ic, t, d, _ in items[:4]]
        if len(items) > 4:
            lines.append(f"…i jeszcze {len(items) - 4}.")
        lines.append(f"\nZacznij od: {title.lower()}. {self._TODO_ADVICE.get(icon, '')}")
        if len(items) > 1:
            lines.append("Kliknij mnie, a wybierzesz sprawę.")
            handler = lambda: self.assistant.show_choices(
                [(f"{ic} {t}", a) for ic, t, _, a in items] + [("📊 Otwórz pulpit", lambda: self._go_to_tab(TAB_DASHBOARD))],
                "📋 Co dziś do zrobienia")
        else:
            lines.append("Kliknij mnie, a pokażę listę.")
            handler = action
        self.assistant.say("\n".join(lines), "worry", handler, seconds=30)

    def _assistant_insight_questions(self, tab: str) -> list:
        """Pytania z konkretnymi odpowiedziami dla wybranych kart (dane z usług, nie z tabeli)."""
        from . import assistant_insights as ai

        def open_record(target_tab, number):
            return (lambda: self._goto_record(target_tab, number)) if number else None

        def ask(fn, target_tab):
            def run():
                try:
                    text, number = fn()
                except Exception:
                    _log.warning("Asystentka: nie udalo sie pobrac danych", exc_info=True)
                    return "Nie udało się teraz pobrać tych danych.", None
                return text, open_record(target_tab, number)
            return run

        rec, pay = self.receivables_service, self.payables_service
        if tab in (TAB_SPRZEDAZ, TAB_NALEZNOSCI):
            return [("🕰 Najstarsza zaległość", ask(lambda: ai.oldest_overdue(rec, fmt_currency), TAB_NALEZNOSCI)),
                    ("🏦 Kto najwięcej wisi?", ask(lambda: ai.top_debtors(rec, fmt_currency), TAB_NALEZNOSCI)),
                    ("📅 Co wpłynie w 7 dni?", ask(lambda: ai.due_soon(rec, fmt_currency), TAB_NALEZNOSCI))]
        if tab == TAB_ZOBOWIAZANIA:
            return [("🕰 Najstarsza zaległość", ask(lambda: ai.oldest_overdue(pay, fmt_currency, "Dostawca"), TAB_ZOBOWIAZANIA)),
                    ("🏦 Komu najwięcej jestem winien?", ask(lambda: ai.top_debtors(pay, fmt_currency, "Najwięcej jesteś winien"), TAB_ZOBOWIAZANIA)),
                    ("📅 Co mam zapłacić w 7 dni?", ask(lambda: ai.due_soon(pay, fmt_currency), TAB_ZOBOWIAZANIA))]
        if tab == TAB_ZAMOWIENIA:
            return [("🕰 Które zamówienie jest najbardziej spóźnione?",
                     ask(lambda: ai.oldest_late_order(self.customer_order_service), TAB_ZAMOWIENIA))]
        if tab == TAB_MAGAZYN:
            return [("📉 Czego brakuje najbardziej?", ask(lambda: ai.lowest_stock(find_low_stock_items()), TAB_MAGAZYN))]
        return []

    def _assistant_card_questions(self) -> list:
        """Pytania, które można zadać asystentce o bieżącej karcie (prawy klik)."""
        from . import assistant_cards as ac
        tab = self._raw_tab_name()
        qs: list = []
        pilne = {TAB_MAGAZYN: ("📦",), TAB_SPRZEDAZ: ("💸", "📅"), TAB_NALEZNOSCI: ("💸", "📅", "✉️"),
                 TAB_ZOBOWIAZANIA: ("🧾",), TAB_ZAMOWIENIA: ("🚚",), TAB_FLOTA: ("🔧",), TAB_OGLOSZENIA: ("📣", "🛍️"), TAB_OFERTY: ("📄",), TAB_KALENDARZ: ("🗓️",), TAB_PROGNOZA: ("📉",), TAB_ZDROWIE: ("🩺",)}
        if tab in pilne:
            mine = [it for it in getattr(self, "_todo_items", []) or [] if it[0] in pilne[tab]]
            for ic, title, detail, action in mine:
                qs.append((f"{ic} {title}?", lambda t=title, d=detail, i=ic, a=action:
                           (f"{t} — {d}.\n{self._TODO_ADVICE.get(i, '')}", a)))
            if not mine:
                qs.append(("✅ Czy coś tu jest pilne?", lambda: ("Nic pilnego w tej karcie. 👍", None)))
        qs += self._assistant_insight_questions(tab)
        table = ac.visible_table(self.tabs.currentWidget())
        if table is not None:
            qs += [("🔢 Ile jest pozycji?", lambda: ac.count_answer(table)),
                   ("➕ Podsumuj widok", lambda: ac.sums_answer(table, fmt_currency)),
                   ("🏆 Największe pozycje", lambda: ac.top_answer(table, fmt_currency)),
                   ("👆 Powiedz o zaznaczonym", lambda: ac.selected_answer(table))]
        entry = self.assistant.content.for_kind(f"tab:{tab}")
        qs.append(("💡 Do czego służy ta karta?",
                   lambda: ((entry["text"] if entry else self._ASSISTANT_TIPS.get(tab, "Ta karta nie ma jeszcze mojej wskazówki.")), None)))
        return qs

    def _assistant_tab_tip(self) -> None:
        tab = self._raw_tab_name()
        if not self._assistant_context_tip(tab):
            self.assistant.tab_tip(tab)

    def _assistant_context_tip(self, tab: str) -> bool:
        """Po wejściu do zakładki asystentka mówi o aktualnych danych (nie ogólnikami), z kliknięciem do listy."""
        try:
            def names(rows, key, n=3):
                return ", ".join(str(key(r)) for r in rows[:n]) + ("…" if len(rows) > n else "")
            if tab == TAB_MAGAZYN:
                low = find_low_stock_items()
                if low:
                    return self.assistant.contextual("low", f"Poniżej minimum: {len(low)} poz.\n{names(low, lambda r: r['name'])}",
                                                     "worry", lambda: self.show_filtered("low"))
            elif tab in (TAB_SPRZEDAZ, TAB_NALEZNOSCI):
                late = self.receivables_service.overdue_invoices()
                if late:
                    return self.assistant.contextual(
                        "overdue", f"Po terminie: {len(late)} faktur, razem {fmt_currency(sum(i.balance for i in late))}.",
                        "worry", lambda: self.show_filtered("overdue"))
            elif tab == TAB_ZOBOWIAZANIA:
                due = self.payables_service.overdue_invoices()
                if due:
                    return self.assistant.contextual(
                        "payables", f"Do zapłaty po terminie: {len(due)}, razem {fmt_currency(sum(i.balance for i in due))}.",
                        "worry", lambda: self.show_filtered("payables"))
            elif tab == TAB_ZAMOWIENIA:
                late = [o for o in self.customer_order_service.list_orders() if o.is_overdue]
                if late:
                    return self.assistant.contextual("orders", f"Po terminie realizacji: {len(late)}\n{names(late, lambda o: o.number)}",
                                                     "worry", lambda: self.show_filtered("orders"))
            elif tab == TAB_FLOTA:
                service = find_vehicles_due_service()
                if service:
                    return self.assistant.contextual("fleet", f"Do przeglądu: {names(service, lambda r: r['name'])}",
                                                     "worry", lambda: self.show_filtered("fleet"))
        except Exception:
            _log.warning("Zignorowany blad", exc_info=True)
        return False

    def open_assistant_editor(self) -> None:
        from .assistant_editor import AssistantEditor
        dlg = AssistantEditor(self.assistant.content, self.assistant, self._ASSISTANT_TIPS, self)
        if dlg.exec() == QDialog.Accepted:
            self.assistant.restart_ambient()
            self.assistant.say("Zapisane! Od teraz mówię po Twojemu. ✍", "happy", seconds=6)

    def _assistant_backup_check(self) -> None:
        """Przypomina o kopii zapasowej, gdy najnowsza ma więcej niż 7 dni (albo jej brak)."""
        try:
            from pathlib import Path
            import time as _time
            newest = 0.0
            for b in self._backup_svc.list_backups():
                newest = max(newest, Path(getattr(b, "path", b)).stat().st_mtime)
        except Exception:
            return
        if not newest or _time.time() - newest > 7 * 86400:
            self.assistant.event("event:backup", "worry", self.open_backup, polite=True)

    def _toggle_assistant(self, checked: bool = True) -> None:
        self.assistant.set_enabled(checked)
        self._assistant_action.setChecked(self.assistant.is_enabled())
        if checked:
            self.assistant.say("Jestem z powrotem! Będę się odzywać tylko w ważnych sprawach.", "happy", seconds=7)

    def _assistant_hint(self, items) -> None:
        """Asystentka zgłasza najważniejszą sprawę z panelu „Co dziś do zrobienia” (z limitem odzywek)."""
        if not items or not hasattr(self, "assistant"):
            return
        icon, title, detail, action = items[0]
        self.assistant.suggest(title, f"{title}" + (f"\n{detail}" if detail else ""), "worry", action)

    def _install_lazy_views(self) -> None:
        """Wydajność: ciężkie listy (należności, zobowiązania, klienci, zakupy) odświeżamy dopiero,
        gdy zakładka jest otwarta. Dane czekają w `_lazy_pending` i trafiają do widoku przy wejściu
        na zakładkę albo przy pierwszym odczycie zaznaczenia (selected_*)."""
        self._lazy_pending: dict = {}

        def flush(view) -> None:
            pending = self._lazy_pending.pop(id(view), None)
            if pending is not None:
                pending[0](*pending[1], **pending[2])

        for view in (self.receivables_view, self.payables_view, self.clients_view, self.purchases_view):
            original = view.set_data

            def lazy_set_data(*args, _view=view, _orig=original, **kwargs):
                if self.tabs.currentWidget() is _view:
                    self._lazy_pending.pop(id(_view), None)
                    _orig(*args, **kwargs)
                else:
                    self._lazy_pending[id(_view)] = (_orig, args, kwargs)

            view.set_data = lazy_set_data
            for name in ("selected_invoice", "selected_client", "selected_purchase"):
                getter = getattr(view, name, None)
                if getter is not None:
                    setattr(view, name, lambda *a, _v=view, _g=getter, **k: (flush(_v), _g(*a, **k))[1])
        self._flush_lazy = flush

    def _wire_links(self) -> None:
        """Klikalne powiązania między rekordami: menu prawego przycisku → „↗ Przejdź do…”."""
        def pick(view, table, getter):
            def provider(row):
                table.selectRow(row)
                return getter(view)
            return provider

        def invoice_links(view):
            inv = view.selected_invoice()
            if inv is None:
                return []
            name = getattr(inv, "client_name", "")
            return [(f"Klient: {name}", lambda: self._goto_record(TAB_KLIENCI, name)),
                    (f"Należność {inv.invoice_number}",
                     lambda: self._goto_record(TAB_NALEZNOSCI, inv.invoice_number))]

        def debt_links(view):
            inv = view.selected_invoice()
            if inv is None:
                return []
            return [(f"Klient: {inv.client_name}", lambda: self._goto_record(TAB_KLIENCI, inv.client_name)),
                    (f"Faktura {inv.invoice_number}", lambda: self._goto_record(TAB_SPRZEDAZ, inv.invoice_number))]

        def order_links(view):
            o = view.selected_order()
            if o is None:
                return []
            return [(f"Receptura: {o.product_name}", lambda: self._goto_record(TAB_RECEPTURY, o.product_name)),
                    (f"Pozycja w magazynie: {o.product_name}", lambda: self._goto_record(TAB_MAGAZYN, o.product_name))]

        def purchase_links(view):
            p = view.selected_purchase()
            if p is None:
                return []
            return [(f"Pozycja w magazynie: {p.item_name}", lambda: self._goto_record(TAB_MAGAZYN, p.item_name))]

        for view, table, getter in (
                (self.sales_view, self.sales_view.sales_table, invoice_links),
                (self.receivables_view, self.receivables_view.table, debt_links),
                (self.orders_view, self.orders_view.table, order_links),
                (self.purchases_view, self.purchases_view.table, purchase_links)):
            table.set_link_provider(pick(view, table, getter))

    def show_filtered(self, kind: str) -> None:
        """Przechodzi do listy już przefiltrowanej pod daną sprawę (alerty, panel „Co dziś”)."""
        if kind in ("overdue", "unpaid"):
            self._go_to_tab(TAB_SPRZEDAZ)
            self.sales_view._chips.select(kind)
        elif kind == "low":
            self._go_to_tab(TAB_MAGAZYN)
            self._low_btn.setChecked(True)
        elif kind == "payables":
            self._go_to_tab(TAB_ZOBOWIAZANIA)
        elif kind == "orders":
            self._go_to_tab(TAB_ZAMOWIENIA)
        elif kind == "fleet":
            self._go_to_tab(TAB_FLOTA)
        elif kind == "health":
            self._go_to_tab(TAB_ZDROWIE)
        elif kind == "forecast":
            self._go_to_tab(TAB_PROGNOZA)
            self._forecast_tab.show_filter(1)
        elif kind == "calendar":
            self._go_to_tab(TAB_KALENDARZ)
        elif kind == "offers_expiring":
            self._go_to_tab(TAB_OFERTY)
            self._offers_tab._filter.setCurrentIndex(2)
        elif kind in ("listings_stale", "listings_missing"):
            self._go_to_tab(TAB_OGLOSZENIA)
            self._listings_tab.show_filter(5 if kind == "listings_stale" else 3)

    def _refresh_todo(self) -> None:
        """Buduje listę „Co dziś do zrobienia” z tych samych danych co alerty."""
        if not getattr(self, "_ui_ready", False):
            return   # sygnal zmiany zakladki w trakcie budowania okna - pelne odswiezenie nastapi zaraz potem
        from datetime import date, timedelta
        items = []
        try:
            overdue = self.receivables_service.overdue_invoices()
            if overdue:
                items.append(("💸", f"Przeterminowane należności: {len(overdue)}",
                              f"razem {fmt_currency(sum(i.balance for i in overdue))}",
                              lambda: self.show_filtered("overdue")))
            soon = (date.today() + timedelta(days=7)).isoformat()
            coming = [d for d in self.receivables_service.list_invoices()
                      if d.balance > 0.004 and d.status != "Po terminie" and d.due_date <= soon]
            if coming:
                items.append(("📅", f"Terminy płatności w 7 dni: {len(coming)}",
                              f"razem {fmt_currency(sum(i.balance for i in coming))}",
                              lambda: self.show_filtered("unpaid")))
            due = self.payables_service.overdue_invoices()
            if due:
                items.append(("🧾", f"Zobowiązania po terminie: {len(due)}",
                              f"razem {fmt_currency(sum(i.balance for i in due))}",
                              lambda: self.show_filtered("payables")))
            low = find_low_stock_items()
            if low:
                items.append(("📦", f"Do uzupełnienia w magazynie: {len(low)}",
                              ", ".join(r["name"] for r in low[:3]) + ("…" if len(low) > 3 else ""),
                              lambda: self.show_filtered("low")))
            late = [o for o in self.customer_order_service.list_orders() if o.is_overdue]
            if late:
                items.append(("🚚", f"Zamówienia po terminie realizacji: {len(late)}",
                              ", ".join(o.number for o in late[:3]) + ("…" if len(late) > 3 else ""),
                              lambda: self.show_filtered("orders")))
            service = find_vehicles_due_service()
            if service:
                items.append(("🔧", f"Pojazdy do przeglądu: {len(service)}",
                              ", ".join(r["name"] for r in service[:3]),
                              lambda: self.show_filtered("fleet")))
            if not hasattr(self, "_reminder_service"):
                from mini_erp.reminder_service import ReminderService
                self._reminder_service = ReminderService(self.receivables_service)
            remind = self._reminder_service.to_remind()
            if remind:
                items.append(("✉️", f"Dłużnicy do przypomnienia: {len(remind)}",
                              ", ".join(d.client_name for d in remind[:3]) + ("…" if len(remind) > 3 else ""),
                              lambda: self.payment_reminder()))
            from mini_erp.forecast_service import ForecastService
            urgent = ForecastService().urgent()
            if urgent:
                items.append(("📉", f"Zapas kończy się przed dostawą: {len(urgent)}",
                              ", ".join(r.name for r in urgent[:3]) + ("…" if len(urgent) > 3 else ""),
                              lambda: self.show_filtered("forecast")))
            herr = self._health_service.error_count(60)
            if herr:
                items.append(("🩺", f"Błędy w danych: {herr}", "ujemne stany, nadpłaty lub uszkodzone powiązania",
                              lambda: self.show_filtered("health")))
            own = self._calendar_service.due_own_events()
            if own:
                items.append(("🗓️", f"Wydarzenia w kalendarzu: {len(own)}",
                              ", ".join(e.title for e in own[:3]) + ("…" if len(own) > 3 else ""),
                              lambda: self.show_filtered("calendar")))
            exp = self._offers_tab._svc.expiring(3)
            if exp:
                items.append(("📄", f"Oferty bliskie wygaśnięcia: {len(exp)}",
                              ", ".join(f"{o.client_name} ({o.number})" for o in exp[:2]) + ("…" if len(exp) > 2 else ""),
                              lambda: self.show_filtered("offers_expiring")))
            stale = self._listings_tab._svc.stale_listings()
            if stale:
                items.append(("📣", f"Ogłoszenia do zdjęcia: {len(stale)}",
                              ", ".join(n for n, _ in stale[:3]) + ("…" if len(stale) > 3 else ""),
                              lambda: self.show_filtered("listings_stale")))
            unlisted = self._listings_tab._svc.unlisted_in_stock()
            if unlisted:
                items.append(("🛍️", f"Towar ze stanem bez ogłoszenia: {len(unlisted)}",
                              ", ".join(unlisted[:3]) + ("…" if len(unlisted) > 3 else ""),
                              lambda: self.show_filtered("listings_missing")))
        except Exception:
            _log.warning("Zignorowany blad", exc_info=True)
        self._todo_panel.set_items(items)
        self._todo_items = items
        if hasattr(self, "assistant"):
            self.assistant.set_todo_count(len(items))
        self._assistant_hint(items)

    def _go_to_tab(self, tab_name: str) -> None:
        """Przelacza na zakladke po jej nazwie (bez wzgledu na prefix emoji) -
        uzywane przez klikalne toasty (np. alert magazynowy -> zakladka Magazyn)."""
        for i in range(self.tabs.count()):
            text = self.tabs.tabText(i)
            parts = text.split(" ", 1)
            raw = parts[1] if len(parts) == 2 else text
            if raw == tab_name:
                self.tabs.setCurrentIndex(i)
                return

    def _add_tab(self, title: str, model: ListTableModel, editable: bool = False,
                 empty_text: str = "Brak danych",
                 on_edit=None, on_delete=None, searchable: bool = True) -> PieselTableView:
        proxy = QSortFilterProxyModel(self)
        proxy.setSourceModel(model)
        proxy.setFilterCaseSensitivity(Qt.CaseInsensitive)
        # Filtruje po wszystkich kolumnach naraz (domyslnie tylko kolumna 0,
        # wiec ustawiamy -1 = wszystkie kolumny).
        proxy.setFilterKeyColumn(-1)

        table = PieselTableView(
            empty_text=empty_text,
            on_edit_request=on_edit,
            on_delete_request=on_delete,
        )
        table.setModel(proxy)
        if editable:
            from PySide6.QtWidgets import QAbstractItemView
            table.setEditTriggers(
                QAbstractItemView.DoubleClicked | QAbstractItemView.EditKeyPressed
            )
        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)

        if searchable:
            from PySide6.QtWidgets import QLineEdit
            search = QLineEdit()
            search.setPlaceholderText("Szukaj…")
            search.setClearButtonEnabled(True)
            search.setMaximumWidth(240)
            search.textChanged.connect(proxy.setFilterFixedString)
            search.setToolTip("Ctrl+F — szukaj, Esc — wyczyść")
            from PySide6.QtGui import QKeySequence, QShortcut
            for seq, fn in (("Ctrl+F", lambda s=search: (s.setFocus(), s.selectAll())), ("Esc", lambda s=search, t=table: (s.clear(), t.setFocus()))):
                sc = QShortcut(QKeySequence(seq), container); sc.setContext(Qt.WidgetWithChildrenShortcut); sc.activated.connect(fn)
            lay.addWidget(search)

        lay.addWidget(table)
        self.tabs.addTab(container, title)
        return table

    def _run_erp_checks(self) -> None:
        """Sprawdza warunki alertowe (niski stan, zbliżający się przegląd) i pokazuje
        powiadomienia dla tych, które jeszcze nie były zgłoszone w tej sesji.
        Wołane raz po starcie appki i cyklicznie co 10 minut."""
        current_ids: set[tuple[str, int]] = set()

        for row in find_low_stock_items():
            key = ("low_stock", row["id"])
            current_ids.add(key)
            if key not in self._notified_problem_ids:
                self._notifications.notify(
                    kind="warning",
                    title=f"Niski stan: {row['name']}",
                    subtitle=f"Zostało {fmt_qty(row['stock_quantity'])} {row['unit']} (próg: {fmt_qty(row['min_quantity'])})",
                    on_click=lambda: self.show_filtered("low"),
                )

        for row in find_vehicles_due_service():
            key = ("vehicle_service", row["id"])
            current_ids.add(key)
            if key not in self._notified_problem_ids:
                self._notifications.notify(
                    kind="warning",
                    title=f"Przegląd: {row['name']}",
                    subtitle=f"Przebieg {row['km_total']:.0f} km ≥ próg {row['next_service_km']:.0f} km",
                    on_click=lambda: self._go_to_tab(TAB_FLOTA),
                )

        overdue = self.receivables_service.overdue_invoices()
        overdue_keys = {("overdue_invoice", zlib.crc32(i.invoice_number.encode())) for i in overdue}
        current_ids |= overdue_keys
        if overdue_keys - self._notified_problem_ids:
            oldest = max(overdue, key=lambda i: i.days_overdue)
            self._notifications.notify(
                kind="warning",
                title=f"Przeterminowane należności: {len(overdue)}",
                subtitle=(f"Razem {fmt_currency(sum(i.balance for i in overdue))} · najstarsza: "
                          f"{oldest.client_name}, {oldest.invoice_number} ({oldest.days_overdue} dni)"),
                on_click=lambda: self.show_filtered("overdue"),
            )

        due_purchases = self.payables_service.overdue_invoices()
        due_keys = {("overdue_purchase", zlib.crc32(i.invoice_number.encode())) for i in due_purchases}
        current_ids |= due_keys
        if due_keys - self._notified_problem_ids:
            oldest = max(due_purchases, key=lambda i: i.days_overdue)
            self._notifications.notify(
                kind="warning",
                title=f"Przeterminowane zobowiązania: {len(due_purchases)}",
                subtitle=(f"Razem {fmt_currency(sum(i.balance for i in due_purchases))} · najstarsze: "
                          f"{oldest.client_name} ({oldest.days_overdue} dni)"),
                on_click=lambda: self._go_to_tab(TAB_ZOBOWIAZANIA),
            )

        late_orders = [o for o in self.customer_order_service.list_orders() if o.is_overdue]
        late_keys = {("late_order", o.id) for o in late_orders}
        current_ids |= late_keys
        if late_keys - self._notified_problem_ids:
            self._notifications.notify(
                kind="warning",
                title=f"Zamówienia po terminie realizacji: {len(late_orders)}",
                subtitle=", ".join(o.number for o in late_orders[:3]) + ("…" if len(late_orders) > 3 else ""),
                on_click=lambda: self._go_to_tab(TAB_ZAMOWIENIA),
            )

        # Problemy, ktore juz nie wystepuja (np. uzupelniono magazyn albo
        # zrobiono przeglad) - usuwamy z "juz zgloszonych", zeby ewentualny
        # powrot tego samego problemu ponownie wywolal powiadomienie.
        self._notified_problem_ids = current_ids

    def _add_tab_with_filter(self, title: str, model: ListTableModel,
                              empty_text: str = "Brak danych",
                              on_delete=None) -> tuple:
        proxy = DateRangeProxyModel(date_column=0)
        proxy.setSourceModel(model)
        table = PieselTableView(
            empty_text=empty_text,
            on_delete_request=on_delete,
        )
        table.setModel(proxy)
        filter_bar = DateFilterBar(proxy)
        container = QWidget()
        lay = QVBoxLayout(container)
        lay.setContentsMargins(6, 6, 6, 6)
        lay.setSpacing(6)
        lay.addWidget(filter_bar)
        lay.addWidget(table)
        self.tabs.addTab(container, title)
        return table, proxy

    def _selected_source_row(self, table: QTableView):
        sel = table.selectionModel()
        if not sel:
            return None
        rows = sel.selectedRows()
        if not rows:
            return None
        proxy = table.model()
        return proxy.sourceModel().row_object(proxy.mapToSource(rows[0]).row())

    def _update_sale_lines(self, *_) -> None:
        self.sales_view.update_lines()

    # ------------------------------------------------------------------
    # Odświeżanie
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        items     = self.service.list_items()
        orders    = self.service.list_orders()
        clients   = self.sales_service.list_clients()
        sales     = self.sales_service.list_sales()
        purchases = self.purchase_service.list_purchases()

        # KPI liczby/kafelki przez _refresh_kpi (obsluguje filtr roku)
        self._populate_year_combo()
        self._refresh_kpi()

        self._costing = self.costing_service.compute()
        self._reserved = self.customer_order_service.reserved_quantities()
        self.items_model.reserved = self._reserved
        self._on_order = self.supplier_order_service.on_order_quantities()
        self._update_item_valuation(items, purchases)
        self._items_cache = items
        self.items_model.set_rows(items)
        self._update_low_button(items)
        self.items_tile_view.load_items(items)
        invoices_debt = self.receivables_service.list_invoices()
        client_debts = self.receivables_service.client_debts()
        self.clients_view.set_data(clients, sales, {d.client_id: d for d in client_debts})
        self.receivables_view.set_data(invoices_debt, client_debts)
        self.sales_view.set_debts(invoices_debt)
        self._refresh_todo()
        self.customer_orders_view.set_data(self.customer_order_service.list_orders())
        self.supplier_orders_view.set_data(self.supplier_order_service.list_orders())
        self.stock_counts_view.set_data(self.stock_count_service.list_counts())
        self._refresh_warehouses()
        self.returns_view.set_data(self.returns_service.list_notes())
        self.payables_view.set_data(self.payables_service.list_invoices(), self.payables_service.client_debts())
        self.sales_view.set_costs(self._costing.sales)      # przed set_rows: widok od razu ma koszty
        self.sales_model.set_rows(group_invoices(sales))
        self.profitability_view.set_data(self._costing.sales)
        self._update_sale_lines()
        self.purchases_view.set_data(purchases, items)
        recipes = self.service.list_recipes()
        self._recipe_waste = self.service.recipe_waste_map()
        self._recipes_by_product = {}
        for line in recipes:
            self._recipes_by_product.setdefault(line.product_id, []).append(line)
        # Receptury: wszystkie produkty + materialy, ktore maja recepture (np. transformator odzyskiwany ze zlomu)
        with_recipe = set(self._recipes_by_product)
        self.recipes_view.set_data(
            recipes,
            [i for i in items if i.item_type == PRODUCT or (i.item_type == MATERIAL and i.id in with_recipe)],
            [i for i in items if i.item_type in (MATERIAL, PRODUCT)],
        )
        list_consumptions = getattr(self.service, "list_consumptions", None)
        self.orders_view.set_data(orders, list_consumptions() if list_consumptions else [])
        self._refresh_contacts()
        self.prices_view.set_data(self._price_service.list_prices())
        self._update_nav_badges(items, invoices_debt)

    def _on_tab_changed(self, index: int) -> None:
        raw = self._raw_tab_name()
        if hasattr(self, "_assistant_tip_timer"):
            self._assistant_tip_timer.start(450)
        if getattr(self, "_lazy_pending", None):
            self._flush_lazy(self.tabs.widget(index))
        if raw and raw != TAB_DASHBOARD:
            ux_state.push_recent(f"tab:{raw}")
        self._rebuild_action_bar(raw)
        if raw == TAB_KSIAZKA:
            self._refresh_contacts(self._contact_search.text())
        if raw == TAB_DASHBOARD:
            self._refresh_todo()
            self._dashboard.refresh()
        if raw == TAB_LOGISTYKA:
            self._logistics_tab.refresh()
        if raw == TAB_OGLOSZENIA:
            self._listings_tab.refresh()
        if raw == TAB_OFERTY:
            self._offers_tab.refresh()
        if raw == TAB_KALENDARZ:
            self._calendar_tab.refresh()
        if raw == TAB_PROGNOZA:
            self._forecast_tab.refresh()
        if raw == TAB_WYCENA:
            self._pricing_tab.refresh()
        if raw == TAB_ETYKIETY:
            self._labels_tab.refresh()
        if raw == TAB_ZDROWIE:
            self._health_tab.refresh()
        if raw == TAB_PRZYJECIA:
            self._receipts_tab.refresh()
        if raw == TAB_QUESTY:
            self._quest_tab.refresh()
        if raw == TAB_TREASURY:
            self._treasury_tab.refresh()
        if raw == TAB_PORTFEL:
            self._portfolio_tab.refresh()

    def delete_selected(self) -> None:
        tab_name = self._raw_tab_name()
        if tab_name == TAB_KSIAZKA:
            self.delete_contact(); return
        entry = self.tables_by_tab.get(tab_name)
        if not entry:
            return
        table, _ = entry
        record = self._selected_source_row(table)
        if not record:
            self._status("Zaznacz wiersz do usuniecia.")
            return
        # Szczegolowy komunikat potwierdzenia
        detail = self._delete_detail(tab_name, record)
        msg = "Usunac rekord?\n\n" + detail
        if ask_yes_no(self, "Potwierdzenie usuniecia", msg) != QMessageBox.Yes:
            return
        try:
            if tab_name == TAB_MAGAZYN:
                self.service.delete_item(record.id)
                msg = f"Usunieto pozycje: {record.name}"
            elif tab_name == TAB_KLIENCI:
                self.sales_service.delete_client(record.id)
                msg = f"Usunieto klienta: {record.name}"
            elif tab_name == TAB_SPRZEDAZ:
                self.sales_service.delete_invoice(record.invoice_number)
                msg = f"Usunieto fakture: {record.invoice_number}"
            elif tab_name == TAB_ZAKUPY:
                self.purchase_service.delete_purchase(record.id)
                msg = f"Usunieto zakup: {record.item_name}"
            elif tab_name == TAB_RECEPTURY:
                self.service.delete_recipe_line(record.id)
                msg = "Usunieto skladnik receptury."
            elif tab_name == TAB_HISTORIA_PRODUKCJI:
                self.service.delete_order(record.id)
                msg = f"Usunieto zlecenie: {record.product_name}"
            else:
                msg = "Usunieto rekord."
            self._status(msg)
            self._notify_ok(msg)
            self.refresh()
        except (ProductionError, SalesError, PurchaseError) as e:
            self._notify_error(str(e), title="Nie można usunąć")

    def _delete_detail(self, tab_name: str, record) -> str:
        if tab_name == TAB_MAGAZYN:
            return f"Pozycja: {record.name} ({record.sku})  |  Stan: {fmt_qty(record.stock_quantity)} {record.unit}"
        if tab_name == TAB_KLIENCI:
            return f"Klient: {record.name}  |  NIP: {record.tax_id or '—'}"
        if tab_name == TAB_SPRZEDAZ:
            return f"Faktura: {record.invoice_number}  |  {record.client_name}  |  {fmt_currency(record.total)}"
        if tab_name == TAB_ZAKUPY:
            return f"Dostawca: {record.supplier}  |  {record.item_name}  |  {fmt_currency(record.total)}"
        if tab_name == TAB_RECEPTURY:
            return f"Produkt: {record.product_name}  |  Material: {record.material_name}"
        if tab_name == TAB_HISTORIA_PRODUKCJI:
            return f"Produkt: {record.product_name}  |  Ilość: {fmt_qty(record.quantity)}  |  {record.created_at[:10]}"
        return 

