from __future__ import annotations

from PySide6.QtCore import QObject, Property, Signal, Slot


class PortfolioAnalyticsBridge(QObject):
    """Cienki most Python <-> QML dla widoku Analityka w Portfelu osobistym.

    Zasada: ten obiekt NIE zawiera logiki biznesowej - woła
    PortfolioService.portfolio_summary() (dokladnie ta sama metoda, ktorej
    uzywa widok Tabela) i tylko przeksztalca wynik na typy, ktore QML umie
    czytac (listy dict -> QVariantList/QVariantMap dzieje sie automatycznie
    przy zwracaniu zwyklej listy z Property typu "QVariantList").
    """

    dataChanged = Signal()

    def __init__(self, portfolio_service, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._svc = portfolio_service
        self._total_value = 0.0
        self._total_cost = 0.0
        self._total_profit = 0.0
        self._by_class: list[dict] = []
        self.refresh()

    @Slot()
    def refresh(self) -> None:
        """Wolane z Python (PortfolioTab.refresh()) po kazdej zmianie danych -
        te same wywolania co odswiezajace widok Tabela."""
        summary = self._svc.portfolio_summary()
        self._total_value = summary["total_value"]
        self._total_cost = summary["total_cost"]
        self._total_profit = summary["total_profit"]
        self._by_class = [
            {
                "name": name,
                "value": bucket["value"],
                "cost": bucket["cost"],
                "profit": bucket["profit"],
                "sharePct": bucket["share_pct"],
            }
            for name, bucket in sorted(summary["by_class"].items(), key=lambda kv: -kv[1]["value"])
        ]
        self.dataChanged.emit()

    def _get_total_value(self) -> float:
        return self._total_value

    def _get_total_cost(self) -> float:
        return self._total_cost

    def _get_total_profit(self) -> float:
        return self._total_profit

    def _get_by_class(self) -> list[dict]:
        return self._by_class

    totalValue = Property(float, _get_total_value, notify=dataChanged)
    totalCost = Property(float, _get_total_cost, notify=dataChanged)
    totalProfit = Property(float, _get_total_profit, notify=dataChanged)
    byClass = Property("QVariantList", _get_by_class, notify=dataChanged)
