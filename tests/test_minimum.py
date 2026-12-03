"""Stan minimalny: alert dopiero PONIZEJ minimum. Stan rowny minimum (np. 6 kg przy min. 6 kg) jest ok."""
from __future__ import annotations

from types import SimpleNamespace

import pytest


@pytest.fixture()
def items(db):
    from mini_erp.production_service import ProductionService
    svc = ProductionService()

    def make(name, sku, stock, minimum):
        svc.create_item(name=name, sku=sku, item_type="material", unit="kg", stock_quantity=stock,
                        min_quantity=minimum)
    make("Rowno", "R1", 6, 6)
    make("Ponizej", "P1", 5.5, 6)
    make("Powyzej", "W1", 7, 6)
    make("Zaokraglenie", "Z1", 6.0000000001 - 1e-10, 6)   # 6 po rachunkach na float
    return svc


def test_alert_tylko_ponizej_minimum(items):
    from ui_qt.erp_checks import find_low_stock_items
    names = {r["name"] for r in find_low_stock_items()}
    assert names == {"Ponizej"}


def test_model_i_zamowienia_zgodne(items):
    from ui_qt.item_models import is_low_stock
    from mini_erp.supplier_order_service import SupplierOrderService
    assert not is_low_stock(SimpleNamespace(item_type="material", min_quantity=6, stock_quantity=6))
    assert is_low_stock(SimpleNamespace(item_type="material", min_quantity=6, stock_quantity=5.99))
    assert {r.name for r in SupplierOrderService().restock_suggestions()} == {"Ponizej"}


def test_asystentka_nie_zglasza_rownego_minimum(items):
    from mini_erp import assistant_brain as ab
    text = ab.Brain().ask("co się kończy").text
    assert "Ponizej" in text and "Rowno" not in text
