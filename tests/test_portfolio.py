"""Portfel osobisty: zakupy (transze) w ramach jednego aktywa, srednia cena, laczenie pozycji."""
from __future__ import annotations

import os

import pytest


@pytest.fixture()
def svc(db):
    from mini_erp.portfolio_service import PortfolioService
    s = PortfolioService()
    s.class_id = next(c.id for c in s.list_asset_classes() if c.name == "Akcje")
    return s


def _asset(svc, asset_id):
    return next(a for a in svc.list_assets() if a.id == asset_id)


def test_dokupienie_po_innej_cenie_to_jedno_aktywo(svc):
    aid = svc.create_asset(name="Akcje XYZ", asset_class_id=svc.class_id, quantity=10, purchase_price=100,
                           purchase_date="2026-01-10", current_price=130)
    svc.add_lot(aid, quantity=30, unit_price=120, bought_on="2026-03-05")
    assert len(svc.list_assets()) == 1
    a = _asset(svc, aid)
    assert a.quantity == pytest.approx(40)
    assert a.purchase_price == pytest.approx(115)          # (10*100 + 30*120) / 40
    assert a.purchase_date == "2026-01-10"
    assert a.cost_basis == pytest.approx(4600)
    assert a.current_value == pytest.approx(5200)
    assert svc.portfolio_summary()["total_profit"] == pytest.approx(600)
    lots = svc.list_lots(aid)
    assert [(l.quantity, l.unit_price) for l in lots] == [(10, 100), (30, 120)]
    assert lots[1].profit(a.current_price) == pytest.approx(300)


def test_poprawka_i_usuniecie_zakupu_przelicza_srednia(svc):
    aid = svc.create_asset(name="Złoto", asset_class_id=svc.class_id, quantity=1, purchase_price=100)
    lot = svc.add_lot(aid, quantity=1, unit_price=200)
    svc.update_lot(lot, quantity=3, unit_price=200, bought_on="2026-02-01")
    assert _asset(svc, aid).purchase_price == pytest.approx(175)
    svc.delete_lot(lot)
    assert _asset(svc, aid).quantity == pytest.approx(1)
    assert _asset(svc, aid).purchase_price == pytest.approx(100)


def test_nie_mozna_usunac_jedynego_zakupu(svc):
    from mini_erp.portfolio_service import PortfolioError
    aid = svc.create_asset(name="X", asset_class_id=svc.class_id, quantity=1, purchase_price=1)
    with pytest.raises(PortfolioError):
        svc.delete_lot(svc.list_lots(aid)[0].id)


def test_usuniecie_aktywa_usuwa_zakupy(svc):
    aid = svc.create_asset(name="X", asset_class_id=svc.class_id, quantity=1, purchase_price=1)
    svc.add_lot(aid, quantity=2, unit_price=2)
    svc.delete_asset(aid)
    assert svc.list_lots() == []


def test_laczenie_starych_pozycji(svc):
    a = svc.create_asset(name="Akcje XYZ", asset_class_id=svc.class_id, quantity=10, purchase_price=100)
    b = svc.create_asset(name="Akcje XYZ", asset_class_id=svc.class_id, quantity=10, purchase_price=200)
    svc.update_current_price(b, 250)
    svc.merge_assets(b, [a, b])
    assets = svc.list_assets()
    assert len(assets) == 1 and assets[0].id == b
    assert assets[0].quantity == pytest.approx(20)
    assert assets[0].purchase_price == pytest.approx(150)
    assert assets[0].current_price == pytest.approx(250)
    assert len(svc.list_lots(b)) == 2


def test_find_asset_ignoruje_wielkosc_liter_i_spacje(svc):
    aid = svc.create_asset(name="Akcje  XYZ", asset_class_id=svc.class_id, quantity=1, purchase_price=1)
    assert svc.find_asset("akcje xyz", svc.class_id).id == aid
    other = next(c.id for c in svc.list_asset_classes() if c.name == "Krypto")
    assert svc.find_asset("akcje xyz", other) is None


