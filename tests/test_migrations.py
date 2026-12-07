"""Migracje: atomowosc, pomijanie istniejacych kolumn, naprawa starych baz, baza nowsza niz kod."""
from __future__ import annotations

import pytest


def _columns(conn, table):
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _version(conn):
    return conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]


def _rewind_to(db, version):
    with db.connect() as conn:
        conn.execute("DELETE FROM schema_version WHERE version > ?", (version,))


def test_split_sql_nie_tnie_srednika_w_tekscie(db):
    stmts = db._split_sql("""
        -- komentarz
        INSERT INTO t VALUES ('a;b');
        CREATE TABLE x (y);
    """)
    assert len(stmts) == 2
    assert "'a;b'" in stmts[0]


def test_istniejaca_kolumna_nie_blokuje_reszty_migracji(db):
    """Dawny blad: migracja 20 (3 kolumny) - gdy pierwsza juz byla, dwie pozostale
    nigdy nie powstawaly, a wersja 20 i tak byla zapisywana."""
    with db.connect() as conn:
        conn.execute("ALTER TABLE production_consumptions DROP COLUMN waste_quantity")
    _rewind_to(db, 19)

    db.init_db()

    with db.connect() as conn:
        assert "waste_percent" in _columns(conn, "recipe_lines")
        assert "waste_quantity" in _columns(conn, "production_consumptions")
        assert "parent_order_id" in _columns(conn, "production_orders")
        assert _version(conn) == max(n for n, _ in db.MIGRATIONS)


def test_naprawa_kolumny_brakujacej_mimo_zapisanej_migracji(db):
    """Baza uszkodzona starym bledem: wersja 20 zapisana, kolumny brak."""
    with db.connect() as conn:
        conn.execute("ALTER TABLE production_consumptions DROP COLUMN waste_quantity")

    db.init_db()

    with db.connect() as conn:
        assert "waste_quantity" in _columns(conn, "production_consumptions")


def test_nieudana_migracja_jest_wycofywana_w_calosci(db, monkeypatch):
    last = max(n for n, _ in db.MIGRATIONS)
    broken = (last + 1, """
        CREATE TABLE tabela_z_polowy_migracji (x INTEGER);
        INSERT INTO tabela_ktorej_nie_ma VALUES (1);
    """)
    monkeypatch.setattr(db, "MIGRATIONS", [*db.MIGRATIONS, broken])

    with pytest.raises(Exception):
        db.init_db()

    with db.connect() as conn:
        assert _version(conn) == last
        exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE name = 'tabela_z_polowy_migracji'").fetchone()
        assert exists is None


def test_przebudowa_items_nie_kasuje_powiazanych_danych(db):
    """Migracja 11 przebudowuje items - klucze obce musza byc wylaczone, inaczej
    DROP TABLE items skasowalby kaskadowo receptury."""
    with db.connect() as conn:
        conn.execute("INSERT INTO items (id, name, sku, item_type) VALUES (1, 'Drewno', 'M1', 'material')")
        conn.execute("INSERT INTO items (id, name, sku, item_type) VALUES (2, 'Budka', 'P1', 'produkt')")
        conn.execute("INSERT INTO recipe_lines (product_id, material_id, quantity_per_unit) VALUES (2, 1, 2)")
    _rewind_to(db, 10)

    db.init_db()

    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM recipe_lines").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 2
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1


def test_schema_ahead(db):
    assert db.schema_ahead() is None
    with db.connect() as conn:
        conn.execute("INSERT INTO schema_version (version) VALUES (999)")
    ahead = db.schema_ahead()
    assert ahead is not None
    assert ahead["db_version"] == 999
    assert ahead["code_version"] == max(n for n, _ in db.MIGRATIONS)


def test_init_db_na_bazie_nowszej_niz_kod_nic_nie_psuje(db):
    with db.connect() as conn:
        conn.execute("INSERT INTO schema_version (version) VALUES (999)")
    db.init_db()
    with db.connect() as conn:
        assert _version(conn) == 999
