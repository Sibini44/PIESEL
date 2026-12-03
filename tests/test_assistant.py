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


# ---------------------------------------------------------------- kontekst, polecenia, nowe pytania

def test_towar_z_pytania_wygrywa_z_kontekstem(shop):
    b = ab.Brain()
    b.ask("ile mam drewna")
    a = b.ask("jaka jest marża na karmnik")
    assert "Drewno" not in a.text and "Karmnik" in a.text


def test_krotkie_dopytanie_dalej_pamieta_towar(shop):
    b = ab.Brain()
    b.ask("ile kosztuje budka")
    a = b.ask("a ile jej mam?")
    assert "Budka" in a.text


def test_obce_slowo_nie_dokleja_towaru(shop):
    b = ab.Brain()
    b.ask("ile mam drewna")
    a = b.ask("ile mam na koncie")
    assert "Drewno" not in a.text


@pytest.mark.parametrize("text,cmd", [
    ("dodaj sprzedaż", "new_sale"), ("zrób kopię zapasową", "backup"), ("nowy zakup", "new_purchase"),
    ("dodaj klienta", "new_client"), ("zamów braki", "restock"),
])
def test_polecenia_otwieraja_okna(shop, text, cmd):
    a = ab.Brain().ask(text)
    assert a.intent == "command" and a.auto[:2] == ("cmd", cmd)


def test_faktura_dla_klienta(shop):
    a = ab.Brain().ask("wystaw fakturę dla Kowalskiego")
    client_id = a.auto[2]
    assert a.auto[1] == "new_sale" and client_id is not None


def test_jak_dodac_recepture_to_instrukcja(shop):
    a = ab.Brain().ask("jak dodać recepturę")
    assert a.intent == "howto" and "Dodaj składnik" in a.text


def test_przypomnienie_z_data(shop):
    a = ab.Brain().ask("przypomnij 15.12 o przeglądzie auta")
    act = a.actions[0]
    assert act[:2] == ("cmd", "remind") and act[2].endswith("-12-15") and act[3] == "Pamiętaj o przeglądzie auta"


def test_sprzedaz_jednego_towaru(shop):
    a = ab.Brain().ask("ile sprzedałem karmników w tym roku")
    assert "Karmnik" in a.text and "120,00" in a.text and "170,00" not in a.text


def test_marza_pomija_sprzedaz_bez_kosztu(shop):
    # Karmnik nie ma zakupu ani receptury -> nieznany koszt, pomijany; Budka liczona z receptury (drewno bez ceny -> tez nieznana)
    a = ab.Brain().ask("jaki mam zysk")
    assert "100%" not in a.text or "Pominąłem" in a.text


def test_co_sie_konczy_uwzglednia_minimum(shop):
    from mini_erp.production_service import ProductionService
    svc = ProductionService()
    item = next(i for i in svc.list_items() if i.sku == "M1")
    from mini_erp.database import connect
    with connect() as conn:
        conn.execute("UPDATE items SET min_quantity = 500 WHERE id = ?", (item.id,))
    a = ab.Brain().ask("co się kończy")
    assert "Poniżej minimum" in a.text and "Drewno" in a.text


def test_porownanie_i_dostawcy_nie_wywracaja(shop):
    b = ab.Brain()
    assert b.ask("porównaj listopad z październikiem").intent == "compare"
    assert b.ask("od kogo najwięcej kupuję").intent == "suppliers"
    assert b.ask("jaka jest wartość magazynu").intent == "stock_value"
    assert b.ask("jak idzie firma").intent == "summary"