def test_migracja_tworzy_zakup_dla_starych_aktywow(db, svc):
    with db.connect() as conn:
        conn.execute("INSERT INTO portfolio_assets (name, asset_class_id, quantity, purchase_price, purchase_date, "
                     "current_price) VALUES ('Stare', ?, 5, 40, '2025-05-05', 50)", (svc.class_id,))
        conn.execute("DROP TABLE portfolio_lots")
        conn.execute("DELETE FROM schema_version WHERE version >= 23")
    db.init_db()
    a = svc.list_assets()[0]
    lots = svc.list_lots(a.id)
    assert [(l.quantity, l.unit_price, l.bought_on) for l in lots] == [(5, 40, "2025-05-05")]


def test_sprzedaz_czesci_liczy_fifo(svc):
    aid = svc.create_asset(name="XYZ", asset_class_id=svc.class_id, quantity=10, purchase_price=100,
                           purchase_date="2026-01-01", current_price=150)
    svc.add_lot(aid, quantity=10, unit_price=200, bought_on="2026-02-01")
    assert svc.fifo_cost(aid, 15) == pytest.approx(10 * 100 + 5 * 200)
    sid = svc.sell_asset(aid, quantity=15, unit_price=250, fee=10, sold_on="2026-05-05")
    sale = svc.list_sales()[0]
    assert sale.id == sid and sale.asset_id == aid
    assert sale.cost_basis == pytest.approx(2000)
    assert sale.profit == pytest.approx(15 * 250 - 10 - 2000)
    a = _asset(svc, aid)
    assert a.quantity == pytest.approx(5) and a.purchase_price == pytest.approx(200)


def test_sprzedaz_calosci_usuwa_aktywo_a_cofniecie_przywraca(svc):
    aid = svc.create_asset(name="XYZ", asset_class_id=svc.class_id, quantity=10, purchase_price=100,
                           purchase_date="2026-01-01")
    svc.add_lot(aid, quantity=10, unit_price=200, bought_on="2026-02-01")
    sid = svc.sell_asset(aid, quantity=20, unit_price=300)
    assert svc.list_assets() == []
    sale = svc.list_sales()[0]
    assert sale.asset_id is None and sale.asset_name == "XYZ" and sale.profit == pytest.approx(3000)
    new_id = svc.delete_sale(sid)
    a = _asset(svc, new_id)
    assert a.name == "XYZ" and a.asset_class_id == svc.class_id and a.quantity == pytest.approx(20)
    assert [(l.quantity, l.unit_price, l.bought_on) for l in svc.list_lots(new_id)] == [
        (10, 100, "2026-01-01"), (10, 200, "2026-02-01")]
    assert svc.list_sales() == []


def test_cofniecie_czesciowej_sprzedazy(svc):
    aid = svc.create_asset(name="XYZ", asset_class_id=svc.class_id, quantity=10, purchase_price=100)
    svc.add_lot(aid, quantity=10, unit_price=200)
    sid = svc.sell_asset(aid, quantity=12, unit_price=1)
    svc.delete_sale(sid)
    assert _asset(svc, aid).quantity == pytest.approx(20)
    assert _asset(svc, aid).purchase_price == pytest.approx(150)


def test_nie_mozna_sprzedac_wiecej_niz_jest(svc):
    aid = svc.create_asset(name="XYZ", asset_class_id=svc.class_id, quantity=1, purchase_price=1)
    with pytest.raises(ValueError):
        svc.sell_asset(aid, quantity=2, unit_price=1)


def test_konto_odsetkowe_kapitalizacja_bez_podwojnego_zysku(svc):
    acc = svc.create_interest_account("Konto oszczędnościowe", 10_000, opened_on="2026-01-01")
    svc.add_income(acc, amount=50, capitalize=True, received_on="2026-03-31")
    svc.add_income(acc, amount=20, received_on="2026-04-30")          # wyplacone na inne konto
    a = _asset(svc, acc)
    assert a.asset_class_name == "Konta odsetkowe"
    assert a.current_value == pytest.approx(10_050) and a.profit == pytest.approx(0)
    svc.sell_asset(acc, quantity=3_000, unit_price=1)                   # wyplata - bez zysku
    rep = svc.profit_report(2026)
    assert rep["categories"]["odsetki"]["profit"] == pytest.approx(70)
    assert rep["categories"]["aktywa"]["profit"] == pytest.approx(0)
    inc = svc.list_income()[0]
    svc.delete_income(inc.id)
    assert _asset(svc, acc).quantity == pytest.approx(7_000)


