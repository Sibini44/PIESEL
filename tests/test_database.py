from __future__ import annotations


def test_init_db_ustawia_najnowsza_migracje(db):
    with db.connect() as conn:
        version = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()[0]
    assert version == max(n for n, _ in db.MIGRATIONS)


def test_init_db_mozna_wywolac_wielokrotnie(db):
    db.init_db()
    db.init_db()
    with db.connect() as conn:
        assert conn.execute("SELECT COUNT(*) FROM items").fetchone()[0] == 0


def test_numery_migracji_sa_unikalne_i_rosnace(db):
    numbers = [n for n, _ in db.MIGRATIONS]
    assert numbers == sorted(set(numbers))
