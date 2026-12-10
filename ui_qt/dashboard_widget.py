from __future__ import annotations

from datetime import date

from PySide6.QtCharts import (
    QBarCategoryAxis,
    QBarSeries,
    QBarSet,
    QChart,
    QChartView,
    QLineSeries,
    QValueAxis,
)
from PySide6.QtCore import QMargins, Qt
from PySide6.QtGui import QBrush, QColor, QPainter, QPen
from PySide6.QtWidgets import (
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QScrollArea,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from mini_erp.database import connect
from mini_erp.finance_summary_service import AGING_LABELS, FinanceSummaryService, month_keys
from mini_erp.suggestion_service import Suggestion, SuggestionService

from .formatters import fmt_currency, fmt_pct

SUGGESTION_COLUMNS = 3


def _last_n_months(n: int = 6) -> list[str]:
    """Zwraca listę n ostatnich miesięcy jako 'YYYY-MM'."""
    return month_keys(n)


_MONTH_SHORT = ["sty", "lut", "mar", "kwi", "maj", "cze", "lip", "sie", "wrz", "paź", "lis", "gru"]


def _month_labels(months: list[str]) -> list[str]:
    """'2026-07' -> 'lip'; przy styczniu i na pierwszej pozycji dopisuje rok ('sty 27')."""
    out = []
    for i, m in enumerate(months):
        name = _MONTH_SHORT[int(m[5:7]) - 1]
        out.append(f"{name} {m[2:4]}" if i == 0 or m[5:7] == "01" else name)
    return out


def _fetch_monthly(query: str, months: list[str]) -> list[float]:
    with connect() as conn:
        raw = {
            row[0]: float(row[1])
            for row in conn.execute(query).fetchall()
        }
    return [raw.get(m, 0.0) for m in months]


def _money(value: float) -> str:
    return fmt_currency(value)


class _KpiCard(QFrame):
    """Kafelek KPI w stylu kpi_card_styles (theme.py). W rzedzie wszystkie kafelki maja te sama
    wysokosc (pionowa polityka Preferred), nawet gdy tylko niektore maja linie z objasnieniem."""

    def __init__(self, title: str, color: str, parent=None) -> None:
        super().__init__(parent)
        from ui_qt.theme import BUILT_IN_THEMES
        self.setObjectName("kpiCard")
        self._color = color
        self._theme = BUILT_IN_THEMES[0]
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setMinimumHeight(84)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(2)
        self._title = QLabel(title)
        self._value = QLabel("—")
        self._detail = QLabel("")
        self._detail.setWordWrap(True)
        self._detail.hide()
        lay.addWidget(self._title)
        lay.addWidget(self._value)
        lay.addWidget(self._detail)
        lay.addStretch(1)
        self._restyle()

    def set_theme(self, theme) -> None:
        self._theme = theme
        self._restyle()

    def set_color(self, color: str) -> None:
        if color != self._color:
            self._color = color
            self._restyle()

    def _restyle(self) -> None:
        from ui_qt.theme import kpi_card_styles
        css = kpi_card_styles(self._theme, self._color)
        self.setStyleSheet(css["card"])
        self._title.setStyleSheet(css["title"])
        self._value.setStyleSheet(css["value"])
        self._detail.setStyleSheet(css["detail"])

    def set_value(self, text: str) -> None:
        self._value.setText(text)

    def set_detail(self, text: str, tooltip: str = "") -> None:
        """Mala linia pod kwota (np. procent, objasnienie) - kwota zostaje czytelna."""
        self._detail.setText(text)
        self._detail.setVisible(bool(text))
        self.setToolTip(tooltip)


class DashboardWidget(QWidget):
    """Dashboard: kafelki KPI (wynik roku + finanse: należności, zobowiązania, marża FIFO),
    rzeczy wymagające uwagi oraz wykresy za ostatnie 6 miesięcy: sprzedaż, zakupy, przepływ
    pieniędzy, marża, wiekowanie należności, najlepsi klienci i wynik. Całość jest przewijana."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        from ui_qt.theme import BUILT_IN_THEMES
        self._theme = BUILT_IN_THEMES[0]
        self._build_ui()
        self.refresh()

    def _build_ui(self) -> None:
        outer = QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        bar = QHBoxLayout(); bar.setContentsMargins(0, 0, 8, 0); bar.addStretch(1)
        self._btn_customize = QPushButton("⚙  Dostosuj Pulpit")
        self._btn_customize.setToolTip("Ukryj sekcje albo zmień ich kolejność")
        self._btn_customize.clicked.connect(self._customize)
        bar.addWidget(self._btn_customize)
        outer.addLayout(bar)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setStyleSheet("QScrollArea{background:transparent;border:none;}")
        scroll.viewport().setObjectName("dashViewport")
        scroll.viewport().setStyleSheet("#dashViewport{background:transparent;}")
        inner = QWidget()
        inner.setObjectName("dashInner")
        inner.setStyleSheet("#dashInner{background:transparent;}")
        scroll.setWidget(inner)
        outer.addWidget(scroll)

        root = QVBoxLayout(inner)
        root.setContentsMargins(0, 0, 8, 0)
        root.setSpacing(16)
        self._root = root
        self._sections: dict[str, QWidget] = {}
        self._section_titles: dict[str, str] = {}

        def section(key: str, title: str, content) -> None:
            """Kazda sekcja to osobny widget, wiec mozna ja ukryc albo przestawic (dashboard_layout.py)."""
            box = QWidget(); box.setObjectName("dashSection"); box.setStyleSheet("#dashSection{background:transparent;}")
            lay = QVBoxLayout(box); lay.setContentsMargins(0, 0, 0, 0); lay.setSpacing(16)
            lay.addLayout(content)
            self._sections[key] = box; self._section_titles[key] = title

        # 4 kafelki KPI (rok biezacy)
        kpi_row = QHBoxLayout()
        kpi_row.setSpacing(12)
        specs = [
            ("Przychód (rok)", "#4f46e5"),
            ("Koszty (rok)", "#db2777"),
            ("Wynik (rok)", "#16a34a"),
            ("Wartość magazynu (FIFO)", "#0891b2"),
        ]
        self._kpi: list[_KpiCard] = []
        for title, color in specs:
            card = _KpiCard(title, color)
            self._kpi.append(card)
            kpi_row.addWidget(card)
        section("kpi", "Wyniki roku (przychód, koszty, wynik, magazyn)", kpi_row)

        # Finanse: naleznosci, zobowiazania, marza FIFO
        fin_row = QHBoxLayout()
        fin_row.setSpacing(12)
        fin_specs = [
            ("Należności (do zapłaty)", "#2563eb"),
            ("Po terminie (należności)", "#16a34a"),
            ("Zobowiązania", "#d97706"),
            ("Marża FIFO (rok)", "#7c3aed"),
        ]
        self._fin: list[_KpiCard] = []
        for title, color in fin_specs:
            card = _KpiCard(title, color)
            self._fin.append(card)
            fin_row.addWidget(card)
        self._fin_note = QLabel("")
        self._fin_note.setObjectName("subtitle")
        self._fin_note.setWordWrap(True)
        self._fin_note.hide()
        fin_box = QVBoxLayout(); fin_box.setSpacing(16); fin_box.addLayout(fin_row); fin_box.addWidget(self._fin_note)
        section("fin", "Finanse (należności, zobowiązania, marża)", fin_box)

        # Wymaga uwagi (ukryte, gdy nie ma nic do pokazania)
        self._attention_title = QLabel("Wymaga uwagi")
        self._attention_title.setStyleSheet("font-size:14px;font-weight:700;")
        self._attention_title.hide()

        self._suggestions_scroll = QWidget()
        self._suggestions_layout = QVBoxLayout(self._suggestions_scroll)
        self._suggestions_layout.setSpacing(4)
        self._suggestions_layout.setContentsMargins(0, 0, 0, 0)
        att_box = QVBoxLayout(); att_box.setSpacing(16); att_box.addWidget(self._attention_title); att_box.addWidget(self._suggestions_scroll)
        section("attention", "Wymaga uwagi (podpowiedzi)", att_box)

        # Wykresy: sprzedaz i zakupy obok siebie, wynik miesieczny pod spodem
        charts_row = QHBoxLayout()
        charts_row.setSpacing(12)
        self._chart_revenue = self._make_bar_chart("Sprzedaż miesięcznie (6 mies.)")
        self._chart_purchases = self._make_bar_chart("Zakupy miesięcznie (6 mies.)")
        charts_row.addWidget(self._chart_revenue)
        charts_row.addWidget(self._chart_purchases)
        section("charts_sales", "Wykresy: sprzedaż i zakupy", charts_row)

        money_row = QHBoxLayout()
        money_row.setSpacing(12)
        self._chart_cash = self._make_bar_chart("Przepływ pieniędzy: wpłaty i płatności (6 mies.)", legend=True)
        self._chart_margin = self._make_bar_chart("Marża wg FIFO miesięcznie (6 mies.)")
        money_row.addWidget(self._chart_cash)
        money_row.addWidget(self._chart_margin)
        section("charts_money", "Wykresy: przepływ pieniędzy i marża", money_row)

        debt_row = QHBoxLayout()
        debt_row.setSpacing(12)
        self._chart_aging = self._make_bar_chart("Wiekowanie należności (dni po terminie)")
        self._chart_clients = self._make_bar_chart("Najwięksi klienci (przychód, rok)")
        debt_row.addWidget(self._chart_aging)
        debt_row.addWidget(self._chart_clients)
        section("charts_debt", "Wykresy: wiekowanie należności i najwięksi klienci", debt_row)

        self._chart_pnl = self._make_line_chart("Wynik miesięczny (6 mies.)")
        pnl_box = QVBoxLayout(); pnl_box.addWidget(self._chart_pnl)
        section("pnl", "Wykres: wynik miesięczny", pnl_box)
        self._apply_layout()

    # ------------------------------------------------------------------
    # Uklad: widocznosc i kolejnosc sekcji
    # ------------------------------------------------------------------

    def _apply_layout(self) -> None:
        from . import dashboard_layout
        order, hidden = dashboard_layout.load(list(self._sections))
        while self._root.count():                 # sekcje i dolny "rozpychacz" ukladamy od nowa
            self._root.takeAt(0)
        for key in order:
            self._root.addWidget(self._sections[key])
            self._sections[key].setVisible(key not in hidden)
        # wolne miejsce (np. po ukryciu wykresow) zostaje na dole, zamiast rozciagac kafelki
        self._root.addStretch(1)

    def _customize(self) -> None:
        from . import dashboard_layout
        order, hidden = dashboard_layout.load(list(self._sections))
        dlg = dashboard_layout.DashboardLayoutDialog(self._section_titles, order, hidden, self)
        if dlg.exec():
            dashboard_layout.save(*dlg.result_layout())
            self._apply_layout()

    # ------------------------------------------------------------------
    # Fabryki wykresow
    # ------------------------------------------------------------------

    @staticmethod
    def _chart_view(chart: QChart, min_height: int) -> QChartView:
        """Wykres jako karta: zaokraglone tlo w kolorze panelu, bez cienia i bez jasnej ramki
        samego widoku (wczesniej w ciemnym motywie wykres mial biala obwodke)."""
        chart.setAnimationOptions(QChart.SeriesAnimations)
        chart.setBackgroundRoundness(12)
        chart.setDropShadowEnabled(False)
        chart.setMargins(QMargins(6, 6, 6, 6))
        font = chart.titleFont()
        font.setBold(True)
        chart.setTitleFont(font)
        view = QChartView(chart)
        view.setRenderHint(QPainter.Antialiasing)
        view.setFrameShape(QFrame.NoFrame)
        view.setStyleSheet("QChartView { background: transparent; border: none; }")
        view.setBackgroundBrush(QBrush(Qt.transparent))
        view.setMinimumHeight(min_height)
        return view

    def _make_bar_chart(self, title: str, legend: bool = False) -> QChartView:
        chart = QChart()
        chart.setTitle(title)
        chart.legend().setVisible(legend)
        return self._chart_view(chart, 240)

    def _make_line_chart(self, title: str) -> QChartView:
        chart = QChart()
        chart.setTitle(title)
        chart.legend().setVisible(True)
        return self._chart_view(chart, 220)

    # ------------------------------------------------------------------
    # Motyw
    # ------------------------------------------------------------------

    def apply_theme(self, theme) -> None:
        self._theme = theme
        for card in (*self._kpi, *self._fin):
            card.set_theme(theme)
        self.refresh()

    def _color(self, i: int) -> str:
        """Kolor serii z palety motywu (wykresy z jedna seria) - Pulpit w kolorach wybranego motywu."""
        palette = self._theme.stat_palette or ["#4f46e5", "#0891b2", "#d97706", "#16a34a", "#db2777", "#7c3aed"]
        return palette[i % len(palette)]

    def _apply_theme_to_chart(self, chart: QChart) -> None:
        from ui_qt.theme import tokens
        t = self._theme
        tk = tokens(t)
        chart.setBackgroundBrush(QBrush(QColor(t.panel_background)))
        chart.setBackgroundPen(QPen(QColor(t.border), 1))
        chart.setTitleBrush(QBrush(QColor(t.text)))
        chart.setPlotAreaBackgroundVisible(False)
        chart.legend().setLabelColor(QColor(t.text))
        muted = QColor(t.muted_text)
        for axis in chart.axes():
            axis.setLabelsBrush(QBrush(muted))
            axis.setTitleBrush(QBrush(muted))
            axis.setLinePen(QPen(QColor(t.border)))
            axis.setGridLinePen(QPen(QColor(tk["grid"]), 1))

    # ------------------------------------------------------------------
    # Dane
    # ------------------------------------------------------------------

    def refresh(self) -> None:
        self._refresh_kpi()
        months = _last_n_months(6)
        labels = _month_labels(months)

        rev_data = _fetch_monthly(
            "SELECT strftime('%Y-%m',created_at) AS m, SUM(total) FROM sales_net GROUP BY m", months
        )
        pur_data = _fetch_monthly(
            "SELECT strftime('%Y-%m',created_at) AS m, SUM(total) FROM purchases GROUP BY m", months
        )
        pnl_data = [r - p for r, p in zip(rev_data, pur_data)]

        self._fill_bar(self._chart_revenue.chart(), labels, rev_data, self._color(0), "Sprzedaż")
        self._fill_bar(self._chart_purchases.chart(), labels, pur_data, self._color(4), "Zakupy")
        self._fill_pnl(self._chart_pnl.chart(), labels, rev_data, pur_data, pnl_data)

        self._refresh_finance(months, labels)

        for view in (self._chart_revenue, self._chart_purchases, self._chart_pnl, self._chart_cash,
                     self._chart_margin, self._chart_aging, self._chart_clients):
            self._apply_theme_to_chart(view.chart())
        self._refresh_suggestions()

    def _refresh_kpi(self) -> None:
        year = date.today().year
        y0 = f"{year}-01-01"
        y1 = f"{year}-12-31 23:59:59"
        with connect() as conn:
            rev = conn.execute(
                "SELECT COALESCE(SUM(total),0) FROM sales_net WHERE created_at BETWEEN ? AND ?",
                (y0, y1)).fetchone()[0]
            pur = conn.execute(
                "SELECT COALESCE(SUM(total),0) FROM purchases WHERE created_at BETWEEN ? AND ?",
                (y0, y1)).fetchone()[0]

        profit = float(rev) - float(pur)
        self._kpi[0].set_value(_money(float(rev)))
        self._kpi[1].set_value(_money(float(pur)))
        self._kpi[2].set_value(_money(profit))
        self._kpi[2].set_detail("przychód − wszystkie zakupy w roku",
                                "Wynik kasowy: od przychodu odejmujemy wszystkie zakupy w tym roku, także materiały, "
                                "które jeszcze leżą w magazynie. Dlatego może być na minusie, gdy marża jest dodatnia.")
        self._kpi[2].set_color("#16a34a" if profit >= 0 else "#dc2626")

    def _refresh_finance(self, months: list[str], labels: list[str]) -> None:
        service = FinanceSummaryService()
        today = date.today()
        ov = service.overview(today)
        sales_costs = service.sale_costs()

        self._kpi[3].set_value(_money(ov.stock_value_fifo))
        self._fin[0].set_value(_money(ov.receivable_total))
        self._fin[1].set_value(_money(ov.receivable_overdue))
        self._fin[1].set_color("#dc2626" if ov.receivable_overdue > 0 else "#16a34a")
        self._fin[2].set_value(_money(ov.payable_total))
        self._fin[2].set_color("#dc2626" if ov.payable_overdue > 0 else "#d97706")
        self._fin[3].set_value(("~" if ov.margin_estimated else "") + _money(ov.margin_year))
        detail = f"{fmt_pct(ov.margin_year_pct)} przychodu" if ov.margin_year_pct is not None else "brak danych"
        if ov.margin_unknown_lines:
            detail += f" · {ov.margin_unknown_lines} poz. z kosztem 0"
        self._fin[3].set_detail(detail,
                                "Marża = przychód − koszt sprzedanego towaru (FIFO). Koszt produkcji własnej liczony jest "
                                "ze zleceń produkcyjnych, a gdy ich brak - z receptury. ~ oznacza, że część kosztu "
                                "jest szacowana. Towar bez zakupu i bez receptury ma koszt 0 (marża 100%).")
        self._fin[3].set_color("#7c3aed" if ov.margin_year >= 0 else "#dc2626")

        notes = []
        if ov.receivable_overdue_count:
            notes.append(f"faktury po terminie (należności): {ov.receivable_overdue_count}")
        if ov.payable_overdue_count:
            notes.append(f"zobowiązania po terminie: {ov.payable_overdue_count} ({_money(ov.payable_overdue)})")
        if ov.late_orders:
            notes.append(f"zamówienia klientów po terminie realizacji: {ov.late_orders}")
        self._fin_note.setText("⚠ " + "; ".join(notes) + "." if notes else "")
        self._fin_note.setVisible(bool(notes))

        incoming, outgoing = service.cashflow(months)
        self._fill_bars(self._chart_cash.chart(), labels,
                        [("Wpłaty od klientów", "#16a34a", incoming), ("Płatności dla dostawców", "#d97706", outgoing)])
        self._fill_bars(self._chart_margin.chart(), labels,
                        [("Marża", self._color(5), service.monthly_margin(sales_costs, months))])

        aging = service.aging(service._receivables.list_invoices(today), today)
        self._fill_bars(self._chart_aging.chart(), AGING_LABELS, [("Należności", self._color(1), aging)])
        top = service.top_clients(today.year)
        self._fill_bars(self._chart_clients.chart(), [self._short(n) for n, _v in top] or ["—"],
                        [("Przychód", self._color(0), [v for _n, v in top] or [0.0])])

    @staticmethod
    def _short(name: str, limit: int = 14) -> str:
        return name if len(name) <= limit else name[:limit - 1] + "…"

    def _refresh_suggestions(self) -> None:
        while self._suggestions_layout.count():
            item = self._suggestions_layout.takeAt(0)
            if item.widget():
                item.widget().hide()          # bez nakladania sie starych i nowych kart przed usunieciem
                item.widget().deleteLater()

        suggestions = SuggestionService().get_suggestions()
        self._attention_title.setVisible(bool(suggestions))
        if not suggestions:
            return

        grid = QGridLayout()
        grid.setSpacing(8)
        for n, sug in enumerate(suggestions):
            grid.addWidget(self._make_suggestion_card(sug), n // SUGGESTION_COLUMNS, n % SUGGESTION_COLUMNS)
        for col in range(SUGGESTION_COLUMNS):
            grid.setColumnStretch(col, 1)
        container = QWidget()
        container.setLayout(grid)
        self._suggestions_layout.addWidget(container)

    def _make_suggestion_card(self, s: Suggestion) -> QFrame:
        # Ten sam styl co kafelki KPI (theme.kpi_card_styles): delikatne tlo w kolorze wagi
        # podpowiedzi zamiast pelnych, ciemnoczerwonych/granatowych blokow.
        from ui_qt.theme import kpi_card_styles
        t = self._theme
        severity_color = {"error": "#dc2626", "warning": "#d97706", "info": "#2563eb",
                          "success": "#16a34a"}.get(s.severity, t.accent)
        css = kpi_card_styles(t, severity_color, "suggestionCard")  # selektor po nazwie - nie dziedziczy sie na QLabel-e
        card = QFrame()
        card.setObjectName("suggestionCard")
        card.setStyleSheet(css["card"].replace("border-radius: 12px", "border-radius: 10px"))
        lay = QVBoxLayout(card)
        lay.setContentsMargins(12, 8, 12, 8)
        lay.setSpacing(2)
        title = QLabel(f"{s.icon}  {s.title}")
        title.setStyleSheet(css["title"].replace("font-weight: 600", "font-weight: 700"))
        title.setWordWrap(True)
        body = QLabel(s.body)
        body.setStyleSheet(f"color:{t.text};font-size:11px;background:transparent;border:none;")
        body.setWordWrap(True)
        lay.addWidget(title)
        lay.addWidget(body)
        return card

    def _fill_bar(self, chart: QChart, labels: list[str],
                  values: list[float], color: str, name: str) -> None:
        self._fill_bars(chart, labels, [(name, color, values)])

    def _fill_bars(self, chart: QChart, labels: list[str],
                   sets: list[tuple[str, str, list[float]]]) -> None:
        """Wykres słupkowy z jedną lub kilkoma seriami: sets = [(nazwa, kolor, wartości)]."""
        chart.removeAllSeries()
        for ax in chart.axes():
            chart.removeAxis(ax)

        series = QBarSeries()
        for name, color, values in sets:
            bar_set = QBarSet(name)
            bar_set.setColor(QColor(color))
            for v in values:
                bar_set.append(v)
            series.append(bar_set)
        chart.addSeries(series)

        axis_x = QBarCategoryAxis()
        axis_x.append(labels)
        chart.addAxis(axis_x, Qt.AlignBottom)
        series.attachAxis(axis_x)

        axis_y = QValueAxis()
        axis_y.setLabelFormat("%.0f")
        chart.addAxis(axis_y, Qt.AlignLeft)
        series.attachAxis(axis_y)
        values = [v for _n, _c, vals in sets for v in vals] or [0.0]
        lo, hi = min(0.0, min(values)), max(0.0, max(values))
        axis_y.setRange(lo, hi if hi > lo else lo + 1)
        axis_y.applyNiceNumbers()           # okragle podzialki (0, 200, 400…) zamiast 132, 264, 396…

    def _fill_pnl(self, chart: QChart, labels: list[str],
                  rev: list[float], pur: list[float], pnl: list[float]) -> None:
        chart.removeAllSeries()
        for ax in chart.axes():
            chart.removeAxis(ax)

        def make_series(data, name, color):
            ls = QLineSeries()
            ls.setName(name)
            ls.setColor(QColor(color))
            for i, v in enumerate(data):
                ls.append(i, v)
            return ls

        s_rev = make_series(rev, "Sprzedaż", "#4f46e5")
        s_pur = make_series(pur, "Zakupy", "#db2777")
        s_pnl = make_series(pnl, "Wynik", "#16a34a")

        for ser in (s_rev, s_pur, s_pnl):
            chart.addSeries(ser)

        axis_x = QBarCategoryAxis()
        axis_x.append(labels)
        chart.addAxis(axis_x, Qt.AlignBottom)
        for ser in (s_rev, s_pur, s_pnl):
            ser.attachAxis(axis_x)

        axis_y = QValueAxis()
        axis_y.setLabelFormat("%.0f")
        chart.addAxis(axis_y, Qt.AlignLeft)
        for ser in (s_rev, s_pur, s_pnl):
            ser.attachAxis(axis_y)
        # zakres ze WSZYSTKICH serii (zakupy i ujemny wynik tez), potem okragle podzialki
        values = [v for data in (rev, pur, pnl) for v in data] or [0.0]
        lo, hi = min(0.0, min(values)), max(0.0, max(values))
        axis_y.setRange(lo, hi if hi > lo else lo + 1)
        axis_y.applyNiceNumbers()