def test_raport_zyskow_rozdziela_kategorie(svc):
    from mini_erp.production_service import ProductionService
    from mini_erp.purchase_service import PurchaseService
    from mini_erp.sales_service import SalesService
    prod, sales = ProductionService(), SalesService()
    prod.create_item(name="Towar", sku="T1", item_type="material", unit="szt.", stock_quantity=0)
    item = next(i for i in prod.list_items() if i.sku == "T1")
    PurchaseService().create_purchase(supplier="Hurt", item_id=item.id, quantity=10, unit_cost=5, note="")
    sales.create_client(name="Klient")
    sales.record_sale(client_id=sales.list_clients()[0].id,
                      lines=[{"product_id": item.id, "quantity": 4, "unit_price": 20}])

    aid = svc.create_asset(name="XYZ", asset_class_id=svc.class_id, quantity=2, purchase_price=100, current_price=120)
    svc.sell_asset(aid, quantity=1, unit_price=150)
    acc = svc.create_interest_account("Lokata", 1000)
    svc.add_income(acc, amount=12.5)

    rep = svc.profit_report()
    c = rep["categories"]
    assert c["sprzedaz"]["profit"] == pytest.approx(4 * 20 - 4 * 5)
    assert c["aktywa"]["profit"] == pytest.approx(50)
    assert c["odsetki"]["profit"] == pytest.approx(12.5)
    assert rep["total_profit"] == pytest.approx(60 + 50 + 12.5)
    assert rep["unrealized"] == pytest.approx(20)
    assert svc.profit_report(1999)["total_profit"] == 0


def test_laczenie_przenosi_sprzedaze_i_odsetki(svc):
    a = svc.create_asset(name="EDO", asset_class_id=svc.class_id, quantity=10, purchase_price=100)
    b = svc.create_asset(name="EDO", asset_class_id=svc.class_id, quantity=10, purchase_price=100)
    svc.sell_asset(a, quantity=1, unit_price=110)
    svc.add_income(a, amount=5)
    svc.merge_assets(b, [a, b])
    assert svc.list_sales()[0].asset_id == b and svc.list_income()[0].asset_id == b


def test_okno_dodania_dopisuje_zakup_do_istniejacego(svc):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from ui_qt.dialogs.portfolio import AssetDialog, PortfolioManageDialog
    aid = svc.create_asset(name="Akcje XYZ", asset_class_id=svc.class_id, quantity=10, purchase_price=100)
    dlg = AssetDialog(svc)
    dlg.name_edit.setText("akcje xyz")
    dlg.class_combo.setCurrentIndex(dlg.class_combo.findData(svc.class_id))
    assert "dopisany" in dlg._existing_hint.text()
    dlg.qty_spin.setValue(10)
    dlg.price_spin.setValue(300)
    dlg._save()
    assert len(svc.list_assets()) == 1
    assert _asset(svc, aid).purchase_price == pytest.approx(200)

    win = PortfolioManageDialog(svc)
    win.refresh(expand=aid)
    top = win._tree.topLevelItem(0)
    assert top.childCount() == 2 and top.isExpanded()


