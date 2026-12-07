from __future__ import annotations

import sqlite3
from datetime import date

from mini_erp.database import connect
from mini_erp.models import AssetClass, PortfolioAsset, PortfolioIncome, PortfolioLot, PortfolioSale

EPS = 1e-9
INTEREST_CLASS = "Konta odsetkowe"

# Kategorie zysku w raporcie: (klucz, etykieta). Sprzedaz = marza ze sprzedazy firmowej (FIFO z magazynu).
PROFIT_CATEGORIES = [
    ("sprzedaz", "Sprzedaż (firma)"),
    ("aktywa", "Aktywa (sprzedaż aktywów)"),
    ("dywidendy", "Dywidendy"),
    ("odsetki", "Odsetki"),
]


class PortfolioError(Exception):
    pass


class PortfolioService:
    """Portfel osobisty - klasy aktywow definiowane przez uzytkownika (patrz
    domyslne w migracji v10: Akcje/Obligacje/Nieruchomosci/Gotowka/Krypto/Inne),
    aktywa z cena zakupu i recznie aktualizowana biezaca wycena. Struktura
    portfela (wartosc/zysk/udzial %) jest liczona w PortfolioAsset (property)
    i w portfolio_summary() - nic z tego nie jest trzymane w bazie."""

    # --- klasy aktywow ---

    def create_asset_class(self, name: str) -> None:
        name = name.strip()
        if not name:
            raise ValueError("Nazwa klasy aktywow jest wymagana.")
        try:
            with connect() as connection:
                connection.execute("INSERT INTO asset_classes (name) VALUES (?)", (name,))
        except sqlite3.IntegrityError as exc:
            raise ValueError("Taka klasa aktywow juz istnieje.") from exc

    def delete_asset_class(self, asset_class_id: int) -> None:
        try:
            with connect() as connection:
                connection.execute("DELETE FROM asset_classes WHERE id = ?", (asset_class_id,))
        except sqlite3.IntegrityError as exc:
            raise PortfolioError("Nie mozna usunac klasy, ktora ma przypisane aktywa.") from exc

    def list_asset_classes(self) -> list[AssetClass]:
        with connect() as connection:
            rows = connection.execute("SELECT * FROM asset_classes ORDER BY name").fetchall()
        return [AssetClass(**dict(row)) for row in rows]

    # --- aktywa ---
    #
    # Aktywo (np. "Akcje XYZ") to grupa zakupow - transz w tabeli portfolio_lots. Dokupienie po innej
    # cenie to nowa transza tego samego aktywa, nie nowa pozycja. Kolumny quantity / purchase_price /
    # purchase_date w portfolio_assets sa wyliczane z transz (_recompute) - dzieki temu podsumowania,
    # analityka i asystentka czytaja jak dawniej i zawsze widza sume / srednia cene zakupu.

    @staticmethod
    def _validate_lot(quantity: float, unit_price: float) -> None:
        if quantity <= 0:
            raise ValueError("Ilosc musi byc wieksza od zera.")
        if unit_price < 0:
            raise ValueError("Cena zakupu nie moze byc ujemna.")

    @staticmethod
    def _recompute(connection, asset_id: int) -> None:
        """Ilosc = suma transz, cena zakupu = srednia wazona ilosciami, data = najwczesniejszy zakup."""
        connection.execute(
            """
            UPDATE portfolio_assets SET
                quantity = (SELECT SUM(quantity) FROM portfolio_lots WHERE asset_id = :id),
                purchase_price = (SELECT SUM(quantity * unit_price) / SUM(quantity)
                                  FROM portfolio_lots WHERE asset_id = :id),
                purchase_date = (SELECT MIN(bought_on) FROM portfolio_lots WHERE asset_id = :id)
            WHERE id = :id AND EXISTS (SELECT 1 FROM portfolio_lots WHERE asset_id = :id)
            """,
            {"id": asset_id},
        )

    @staticmethod
    def _insert_lot(connection, asset_id: int, quantity: float, unit_price: float,
                    bought_on: str | None, note: str) -> int:
        if bought_on:
            cur = connection.execute(
                "INSERT INTO portfolio_lots (asset_id, quantity, unit_price, bought_on, note) VALUES (?, ?, ?, ?, ?)",
                (asset_id, quantity, unit_price, bought_on, note.strip()))
        else:
            cur = connection.execute(
                "INSERT INTO portfolio_lots (asset_id, quantity, unit_price, note) VALUES (?, ?, ?, ?)",
                (asset_id, quantity, unit_price, note.strip()))
        return int(cur.lastrowid)

    def create_asset(self, *, name: str, asset_class_id: int, quantity: float,
                      purchase_price: float, purchase_date: str | None = None,
                      current_price: float | None = None, note: str = "") -> int:
        """Nowe aktywo z pierwszym zakupem. Zwraca id aktywa."""
        if not name.strip():
            raise ValueError("Nazwa aktywa jest wymagana.")
        self._validate_lot(quantity, purchase_price)

        with connect() as connection:
            asset_class = connection.execute(
                "SELECT id FROM asset_classes WHERE id = ?", (asset_class_id,)
            ).fetchone()
            if asset_class is None:
                raise ValueError("Wybierz poprawna klase aktywow.")

            # Domyslnie biezaca wycena = cena zakupu (dopoki ktos jej nie
            # zaktualizuje) - inaczej swiezo dodane aktywo od razu pokazywaloby
            # zysk/strate 0 kontra "brak wyceny", co jest mylace.
            effective_current_price = current_price if current_price is not None else purchase_price

            cur = connection.execute(
                """INSERT INTO portfolio_assets
                   (name, asset_class_id, quantity, purchase_price, current_price, note)
                   VALUES (?, ?, ?, ?, ?, ?)""",
                (name.strip(), asset_class_id, quantity, purchase_price, effective_current_price, note.strip()),
            )
            asset_id = int(cur.lastrowid)
            self._insert_lot(connection, asset_id, quantity, purchase_price, purchase_date, "")
            self._recompute(connection, asset_id)
        return asset_id

    def find_asset(self, name: str, asset_class_id: int) -> PortfolioAsset | None:
        """Aktywo o tej samej nazwie (bez wzgledu na wielkosc liter) w tej samej klasie."""
        key = " ".join(name.split()).casefold()
        return next((a for a in self.list_assets()
                     if a.asset_class_id == asset_class_id and " ".join(a.name.split()).casefold() == key), None)

    # --- zakupy (transze) ---

    def add_lot(self, asset_id: int, *, quantity: float, unit_price: float,
                bought_on: str | None = None, note: str = "") -> int:
        """Dokupienie aktywa (po dowolnej cenie). Zwraca id transzy."""
        self._validate_lot(quantity, unit_price)
        with connect() as connection:
            if connection.execute("SELECT 1 FROM portfolio_assets WHERE id = ?", (asset_id,)).fetchone() is None:
                raise PortfolioError("Nie znaleziono aktywa.")
            lot_id = self._insert_lot(connection, asset_id, quantity, unit_price, bought_on, note)
            self._recompute(connection, asset_id)
        return lot_id

    def list_lots(self, asset_id: int | None = None) -> list[PortfolioLot]:
        with connect() as connection:
            if asset_id is None:
                rows = connection.execute("SELECT * FROM portfolio_lots ORDER BY asset_id, bought_on, id").fetchall()
            else:
                rows = connection.execute("SELECT * FROM portfolio_lots WHERE asset_id = ? ORDER BY bought_on, id",
                                          (asset_id,)).fetchall()
        return [PortfolioLot(**dict(r)) for r in rows]

    def update_lot(self, lot_id: int, *, quantity: float, unit_price: float, bought_on: str, note: str = "") -> None:
        self._validate_lot(quantity, unit_price)
        with connect() as connection:
            row = connection.execute("SELECT asset_id FROM portfolio_lots WHERE id = ?", (lot_id,)).fetchone()
            if row is None:
                raise PortfolioError("Nie znaleziono zakupu.")
            connection.execute("UPDATE portfolio_lots SET quantity = ?, unit_price = ?, bought_on = ?, note = ? "
                               "WHERE id = ?", (quantity, unit_price, bought_on, note.strip(), lot_id))
            self._recompute(connection, row["asset_id"])

    def delete_lot(self, lot_id: int) -> None:
        with connect() as connection:
            row = connection.execute("SELECT asset_id FROM portfolio_lots WHERE id = ?", (lot_id,)).fetchone()
            if row is None:
                return
            left = connection.execute("SELECT COUNT(*) FROM portfolio_lots WHERE asset_id = ?",
                                      (row["asset_id"],)).fetchone()[0]
            if left <= 1:
                raise PortfolioError("To jedyny zakup tego aktywa — usuń całe aktywo.")
            connection.execute("DELETE FROM portfolio_lots WHERE id = ?", (lot_id,))
            self._recompute(connection, row["asset_id"])

    def merge_assets(self, target_id: int, other_ids: list[int]) -> None:
        """Laczy pozycje w jedno aktywo: zakupy z other_ids przechodza do target_id, a tamte pozycje znikaja.
        Wycena biezaca i nazwa zostaja z target_id. Do porzadkowania portfela sprzed transz."""
        others = [i for i in dict.fromkeys(other_ids) if i != target_id]
        if not others:
            return
        with connect() as connection:
            if connection.execute("SELECT 1 FROM portfolio_assets WHERE id = ?", (target_id,)).fetchone() is None:
                raise PortfolioError("Nie znaleziono aktywa.")
            q = ",".join("?" * len(others))
            for table in ("portfolio_lots", "portfolio_sales", "portfolio_income"):
                connection.execute(f"UPDATE {table} SET asset_id = ? WHERE asset_id IN ({q})", (target_id, *others))
            connection.execute(f"DELETE FROM portfolio_assets WHERE id IN ({q})", others)
            self._recompute(connection, target_id)

    def update_current_price(self, asset_id: int, current_price: float) -> None:
        """Aktualizacja biezacej wyceny - to jest 'aktualizacja struktury portfela'
        wspomniana w wymaganiach: zmiana ceny automatycznie przelicza wartosc/
        zysk/udzial % przy kazdym odczycie, bez dodatkowej akcji."""
        if current_price < 0:
            raise ValueError("Wycena nie moze byc ujemna.")
        with connect() as connection:
            cursor = connection.execute(
                "UPDATE portfolio_assets SET current_price = ?, updated_at = datetime('now', 'localtime') WHERE id = ?",
                (current_price, asset_id),
            )
            if cursor.rowcount == 0:
                raise PortfolioError("Nie znaleziono aktywa.")

    def update_asset(self, asset_id: int, **fields: object) -> None:
        if not fields:
            return
        # Ilosc, cena i data zakupu sa liczone z transz - zmienia sie je przez add_lot / update_lot.
        allowed = {"name", "asset_class_id", "note"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Nieznane pola: {', '.join(sorted(unknown))} (ilość i cenę zmienia się w zakupach)")

        if "name" in fields:
            name = str(fields["name"]).strip()
            if not name:
                raise ValueError("Nazwa aktywa jest wymagana.")
            fields["name"] = name

        assignments = ", ".join(f"{column} = ?" for column in fields)
        values = [*fields.values(), asset_id]
        with connect() as connection:
            cursor = connection.execute(
                f"UPDATE portfolio_assets SET {assignments} WHERE id = ?", values
            )
            if cursor.rowcount == 0:
                raise PortfolioError("Nie znaleziono aktywa.")

    def delete_asset(self, asset_id: int) -> None:
        with connect() as connection:
            connection.execute("DELETE FROM portfolio_assets WHERE id = ?", (asset_id,))

    def list_assets(self) -> list[PortfolioAsset]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    p.id, p.name, p.asset_class_id, c.name AS asset_class_name,
                    p.quantity, p.purchase_price, p.purchase_date,
                    p.current_price, p.updated_at, p.note
                FROM portfolio_assets p
                JOIN asset_classes c ON c.id = p.asset_class_id
                ORDER BY c.name, p.name
                """
            ).fetchall()
        return [PortfolioAsset(**dict(row)) for row in rows]

    def portfolio_summary(self) -> dict:
        """Struktura portfela: wartosc/koszt/zysk per klasa aktywow + udzial %
        kazdej klasy w calym portfelu. To jest to, co ma sie przeliczac za
        kazdym razem, gdy ktos zaktualizuje wycene."""
        assets = self.list_assets()
        total_value = sum(a.current_value for a in assets)
        total_cost = sum(a.cost_basis for a in assets)

        by_class: dict[str, dict] = {}
        for asset in assets:
            bucket = by_class.setdefault(asset.asset_class_name, {"value": 0.0, "cost": 0.0})
            bucket["value"] += asset.current_value
            bucket["cost"] += asset.cost_basis

        for name, bucket in by_class.items():
            bucket["profit"] = bucket["value"] - bucket["cost"]
            bucket["share_pct"] = (bucket["value"] / total_value * 100) if total_value else 0.0

        return {
            "total_value": total_value,
            "total_cost": total_cost,
            "total_profit": total_value - total_cost,
            "by_class": by_class,
        }

    # --- sprzedaz aktywow (FIFO) ---
    #
    # Sprzedaz zdejmuje ilosc z najstarszych zakupow (FIFO - tak jak liczy sie podatek od akcji w PIT-38).
    # Koszt nabycia sprzedanej czesci = suma (ilosc x cena) zdjetych zakupow, zysk zrealizowany =
    # przychod - prowizja - koszt. Zdjete kawalki zakupow zostaja w portfolio_sale_parts, wiec usuniecie
    # sprzedazy (pomylka) przywraca zakupy. Sprzedaz calosci usuwa aktywo z portfela - historia zostaje.

    @staticmethod
    def _lots(connection, asset_id: int) -> list[PortfolioLot]:
        rows = connection.execute("SELECT * FROM portfolio_lots WHERE asset_id = ? ORDER BY bought_on, id",
                                  (asset_id,)).fetchall()
        return [PortfolioLot(**dict(r)) for r in rows]

    @staticmethod
    def _fifo(lots: list[PortfolioLot], quantity: float) -> list[tuple[PortfolioLot, float]]:
        total = sum(l.quantity for l in lots)
        if quantity <= 0:
            raise ValueError("Ilość do sprzedaży musi być większa od zera.")
        if quantity > total + 1e-7:
            raise ValueError(f"W portfelu jest tylko {total:g} — nie można sprzedać {quantity:g}.")
        parts, left = [], min(quantity, total)
        for lot in lots:
            if left <= EPS:
                break
            take = min(lot.quantity, left)
            parts.append((lot, take))
            left -= take
        return parts

    def fifo_cost(self, asset_id: int, quantity: float) -> float:
        """Koszt nabycia `quantity` sztuk wg FIFO - podglad w oknie sprzedazy, nic nie zapisuje."""
        with connect() as connection:
            parts = self._fifo(self._lots(connection, asset_id), quantity)
        return sum(lot.unit_price * q for lot, q in parts)

    def sell_asset(self, asset_id: int, *, quantity: float, unit_price: float, fee: float = 0.0,
                   sold_on: str | None = None, note: str = "") -> int:
        """Sprzedaz calosci albo czesci aktywa. Zwraca id sprzedazy."""
        if unit_price < 0:
            raise ValueError("Cena sprzedaży nie może być ujemna.")
        if fee < 0:
            raise ValueError("Prowizja nie może być ujemna.")
        sold_on = sold_on or date.today().isoformat()
        with connect() as connection:
            asset = connection.execute(
                "SELECT p.name, p.asset_class_id, c.name AS class_name FROM portfolio_assets p "
                "JOIN asset_classes c ON c.id = p.asset_class_id WHERE p.id = ?", (asset_id,)).fetchone()
            if asset is None:
                raise PortfolioError("Nie znaleziono aktywa.")
            lots = self._lots(connection, asset_id)
            parts = self._fifo(lots, quantity)
            sold_qty = sum(q for _, q in parts)
            cost = sum(lot.unit_price * q for lot, q in parts)
            cur = connection.execute(
                "INSERT INTO portfolio_sales (asset_id, asset_name, asset_class_id, asset_class_name, quantity, "
                "unit_price, fee, cost_basis, sold_on, note) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (asset_id, asset["name"], asset["asset_class_id"], asset["class_name"], sold_qty, unit_price,
                 fee, cost, sold_on, note.strip()))
            sale_id = int(cur.lastrowid)
            for lot, q in parts:
                connection.execute(
                    "INSERT INTO portfolio_sale_parts (sale_id, lot_id, quantity, unit_price, bought_on, note) "
                    "VALUES (?, ?, ?, ?, ?, ?)", (sale_id, lot.id, q, lot.unit_price, lot.bought_on, lot.note))
                if q >= lot.quantity - EPS:
                    connection.execute("DELETE FROM portfolio_lots WHERE id = ?", (lot.id,))
                else:
                    connection.execute("UPDATE portfolio_lots SET quantity = quantity - ? WHERE id = ?", (q, lot.id))
            if connection.execute("SELECT 1 FROM portfolio_lots WHERE asset_id = ?", (asset_id,)).fetchone():
                self._recompute(connection, asset_id)
            else:
                connection.execute("DELETE FROM portfolio_assets WHERE id = ?", (asset_id,))
        return sale_id

    def list_sales(self, asset_id: int | None = None) -> list[PortfolioSale]:
        with connect() as connection:
            if asset_id is None:
                rows = connection.execute("SELECT * FROM portfolio_sales ORDER BY sold_on, id").fetchall()
            else:
                rows = connection.execute("SELECT * FROM portfolio_sales WHERE asset_id = ? ORDER BY sold_on, id",
                                          (asset_id,)).fetchall()
        return [PortfolioSale(**dict(r)) for r in rows]

    def delete_sale(self, sale_id: int) -> int | None:
        """Cofniecie sprzedazy: zdjete zakupy wracaja do aktywa (gdy aktywo sprzedano w calosci - zostaje
        odtworzone z wycena rowna cenie sprzedazy). Zwraca id aktywa."""
        with connect() as connection:
            sale = connection.execute("SELECT * FROM portfolio_sales WHERE id = ?", (sale_id,)).fetchone()
            if sale is None:
                return None
            parts = connection.execute("SELECT * FROM portfolio_sale_parts WHERE sale_id = ?", (sale_id,)).fetchall()
            asset_id = sale["asset_id"]
            if asset_id is None:
                class_id = sale["asset_class_id"]
                if class_id is None or connection.execute(
                        "SELECT 1 FROM asset_classes WHERE id = ?", (class_id,)).fetchone() is None:
                    row = connection.execute("SELECT id FROM asset_classes ORDER BY name = 'Inne' DESC, id").fetchone()
                    if row is None:
                        raise PortfolioError("Brak klasy aktywów, do której można przywrócić aktywo.")
                    class_id = row["id"]
                cur = connection.execute(
                    "INSERT INTO portfolio_assets (name, asset_class_id, quantity, purchase_price, current_price) "
                    "VALUES (?, ?, ?, ?, ?)", (sale["asset_name"], class_id, sale["quantity"],
                                               sale["cost_basis"] / sale["quantity"], sale["unit_price"]))
                asset_id = int(cur.lastrowid)
            for p in parts:
                lot = connection.execute("SELECT asset_id FROM portfolio_lots WHERE id = ?",
                                         (p["lot_id"],)).fetchone() if p["lot_id"] else None
                if lot is not None and lot["asset_id"] == asset_id:
                    connection.execute("UPDATE portfolio_lots SET quantity = quantity + ? WHERE id = ?",
                                       (p["quantity"], p["lot_id"]))
                else:
                    self._insert_lot(connection, asset_id, p["quantity"], p["unit_price"], p["bought_on"], p["note"])
            connection.execute("DELETE FROM portfolio_sales WHERE id = ?", (sale_id,))
            self._recompute(connection, asset_id)
        return asset_id

    # --- odsetki (i dywidendy) ---
    #
    # Dochod z aktywa bez jego sprzedazy. Przy kapitalizacji (odsetki dopisane do salda konta) kwota
    # trafia tez do aktywa jako zakup po biezacej wycenie - koszt rosnie razem z saldem, wiec te same
    # pieniadze nie licza sie drugi raz jako zysk "na papierze" ani przy pozniejszej wyplacie.

    def add_income(self, asset_id: int, *, amount: float, received_on: str | None = None,
                   kind: str = "odsetki", capitalize: bool = False, note: str = "", tax: float = 0.0) -> int:
        """Odsetki albo dywidenda. amount = kwota, ktora wplynela (netto), tax = podatek pobrany u zrodla."""
        if amount <= 0:
            raise ValueError("Kwota musi być większa od zera.")
        if tax < 0:
            raise ValueError("Podatek nie może być ujemny.")
        if kind not in ("odsetki", "dywidenda"):
            raise ValueError("Nieznany rodzaj dochodu.")
        received_on = received_on or date.today().isoformat()
        with connect() as connection:
            asset = connection.execute("SELECT name, current_price FROM portfolio_assets WHERE id = ?",
                                       (asset_id,)).fetchone()
            if asset is None:
                raise PortfolioError("Nie znaleziono aktywa.")
            lot_id = None
            if capitalize:
                price = asset["current_price"]
                if price <= 0:
                    raise ValueError("Ustaw najpierw wycenę aktywa — kapitalizacja dopisuje kwotę po bieżącej cenie.")
                lot_id = self._insert_lot(connection, asset_id, amount / price, price, received_on, kind)
                self._recompute(connection, asset_id)
            cur = connection.execute(
                "INSERT INTO portfolio_income (asset_id, asset_name, kind, amount, tax, received_on, lot_id, note) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (asset_id, asset["name"], kind, amount, tax, received_on, lot_id, note.strip()))
        return int(cur.lastrowid)

    def list_income(self, asset_id: int | None = None) -> list[PortfolioIncome]:
        with connect() as connection:
            if asset_id is None:
                rows = connection.execute("SELECT * FROM portfolio_income ORDER BY received_on, id").fetchall()
            else:
                rows = connection.execute("SELECT * FROM portfolio_income WHERE asset_id = ? ORDER BY received_on, id",
                                          (asset_id,)).fetchall()
        return [PortfolioIncome(**dict(r)) for r in rows]

    def delete_income(self, income_id: int) -> None:
        """Usuwa wpis; przy kapitalizacji zdejmuje tez dopisana kwote z salda."""
        with connect() as connection:
            row = connection.execute("SELECT lot_id FROM portfolio_income WHERE id = ?", (income_id,)).fetchone()
            if row is None:
                return
            lot = connection.execute("SELECT asset_id FROM portfolio_lots WHERE id = ?",
                                     (row["lot_id"],)).fetchone() if row["lot_id"] else None
            if lot is not None:
                left = connection.execute("SELECT COUNT(*) FROM portfolio_lots WHERE asset_id = ?",
                                          (lot["asset_id"],)).fetchone()[0]
                if left <= 1:
                    raise PortfolioError("Te odsetki to już całe saldo aktywa — usuń całe aktywo.")
                connection.execute("DELETE FROM portfolio_lots WHERE id = ?", (row["lot_id"],))
                self._recompute(connection, lot["asset_id"])
            connection.execute("DELETE FROM portfolio_income WHERE id = ?", (income_id,))

    # --- konto odsetkowe ---

    def create_interest_account(self, name: str, balance: float, opened_on: str | None = None) -> int:
        """Konto oszczednosciowe / lokata jako aktywo: ilosc = saldo w zl, cena 1 zl. Wplata = "Dokup",
        wyplata = "Sprzedaj" (po 1 zl - bez zysku), odsetki = add_income(capitalize=True)."""
        with connect() as connection:
            connection.execute("INSERT OR IGNORE INTO asset_classes (name) VALUES (?)", (INTEREST_CLASS,))
            class_id = connection.execute("SELECT id FROM asset_classes WHERE name = ?",
                                          (INTEREST_CLASS,)).fetchone()["id"]
        return self.create_asset(name=name, asset_class_id=class_id, quantity=balance, purchase_price=1.0,
                                 purchase_date=opened_on, current_price=1.0)

    def interest_class_id(self) -> int | None:
        with connect() as connection:
            row = connection.execute("SELECT id FROM asset_classes WHERE name = ?", (INTEREST_CLASS,)).fetchone()
        return row["id"] if row else None

    # --- zyski wg kategorii ---

    def profit_report(self, year: int | None = None, date_from: str | None = None,
                      date_to: str | None = None) -> dict:
        """Zysk zrealizowany w kategoriach: sprzedaz firmowa (marza FIFO), sprzedaz aktywow, dywidendy,
        odsetki. Okres: rok albo zakres dat 'RRRR-MM-DD' (wlacznie); bez nich - caly okres.
        Osobno zysk niezrealizowany (biezaca wycena portfela) i wynik w rozbiciu na aktywa."""
        from mini_erp.costing_service import CostingService     # leniwie - ciezki serwis, tylko do raportu

        company_all = CostingService().compute().sales
        sales_all = self.list_sales()
        income_all = self.list_income()
        years = sorted({int(d[:4]) for d in ([s.date for s in company_all] + [s.sold_on for s in sales_all]
                                              + [i.received_on for i in income_all]) if d[:4].isdigit()},
                       reverse=True)

        def in_period(d: str) -> bool:
            d = (d or "")[:10]
            if year is not None and d[:4] != str(year):
                return False
            return (not date_from or d >= date_from) and (not date_to or d <= date_to)

        company = [s for s in company_all if in_period(s.date)]
        sales = [s for s in sales_all if in_period(s.sold_on)]
        interest = [i for i in income_all if i.kind == "odsetki" and in_period(i.received_on)]
        dividends = [i for i in income_all if i.kind == "dywidenda" and in_period(i.received_on)]

        def bucket(revenue: float, cost: float, count: int, **extra) -> dict:
            return {"revenue": revenue, "cost": cost, "profit": revenue - cost, "count": count, **extra}

        categories = {
            "sprzedaz": bucket(sum(s.revenue for s in company), sum(s.cost for s in company), len(company),
                               estimated=any(s.status == "est" for s in company)),
            "aktywa": bucket(sum(s.proceeds for s in sales), sum(s.cost_basis for s in sales), len(sales)),
            "dywidendy": bucket(sum(i.amount for i in dividends), 0.0, len(dividends),
                                tax=sum(i.tax for i in dividends)),
            "odsetki": bucket(sum(i.amount for i in interest), 0.0, len(interest)),
        }

        # Wynik na kazdym aktywie w okresie: zysk ze sprzedazy + dywidendy + odsetki.
        by_asset: dict[str, dict] = {}
        def row(name: str) -> dict:
            return by_asset.setdefault(name, {"aktywa": 0.0, "dywidendy": 0.0, "odsetki": 0.0})
        for s in sales:
            row(s.asset_name)["aktywa"] += s.profit
        for i in dividends:
            row(i.asset_name)["dywidendy"] += i.amount
        for i in interest:
            row(i.asset_name)["odsetki"] += i.amount
        for r in by_asset.values():
            r["total"] = r["aktywa"] + r["dywidendy"] + r["odsetki"]

        return {
            "year": year,
            "years": years,
            "categories": categories,
            "total_profit": sum(c["profit"] for c in categories.values()),
            "unrealized": self.portfolio_summary()["total_profit"],
            "company": company,
            "sales": sales,
            "interest": interest,
            "dividends": dividends,
            "by_asset": dict(sorted(by_asset.items(), key=lambda kv: -kv[1]["total"])),
        }
