from __future__ import annotations

import logging
import re
import shutil
import sqlite3
from pathlib import Path
from datetime import datetime

from mini_erp.paths import get_app_dir

log = logging.getLogger(__name__)

# Baza danych w folderze "data" OBOK pliku .exe (tryb przenosny, bez UAC).
# Skopiowanie calego folderu z aplikacja przenosi rowniez baze danych.
DATABASE_PATH = get_app_dir() / "mini_erp.sqlite3"


class _ClosingConnection(sqlite3.Connection):
    """`with connect() as c:` - na koncu bloku commit (albo rollback przy wyjatku), a potem
    ZAMKNIECIE polaczenia. Zwykly sqlite3.Connection tylko zatwierdza i zostawia otwarte
    polaczenie do czasu sprzatniecia przez GC (setki otwartych uchwytow do pliku bazy)."""

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


def connect() -> sqlite3.Connection:
    connection = sqlite3.connect(DATABASE_PATH, factory=_ClosingConnection)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# ---------------------------------------------------------------------------
# Migracje schematu bazy danych
#
# Kazda migracja to para (numer, SQL). Numer musi byc unikalny i rosnacy.
# Przy dodawaniu nowej funkcji wymagajacej zmiany schematu: dopisz nowy
# wpis na KONIEC listy - nigdy nie modyfikuj istniejacych.
#
# Migracje sa wykonywane automatycznie przy starcie aplikacji przez init_db().
# Baza przechowuje numer ostatnio zastosowanej migracji w tabeli schema_version.
# ---------------------------------------------------------------------------

