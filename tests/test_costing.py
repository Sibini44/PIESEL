"""Marza: koszt produkcji wlasnej (receptura), nie tylko zakupy."""
from __future__ import annotations

import pytest

from mini_erp.models import MATERIAL, PRODUCT


@pytest.fixture()
def svc(db):
    from mini_erp.costing_service import CostingService
    from mini_erp.production_service import ProductionService
    from mini_erp.purchase_service import PurchaseService
    from mini_erp.sales_service import SalesService
    prod, purch, sales = ProductionService(), PurchaseService(), SalesService()
    sales.create_client(name="Jan")

    def item(name, sku, kind, stock=0.0):
        prod.create_item(name=name, sku=sku, item_type=kind, unit="szt.", stock_quantity=stock)
        return next(i for i in prod.list_items() if i.sku == sku)

    def sell(product, qty, price):
        client = sales.list_clients()[0]
        sales.record_sale(client_id=client.id, lines=[{"product_id": product.id, "quantity": qty, "unit_price": price}])

    def sale_costs():
        return CostingService().compute().sales

    return prod, purch, item, sell, sale_costs


def test_produkt_wlasny_ze_stanem_recznym_ma_koszt_z_receptury(svc):
    prod, purch, item, sell, sale_costs = svc
    drewno = item("Drewno", "M1", MATERIAL)
    purch.create_purchase(supplier="Tartak", item_id=drewno.id, quantity=10, unit_cost=5, note="")
    budka = item("Budka", "P1", PRODUCT, stock=4)          # stan wpisany recznie, bez zlecenia
    prod.add_recipe_line(product_id=budka.id, material_id=drewno.id, quantity_per_unit=2, waste_percent=10)

    sell(budka, 2, 30)
    s = sale_costs()[0]
    assert s.cost == pytest.approx(2 * 2 * 5 * 1.1)          # 22 zl, a nie 0
    assert s.status == "est" and s.unknown_qty == 0
    assert s.margin_pct == pytest.approx((60 - 22) / 60 * 100)


def test_polprodukt_liczony_rekurencyjnie(svc):
    prod, purch, item, sell, sale_costs = svc
    drewno = item("Drewno", "M1", MATERIAL)
    purch.create_purchase(supplier="Tartak", item_id=drewno.id, quantity=10, unit_cost=5, note="")
    deska = item("Deska", "S1", PRODUCT)
    prod.add_recipe_line(product_id=deska.id, material_id=drewno.id, quantity_per_unit=1)
    szafka = item("Szafka", "P2", PRODUCT, stock=1)
    prod.add_recipe_line(product_id=szafka.id, material_id=deska.id, quantity_per_unit=3)
    sell(szafka, 1, 100)
    assert sale_costs()[0].cost == pytest.approx(15)


def test_zlecenie_produkcyjne_daje_koszt_fifo(svc):
    prod, purch, item, sell, sale_costs = svc
    drewno = item("Drewno", "M1", MATERIAL)
    purch.create_purchase(supplier="Tartak", item_id=drewno.id, quantity=10, unit_cost=5, note="")
    budka = item("Budka", "P1", PRODUCT)
    prod.add_recipe_line(product_id=budka.id, material_id=drewno.id, quantity_per_unit=2)
    prod.complete_order(product_id=budka.id, quantity=3, note="")
    sell(budka, 1, 30)
    s = sale_costs()[0]
    assert s.cost == pytest.approx(10) and s.status == "ok"


def test_bez_receptury_i_zakupow_koszt_zero(svc):
    _prod, _purch, item, sell, sale_costs = svc
    gra = item("Gra", "P9", PRODUCT, stock=5)
    sell(gra, 1, 50)
    s = sale_costs()[0]
    assert s.cost == 0 and s.status == "ok" and s.zero_cost        # marza 100%
    assert s.margin == pytest.approx(50)


def test_skladnik_bez_ceny_liczony_jako_zero(svc):
    prod, purch, item, sell, sale_costs = svc
    drewno = item("Drewno", "M1", MATERIAL)
    purch.create_purchase(supplier="Tartak", item_id=drewno.id, quantity=10, unit_cost=5, note="")
    farba = item("Farba", "M2", MATERIAL)                 # nigdy nie kupiona - brak ceny
    budka = item("Budka", "P1", PRODUCT, stock=2)
    prod.add_recipe_line(product_id=budka.id, material_id=drewno.id, quantity_per_unit=2)
    prod.add_recipe_line(product_id=budka.id, material_id=farba.id, quantity_per_unit=1)
    sell(budka, 1, 30)
    s = sale_costs()[0]
    assert s.cost == pytest.approx(10) and not s.zero_cost      # drewno 2*5, farba bez ceny = 0
