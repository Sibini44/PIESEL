"""Produkcja materialow (np. transformator odzyskany ze zlomu) i sprzedaz surowych materialow."""
from __future__ import annotations

import os

import pytest

from mini_erp.models import MATERIAL, PRODUCT


@pytest.fixture()
def env(db):
    from mini_erp.costing_service import CostingService
    from mini_erp.production_service import ProductionService
    from mini_erp.purchase_service import PurchaseService
    from mini_erp.sales_service import SalesService
    prod, purch, sales = ProductionService(), PurchaseService(), SalesService()
    sales.create_client(name="Skup")

    def item(name, sku, kind, stock=0.0):
        prod.create_item(name=name, sku=sku, item_type=kind, unit="szt.", stock_quantity=stock)
        return next(i for i in prod.list_items() if i.sku == sku)

    def stock(it):
        return next(i for i in prod.list_items() if i.id == it.id).stock_quantity

    def sell(it, qty, price):
        sales.record_sale(client_id=sales.list_clients()[0].id,
                          lines=[{"product_id": it.id, "quantity": qty, "unit_price": price}])

    class Env:
        pass
    e = Env()
    e.prod, e.purch, e.sales, e.item, e.stock, e.sell = prod, purch, sales, item, stock, sell
    e.costs = lambda: CostingService().compute()
    return e


def test_material_powstaje_ze_zlomu_recznie(env):
    zlom = env.item("Złom elektro", "Z1", MATERIAL)
    trafo = env.item("Transformator", "T1", MATERIAL)
    env.purch.create_purchase(supplier="Skup", item_id=zlom.id, quantity=100, unit_cost=2, note="")
    env.prod.complete_order(product_id=trafo.id, quantity=2, note="rozbiórka",
                            materials=[{"material_id": zlom.id, "quantity": 30}])
    assert env.stock(zlom) == pytest.approx(70)
    assert env.stock(trafo) == pytest.approx(2)
    layer = env.costs().layers[trafo.id][0]
    assert layer.unit_cost == pytest.approx(30 * 2 / 2)       # koszt zlomu przechodzi na transformator


def test_material_z_receptura(env):
    zlom = env.item("Złom", "Z1", MATERIAL, stock=50)
    trafo = env.item("Transformator", "T1", MATERIAL)
    env.prod.add_recipe_line(product_id=trafo.id, material_id=zlom.id, quantity_per_unit=12)
    assert env.prod.max_producible(trafo.id) == 4
    env.prod.complete_order(product_id=trafo.id, quantity=3, note="")
    assert env.stock(zlom) == pytest.approx(14) and env.stock(trafo) == pytest.approx(3)
    with pytest.raises(ValueError):                           # petla: zlom z transformatora z zlomu
        env.prod.add_recipe_line(product_id=zlom.id, material_id=trafo.id, quantity_per_unit=1)


def test_produkcja_zbiorcza_daje_materialy(env):
    kable = env.item("Kable", "K1", MATERIAL)
    miedz = env.item("Miedź", "M1", MATERIAL)
    plastik = env.item("Plastik", "P1", MATERIAL)
    env.purch.create_purchase(supplier="Skup", item_id=kable.id, quantity=100, unit_cost=10, note="")
    env.prod.complete_batch(outputs=[{"product_id": miedz.id, "quantity": 40, "share": 90},
                                     {"product_id": plastik.id, "quantity": 50, "share": 10}],
                            materials=[{"material_id": kable.id, "quantity": 100}])
    assert env.stock(miedz) == pytest.approx(40) and env.stock(plastik) == pytest.approx(50)
    layers = env.costs().layers
    assert layers[miedz.id][0].unit_cost == pytest.approx(1000 * 0.9 / 40)


def test_pozycja_nie_powstaje_z_samej_siebie(env):
    from mini_erp.production_service import ProductionError
    zlom = env.item("Złom", "Z1", MATERIAL, stock=10)
    with pytest.raises(ProductionError, match="samego siebie"):
        env.prod.complete_order(product_id=zlom.id, quantity=1, note="",
                                materials=[{"material_id": zlom.id, "quantity": 1}])
    with pytest.raises(ProductionError, match="zużywany i produkowany"):
        env.prod.complete_batch(outputs=[{"product_id": zlom.id, "quantity": 1}],
                                materials=[{"material_id": zlom.id, "quantity": 1}])