MIGRATIONS: list[tuple[int, str]] = [
    # v1: dodanie kolumny client_id do purchases
    #     (dla baz z pierwszej wersji aplikacji ktore jej nie mialy)
    (1, "ALTER TABLE purchases ADD COLUMN client_id INTEGER REFERENCES clients(id)"),

    # v2: kolumna na zdjecie/ikone pozycji magazynowej (widok kafelkowy)
    (2, "ALTER TABLE items ADD COLUMN image_path TEXT"),

    # v3/v4: logistics_service.py zaklada te kolumny (cena jednostkowa
    # pozycji logistycznej + koszt pojedynczego wpisu zuzycia), ale nigdy
    # nie bylo dla nich migracji - CREATE TABLE powyzej ich nie ma.
    (3, "ALTER TABLE logistics_items ADD COLUMN cost_per_unit REAL NOT NULL DEFAULT 0"),
    (4, "ALTER TABLE logistics_usage ADD COLUMN cost REAL NOT NULL DEFAULT 0"),

    # v5: powtorzona proba dodania image_path pod nowym numerem - na wypadek
    # gdyby baza miala juz zapisane "wersja 2 wykonana" bez realnego dodania
    # kolumny (np. z powodu wczesniejszej niezgodnosci plikow). Bezpieczne:
    # jesli kolumna juz istnieje, _run_migrations lapie "duplicate column"
    # i po prostu pomija.
    (5, "ALTER TABLE items ADD COLUMN image_path TEXT"),

    # v6: sales.invoice_number mialo UNIQUE, co uniemozliwia kilku pozycjom
    # (wierszom) dzielenie jednego numeru faktury - a to jest wlasnie sens
    # faktur wielopozycyjnych. SQLite nie pozwala usunac UNIQUE samym ALTER
    # TABLE, wiec przebudowujemy cala tabele (kopia bez UNIQUE -> podmiana).
    # Indeks (nie-unikalny) zostaje, bo invoice_number i tak jest czesto
    # wyszukiwane (auto-numeracja, ewentualne grupowanie po fakturze).
    (6, """
        CREATE TABLE sales_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_number TEXT NOT NULL,
            client_id INTEGER NOT NULL REFERENCES clients(id),
            product_id INTEGER NOT NULL REFERENCES items(id),
            quantity REAL NOT NULL CHECK (quantity > 0),
            unit_price REAL NOT NULL CHECK (unit_price >= 0),
            total REAL NOT NULL CHECK (total >= 0),
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );
        INSERT INTO sales_new (id, invoice_number, client_id, product_id, quantity, unit_price, total, note, created_at)
            SELECT id, invoice_number, client_id, product_id, quantity, unit_price, total, note, created_at FROM sales;
        DROP TABLE sales;
        ALTER TABLE sales_new RENAME TO sales;
        CREATE INDEX IF NOT EXISTS idx_sales_invoice_number ON sales(invoice_number);
    """),

    # v7: system zadan pobocznych (questy) - narazie tabela questow + log
    # postepu + XP gracza. Tabele NPC/dialogow mentora dojda w kolejnej
    # migracji, gdy dojdziemy do warstwy prezentacji.
    (7, """
        CREATE TABLE IF NOT EXISTS quests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            quest_type TEXT NOT NULL CHECK (quest_type IN ('sell', 'produce')),
            target_product_id INTEGER NOT NULL REFERENCES items(id),
            target_qty REAL NOT NULL CHECK (target_qty > 0),
            progress_qty REAL NOT NULL DEFAULT 0,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'completed', 'failed')),
            deadline TEXT,
            reward_xp INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            completed_at TEXT
        );

        CREATE TABLE IF NOT EXISTS quest_progress_log (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            quest_id INTEGER NOT NULL REFERENCES quests(id) ON DELETE CASCADE,
            delta_qty REAL NOT NULL,
            source_event TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS player_progress (
            id INTEGER PRIMARY KEY CHECK (id = 1),
            xp INTEGER NOT NULL DEFAULT 0,
            level INTEGER NOT NULL DEFAULT 1
        );

        INSERT OR IGNORE INTO player_progress (id, xp, level) VALUES (1, 0, 1);
    """),

    # v8: obrazek questa (wyswietlany w zakladce Questy i w popupie osiagniecia)
    (8, "ALTER TABLE quests ADD COLUMN icon_path TEXT"),

    # v9: prog niskiego stanu magazynowego - 0 (domyslnie) = brak alertu dla
    # danej pozycji, uzytkownik ustawia recznie ile ma byc minimum.
    (9, "ALTER TABLE items ADD COLUMN min_quantity REAL NOT NULL DEFAULT 0"),

    # v10: moduly finansowe - Treasury (konta/transakcje firmowe) i Portfel
    # osobisty (klasy aktywow, wycena). Dwa niezalezne obiegi, celowo bez
    # wspolnych tabel z reszta ERP - to osobna warstwa finansowa, nie
    # rozszerzenie sales/purchases.
    (10, """
        CREATE TABLE IF NOT EXISTS treasury_accounts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            account_type TEXT NOT NULL DEFAULT 'bank' CHECK (account_type IN ('bank', 'gotowka')),
            opening_balance REAL NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT ''
        );

        CREATE TABLE IF NOT EXISTS treasury_transactions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            account_id INTEGER NOT NULL REFERENCES treasury_accounts(id) ON DELETE CASCADE,
            date TEXT NOT NULL DEFAULT (date('now', 'localtime')),
            direction TEXT NOT NULL CHECK (direction IN ('przychod', 'koszt')),
            amount REAL NOT NULL CHECK (amount > 0),
            category TEXT NOT NULL DEFAULT '',
            is_tax_deductible INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );

        CREATE TABLE IF NOT EXISTS asset_classes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE
        );

        CREATE TABLE IF NOT EXISTS portfolio_assets (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            asset_class_id INTEGER NOT NULL REFERENCES asset_classes(id),
            quantity REAL NOT NULL DEFAULT 1 CHECK (quantity > 0),
            purchase_price REAL NOT NULL CHECK (purchase_price >= 0),
            purchase_date TEXT NOT NULL DEFAULT (date('now', 'localtime')),
            current_price REAL NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            note TEXT NOT NULL DEFAULT ''
        );

        INSERT OR IGNORE INTO asset_classes (name) VALUES
            ('Akcje'), ('Obligacje'), ('Nieruchomosci'), ('Gotowka'), ('Krypto'), ('Inne');
    """),

    # v11: nowy typ pozycji "usluga" (pozycja bez stanu). items.item_type ma
    # CHECK tylko na ('material','produkt'), a SQLite nie pozwala zmienic
    # ograniczenia przez ALTER, wiec przebudowujemy tabele (procedura z
    # dokumentacji SQLite). Klucze obce MUSZA byc wylaczone na czas przebudowy:
    # inaczej DROP TABLE items skasowalby kaskadowo recepty i ceny. Ten PRAGMA
    # dziala, bo executescript najpierw zatwierdza otwarta transakcje.
    (11, """
        PRAGMA foreign_keys = OFF;
        CREATE TABLE items_new (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            sku TEXT NOT NULL UNIQUE,
            item_type TEXT NOT NULL CHECK (item_type IN ('material', 'produkt', 'usluga')),
            unit TEXT NOT NULL DEFAULT 'szt.',
            stock_quantity REAL NOT NULL DEFAULT 0,
            image_path TEXT,
            min_quantity REAL NOT NULL DEFAULT 0
        );
        INSERT INTO items_new (id, name, sku, item_type, unit, stock_quantity, image_path, min_quantity)
            SELECT id, name, sku, item_type, unit, stock_quantity, image_path, min_quantity FROM items;
        DROP TABLE items;
        ALTER TABLE items_new RENAME TO items;
        PRAGMA foreign_keys = ON;
    """),

    # Naleznosci: termin platnosci faktury + wplaty (takze czesciowe).
    # Faktury sprzed tej migracji uznajemy za rozliczone ("saldo poczatkowe"),
    # zeby po aktualizacji nie pojawila sie lista starych "zaleglosci".
    (12, """
        CREATE TABLE IF NOT EXISTS invoice_terms (
            invoice_number TEXT PRIMARY KEY,
            due_date TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS invoice_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_number TEXT NOT NULL,
            amount REAL NOT NULL CHECK (amount > 0),
            paid_at TEXT NOT NULL DEFAULT (date('now', 'localtime')),
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_invoice_payments_invoice ON invoice_payments (invoice_number);
        INSERT OR IGNORE INTO invoice_terms (invoice_number, due_date)
            SELECT invoice_number, date(MIN(created_at)) FROM sales GROUP BY invoice_number;
        INSERT INTO invoice_payments (invoice_number, amount, paid_at, note)
            SELECT invoice_number, SUM(total), date(MIN(created_at)), 'Saldo początkowe'
            FROM sales GROUP BY invoice_number HAVING SUM(total) > 0;
    """),

    # Zamowienia klientow: rezerwuja towar, a po realizacji tworza fakture
    (13, """
        CREATE TABLE IF NOT EXISTS customer_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT NOT NULL UNIQUE,
            client_id INTEGER NOT NULL REFERENCES clients(id),
            status TEXT NOT NULL DEFAULT 'nowe'
                CHECK (status IN ('nowe', 'potwierdzone', 'zrealizowane', 'anulowane')),
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            due_date TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            invoice_number TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS customer_order_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES customer_orders(id) ON DELETE CASCADE,
            product_id INTEGER NOT NULL REFERENCES items(id),
            quantity REAL NOT NULL CHECK (quantity > 0),
            unit_price REAL NOT NULL CHECK (unit_price >= 0)
        );
        CREATE INDEX IF NOT EXISTS idx_customer_order_lines_order ON customer_order_lines (order_id);
    """),

    # Zobowiazania wobec dostawcow (termin + platnosci per zakup) i zamowienia do dostawcow.
    # Zakupy sprzed tej migracji uznajemy za oplacone ("saldo poczatkowe").
    (14, """
        CREATE TABLE IF NOT EXISTS purchase_terms (
            purchase_id INTEGER PRIMARY KEY,
            due_date TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS purchase_payments (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            purchase_id INTEGER NOT NULL,
            amount REAL NOT NULL CHECK (amount > 0),
            paid_at TEXT NOT NULL DEFAULT (date('now', 'localtime')),
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_purchase_payments_purchase ON purchase_payments (purchase_id);
        INSERT OR IGNORE INTO purchase_terms (purchase_id, due_date)
            SELECT id, date(created_at) FROM purchases;
        INSERT INTO purchase_payments (purchase_id, amount, paid_at, note)
            SELECT id, total, date(created_at), 'Saldo początkowe' FROM purchases WHERE total > 0;

        CREATE TABLE IF NOT EXISTS supplier_orders (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT NOT NULL UNIQUE,
            supplier TEXT NOT NULL,
            client_id INTEGER REFERENCES clients(id),
            status TEXT NOT NULL DEFAULT 'zlozone' CHECK (status IN ('zlozone', 'przyjete', 'anulowane')),
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS supplier_order_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            order_id INTEGER NOT NULL REFERENCES supplier_orders(id) ON DELETE CASCADE,
            item_id INTEGER NOT NULL REFERENCES items(id),
            quantity REAL NOT NULL CHECK (quantity > 0),
            unit_cost REAL NOT NULL CHECK (unit_cost >= 0)
        );
        CREATE INDEX IF NOT EXISTS idx_supplier_order_lines_order ON supplier_order_lines (order_id);
    """),

    # Inwentaryzacja: migawka stanow w chwili utworzenia spisu + policzone ilosci
    (15, """
        CREATE TABLE IF NOT EXISTS stock_counts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT NOT NULL UNIQUE,
            status TEXT NOT NULL DEFAULT 'otwarta' CHECK (status IN ('otwarta', 'zatwierdzona', 'anulowana')),
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
            approved_at TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS stock_count_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            count_id INTEGER NOT NULL REFERENCES stock_counts(id) ON DELETE CASCADE,
            item_id INTEGER NOT NULL REFERENCES items(id),
            system_qty REAL NOT NULL,
            counted_qty REAL CHECK (counted_qty IS NULL OR counted_qty >= 0),
            unit_value REAL NOT NULL DEFAULT 0
        );
        CREATE INDEX IF NOT EXISTS idx_stock_count_lines_count ON stock_count_lines (count_id);
    """),

    # Zwroty i korekty faktur sprzedazy (dokument KOR/RRRR/MM/N)
    (16, """
        CREATE TABLE IF NOT EXISTS credit_notes (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT NOT NULL UNIQUE,
            invoice_number TEXT NOT NULL,
            client_id INTEGER NOT NULL REFERENCES clients(id),
            kind TEXT NOT NULL DEFAULT 'zwrot' CHECK (kind IN ('zwrot', 'korekta')),
            restock INTEGER NOT NULL DEFAULT 0,
            reason TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );
        CREATE TABLE IF NOT EXISTS credit_note_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            note_id INTEGER NOT NULL REFERENCES credit_notes(id) ON DELETE CASCADE,
            sale_id INTEGER NOT NULL REFERENCES sales(id),
            product_id INTEGER NOT NULL REFERENCES items(id),
            quantity REAL NOT NULL DEFAULT 0 CHECK (quantity >= 0),
            total REAL NOT NULL CHECK (total > 0)
        );
        CREATE INDEX IF NOT EXISTS idx_credit_note_lines_note ON credit_note_lines (note_id);
        CREATE INDEX IF NOT EXISTS idx_credit_note_lines_sale ON credit_note_lines (sale_id);
    """),

    # Widok sprzedazy netto: pozycje faktur + pozycje korekt (ujemne, z data korekty). Raporty, KPI i eksport
    # czytaja z niego zamiast z surowej tabeli sales, wiec zwroty/korekty obnizaja przychod od dnia korekty.
    (17, """
        DROP VIEW IF EXISTS sales_net;
        CREATE VIEW sales_net AS
            SELECT id, invoice_number, client_id, product_id, quantity, unit_price, total, note, created_at
            FROM sales
            UNION ALL
            SELECT -l.id, n.number, n.client_id, l.product_id, -l.quantity,
                   CASE WHEN l.quantity > 0 THEN l.total / l.quantity ELSE 0 END,
                   -l.total, n.reason, n.created_at
            FROM credit_note_lines l JOIN credit_notes n ON n.id = l.note_id;
    """),

    # Cele finansowe (zakladka Questy): przychod, wynik, marza, limit zaleglosci - z terminem koncowym.
    (18, """
        CREATE TABLE IF NOT EXISTS goals (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            goal_type TEXT NOT NULL CHECK (goal_type IN ('revenue', 'result', 'margin_pct', 'overdue_max')),
            target REAL NOT NULL CHECK (target >= 0),
            date_from TEXT NOT NULL,
            date_to TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );
    """),

    # Wiele magazynow + dokumenty magazynowe MM (przesuniecie) i RW (rozchod wewnetrzny).
    # items.stock_quantity zostaje stanem lacznym; stan magazynu glownego = stan laczny - suma stanow pozostalych
    # magazynow (tabela stock_locations trzyma ilosci tylko dla magazynow niegłownych oraz lokalizacje tekstowe).
    (19, """
        CREATE TABLE IF NOT EXISTS warehouses (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            is_main INTEGER NOT NULL DEFAULT 0,
            note TEXT NOT NULL DEFAULT ''
        );
        INSERT OR IGNORE INTO warehouses (name, is_main) VALUES ('Magazyn główny', 1);
        CREATE TABLE IF NOT EXISTS stock_locations (
            item_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
            warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
            quantity REAL NOT NULL DEFAULT 0 CHECK (quantity >= 0),
            location TEXT NOT NULL DEFAULT '',
            PRIMARY KEY (item_id, warehouse_id)
        );
        CREATE TABLE IF NOT EXISTS stock_documents (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            number TEXT NOT NULL UNIQUE,
            doc_type TEXT NOT NULL CHECK (doc_type IN ('MM', 'RW')),
            warehouse_id INTEGER NOT NULL REFERENCES warehouses(id),
            to_warehouse_id INTEGER REFERENCES warehouses(id),
            reason TEXT NOT NULL DEFAULT '',
            note TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
        );
        CREATE TABLE IF NOT EXISTS stock_document_lines (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            document_id INTEGER NOT NULL REFERENCES stock_documents(id) ON DELETE CASCADE,
            item_id INTEGER NOT NULL REFERENCES items(id),
            quantity REAL NOT NULL CHECK (quantity > 0)
        );
    """),

    # (20, ...) kolejne migracje dopisuj tu
    # Tabele floty - nie wymagaja ALTER (tworzone przez CREATE IF NOT EXISTS powyzej)

    # Receptury wielopoziomowe i odpad: odpad % w linii receptury, odpad w zapisie zuzycia
    # oraz powiazanie zlecenia-polproduktu ze zleceniem glownym.
    (20, """
        ALTER TABLE recipe_lines ADD COLUMN waste_percent REAL NOT NULL DEFAULT 0;
        ALTER TABLE production_consumptions ADD COLUMN waste_quantity REAL NOT NULL DEFAULT 0;
        ALTER TABLE production_orders ADD COLUMN parent_order_id INTEGER REFERENCES production_orders(id) ON DELETE SET NULL;
    """),

    # Produkcja zbiorcza: kilka produktow z jednego zestawu materialow (zlecenia wspolnej partii).
    (21, """
        ALTER TABLE production_orders ADD COLUMN batch_id INTEGER;
    """),

    # Liczniki numerow dokumentow (FV, KOR). Numer nigdy sie nie cofa - takze po usunieciu
    # ostatniej faktury - wiec raz wydany numer nie trafi drugi raz do innego klienta.
    # Liczniki startuja od najwyzszych numerow juz zapisanych w bazie.
    (22, """
        CREATE TABLE IF NOT EXISTS document_counters (
            series TEXT NOT NULL,
            period TEXT NOT NULL,
            last_number INTEGER NOT NULL DEFAULT 0,
            PRIMARY KEY (series, period)
        );
        INSERT OR IGNORE INTO document_counters (series, period, last_number)
            SELECT 'FV', substr(invoice_number, 4, 7), MAX(CAST(substr(invoice_number, 12) AS INTEGER))
            FROM sales WHERE invoice_number GLOB 'FV/[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9]*'
            GROUP BY substr(invoice_number, 4, 7);
        INSERT OR IGNORE INTO document_counters (series, period, last_number)
            SELECT 'KOR', substr(number, 5, 7), MAX(CAST(substr(number, 13) AS INTEGER))
            FROM credit_notes WHERE number GLOB 'KOR/[0-9][0-9][0-9][0-9]/[0-9][0-9]/[0-9]*'
            GROUP BY substr(number, 5, 7);
    """),

    # Portfel osobisty: zakupy (transze) w ramach jednego aktywa - dokupienie akcji po innej cenie
    # nie tworzy osobnej pozycji. portfolio_assets.quantity / purchase_price / purchase_date sa od teraz
    # wyliczane z transz (suma / srednia wazona / najwczesniejsza data). Kazde dotychczasowe aktywo
    # dostaje jedna transze z dotychczasowymi danymi.
    (23, """
        CREATE TABLE IF NOT EXISTS portfolio_lots (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER NOT NULL REFERENCES portfolio_assets(id) ON DELETE CASCADE,
            quantity REAL NOT NULL CHECK (quantity > 0),
            unit_price REAL NOT NULL CHECK (unit_price >= 0),
            bought_on TEXT NOT NULL DEFAULT (date('now', 'localtime')),
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_portfolio_lots_asset ON portfolio_lots (asset_id);
        INSERT INTO portfolio_lots (asset_id, quantity, unit_price, bought_on)
            SELECT id, quantity, purchase_price, purchase_date FROM portfolio_assets;
    """),

    # v24: sprzedaz aktywow (FIFO po zakupach) i dochody z aktywow (odsetki; dywidendy - na przyszlosc).
    # Sprzedaz trzyma nazwe/klase aktywa na wypadek usuniecia aktywa (pelna sprzedaz usuwa pozycje) oraz
    # zuzyte zakupy w portfolio_sale_parts - z nich sprzedaz da sie cofnac. Nowa klasa "Konta odsetkowe".
    (24, """
        CREATE TABLE IF NOT EXISTS portfolio_sales (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER REFERENCES portfolio_assets(id) ON DELETE SET NULL,
            asset_name TEXT NOT NULL,
            asset_class_id INTEGER,
            asset_class_name TEXT NOT NULL DEFAULT '',
            quantity REAL NOT NULL CHECK (quantity > 0),
            unit_price REAL NOT NULL CHECK (unit_price >= 0),
            fee REAL NOT NULL DEFAULT 0 CHECK (fee >= 0),
            cost_basis REAL NOT NULL,
            sold_on TEXT NOT NULL DEFAULT (date('now', 'localtime')),
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE TABLE IF NOT EXISTS portfolio_sale_parts (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            sale_id INTEGER NOT NULL REFERENCES portfolio_sales(id) ON DELETE CASCADE,
            lot_id INTEGER REFERENCES portfolio_lots(id) ON DELETE SET NULL,
            quantity REAL NOT NULL,
            unit_price REAL NOT NULL,
            bought_on TEXT NOT NULL,
            note TEXT NOT NULL DEFAULT ''
        );
        CREATE INDEX IF NOT EXISTS idx_portfolio_sale_parts_sale ON portfolio_sale_parts (sale_id);
        CREATE TABLE IF NOT EXISTS portfolio_income (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            asset_id INTEGER REFERENCES portfolio_assets(id) ON DELETE SET NULL,
            asset_name TEXT NOT NULL DEFAULT '',
            kind TEXT NOT NULL DEFAULT 'odsetki' CHECK (kind IN ('odsetki', 'dywidenda')),
            amount REAL NOT NULL CHECK (amount > 0),
            received_on TEXT NOT NULL DEFAULT (date('now', 'localtime')),
            lot_id INTEGER REFERENCES portfolio_lots(id) ON DELETE SET NULL,
            note TEXT NOT NULL DEFAULT ''
        );
        INSERT OR IGNORE INTO asset_classes (name) VALUES ('Konta odsetkowe');
    """),

    # v25: dywidendy - podatek pobrany u zrodla (amount to kwota netto, ktora wplynela; brutto = amount + tax).
    (25, """
        ALTER TABLE portfolio_income ADD COLUMN tax REAL NOT NULL DEFAULT 0;
    """),
]


