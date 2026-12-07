"""Numeracja dokumentow (FV, KOR): numer raz wydany nie wraca po usunieciu."""
from __future__ import annotations

from datetime import date

import pytest

from mini_erp.models import PRODUCT


@pytest.fixture()
def sale_setup(db):
    from mini_erp.production_service import ProductionService
    from mini_erp.sales_service import SalesService
    prod, sales = ProductionService(), SalesService()
    prod.create_item(name="Budka", sku="P1", item_type=PRODUCT, unit="szt.", stock_quantity=100)
    product = prod.list_items()[0]
    sales.create_client(name="Jan")
    client = sales.list_clients()[0]

    def sell():
        return sales.record_sale(client_id=client.id,
                                 lines=[{"product_id": product.id, "quantity": 1, "unit_price": 10}])
    return sales, sell


def _prefix(series):
    t = date.today()
    return f"{series}/{t.year}/{t.month:02d}/"


def test_kolejne_faktury_maja_kolejne_numery(sale_setup):
    _, sell = sale_setup
    assert sell() == _prefix("FV") + "1"
    assert sell() == _prefix("FV") + "2"


def test_numer_usunietej_ostatniej_faktury_nie_wraca(sale_setup):
    sales, sell = sale_setup
    sell()
    second = sell()
    sales.delete_invoice(second)
    assert sell() == _prefix("FV") + "3"


def test_migracja_ustawia_licznik_od_istniejacych_faktur(db):
    """Baza sprzed licznikow: najwyzszy numer w miesiacu = punkt startu."""
    with db.connect() as conn:
        conn.execute("INSERT INTO clients (id, name) VALUES (1, 'Jan')")
        conn.execute("INSERT INTO items (id, name, sku, item_type, stock_quantity) VALUES (1, 'B', 'P1', 'produkt', 10)")
        for n in ("FV/2025/03/9", "FV/2025/03/10", "FV/2025/04/2"):
            conn.execute("INSERT INTO sales (invoice_number, client_id, product_id, quantity, unit_price, total) "
                         "VALUES (?, 1, 1, 1, 1, 1)", (n,))
        conn.execute("DROP TABLE document_counters")
        conn.execute("DELETE FROM schema_version WHERE version >= 22")

    db.init_db()

    with db.connect() as conn:
        rows = dict(conn.execute("SELECT period, last_number FROM document_counters WHERE series = 'FV'").fetchall())
        assert rows == {"2025/03": 10, "2025/04": 2}
        conn.execute("DELETE FROM sales WHERE invoice_number = 'FV/2025/03/10'")
        assert db.next_document_number(conn, "FV", 2025, 3, "sales", "invoice_number") == "FV/2025/03/11"


def test_licznik_nie_jest_nizszy_niz_istniejace_numery(db):
    """Dokumenty zapisane poza licznikiem (np. stara wersja programu) nie dostana duplikatu."""
    with db.connect() as conn:
        conn.execute("INSERT INTO clients (id, name) VALUES (1, 'Jan')")
        conn.execute("INSERT INTO credit_notes (number, invoice_number, client_id) VALUES ('KOR/2025/05/4', 'FV/x', 1)")
        assert db.next_document_number(conn, "KOR", 2025, 5, "credit_notes", "number") == "KOR/2025/05/5"
