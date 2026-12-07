"""Generator ogloszen: opis bez stanow magazynowych, konkretne sekcje, eksport TXT/PDF."""
from __future__ import annotations

import os

import pytest

from mini_erp.listing_service import build_description, build_title, listing_plain_text


def test_opis_bez_stanow_i_sku():
    text = build_description(name="Budka dla ptaków", condition="nowy", components=["Deska sosnowa"],
                             package="Paczkomat B", weight_kg=1.2, length_cm=30, width_cm=20, height_cm=15,
                             seed="P1", stock=7, unit="szt.", sku="P1")
    assert "Dostępne" not in text
    assert "Stan" not in text
    assert "P1" not in text
    assert "Deska sosnowa" in text
    assert "30 × 20 × 15 cm" in text
    assert "1,2 kg" in text
    assert "Paczkomatem InPost (gabaryt B)" in text


def test_opis_uzywa_cech_zastosowania_i_zestawu():
    text = build_description(name="Budka", highlights="• Impregnowane drewno\n\n- Daszek z papy.",
                             usage="do ogrodu i na balkon", in_box="Budka\nWkręty", seed="X")
    assert "Najważniejsze cechy:\n• Impregnowane drewno\n• Daszek z papy" in text
    assert "Zastosowanie: do ogrodu i na balkon." in text
    assert "W zestawie:\n• Budka\n• Wkręty" in text


def test_stan_tylko_gdy_nie_nowy():
    assert "używany" in build_description(name="X", condition="używany", seed="a")
    assert build_title("Budka", "nowy") == "Budka"
    assert build_title("Budka", "używany") == "Budka — używany"


def test_ten_sam_produkt_ten_sam_tekst_rozne_produkty_rozne_warianty():
    kw = dict(name="Budka", components=["Deska", "Wkręty"])
    assert build_description(seed="P1", **kw) == build_description(seed="P1", **kw)
    variants = {build_description(seed=f"P{i}", **kw).split("\n")[0] for i in range(30)}
    assert len(variants) > 1


def test_faktura_vat_gdy_firma_ma_nip():
    assert "fakturę VAT" in build_description(name="X", seller={"tax_id": "1234567890"})
    assert "fakturę VAT" not in build_description(name="X", seller={})


def test_tekst_do_schowka():
    assert listing_plain_text("Tytuł", "Opis\n", 49.9) == "Tytuł\nCena: 49,90 zł\n\nOpis"


@pytest.fixture()
def listing_rows(db):
    from mini_erp.listing_service import ListingService
    from mini_erp.production_service import ProductionService
    prod = ProductionService()
    prod.create_item(name="Deska sosnowa", sku="M1", item_type="material", unit="szt.", stock_quantity=10)
    prod.create_item(name="Budka", sku="P1", item_type="produkt", unit="szt.", stock_quantity=3)
    items = {i.sku: i for i in prod.list_items()}
    prod.add_recipe_line(product_id=items["P1"].id, material_id=items["M1"].id, quantity_per_unit=2)
    svc = ListingService()
    rows = svc.list_rows()
    rows[0].draft = None
    svc.generate(rows)
    return svc, svc.list_rows()


def test_generowanie_i_nowe_pola_zapisuja_sie(listing_rows):
    svc, rows = listing_rows
    d = rows[0].draft
    assert "Deska sosnowa" in d.description and "Dostępne" not in d.description
    d.highlights, d.usage, d.in_box = "Ręcznie szlifowana", "do ogrodu", "Budka"
    svc.save_draft(d)
    again = svc.list_rows()[0].draft
    assert (again.highlights, again.usage, again.in_box) == ("Ręcznie szlifowana", "do ogrodu", "Budka")
    assert "Ręcznie szlifowana" in svc.describe(svc.list_rows()[0], again)


def test_eksport_txt(listing_rows, tmp_path):
    svc, rows = listing_rows
    path = tmp_path / "o.txt"
    assert svc.export_txt(str(path), rows) == 1
    text = path.read_text(encoding="utf-8")
    assert text.startswith("Budka")
    assert "Deska sosnowa" in text


def test_eksport_pdf(listing_rows, tmp_path):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from ui_qt.listing_export import export_pdf
    _svc, rows = listing_rows
    path = tmp_path / "o.pdf"
    assert export_pdf(str(path), rows) == 1
    assert path.read_bytes()[:5] == b"%PDF-"