BACKUP_KEEP_LAST = 10


def _backup_before_migration() -> None:
    """Kopia bazy tuz przed zastosowaniem nowych migracji - jedna literowka
    w ALTER TABLE i inaczej nie ma do czego wrocic. Kopiuje tylko gdy:
    1) baza juz istnieje (nie przy pierwszym uruchomieniu, bo nie ma czego kopiowac)
    2) sa faktycznie jakies migracje nowsze niz zapisana wersja (nie zaśmiecamy
       dysku kopia przy kazdym zwyklym starcie appki, gdy nic sie nie zmienia)."""
    if not DATABASE_PATH.exists():
        return

    with connect() as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"
        )
        row = connection.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current_version = row[0] if row[0] is not None else 0

    highest_known = max((v for v, _ in MIGRATIONS), default=0)
    if highest_known <= current_version:
        return  # nic nowego do zastosowania - nie ma sensu robic kopii

    backups_dir = DATABASE_PATH.parent / "backups"
    backups_dir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    dest = backups_dir / f"{DATABASE_PATH.stem}_pre_v{highest_known}_{stamp}{DATABASE_PATH.suffix}"
    try:
        shutil.copy2(DATABASE_PATH, dest)
        log.info("Kopia zapasowa bazy przed migracja: %s", dest.name)
        _prune_old_backups(backups_dir)
    except OSError as exc:
        # Brak miejsca na dysku, brak uprawnien itp. - nie blokujemy startu
        # appki z tego powodu, tylko zapisujemy w logu.
        log.warning("Nie udalo sie zrobic kopii bazy przed migracja: %s", exc)