def test_sprzedaz_surowego_materialu(env):
    from mini_erp.sales_service import SalesError
    miedz = env.item("Miedź", "M1", MATERIAL)
    env.purch.create_purchase(supplier="Skup", item_id=miedz.id, quantity=20, unit_cost=30, note="")
    env.sell(miedz, 5, 42)
    assert env.stock(miedz) == pytest.approx(15)
    sale = env.costs().sales[0]
    assert sale.product_id == miedz.id and sale.margin == pytest.approx(5 * 12)
    with pytest.raises(SalesError):
        env.sell(miedz, 100, 42)                               # stan pilnowany jak przy produkcie


def test_okna_produkcji_i_sprzedazy_pokazuja_materialy(env):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from ui_qt.batch_production_dialog import BatchProductionDialog
    from ui_qt.dialogs import SaleDialog
    from ui_qt.dialogs.items import ProductionOrderDialog
    zlom = env.item("Złom", "Z1", MATERIAL, stock=10)
    trafo = env.item("Transformator", "T1", MATERIAL)
    budka = env.item("Budka", "B1", PRODUCT, stock=1)
    items = env.prod.list_items()
    outputs = [i for i in items if i.item_type == PRODUCT] + [i for i in items if i.item_type == MATERIAL]
    components = [i for i in items if i.item_type == MATERIAL] + [i for i in items if i.item_type == PRODUCT]

    dlg = ProductionOrderDialog(outputs, components, recipes=[], waste={})
    labels = [dlg.product_combo._combo.itemText(i) for i in range(dlg.product_combo.count())]
    assert "T1 — Transformator (materiał)" in labels and "B1 — Budka" in labels
    dlg.product_combo.select_object(next(i for i in outputs if i.id == trafo.id))
    dlg.material_combo.select_object(next(i for i in components if i.id == trafo.id))
    dlg._add_material()
    assert not dlg._lines                                       # transformator nie zuzywa sam siebie
    dlg.material_combo.select_object(next(i for i in components if i.id == zlom.id))
    dlg.material_qty_spin.setValue(4)
    dlg._add_material()
    dlg._save()
    assert dlg.result_data["product_id"] == trafo.id
    assert dlg.result_data["materials"] == [{"material_id": zlom.id, "quantity": 4}]
    env.prod.complete_order(**dlg.result_data)
    assert env.stock(trafo) == pytest.approx(1)

    batch = BatchProductionDialog(outputs, components)
    batch._outputs = [{"item": next(i for i in outputs if i.id == zlom.id), "quantity": 1, "share": 100}]
    batch._used = [{"item": next(i for i in components if i.id == zlom.id), "quantity": 1}]
    assert any("zużywany i produkowany" in p for p in batch._problems())

    sellable = env.prod.list_items(PRODUCT) + env.prod.list_items(MATERIAL)
    sale = SaleDialog(env.sales.list_clients(), sellable)
    labels = [sale.product_combo._combo.itemText(i) for i in range(sale.product_combo.count())]
    assert "Z1 — Złom (materiał)" in labels and "B1 — Budka" in labels


def test_analityka_portfela_bez_bledow_qml(db):
    """PortfolioAnalytics.qml: najechanie na wycinek obslugiwala seria, a nie slice.hovered.connect
    (w Qt 6.11 dawalo 'Cannot call method connect of undefined')."""
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtCore import qInstallMessageHandler
    from PySide6.QtQml import QQmlEngine, QQmlExpression
    from PySide6.QtWidgets import QApplication
    app = QApplication.instance() or QApplication([])
    from mini_erp.portfolio_service import PortfolioService
    from ui_qt.dialogs.portfolio import PortfolioTab
    svc = PortfolioService()
    classes = {c.name: c.id for c in svc.list_asset_classes()}
    svc.create_asset(name="A", asset_class_id=classes["Akcje"], quantity=1, purchase_price=10, current_price=12)
    svc.create_asset(name="B", asset_class_id=classes["Krypto"], quantity=1, purchase_price=5)
    messages = []
    previous = qInstallMessageHandler(lambda _m, _c, msg: messages.append(msg))
    try:
        tab = PortfolioTab(svc)
        for _ in range(5):
            app.processEvents()
        root = tab._analytics_view.rootObject()
        expr = QQmlExpression(QQmlEngine.contextForObject(root), root,
                              "pieSeries.hovered(pieSeries.at(0), true); root.hoverName")
        hovered = expr.evaluate()[0]
    finally:
        qInstallMessageHandler(previous)
    assert not [m for m in messages if "qml" in m.lower() or "TypeError" in m], messages
    assert hovered in ("Akcje", "Krypto")
