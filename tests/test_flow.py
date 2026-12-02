"""Podstawowy obieg: zakup materialu -> produkcja -> sprzedaz."""
from __future__ import annotations

import pytest

from mini_erp.models import MATERIAL, PRODUCT


def _item(items, sku):
    return next(i for i in items if i.sku == sku)


@pytest.fixture()
def services(db):
    from mini_erp.production_service import ProductionService
    from mini_erp.purchase_service import PurchaseService
    from mini_erp.sales_service import SalesService
    return ProductionService(), PurchaseService(), SalesService()


def test_zakup_produkcja_sprzedaz(services):
    prod, purch, sales = services
    prod.create_item(name="Drewno", sku="M1", item_type=MATERIAL, unit="kg", stock_quantity=0)
    prod.create_item(name="Budka", sku="P1", item_type=PRODUCT, unit="szt.", stock_quantity=0)
    items = prod.list_items()
    mat, product = _item(items, "M1"), _item(items, "P1")

    purch.create_purchase(supplier="Tartak", item_id=mat.id, quantity=10, unit_cost=5, note="")
    assert _item(prod.list_items(), "M1").stock_quantity == pytest.approx(10)

    prod.add_recipe_line(product_id=product.id, material_id=mat.id, quantity_per_unit=2)
    prod.complete_order(product_id=product.id, quantity=3, note="")
    items = prod.list_items()
    assert _item(items, "M1").stock_quantity == pytest.approx(4)
    assert _item(items, "P1").stock_quantity == pytest.approx(3)

    sales.create_client(name="Jan")
    client = sales.list_clients()[0]
    number = sales.record_sale(client_id=client.id,
                               lines=[{"product_id": product.id, "quantity": 2, "unit_price": 50}])
    assert number
    assert _item(prod.list_items(), "P1").stock_quantity == pytest.approx(1)


def test_produkcja_bez_materialu_nic_nie_zapisuje(services):
    prod, _, _ = services
    prod.create_item(name="Drewno", sku="M1", item_type=MATERIAL, unit="kg", stock_quantity=1)
    prod.create_item(name="Budka", sku="P1", item_type=PRODUCT, unit="szt.", stock_quantity=0)
    items = prod.list_items()
    mat, product = _item(items, "M1"), _item(items, "P1")
    prod.add_recipe_line(product_id=product.id, material_id=mat.id, quantity_per_unit=2)

    with pytest.raises(Exception):
        prod.complete_order(product_id=product.id, quantity=5, note="")
    items = prod.list_items()
    assert _item(items, "M1").stock_quantity == pytest.approx(1)
    assert _item(items, "P1").stock_quantity == pytest.approx(0)


def test_sprzedaz_ponad_stan_jest_blokowana(services):
    prod, _, sales = services
    from mini_erp.sales_service import SalesError
    prod.create_item(name="Budka", sku="P1", item_type=PRODUCT, unit="szt.", stock_quantity=1)
    product = _item(prod.list_items(), "P1")
    sales.create_client(name="Jan")
    client = sales.list_clients()[0]
    with pytest.raises(SalesError):
        sales.record_sale(client_id=client.id,
                          lines=[{"product_id": product.id, "quantity": 5, "unit_price": 10}])
    assert _item(prod.list_items(), "P1").stock_quantity == pytest.approx(1)