def _prune_old_backups(backups_dir: Path) -> None:
    """Zostawia tylko BACKUP_KEEP_LAST najnowszych kopii - bez tego backups/
    rosloby w nieskonczonosc przy kazdej kolejnej migracji."""
    backups = sorted(
        backups_dir.glob(f"{DATABASE_PATH.stem}_pre_v*{DATABASE_PATH.suffix}"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for old in backups[BACKUP_KEEP_LAST:]:
        try:
            old.unlink()
        except OSError as exc:
            log.warning("Nie udalo sie usunac starej kopii %s: %s", old.name, exc)


_ADD_COLUMN_RE = re.compile(
    r"^\s*ALTER\s+TABLE\s+[\"`\[]?(\w+)[\"`\]]?\s+ADD\s+(?:COLUMN\s+)?[\"`\[]?(\w+)", re.IGNORECASE)
_FK_PRAGMA_RE = re.compile(r"^\s*PRAGMA\s+foreign_keys\b", re.IGNORECASE)


def _split_sql(script: str) -> list[str]:
    """Dzieli skrypt migracji na pojedyncze instrukcje (sqlite3.complete_statement
    pilnuje, zeby nie ciac w srodku tekstu w apostrofach)."""
    statements: list[str] = []
    buf = ""
    for part in script.split(";"):
        buf += part + ";"
        if sqlite3.complete_statement(buf):
            stmt = buf.strip().rstrip(";").strip()
            # sam komentarz (np. "-- opis") to nie instrukcja
            if any(line.strip() and not line.strip().startswith("--") for line in stmt.splitlines()):
                statements.append(stmt)
            buf = ""
    if buf.strip().rstrip(";").strip():
        statements.append(buf.strip().rstrip(";").strip())
    return statements


def _column_exists(connection: sqlite3.Connection, table: str, column: str) -> bool:
    rows = connection.execute(f'PRAGMA table_info("{table}")').fetchall()
    return any(str(r[1]).lower() == column.lower() for r in rows)


def _table_exists(connection: sqlite3.Connection, table: str) -> bool:
    return connection.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (table,)
    ).fetchone() is not None


def _apply_migration(connection: sqlite3.Connection, version: int, sql: str) -> None:
    """Jedna migracja = jedna transakcja razem z wpisem do schema_version.
    Blad w polowie -> ROLLBACK, baza zostaje dokladnie w poprzedniej wersji.

    ALTER TABLE ... ADD COLUMN jest pomijane tylko wtedy, gdy TA kolumna juz
    istnieje - pozostale instrukcje migracji wykonuja sie normalnie (dawniej
    blad "duplicate column" przerywal caly skrypt, a wersja i tak byla
    zapisywana jako wykonana)."""
    connection.execute("BEGIN")
    try:
        for stmt in _split_sql(sql):
            if _FK_PRAGMA_RE.match(stmt):
                continue  # klucze obce sa wylaczone na czas wszystkich migracji (patrz _run_migrations)
            m = _ADD_COLUMN_RE.match(stmt)
            if m and _column_exists(connection, m.group(1), m.group(2)):
                log.info("Migracja %s: kolumna %s.%s juz istnieje - pomijam", version, m.group(1), m.group(2))
                continue
            connection.execute(stmt)
        violations = connection.execute("PRAGMA foreign_key_check").fetchall()
        if violations:
            log.warning("Migracja %s: %d naruszen kluczy obcych w bazie (np. %s)",
                        version, len(violations), tuple(violations[0]))
        connection.execute("INSERT INTO schema_version (version) VALUES (?)", (version,))
        connection.execute("COMMIT")
    except BaseException:
        connection.execute("ROLLBACK")
        raise


def _repair_missing_columns(connection: sqlite3.Connection, current_version: int) -> list[str]:
    """Naprawa baz uszkodzonych przez dawny blad migracji: wersja zapisana jako
    wykonana, a czesc kolumn z ALTER TABLE ADD COLUMN nigdy nie powstala
    (np. migracja 20, gdy pierwsza z trzech kolumn juz istniala).
    Dodaje brakujace kolumny z wykonanych migracji. Uwaga: jesli kiedys
    jakas migracja celowo usunie kolumne dodana wczesniej, wyklucz ja tutaj."""
    repaired: list[str] = []
    for version, sql in MIGRATIONS:
        if version > current_version:
            break
        for stmt in _split_sql(sql):
            m = _ADD_COLUMN_RE.match(stmt)
            if not m:
                continue
            table, column = m.group(1), m.group(2)
            if _table_exists(connection, table) and not _column_exists(connection, table, column):
                connection.execute("BEGIN")
                try:
                    connection.execute(stmt)
                    connection.execute("COMMIT")
                except BaseException:
                    connection.execute("ROLLBACK")
                    raise
                repaired.append(f"{table}.{column}")
    if repaired:
        log.warning("Dodano brakujace kolumny z wczesniejszych migracji: %s", ", ".join(repaired))
    return repaired


def _run_migrations(connection: sqlite3.Connection) -> None:
    """Wykonuje wszystkie migracje, ktorych numer jest wyzszy od wersji zapisanej
    w bazie. Bezpieczne do wywolywania wielokrotnie - juz wykonane migracje
    sa pomijane."""
    old_isolation = connection.isolation_level
    connection.isolation_level = None  # transakcje sterowane recznie (BEGIN/COMMIT)
    try:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"
        )
        row = connection.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current_version = row[0] if row[0] is not None else 0

        # Procedura z dokumentacji SQLite dla przebudowy tabel: klucze obce wylaczone
        # (PRAGMA nie dziala wewnatrz transakcji, wiec ustawiamy go tutaj), inaczej
        # DROP TABLE skasowalby kaskadowo powiazane wiersze.
        connection.execute("PRAGMA foreign_keys = OFF")
        try:
            _repair_missing_columns(connection, current_version)
            applied_now: list[int] = []
            for version, sql in MIGRATIONS:
                if version <= current_version:
                    continue
                _apply_migration(connection, version, sql)
                applied_now.append(version)
        finally:
            connection.execute("PRAGMA foreign_keys = ON")
    finally:
        connection.isolation_level = old_isolation

    if applied_now:
        log.info("Zastosowano nowe migracje bazy: %s", applied_now)
    else:
        log.info("Brak nowych migracji bazy (aktualna wersja: %s)", current_version)


