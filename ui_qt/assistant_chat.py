"""Okno rozmowy z asystentką (albo Piesełem - zależnie od wyglądu): pytania po polsku, odpowiedzi z danych programu, wlasna osobowosc.
Dziala offline (mini_erp/assistant_brain.py). Klikalne akcje w odpowiedziach otwieraja moduly/rekordy."""
from __future__ import annotations

import html
from typing import Callable

from PySide6.QtCore import QEvent, QSettings, Qt, QTimer
from PySide6.QtGui import QPalette
from PySide6.QtWidgets import (
    QComboBox, QDialog, QHBoxLayout, QLabel, QLineEdit, QPushButton, QTextBrowser, QVBoxLayout, QWidget,
)

from mini_erp.assistant_brain import TAB_LABEL, Answer, Brain, Persona

STYLES = [("Rzeczowy", 0), ("Normalny (domyślny)", 1), ("Żywiołowy", 2)]
MOOD_FACES = {
    "piesel": {"talk": "🐶", "happy": "🐕", "worry": "🐕‍🦺"},
    "asystentka": {"talk": "🙂", "happy": "😊", "worry": "😟"},
}


class AssistantChat(QDialog):
    def __init__(self, on_action: Callable[[tuple], None], todo_provider: Callable[[], list] | None = None,
                 fmt: Callable[[float], str] | None = None, parent: QWidget | None = None,
                 persona_kind: str = "asystentka") -> None:
        super().__init__(parent)
        self.setWindowFlag(Qt.WindowContextHelpButtonHint, False)
        self.resize(520, 640)
        self._on_action = on_action
        level = int(QSettings("PIESEL", "Assistant").value("chat_style", 1))
        self._brain = Brain(Persona(level, kind=persona_kind), todo_provider=todo_provider, fmt=fmt)
        self._msgs: list[tuple[str, str, list, tuple | None]] = []   # (kto, tekst, akcje, (pytanie, intencja) dla "to nie to")
        self._links: dict[str, tuple] = {}
        self._history: list[str] = []
        self._hpos = 0

        self._face = QLabel(); self._face.setStyleSheet("font-size:30px;")
        title = self._title = QLabel(); title.setStyleSheet("font-size:17px;font-weight:700;")
        self._sub = QLabel(); self._sub.setObjectName("subtitle"); sub = self._sub
        self._update_sub()
        col = QVBoxLayout(); col.setSpacing(0); col.addWidget(title); col.addWidget(sub)
        self._style = QComboBox()
        for name, lv in STYLES:
            self._style.addItem(name, lv)
        self._style.setCurrentIndex(max(0, min(2, level))); self._style.setToolTip("Charakter asystenta")
        self._style.currentIndexChanged.connect(self._style_changed)
        head = QHBoxLayout(); head.addWidget(self._face); head.addLayout(col, 1); head.addWidget(self._style)

        self._view = QTextBrowser(); self._view.setOpenLinks(False); self._view.anchorClicked.connect(self._link)
        self._chips = QHBoxLayout(); self._chips.setSpacing(6)
        self._chips_box = QWidget(); self._chips_box.setLayout(self._chips)
        self._input = QLineEdit(); self._input.setPlaceholderText("Zapytaj o klienta, towar, sprzedaż, terminy…   (↑ poprzednie pytanie)")
        self._input.returnPressed.connect(self._send); self._input.installEventFilter(self)
        send = QPushButton("Wyślij"); send.setObjectName("primary"); send.clicked.connect(self._send)
        clear = QPushButton("Wyczyść"); clear.clicked.connect(self._clear)
        forget = self._forget_btn = QPushButton("Zapomnij naukę"); forget.clicked.connect(self._forget)
        row = QHBoxLayout(); row.addWidget(self._input, 1); row.addWidget(send); row.addWidget(clear)
        row2 = QHBoxLayout(); row2.addStretch(1); row2.addWidget(forget)
        lay = QVBoxLayout(self); lay.addLayout(head); lay.addWidget(self._view, 1); lay.addWidget(self._chips_box); lay.addLayout(row); lay.addLayout(row2)
        self._apply_persona()
        self._greet()

    # ----- postac (zalezy od wygladu asystentki)
    @property
    def _p(self) -> Persona:
        return self._brain.persona

    def _faces(self) -> dict:
        return MOOD_FACES["piesel" if self._p.is_dog else "asystentka"]

    def _apply_persona(self) -> None:
        dog = self._p.is_dog
        self.setWindowTitle("Rozmowa z Piesełem" if dog else "Rozmowa z asystentką")
        self._title.setText(self._p.NAME)
        self._face.setText(self._faces()["talk"])
        self._forget_btn.setToolTip(f"Usuwa to, czego {self._p.g('Pieseł nauczył', 'asystentka nauczyła')} się z Twoich poprawek")
        self._update_sub()

    def set_persona(self, kind: str) -> None:
        """Zmiana wygladu asystentki na inna postac (asystentka <-> Pieseł) - od razu mowi po nowemu."""
        if kind == self._p.kind:
            return
        self._p.kind = kind
        self._apply_persona()
        self._show(Answer(self._p.g("Hau! Teraz ja tu rządzę. 🐕", "Cześć! Teraz ja tu pomagam. 😊"), "happy"))

    # ----- rozmowa
    def _update_sub(self) -> None:
        n = self._brain.learned_count()
        p = self._p
        self._sub.setText(p.g("Lokalny asystent", "Lokalna asystentka") + " — działa bez internetu"
                          + (f" · {p.g('nauczył', 'nauczyła')} się z Twoich poprawek: {n}" if n else " · uczy się z Twoich poprawek"))

    def _forget(self) -> None:
        self._brain.reset_learning(); self._update_sub()
        self._show(Answer(f"{self._p.g('Zapomniałem', 'Zapomniałam')} wszystko, czego uczyłeś mnie osobiście. "
                          f"Wracam do ustawień fabrycznych.{self._p.paw}", "talk"))

    def _greet(self) -> None:
        self._show(self._brain.greeting())

    def _clear(self) -> None:
        self._msgs.clear(); self._links.clear(); self._greet()

    def _style_changed(self) -> None:
        lv = self._style.currentData()
        self._brain.persona.level = lv
        QSettings("PIESEL", "Assistant").setValue("chat_style", lv)
        p = self._p
        self._show(Answer({0: f"Dobrze, będę {p.g('rzeczowy', 'rzeczowa')}.", 1: f"Wracam do normalnego trybu.{p.paw}",
                           2: "Jazda! Pełna energia! " + p.g("🐕💨", "✨")}[lv], "happy"))

    def ask(self, text: str) -> None:
        """Mozna wywolac z zewnatrz (np. z asystentki) - pytanie pojawia sie w rozmowie."""
        text = (text or "").strip()
        if not text:
            return
        self._history.append(text); self._hpos = len(self._history)
        self._msgs.append(("user", text, [], None))
        self._msgs.append(("typing", "…", [], None)); self._render()
        QTimer.singleShot(280, lambda: self._answer(text))

    def _answer(self, text: str, force: str | None = None, note: str = "") -> None:
        if self._msgs and self._msgs[-1][0] == "typing":
            self._msgs.pop()
        a = self._brain.ask(text, force=force)
        if note:
            a.text = note + "\n" + a.text
        self._show(a)

    def _send(self) -> None:
        t = self._input.text(); self._input.clear(); self.ask(t)

    def _show(self, a: Answer) -> None:
        self._face.setText(self._faces().get(a.mood, self._faces()["talk"]))
        self._msgs.append(("bot", a.text, a.actions, (a.query, a.intent) if a.intent and a.query else None)); self._msgs[:] = self._msgs[-60:]
        self._set_chips(a.chips); self._render()
        if a.auto:                                                      # polecenie ("dodaj sprzedaz") - od razu otwieramy okno
            QTimer.singleShot(250, lambda act=a.auto: self._on_action(act))

    def _set_chips(self, chips: list[str]) -> None:
        while self._chips.count():
            w = self._chips.takeAt(0).widget()
            if w:
                w.deleteLater()
        for c in chips[:4]:
            b = QPushButton(c); b.setCursor(Qt.PointingHandCursor); b.clicked.connect(lambda _=False, t=c: self.ask(t))
            self._chips.addWidget(b)
        self._chips.addStretch(1)
        self._chips_box.setVisible(bool(chips))

    # ----- rysowanie
    def _render(self) -> None:
        pal = self.palette()
        base, text = pal.color(QPalette.Base).name(), pal.color(QPalette.Text).name()
        acc = pal.color(QPalette.Highlight).name()
        bot_bg = pal.color(QPalette.AlternateBase).name()
        parts, self._links = [], {}
        n = 0
        for who, txt, actions, fix in self._msgs:
            body = html.escape(txt).replace("\n", "<br>")
            if who == "user":
                parts.append(f'<table width="100%"><tr><td width="22%"></td><td align="right" style="background:{acc};color:#fff;padding:8px 12px;">{body}</td></tr></table><div></div>')
            elif who == "typing":
                parts.append('<p style="color:gray;">' + ("🐾 węszę…" if self._p.is_dog else "szukam…") + '</p>')
            else:
                links = []
                for a in actions:
                    n += 1; key = f"act{n}"; self._links[key] = a
                    links.append(f'<a href="{key}" style="color:{acc};">{html.escape(self._label(a))}</a>')
                if fix:
                    n += 1; key = f"act{n}"; self._links[key] = ("fix", fix[0], fix[1])
                    links.append(f'<a href="{key}" style="color:gray;">↩ to nie to</a>')
                extra = ("<br><br>" + " &nbsp;·&nbsp; ".join(links)) if links else ""
                parts.append(f'<table width="100%"><tr><td style="background:{bot_bg};color:{text};padding:8px 12px;">{body}{extra}</td><td width="14%"></td></tr></table><div></div>')
        self._view.setHtml(f'<body style="background:{base};color:{text};">' + "".join(parts) + "</body>")
        self._view.verticalScrollBar().setValue(self._view.verticalScrollBar().maximum())

    @staticmethod
    def _label(a: tuple) -> str:
        if a[0] == "tab":
            return f"➜ Otwórz: {TAB_LABEL.get(a[1], a[1])}"
        if a[0] == "record":
            return f"➜ Pokaż {a[2]}"
        if a[0] == "learn":
            return f"👉 {a[3]}"
        if a[0] == "cmd":
            return {"remind": "📅 Dodaj do kalendarza", "restock": "🛒 Zamów braki…", "backup": "💾 Kopia zapasowa…",
                    "new_sale": "➕ Nowa sprzedaż", "new_purchase": "➕ Nowy zakup", "new_client": "➕ Nowy klient",
                    "new_production": "🏭 Nowa produkcja", "new_item": "➕ Nowa pozycja"}.get(a[1], a[1])
        return f"👉 {a[2] if len(a) > 2 else a[1]}"

    def _link(self, url) -> None:
        a = self._links.get(url.toString())
        if not a:
            return
        if a[0] == "ask":
            self.ask(a[1])
        elif a[0] == "learn":                                           # wybor uzytkownika uczy model
            self._brain.learn(a[1], a[2]); self._update_sub()
            self._msgs.append(("typing", "…", [], None)); self._render()
            QTimer.singleShot(200, lambda: self._answer(a[1], force=a[2], note=f"Zapamiętane! Następnym razem zrozumiem to {self._p.g('sam', 'sama')}.{self._p.paw}"))
        elif a[0] == "fix":
            self._show(self._brain.suggest_fix(a[1], a[2]))
        else:
            self._on_action(a)

    # ----- historia pytan strzalkami
    def eventFilter(self, obj, ev) -> bool:                           # noqa: N802
        if obj is self._input and ev.type() == QEvent.KeyPress and self._history:
            if ev.key() == Qt.Key_Up:
                self._hpos = max(0, self._hpos - 1); self._input.setText(self._history[self._hpos]); return True
            if ev.key() == Qt.Key_Down:
                self._hpos = min(len(self._history), self._hpos + 1)
                self._input.setText(self._history[self._hpos] if self._hpos < len(self._history) else ""); return True
        return super().eventFilter(obj, ev)

    def showEvent(self, e) -> None:                                   # noqa: N802
        super().showEvent(e); self._input.setFocus()
