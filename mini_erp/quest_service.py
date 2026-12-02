from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from enum import Enum

from PySide6.QtCore import QObject, Signal

from mini_erp.database import connect


class QuestType(str, Enum):
    SELL = "sell"
    PRODUCE = "produce"


class QuestStatus(str, Enum):
    ACTIVE = "active"
    COMPLETED = "completed"
    FAILED = "failed"


@dataclass
class Quest:
    id: int
    title: str
    quest_type: QuestType
    target_product_id: int
    target_qty: float
    progress_qty: float
    status: QuestStatus
    deadline: str | None
    reward_xp: int
    icon_path: str | None = None

    @property
    def progress_pct(self) -> int:
        if self.target_qty <= 0:
            return 0
        return min(100, int(self.progress_qty / self.target_qty * 100))

    @classmethod
    def from_row(cls, row: sqlite3.Row) -> "Quest":
        return cls(
            id=row["id"],
            title=row["title"],
            quest_type=QuestType(row["quest_type"]),
            target_product_id=row["target_product_id"],
            target_qty=row["target_qty"],
            progress_qty=row["progress_qty"],
            status=QuestStatus(row["status"]),
            deadline=row["deadline"],
            reward_xp=row["reward_xp"],
            icon_path=row["icon_path"] if "icon_path" in row.keys() else None,
        )


class QuestEventBus(QObject):
    """Singleton - importuj `quest_events` z tego modulu, nie twórz nowej instancji.
    Wolamy sale_completed/production_completed z main_window.py, PO udanym
    zapisie sprzedazy/produkcji (patrz INTEGRACJA w main_window.py)."""

    sale_completed = Signal(int, float)         # product_id, quantity
    production_completed = Signal(int, float)   # product_id, quantity
    quest_completed = Signal(int)               # quest_id - do dialogow mentora pozniej


quest_events = QuestEventBus()


class QuestService:
    """Podlacz raz przy starcie appki (np. obok tworzenia innych *_service
    w MainWindow.__init__): self.quest_service = QuestService()
    Samo utworzenie instancji podpina subskrypcje do event busa."""

    def __init__(self) -> None:
        quest_events.sale_completed.connect(
            lambda pid, qty: self._advance(QuestType.SELL, pid, qty, "sale_completed")
        )
        quest_events.production_completed.connect(
            lambda pid, qty: self._advance(QuestType.PRODUCE, pid, qty, "production_completed")
        )

    def _advance(self, quest_type: QuestType, product_id: int, qty: float, source_event: str) -> None:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM quests WHERE quest_type = ? AND target_product_id = ? AND status = 'active'",
                (quest_type.value, product_id),
            ).fetchall()
            for row in rows:
                quest = Quest.from_row(row)
                new_progress = min(quest.target_qty, quest.progress_qty + qty)
                now_complete = new_progress >= quest.target_qty

                conn.execute(
                    """UPDATE quests SET progress_qty = ?, status = ?,
                       completed_at = CASE WHEN ? THEN datetime('now', 'localtime') ELSE completed_at END
                       WHERE id = ?""",
                    (
                        new_progress,
                        QuestStatus.COMPLETED.value if now_complete else quest.status.value,
                        now_complete,
                        quest.id,
                    ),
                )
                conn.execute(
                    "INSERT INTO quest_progress_log (quest_id, delta_qty, source_event) VALUES (?, ?, ?)",
                    (quest.id, qty, source_event),
                )
                if now_complete:
                    conn.execute("UPDATE player_progress SET xp = xp + ? WHERE id = 1", (quest.reward_xp,))
                conn.commit()

                if now_complete:
                    quest_events.quest_completed.emit(quest.id)

    # --- odczyt dla UI (quest log / dashboard) ---

    def get_quest(self, quest_id: int) -> Quest | None:
        with connect() as conn:
            row = conn.execute("SELECT * FROM quests WHERE id = ?", (quest_id,)).fetchone()
            return Quest.from_row(row) if row else None

    def list_active(self) -> list[Quest]:
        with connect() as conn:
            rows = conn.execute("SELECT * FROM quests WHERE status = 'active' ORDER BY created_at").fetchall()
            return [Quest.from_row(r) for r in rows]

    def list_completed(self) -> list[Quest]:
        with connect() as conn:
            rows = conn.execute(
                "SELECT * FROM quests WHERE status = 'completed' ORDER BY completed_at DESC"
            ).fetchall()
            return [Quest.from_row(r) for r in rows]

    def create_quest(
        self,
        title: str,
        quest_type: QuestType | str,
        target_product_id: int,
        target_qty: float,
        reward_xp: int = 0,
        deadline: str | None = None,
        icon_path: str | None = None,
    ) -> int:
        quest_type = QuestType(quest_type)
        with connect() as conn:
            cur = conn.execute(
                """INSERT INTO quests (title, quest_type, target_product_id, target_qty, reward_xp, deadline, icon_path)
                   VALUES (?, ?, ?, ?, ?, ?, ?)""",
                (title, quest_type.value, target_product_id, target_qty, reward_xp, deadline, icon_path),
            )
            conn.commit()
            return cur.lastrowid
