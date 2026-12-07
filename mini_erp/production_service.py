from __future__ import annotations

import sqlite3

from typing import NamedTuple

from mini_erp.database import connect
from mini_erp.stock_locations import main_available
from mini_erp.models import MATERIAL, PRODUCT, Item, ProductionOrder, RecipeLine


class ProductionError(Exception):
    pass


class Consumption(NamedTuple):
    """Jeden material zuzyty w zleceniu produkcyjnym."""
    order_id: int
    material_id: int
    material_name: str
    unit: str
    quantity: float
    waste: float = 0.0      # czesc quantity bedaca odpadem / zapasem wg receptury


# Usluga: pozycja magazynowa bez stanu (sprzedawana/kupowana, ale nie liczona w magazynie).
SERVICE = "usluga"
ITEM_TYPES = {MATERIAL, PRODUCT, SERVICE}
# Co moze powstac w produkcji: produkt, ale tez material (np. ze zlomu odzyskany transformator, z rozbiorki
# kabli miedz i plastik). Material z produkcji dostaje partie z kosztem zuzytych skladnikow jak produkt.
PRODUCIBLE = (PRODUCT, MATERIAL)
MAX_DEPTH = 8           # maks. liczba poziomow receptury wielopoziomowej
EPS = 1e-9


class ProductionService:
    def create_item(self, *, name: str, sku: str, item_type: str, unit: str, stock_quantity: float,
                     min_quantity: float = 0) -> None:
        if not name.strip():
            raise ValueError("Nazwa jest wymagana.")
        if not sku.strip():
            raise ValueError("Kod jest wymagany.")
        if item_type not in ITEM_TYPES:
            raise ValueError("Niepoprawny typ pozycji.")
        if item_type == SERVICE:
            stock_quantity = 0.0
            min_quantity = 0.0

        try:
            with connect() as connection:
                connection.execute(
                    """
                    INSERT INTO items (name, sku, item_type, unit, stock_quantity, min_quantity)
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    (name.strip(), sku.strip(), item_type, unit.strip() or "szt.", stock_quantity, min_quantity),
                )
        except sqlite3.IntegrityError as exc:
            raise ValueError("Taki kod juz istnieje.") from exc

    def update_item(self, item_id: int, **fields: object) -> None:
        """Aktualizuje wybrane pola pozycji magazynowej. Uzywane przez edycje
        "na zywo" w tabeli (Qt UI) - wywolywane zwykle z jednym polem naraz,
        ale obsluguje rowniez kilka na raz."""
        if not fields:
            return

        allowed = {"name", "sku", "item_type", "unit", "stock_quantity", "image_path", "min_quantity"}
        unknown = set(fields) - allowed
        if unknown:
            raise ValueError(f"Nieznane pola: {', '.join(sorted(unknown))}")

        if "name" in fields:
            name = str(fields["name"]).strip()
            if not name:
                raise ValueError("Nazwa jest wymagana.")
            fields["name"] = name

        if "sku" in fields:
            sku = str(fields["sku"]).strip()
            if not sku:
                raise ValueError("Kod jest wymagany.")
            fields["sku"] = sku

        if "item_type" in fields and fields["item_type"] not in ITEM_TYPES:
            raise ValueError("Niepoprawny typ pozycji.")
        if fields.get("item_type") == SERVICE:
            # usluga nie ma stanu - zerujemy go razem ze zmiana typu
            fields["stock_quantity"] = 0.0
            fields["min_quantity"] = 0.0

        if "unit" in fields:
            fields["unit"] = str(fields["unit"]).strip() or "szt."

        if "stock_quantity" in fields and float(fields["stock_quantity"]) < 0:
            raise ValueError("Stan nie moze byc ujemny.")

        if "min_quantity" in fields and float(fields["min_quantity"]) < 0:
            raise ValueError("Prog minimalny nie moze byc ujemny.")

        # Nazwy kolumn pochodza wylacznie z whitelisty `allowed` powyzej,
        # wiec budowanie zapytania przez f-string jest tutaj bezpieczne
        # (wartosci i tak idą jako parametry, nie sa wklejane do SQL).
        assignments = ", ".join(f"{column} = ?" for column in fields)
        values = [*fields.values(), item_id]

        try:
            with connect() as connection:
                cursor = connection.execute(
                    f"UPDATE items SET {assignments} WHERE id = ?",
                    values,
                )
                if cursor.rowcount == 0:
                    raise ProductionError("Nie znaleziono pozycji.")
        except sqlite3.IntegrityError as exc:
            raise ValueError("Taki kod juz istnieje.") from exc

    def delete_item(self, item_id: int) -> None:
        try:
            with connect() as connection:
                connection.execute("DELETE FROM items WHERE id = ?", (item_id,))
        except sqlite3.IntegrityError as exc:
            raise ProductionError("Nie można usunąć pozycji, ktora jest użyta w produkcji, sprzedaży lub zakupach.") from exc

    def list_items(self, item_type: str | None = None) -> list[Item]:
        query = "SELECT * FROM items"
        params: tuple[object, ...] = ()
        if item_type:
            query += " WHERE item_type = ?"
            params = (item_type,)
        query += " ORDER BY item_type, name"

        with connect() as connection:
            rows = connection.execute(query, params).fetchall()
        return [Item(**dict(row)) for row in rows]

    def add_recipe_line(self, *, product_id: int, material_id: int, quantity_per_unit: float,
                        waste_percent: float = 0.0) -> None:
        """Skladnikiem moze byc material albo inny produkt (polprodukt z wlasna receptura). Recepture moze miec
        produkt albo material (np. transformator odzyskiwany ze zlomu).
        waste_percent: odpad / zapas dolozony do zuzycia (np. 5 = zuzycie x1,05)."""
        if quantity_per_unit <= 0:
            raise ValueError("Ilosc w recepturze musi byc wieksza od zera.")
        if not 0 <= waste_percent <= 500:
            raise ValueError("Odpad musi mieścić się w zakresie 0–500 %.")
        if product_id == material_id:
            raise ValueError("Produkt nie może być własnym składnikiem.")

        with connect() as connection:
            product = connection.execute("SELECT item_type FROM items WHERE id = ?", (product_id,)).fetchone()
            component = connection.execute("SELECT item_type FROM items WHERE id = ?", (material_id,)).fetchone()
            if product is None or product["item_type"] not in PRODUCIBLE:
                raise ValueError("Wybierz poprawny produkt lub materiał.")
            if component is None or component["item_type"] not in (MATERIAL, PRODUCT):
                raise ValueError("Wybierz poprawny składnik (materiał lub półprodukt).")
            if self._reaches(connection, material_id, product_id):
                raise ValueError("Taki składnik tworzy pętlę — jego receptura już zawiera tę pozycję.")

            connection.execute(
                """
                INSERT INTO recipe_lines (product_id, material_id, quantity_per_unit, waste_percent)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(product_id, material_id)
                DO UPDATE SET quantity_per_unit = excluded.quantity_per_unit,
                              waste_percent = excluded.waste_percent
                """,
                (product_id, material_id, quantity_per_unit, waste_percent),
            )

    @staticmethod
    def _reaches(connection, start_id: int, target_id: int, depth: int = 0) -> bool:
        """Czy receptura pozycji start_id (rekurencyjnie) zawiera target_id."""
        if depth > MAX_DEPTH * 2:
            return True
        for row in connection.execute("SELECT material_id FROM recipe_lines WHERE product_id = ?", (start_id,)):
            if row["material_id"] == target_id or ProductionService._reaches(
                    connection, row["material_id"], target_id, depth + 1):
                return True
        return False

    def recipe_waste_map(self) -> dict[int, float]:
        """{id linii receptury: odpad %} — tylko linie z odpadem."""
        with connect() as connection:
            rows = connection.execute("SELECT id, waste_percent FROM recipe_lines WHERE waste_percent > 0").fetchall()
        return {r["id"]: float(r["waste_percent"]) for r in rows}

    def order_parents(self) -> dict[int, int]:
        """{id zlecenia-polproduktu: id zlecenia glownego}."""
        with connect() as connection:
            rows = connection.execute(
                "SELECT id, parent_order_id FROM production_orders WHERE parent_order_id IS NOT NULL").fetchall()
        return {r["id"]: r["parent_order_id"] for r in rows}

    def delete_recipe_line(self, recipe_id: int) -> None:
        with connect() as connection:
            connection.execute("DELETE FROM recipe_lines WHERE id = ?", (recipe_id,))

    def list_recipes(self) -> list[RecipeLine]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    rl.id,
                    rl.product_id,
                    product.name AS product_name,
                    rl.material_id,
                    material.name AS material_name,
                    rl.quantity_per_unit
                FROM recipe_lines rl
                JOIN items product ON product.id = rl.product_id
                JOIN items material ON material.id = rl.material_id
                ORDER BY product.name, material.name
                """
            ).fetchall()
        return [RecipeLine(**dict(row)) for row in rows]

    def complete_order(self, *, product_id: int, quantity: float, note: str,
                        materials: list[dict] | None = None) -> None:
        """materials: opcjonalna lista {"material_id": int, "quantity": float}
        z ILOSCIAMI CALKOWITYMI do zuzycia (nie "na sztuke" jak w recepturze).
        Bez materials zuzycie liczy sie z receptury (z odpadem %). Skladnik-polprodukt, ktorego
        brakuje na magazynie, jest dowyprodukowany automatycznie z jego wlasnej receptury
        (zlecenia podrzedne); calosc jest jedna transakcja — przy braku czegokolwiek nic sie nie zapisze."""
        if quantity <= 0:
            raise ProductionError("Ilosc produkcji musi byc wieksza od zera.")
        with connect() as connection:
            self._produce(connection, product_id, quantity, note, materials, 0)

    def _produce(self, connection, product_id: int, quantity: float, note: str,
                 materials: list[dict] | None, depth: int) -> int:
        product = connection.execute("SELECT * FROM items WHERE id = ?", (product_id,)).fetchone()
        if product is None or product["item_type"] not in PRODUCIBLE:
            raise ProductionError("Wybierz poprawny produkt lub materiał.")
        sub_ids: list[int] = []

        if materials is not None:
            if not materials:
                raise ProductionError("Wybierz przynajmniej jeden material do zuzycia.")
            consumption = []
            for entry in materials:
                used_qty = entry["quantity"]
                if used_qty <= 0:
                    raise ProductionError("Ilosc materialu musi byc wieksza od zera.")
                row = connection.execute(
                    "SELECT id, name, unit, stock_quantity, item_type FROM items WHERE id = ?",
                    (entry["material_id"],),
                ).fetchone()
                if row is None or row["item_type"] not in (MATERIAL, PRODUCT):
                    raise ProductionError("Wybierz poprawny material.")
                if row["id"] == product_id:
                    raise ProductionError(f"„{row['name']}” nie może powstać z samego siebie — usuń go z listy zużycia.")
                consumption.append({
                    "material_id": row["id"], "used": used_qty, "waste": 0.0,
                    "name": row["name"], "unit": row["unit"],
                })
        else:
            recipe = connection.execute(
                """
                SELECT rl.material_id, rl.quantity_per_unit, rl.waste_percent, i.name, i.unit, i.item_type
                FROM recipe_lines rl
                JOIN items i ON i.id = rl.material_id
                WHERE rl.product_id = ?
                """,
                (product_id,),
            ).fetchall()
            if not recipe:
                raise ProductionError(
                    "Ten produkt nie ma jeszcze receptury. "
                    "Podaj materialy recznie albo dodaj recepture."
                )
            consumption = []
            for line in recipe:
                base = line["quantity_per_unit"] * quantity
                used = base * (1 + (line["waste_percent"] or 0) / 100)
                if line["item_type"] == PRODUCT:
                    stock = connection.execute("SELECT stock_quantity FROM items WHERE id = ?",
                                               (line["material_id"],)).fetchone()["stock_quantity"]
                    short = used - main_available(connection, line["material_id"], stock)
                    has_recipe = connection.execute(
                        "SELECT 1 FROM recipe_lines WHERE product_id = ? LIMIT 1", (line["material_id"],)).fetchone()
                    if short > EPS and has_recipe:
                        if depth >= MAX_DEPTH:
                            raise ProductionError("Receptura ma zbyt wiele poziomów zagnieżdżenia.")
                        try:
                            sub_ids.append(self._produce(
                                connection, line["material_id"], short,
                                f"Półprodukt do zlecenia: {product['name']}", None, depth + 1))
                        except ProductionError as exc:
                            raise ProductionError(f"Półprodukt „{line['name']}”: {exc}") from exc
                consumption.append({
                    "material_id": line["material_id"], "used": used, "waste": used - base,
                    "name": line["name"], "unit": line["unit"],
                })

        shortages = []
        for line in consumption:       # stany czytane na nowo: podrzedne zlecenia juz zuzyly materialy
            stock = connection.execute("SELECT stock_quantity FROM items WHERE id = ?",
                                       (line["material_id"],)).fetchone()["stock_quantity"]
            available = main_available(connection, line["material_id"], stock)
            if available < line["used"] - EPS:
                shortages.append(
                    f"{line['name']}: potrzeba {line['used']:.3f} {line['unit']}, "
                    f"dostepne {available:.3f} {line['unit']} (magazyn główny)"
                )
        if shortages:
            raise ProductionError("Brakuje materialow:\n" + "\n".join(shortages))

        order_id = connection.execute(
            """
            INSERT INTO production_orders (product_id, quantity, status, note)
            VALUES (?, ?, 'zakonczone', ?)
            """,
            (product_id, quantity, note.strip()),
        ).lastrowid
        for sub_id in sub_ids:
            connection.execute("UPDATE production_orders SET parent_order_id = ? WHERE id = ?", (order_id, sub_id))

        for line in consumption:
            connection.execute(
                "UPDATE items SET stock_quantity = stock_quantity - ? WHERE id = ?",
                (line["used"], line["material_id"]),
            )
            connection.execute(
                """
                INSERT INTO production_consumptions (order_id, material_id, quantity, waste_quantity)
                VALUES (?, ?, ?, ?)
                """,
                (order_id, line["material_id"], line["used"], max(line["waste"], 0.0)),
            )
        connection.execute(
            "UPDATE items SET stock_quantity = stock_quantity + ? WHERE id = ?",
            (quantity, product_id),
        )
        return order_id

    def complete_batch(self, *, outputs: list[dict], materials: list[dict], note: str = "") -> list[int]:
        """Produkcja zbiorcza: kilka produktow z jednego zestawu materialow.

        outputs:   [{"product_id", "quantity", "share": udzial kosztu w % (opcjonalny)}]
        materials: [{"material_id", "quantity"}] - ILOSCI CALKOWITE do zuzycia.
        Koszt materialow dzieli sie miedzy produkty wg "share"; gdy zadnego nie podano - proporcjonalnie
        do ilosci. Kazdy produkt dostaje wlasne zlecenie (z wlasna czescia zuzycia), wiec koszt FIFO,
        historia i stany dzialaja jak dla zwyklej produkcji. Zwraca id zlecen. Calosc = jedna transakcja."""
        if not outputs:
            raise ProductionError("Dodaj przynajmniej jeden produkt do wyprodukowania.")
        if not materials:
            raise ProductionError("Dodaj przynajmniej jeden materiał do zużycia.")
        product_ids = [o["product_id"] for o in outputs]
        if len(set(product_ids)) != len(product_ids):
            raise ProductionError("Ten sam produkt występuje dwa razy — połącz pozycje.")
        weights = []
        manual = any(o.get("share") is not None for o in outputs)
        for o in outputs:
            if o["quantity"] <= 0:
                raise ProductionError("Ilość produktu musi być większa od zera.")
            weight = float(o["share"] or 0) if manual else float(o["quantity"])
            if weight <= 0:
                raise ProductionError("Każdy produkt musi mieć udział w koszcie większy od zera.")
            weights.append(weight)
        total_weight = sum(weights)

        merged: dict[int, float] = {}
        for m in materials:
            if m["quantity"] <= 0:
                raise ProductionError("Ilość materiału musi być większa od zera.")
            merged[m["material_id"]] = merged.get(m["material_id"], 0.0) + m["quantity"]

        with connect() as connection:
            for pid in product_ids:
                row = connection.execute("SELECT item_type FROM items WHERE id = ?", (pid,)).fetchone()
                if row is None or row["item_type"] not in PRODUCIBLE:
                    raise ProductionError("Wybierz poprawny produkt lub materiał.")
            shortages, names = [], {}
            for mid, qty in merged.items():
                row = connection.execute("SELECT name, unit, stock_quantity, item_type FROM items WHERE id = ?",
                                         (mid,)).fetchone()
                if row is None or row["item_type"] not in (MATERIAL, PRODUCT):
                    raise ProductionError("Wybierz poprawny materiał.")
                if mid in product_ids:
                    raise ProductionError(f"„{row['name']}” jest jednocześnie zużywany i produkowany — "
                                          "pozycja nie może powstać z samej siebie.")
                names[mid] = row["name"]
                available = main_available(connection, mid, row["stock_quantity"])
                if available < qty - EPS:
                    shortages.append(f"{row['name']}: potrzeba {qty:.3f} {row['unit']}, "
                                     f"dostepne {available:.3f} {row['unit']} (magazyn główny)")
            if shortages:
                raise ProductionError("Brakuje materialow:\n" + "\n".join(shortages))

            order_ids: list[int] = []
            remaining = dict(merged)
            for index, (o, weight) in enumerate(zip(outputs, weights)):
                order_id = connection.execute(
                    "INSERT INTO production_orders (product_id, quantity, status, note) VALUES (?, ?, 'zakonczone', ?)",
                    (o["product_id"], o["quantity"], note.strip())).lastrowid
                order_ids.append(order_id)
                last = index == len(outputs) - 1
                for mid, qty in merged.items():
                    part = remaining[mid] if last else qty * weight / total_weight
                    remaining[mid] -= part
                    if part <= 0:
                        continue
                    connection.execute(
                        "INSERT INTO production_consumptions (order_id, material_id, quantity, waste_quantity) "
                        "VALUES (?, ?, ?, 0)", (order_id, mid, part))
                connection.execute("UPDATE items SET stock_quantity = stock_quantity + ? WHERE id = ?",
                                   (o["quantity"], o["product_id"]))
            for mid, qty in merged.items():
                connection.execute("UPDATE items SET stock_quantity = stock_quantity - ? WHERE id = ?", (qty, mid))
            batch_id = order_ids[0]
            tag = f"Produkcja zbiorcza #{batch_id}"
            connection.execute(
                f"UPDATE production_orders SET batch_id = ?, note = ? WHERE id IN ({','.join('?' * len(order_ids))})",
                (batch_id, (note.strip() + " · " if note.strip() else "") + tag, *order_ids))
        return order_ids

    def delete_order(self, order_id: int) -> None:
        """Cofa zlecenie razem z jego zleceniami podrzednymi (polproduktami dowyprodukowanymi automatycznie).
        Zlecenie z produkcji zbiorczej cofa cala partie (wszystkie produkty naraz)."""
        with connect() as connection:
            row = connection.execute("SELECT batch_id FROM production_orders WHERE id = ?", (order_id,)).fetchone()
            if row is not None and row["batch_id"] is not None:
                ids = [r["id"] for r in connection.execute(
                    "SELECT id FROM production_orders WHERE batch_id = ? ORDER BY id DESC", (row["batch_id"],))]
                for oid in ids:
                    self._delete_order(connection, oid)
            else:
                self._delete_order(connection, order_id)

    def _delete_order(self, connection, order_id: int) -> None:
        order = connection.execute("SELECT * FROM production_orders WHERE id = ?", (order_id,)).fetchone()
        if order is None:
            return
        product = connection.execute("SELECT stock_quantity, unit FROM items WHERE id = ?", (order["product_id"],)).fetchone()
        if product is None:
            raise ProductionError("Nie mozna cofnac produkcji, bo produkt juz nie istnieje.")
        if product["stock_quantity"] < order["quantity"]:
            raise ProductionError(
                f"Nie mozna usunac produkcji, bo na magazynie jest tylko {product['stock_quantity']:.3f} {product['unit']} produktu."
            )
        children = [r["id"] for r in connection.execute(
            "SELECT id FROM production_orders WHERE parent_order_id = ?", (order_id,))]

        connection.execute(
            "UPDATE items SET stock_quantity = stock_quantity - ? WHERE id = ?",
            (order["quantity"], order["product_id"]),
        )
        consumptions = connection.execute(
            "SELECT material_id, quantity FROM production_consumptions WHERE order_id = ?",
            (order_id,),
        ).fetchall()
        for consumption in consumptions:
            connection.execute(
                "UPDATE items SET stock_quantity = stock_quantity + ? WHERE id = ?",
                (consumption["quantity"], consumption["material_id"]),
            )
        connection.execute("DELETE FROM production_orders WHERE id = ?", (order_id,))
        for child_id in children:      # polprodukty wracaja do skladnikow po zwrocie ich zuzycia
            self._delete_order(connection, child_id)

    # ------------------------------------------------------------------ planowanie (receptury wielopoziomowe)

    def _plan(self, connection, product_id: int, quantity: float, stock: dict, raw: dict, subs: dict,
              missing: dict, depth: int = 0) -> None:
        def have(item_id: int) -> float:
            if item_id not in stock:
                row = connection.execute("SELECT stock_quantity FROM items WHERE id = ?", (item_id,)).fetchone()
                stock[item_id] = main_available(connection, item_id, row["stock_quantity"]) if row else 0.0
            return stock[item_id]

        for line in connection.execute(
                """SELECT rl.material_id, rl.quantity_per_unit, rl.waste_percent, i.item_type
                   FROM recipe_lines rl JOIN items i ON i.id = rl.material_id WHERE rl.product_id = ?""",
                (product_id,)).fetchall():
            comp = line["material_id"]
            used = line["quantity_per_unit"] * quantity * (1 + (line["waste_percent"] or 0) / 100)
            has_recipe = line["item_type"] == PRODUCT and connection.execute(
                "SELECT 1 FROM recipe_lines WHERE product_id = ? LIMIT 1", (comp,)).fetchone()
            if has_recipe and depth < MAX_DEPTH:
                from_stock = min(have(comp), used)
                stock[comp] = have(comp) - from_stock
                short = used - from_stock
                if short > EPS:
                    subs[comp] = subs.get(comp, 0.0) + short
                    self._plan(connection, comp, short, stock, raw, subs, missing, depth + 1)
            else:
                raw[comp] = raw.get(comp, 0.0) + used
                available = have(comp)
                stock[comp] = max(available - used, 0.0)
                if used > available + EPS:
                    missing[comp] = missing.get(comp, 0.0) + used - available

    def plan(self, product_id: int, quantity: float) -> dict:
        """Podglad produkcji bez zapisu: {"raw": {item: potrzeba}, "subassemblies": {item: do dowyprodukowania},
        "missing": {item: brakuje}} — z uwzglednieniem stanow polproduktow i odpadu."""
        raw: dict = {}
        subs: dict = {}
        missing: dict = {}
        with connect() as connection:
            self._plan(connection, product_id, quantity, {}, raw, subs, missing)
        return {"raw": raw, "subassemblies": subs, "missing": missing}

    def max_producible(self, product_id: int) -> int | None:
        """Ile sztuk produktu da sie wyprodukowac z obecnych stanow (wraz z polproduktami); None bez receptury."""
        with connect() as connection:
            if not connection.execute("SELECT 1 FROM recipe_lines WHERE product_id = ? LIMIT 1", (product_id,)).fetchone():
                return None

            def feasible(q: int) -> bool:
                missing: dict = {}
                self._plan(connection, product_id, float(q), {}, {}, {}, missing)
                return not missing

            if not feasible(1):
                return 0
            low, high = 1, 2
            while feasible(high) and high < 1_000_000:
                low, high = high, high * 2
            while high - low > 1:
                mid = (low + high) // 2
                low, high = (mid, high) if feasible(mid) else (low, mid)
            return low

    def list_consumptions(self) -> list[Consumption]:
        """Zuzycie materialow wszystkich zlecen (do panelu szczegolow w Historii produkcji)."""
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT pc.order_id, pc.material_id, i.name AS material_name, i.unit, pc.quantity,
                       pc.waste_quantity AS waste
                FROM production_consumptions pc
                JOIN items i ON i.id = pc.material_id
                ORDER BY pc.order_id, i.name
                """
            ).fetchall()
        return [Consumption(**dict(row)) for row in rows]

    def list_orders(self) -> list[ProductionOrder]:
        with connect() as connection:
            rows = connection.execute(
                """
                SELECT
                    po.id,
                    po.product_id,
                    i.name AS product_name,
                    po.quantity,
                    po.status,
                    po.note,
                    po.created_at
                FROM production_orders po
                JOIN items i ON i.id = po.product_id
                ORDER BY po.created_at DESC, po.id DESC
                """
            ).fetchall()
        return [ProductionOrder(**dict(row)) for row in rows]
