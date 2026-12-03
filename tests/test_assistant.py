"""Asystentka: okresy, kontekst dopytan, ranking produktow, receptury."""
from __future__ import annotations

from datetime import date

import pytest

from mini_erp import assistant_brain as ab
from mini_erp.models import MATERIAL, PRODUCT


def test_miesiac_bez_roku_to_ostatni_taki_miesiac():
    today = date.today()
    s, e, label = ab.Brain._period(ab.toks("sprzedaż w listopadzie"))
    year = today.year if 11 <= today.month else today.year - 1
    assert (s, e) == (date(year, 11, 1), date(year, 11, 30))
    assert "listopadzie" in label


def test_miesiac_i_rok():
    s, e, _ = ab.Brain._period(ab.toks("sprzedaż w lutym 2024"))
    assert (s, e) == (date(2024, 2, 1), date(2024, 2, 29))


def test_sam_rok():
    s, e, label = ab.Brain._period(ab.toks("ile sprzedałem w 2025"))
    assert (s, e) == (date(2025, 1, 1), date(2025, 12, 31)) and "2025" in label


def test_marza_to_nie_marzec():
    assert ab._month_in(ab.toks("jaka jest marża")) is None
    assert ab._month_in(ab.toks("sprzedaż w marcu")) == 3


@pytest.mark.parametrize("text,general", [
    ("dłużnicy", True), ("kto mi wisi", True), ("co się kończy", True), ("czego brakuje", True),
    ("na ile starczy?", False), ("ile kosztuje?", False), ("ile wisi?", False),
])
def test_pytania_ogolne(text, general):
    assert ab._is_general(ab.toks(text)) is general


@pytest.fixture()
def shop(db):
    from mini_erp.production_service import ProductionService
    from mini_erp.sales_service import SalesService
    prod, sales = ProductionService(), SalesService()
    prod.create_item(name="Drewno", sku="M1", item_type=MATERIAL, unit="kg", stock_quantity=100)
    prod.create_item(name="Budka", sku="P1", item_type=PRODUCT, unit="szt.", stock_quantity=10)
    prod.create_item(name="Karmnik", sku="P2", item_type=PRODUCT, unit="szt.", stock_quantity=10)
    items = {i.sku: i for i in prod.list_items()}
    prod.add_recipe_line(product_id=items["P1"].id, material_id=items["M1"].id, quantity_per_unit=2)
    sales.create_client(name="Kowalski")
    client = sales.list_clients()[0]
    sales.record_sale(client_id=client.id, lines=[{"product_id": items["P1"].id, "quantity": 1, "unit_price": 50},
                                                  {"product_id": items["P2"].id, "quantity": 3, "unit_price": 40}])
    return items


def test_ranking_produktow(shop):
    a = ab.Brain().ask("najlepiej sprzedający się produkt")
    lines = a.text.splitlines()
    first = next(i for i, l in enumerate(lines) if l.startswith("1."))
    assert "Karmnik" in lines[first] and "Budka" in lines[first + 1]


def test_przepis_to_receptura(shop):
    a = ab.Brain().ask("przepis na budkę", force=None)
    assert a.intent == "recipe" and "Drewno" in a.text


def test_ogolne_pytanie_nie_dokleja_poprzedniego_klienta(shop):
    b = ab.Brain()
    b.ask("ile wisi Kowalski")
    a = b.ask("dłużnicy")
    assert "Do zapłaty" in a.text and "Kowalski" in a.text   # lista wszystkich, nie karta jednego klienta
    assert "saldo zero" not in a.text