def get_schema_status() -> dict:
    """Stan migracji do wgladu (np. w oknie 'O programie' albo do debugowania) -
    pokazuje wprost, czy numeracja migracji sie zgadza, zamiast czekac na
    traceback jak przy historii z image_path/cost_per_unit."""
    with connect() as connection:
        connection.execute(
            "CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)"
        )
        row = connection.execute("SELECT MAX(version) FROM schema_version").fetchone()
        current_version = row[0] if row[0] is not None else 0
        applied = [r[0] for r in connection.execute(
            "SELECT version FROM schema_version ORDER BY version"
        ).fetchall()]

    known_versions = sorted(v for v, _ in MIGRATIONS)
    return {
        "current_version": current_version,
        "known_migrations": known_versions,
        "applied_versions": applied,
        "pending": [v for v in known_versions if v > current_version],
    }


def next_document_number(connection: sqlite3.Connection, series: str, year: int, month: int,
                         table: str, column: str) -> str:
    """Kolejny numer dokumentu "SERIA/RRRR/MM/N" z licznika document_counters.

    Licznik nigdy sie nie cofa (usuniecie ostatniej faktury NIE zwalnia jej numeru).
    Dodatkowo bierzemy pod uwage najwyzszy numer juz zapisany w tabeli `table`
    (kolumna `column`) - na wypadek dokumentow sprzed licznika. Wolac wewnatrz
    tej samej transakcji, w ktorej zapisywany jest dokument."""
    period = f"{year}/{month:02d}"
    prefix = f"{series}/{period}/"
    row = connection.execute(
        "SELECT last_number FROM document_counters WHERE series = ? AND period = ?", (series, period)
    ).fetchone()
    counter = int(row[0]) if row else 0
    # table/column pochodza wylacznie z kodu serwisow, nie od uzytkownika.
    existing = connection.execute(
        f"SELECT MAX(CAST(substr({column}, ?) AS INTEGER)) FROM {table} WHERE {column} LIKE ?",
        (len(prefix) + 1, prefix + "%"),
    ).fetchone()[0]
    number = max(counter, int(existing or 0)) + 1
    connection.execute(
        "INSERT INTO document_counters (series, period, last_number) VALUES (?, ?, ?) "
        "ON CONFLICT (series, period) DO UPDATE SET last_number = excluded.last_number",
        (series, period, number),
    )
    return f"{prefix}{number}"


