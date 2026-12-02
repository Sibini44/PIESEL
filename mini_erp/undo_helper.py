"""Cofanie usuniec: migawka wierszy (rodzic + zalezne) przed DELETE i ich przywrocenie z tymi samymi id."""
from __future__ import annotations

from typing import Callable, Sequence


class Snapshot:
    def __init__(self, conn_factory: Callable, tables: list[tuple[str, list[dict]]]) -> None:
        self._factory = conn_factory
        self.tables = tables

    @classmethod
    def take(cls, conn_factory: Callable, specs: Sequence[tuple[str, str, tuple]]) -> "Snapshot":
        """specs: (tabela, warunek WHERE, parametry) - rodzic pierwszy, potem tabele zalezne."""
        out = []
        with conn_factory() as conn:
            for table, where, params in specs:
                out.append((table, [dict(r) for r in conn.execute(f"SELECT * FROM {table} WHERE {where}", params).fetchall()]))
        return cls(conn_factory, out)

    @property
    def empty(self) -> bool:
        return not any(rows for _t, rows in self.tables)

    def restore(self) -> None:
        with self._factory() as conn:
            for table, rows in self.tables:
                for row in rows:
                    cols = list(row)
                    conn.execute(f"INSERT OR REPLACE INTO {table} ({', '.join(cols)}) VALUES ({', '.join('?' * len(cols))})", [row[c] for c in cols])