def test_okna_sprzedazy_odsetek_i_zyskow(svc):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from ui_qt.dialogs.portfolio import IncomeDialog, ProfitsDialog, SellDialog
    aid = svc.create_asset(name="XYZ", asset_class_id=svc.class_id, quantity=10, purchase_price=100, current_price=120)
    dlg = SellDialog(svc, _asset(svc, aid))
    dlg.qty_spin.setValue(4)
    assert "+80,00" in dlg._preview.text().replace("\xa0", "")
    dlg._save()
    svc.sell_asset(aid, **dlg.values)
    acc = svc.create_interest_account("Konto", 1000)
    idlg = IncomeDialog(_asset(svc, acc))
    assert idlg.capitalize_check.isChecked()
    idlg.amount_spin.setValue(7)
    idlg._save()
    svc.add_income(acc, **idlg.values)
    ddlg = IncomeDialog(_asset(svc, aid), "dywidenda")
    ddlg.amount_spin.setValue(8.1)
    ddlg.tax_spin.setValue(1.9)
    assert "10,00" in ddlg._gross.text()
    ddlg._save()
    assert ddlg.values["capitalize"] is False
    svc.add_income(aid, **ddlg.values)
    win = ProfitsDialog(svc)
    win._year_combo.setCurrentIndex(0)                       # caly okres
    assert win._cats.topLevelItemCount() == 5               # 4 kategorie + razem
    assert [win._hist.topLevelItem(i).childCount() for i in range(3)] == [1, 1, 1]
    win._hist.setCurrentItem(win._hist.topLevelItem(0).child(0))
    assert win._undo_btn.isEnabled()


def test_dywidendy_osobna_kategoria_i_wynik_na_aktywie(svc):
    aid = svc.create_asset(name="PKO", asset_class_id=svc.class_id, quantity=10, purchase_price=40,
                           purchase_date="2026-01-01", current_price=50)
    svc.add_income(aid, kind="dywidenda", amount=16.2, tax=3.8, received_on="2026-06-20", note="2 zł/akcję")
    svc.sell_asset(aid, quantity=5, unit_price=60, sold_on="2026-07-01")
    a = _asset(svc, aid)
    assert a.purchase_price == pytest.approx(40)            # dywidenda nie zmienia ceny zakupu
    rep = svc.profit_report(date_from="2026-06-01", date_to="2026-06-30")
    assert rep["categories"]["dywidendy"]["profit"] == pytest.approx(16.2)
    assert rep["categories"]["dywidendy"]["tax"] == pytest.approx(3.8)
    assert rep["categories"]["aktywa"]["count"] == 0         # sprzedaz byla w lipcu
    rep = svc.profit_report(2026)
    assert rep["by_asset"]["PKO"] == {"aktywa": pytest.approx(100), "dywidendy": pytest.approx(16.2),
                                      "odsetki": 0.0, "total": pytest.approx(116.2)}
    assert svc.list_income()[0].gross == pytest.approx(20)


def test_raporty_html_i_okno_raportow(svc):
    from datetime import date
    from mini_erp import report_service as rs
    aid = svc.create_asset(name="Akcje <XYZ>", asset_class_id=svc.class_id, quantity=10, purchase_price=100,
                           purchase_date="2026-01-01", current_price=130)
    svc.add_lot(aid, quantity=5, unit_price=110, bought_on="2026-02-01")
    svc.add_income(aid, kind="dywidenda", amount=8, tax=2, received_on="2026-03-01")
    svc.sell_asset(aid, quantity=3, unit_price=150, sold_on="2026-04-01")
    acc = svc.create_interest_account("Lokata", 5000, opened_on="2026-01-01")
    svc.add_income(acc, amount=40, received_on="2026-05-01", capitalize=True)

    html = rs.report_zyski(date(2026, 1, 1), date(2026, 12, 31))
    for text in ("Dywidendy", "Odsetki", "Sprzedaż aktywów", "Wynik na aktywach", "Akcje &lt;XYZ&gt;", "Lokata"):
        assert text in html
    assert "<XYZ>" not in html
    assert "Brak sprzedaży" in rs.report_zyski(date(2020, 1, 1), date(2020, 12, 31))
    port = rs.report_portfel()
    assert "Struktura wg klas" in port and "zakup 01.02.2026" in port and "Konta odsetkowe" in port

    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    from PySide6.QtWidgets import QApplication
    QApplication.instance() or QApplication([])
    from ui_qt.dialogs.system import ReportDialog
    dlg = ReportDialog(initial_key="zyski", initial_preset="Od początku")
    assert dlg._current_key() == "zyski" and "Wynik na aktywach" in dlg._current_html
    dlg = ReportDialog(initial_key="portfel")
    assert "Struktura wg klas" in dlg._current_html and not dlg._period_box.isVisibleTo(dlg)