def schema_ahead() -> dict | None:
    """Sprawdza, czy baza nie jest NOWSZA niz uruchomiony kod - zdarza sie, gdy
    aktualizacja z GitHuba zdazyla wykonac swoje migracje, a potem program wrocil
    do starszej wersji wbudowanej w .exe. Zwraca None, gdy wszystko gra, albo
    {"db_version", "code_version", "backup"} (backup = najnowsza kopia sprzed
    migracji albo None)."""
    if not DATABASE_PATH.exists():
        return None
    with connect() as connection:
        if not _table_exists(connection, "schema_version"):
            return None
        row = connection.execute("SELECT MAX(version) FROM schema_version").fetchone()
    db_version = row[0] or 0
    code_version = max((v for v, _ in MIGRATIONS), default=0)
    if db_version <= code_version:
        return None
    backups = sorted((DATABASE_PATH.parent / "backups").glob(f"{DATABASE_PATH.stem}_pre_v*{DATABASE_PATH.suffix}"),
                     key=lambda p: p.stat().st_mtime, reverse=True)
    return {"db_version": db_version, "code_version": code_version,
            "backup": backups[0] if backups else None}


def init_db() -> None:
    # Upewniamy sie ze katalog na baze istnieje (wazne przy pierwszym uruchomieniu
    # lub po przenosinach na nowy komputer).
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)

    with connect() as connection:
        # Bazowy schemat - tabele tworzone tylko jesli nie istnieja,
        # wiec bezpieczne przy kazdym uruchomieniu.
        connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS items (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                sku TEXT NOT NULL UNIQUE,
                item_type TEXT NOT NULL CHECK (item_type IN ('material', 'produkt')),
                unit TEXT NOT NULL DEFAULT 'szt.',
                stock_quantity REAL NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS recipe_lines (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                material_id INTEGER NOT NULL REFERENCES items(id),
                quantity_per_unit REAL NOT NULL CHECK (quantity_per_unit > 0),
                UNIQUE(product_id, material_id)
            );

            CREATE TABLE IF NOT EXISTS production_orders (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES items(id),
                quantity REAL NOT NULL CHECK (quantity > 0),
                status TEXT NOT NULL DEFAULT 'zakonczone',
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS production_consumptions (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                order_id INTEGER NOT NULL REFERENCES production_orders(id) ON DELETE CASCADE,
                material_id INTEGER NOT NULL REFERENCES items(id),
                quantity REAL NOT NULL CHECK (quantity > 0)
            );

            CREATE TABLE IF NOT EXISTS clients (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                tax_id TEXT NOT NULL DEFAULT '',
                email TEXT NOT NULL DEFAULT '',
                phone TEXT NOT NULL DEFAULT '',
                address TEXT NOT NULL DEFAULT '',
                revenue REAL NOT NULL DEFAULT 0,
                costs REAL NOT NULL DEFAULT 0
            );

            CREATE TABLE IF NOT EXISTS sales (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                invoice_number TEXT NOT NULL,
                client_id INTEGER NOT NULL REFERENCES clients(id),
                product_id INTEGER NOT NULL REFERENCES items(id),
                quantity REAL NOT NULL CHECK (quantity > 0),
                unit_price REAL NOT NULL CHECK (unit_price >= 0),
                total REAL NOT NULL CHECK (total >= 0),
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime'))
            );

            CREATE TABLE IF NOT EXISTS purchases (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                supplier TEXT NOT NULL DEFAULT '',
                item_id INTEGER NOT NULL REFERENCES items(id),
                quantity REAL NOT NULL CHECK (quantity > 0),
                unit_cost REAL NOT NULL CHECK (unit_cost >= 0),
                total REAL NOT NULL CHECK (total >= 0),
                note TEXT NOT NULL DEFAULT '',
                created_at TEXT NOT NULL DEFAULT (datetime('now', 'localtime')),
                client_id INTEGER REFERENCES clients(id)
            );

            CREATE TABLE IF NOT EXISTS contacts (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                first_name TEXT NOT NULL DEFAULT '',
                last_name  TEXT NOT NULL DEFAULT '',
                company    TEXT NOT NULL DEFAULT '',
                phone      TEXT NOT NULL DEFAULT '',
                email      TEXT NOT NULL DEFAULT '',
                address    TEXT NOT NULL DEFAULT '',
                note       TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS prices (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                product_id INTEGER NOT NULL REFERENCES items(id) ON DELETE CASCADE,
                client_id  INTEGER REFERENCES clients(id) ON DELETE CASCADE,
                unit_price REAL NOT NULL CHECK (unit_price >= 0),
                valid_from TEXT NOT NULL DEFAULT (date('now','localtime')),
                UNIQUE(product_id, client_id)
            );

            CREATE TABLE IF NOT EXISTS logistics_items (
                id       INTEGER PRIMARY KEY AUTOINCREMENT,
                name     TEXT NOT NULL,
                unit     TEXT NOT NULL DEFAULT 'szt.',
                category TEXT NOT NULL DEFAULT '',
                note     TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS logistics_norms (
                id        INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id   INTEGER NOT NULL REFERENCES logistics_items(id) ON DELETE CASCADE,
                norm_qty  REAL NOT NULL CHECK (norm_qty > 0),
                norm_per  TEXT NOT NULL DEFAULT 'zmiana',
                active    INTEGER NOT NULL DEFAULT 1
            );

            CREATE TABLE IF NOT EXISTS logistics_usage (
                id      INTEGER PRIMARY KEY AUTOINCREMENT,
                item_id INTEGER NOT NULL REFERENCES logistics_items(id) ON DELETE CASCADE,
                date    TEXT NOT NULL DEFAULT (date('now','localtime')),
                quantity REAL NOT NULL CHECK (quantity > 0),
                note    TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS external_receipts (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                doc_number TEXT NOT NULL DEFAULT '',
                supplier   TEXT NOT NULL DEFAULT '',
                date       TEXT NOT NULL DEFAULT (date('now','localtime')),
                status     TEXT NOT NULL DEFAULT 'robocze',
                note       TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS external_receipt_lines (
                id         INTEGER PRIMARY KEY AUTOINCREMENT,
                receipt_id INTEGER NOT NULL REFERENCES external_receipts(id) ON DELETE CASCADE,
                item_id    INTEGER NOT NULL REFERENCES items(id),
                quantity   REAL NOT NULL CHECK (quantity > 0),
                note       TEXT NOT NULL DEFAULT ''
            );

                        CREATE TABLE IF NOT EXISTS vehicles (
                id    INTEGER PRIMARY KEY AUTOINCREMENT,
                name  TEXT NOT NULL,
                brand TEXT NOT NULL DEFAULT '',
                model TEXT NOT NULL DEFAULT '',
                plate TEXT NOT NULL DEFAULT '',
                year  INTEGER NOT NULL DEFAULT 0,
                note  TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS fuel_logs (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id      INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
                date            TEXT NOT NULL DEFAULT (date('now','localtime')),
                liters          REAL NOT NULL CHECK (liters > 0),
                cost_per_liter  REAL NOT NULL CHECK (cost_per_liter >= 0),
                total_cost      REAL NOT NULL CHECK (total_cost >= 0),
                km_total        REAL NOT NULL DEFAULT 0,
                km_since_last   REAL NOT NULL DEFAULT 0,
                note            TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS maintenance_logs (
                id              INTEGER PRIMARY KEY AUTOINCREMENT,
                vehicle_id      INTEGER NOT NULL REFERENCES vehicles(id) ON DELETE CASCADE,
                date            TEXT NOT NULL DEFAULT (date('now','localtime')),
                description     TEXT NOT NULL,
                cost            REAL NOT NULL DEFAULT 0,
                next_service_km REAL NOT NULL DEFAULT 0,
                note            TEXT NOT NULL DEFAULT ''
            );
            """
        )

    # Migracje wykonywane po executescript (poza with connect() zeby uniknac
    # konfliktu z wewnetrzna transakcja executescript w SQLite).
    _backup_before_migration()
    with connect() as connection:
        _run_migrations(connection)
