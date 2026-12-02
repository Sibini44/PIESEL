from __future__ import annotations

from pathlib import Path

from mini_erp.quest_service import quest_events, QuestService
from .notification_center import NotificationCenter
from .constants import TAB_QUESTY


class AchievementToastManager:
    """Cienki adapter nad NotificationCenter - subskrybuje quest_events.quest_completed
    i przy kazdym ukonczonym queście woła notification_center.notify(kind='achievement', ...).

    Podlacz raz przy starcie appki:

        self._notifications = NotificationCenter(self, sound_path=...)
        self._achievements = AchievementToastManager(self._notifications, self.quest_service, self)
    """

    def __init__(self, notification_center: NotificationCenter, quest_service: QuestService, main_window) -> None:
        self._notifications = notification_center
        self._quest_service = quest_service
        self._main_window = main_window
        quest_events.quest_completed.connect(self._on_quest_completed)

    def _on_quest_completed(self, quest_id: int) -> None:
        quest = self._quest_service.get_quest(quest_id)
        if quest is None:
            return
        self._notifications.notify(
            kind="achievement",
            title=quest.title,
            subtitle=f"+{quest.reward_xp} XP",
            icon_path=quest.icon_path,
            play_sound=True,
            on_click=lambda: self._main_window._go_to_tab(TAB_QUESTY),
        )
