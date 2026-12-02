from __future__ import annotations

import sqlite3

from mini_erp.database import connect
from mini_erp.models import AssetClass, PortfolioAsset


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

    def create_asset(self, *, name: str, asset_class_id: int, quantity: float,
                      purchase_price: float, purchase_date: str | None = None,
                      current_price: float | None = None, note: str = "") -> None:
        if not name.strip():
            raise ValueError("Nazwa aktywa jest wymagana.")
        if quantity <= 0:
            raise ValueError("Ilosc musi byc wieksza od zera.")
        if purchase_price < 0:
            raise ValueError("Cena zakupu nie moze byc ujemna.")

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

            params = [name.strip(), asset_class_id, quantity, purchase_price, effective_current_price, note.strip()]
            if purchase_date:
                connection.execute(
                    """INSERT INTO portfolio_assets
                       (name, asset_class_id, quantity, purchase_price, current_price, note, purchase_date)
                       VALUES (?, ?, ?, ?, ?, ?, ?)""",
                    (*params, purchase_date),
                )
            else:
                connection.execute(
                    """INSERT INTO portfolio_assets
                       (name, asset_class_id, quantity, purchase_price, current_price, note)
                       VALUES (?, ?, ?, ?, ?, ?)""",
                    params,
                )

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
        allowed = {"name", "asset_class_id", "quantity", "purchase_price", "purchase_date", "note"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Nieznane pola: {', '.join(sorted(unknown))}")

        if "name" in fields:
            name = str(fields["name"]).strip()
            if not name:
                raise ValueError("Nazwa aktywa jest wymagana.")
            fields["name"] = name
        if "quantity" in fields and float(fields["quantity"]) <= 0:
            raise ValueError("Ilosc musi byc wieksza od zera.")
        if "purchase_price" in fields and float(fields["purchase_price"]) < 0:
            raise ValueError("Cena zakupu nie moze byc ujemna.")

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
