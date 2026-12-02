"""Okno „Edytuj teksty i głosy” asystentki."""
from __future__ import annotations

from pathlib import Path

from PySide6.QtCore import Qt
from PySide6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                               QMessageBox, QPushButton, QSlider, QSpinBox, QTableWidget, QTableWidgetItem,
                               QVBoxLayout, QWidget)

from .assistant_content import AUDIO_EXT, EVENT_LABELS, KIND_LABELS, AssistantContent

COL_ON, COL_KIND, COL_TEXT, COL_AUDIO = range(4)


def _kind_label(kind: str) -> str:
    if kind in KIND_LABELS:
        return KIND_LABELS[kind]
    if kind in EVENT_LABELS:
        return EVENT_LABELS[kind]
    if kind.startswith("tab:"):
        name = kind[4:].strip()
        parts = name.split(" ", 1)
        if len(parts) == 2 and not parts[0].isascii():
            name = parts[1]
        return f"Wskazówka zakładki: {name}"
    return kind


class AssistantEditor(QDialog):
    def __init__(self, content: AssistantContent, assistant=None, tab_tips: dict | None = None, parent=None) -> None:
        super().__init__(parent)
        self.setWindowTitle("Asystentka — teksty i głosy")
        self.setMinimumSize(1050, 640)
        self._content, self._assistant, self._tab_tips = content, assistant, tab_tips or {}
        self._entries = [dict(e) for e in content.entries]
        self._new_audio: dict[str, Path] = {}       # id -> wskazany plik (kopiowany dopiero po zapisie)
        self._removed_audio: set[str] = set()

        hint = QLabel("Teksty „cykliczne” pojawiają się co jakiś czas, zdarzenia reagują na Twoje akcje, a wskazówki "
                      "zakładek wyświetlają się raz przy pierwszym wejściu. Do każdego tekstu możesz wgrać nagranie "
                      f"({', '.join(AUDIO_EXT)}) — zostanie odtworzone razem z dymkiem.")
        hint.setWordWrap(True)
        hint.setObjectName("subtitle")

        self._table = QTableWidget(0, 4)
        self._table.setHorizontalHeaderLabels(["Aktywny", "Rodzaj", "Tekst", "Dźwięk"])
        self._table.verticalHeader().setVisible(False)
        self._table.setWordWrap(True)
        self._table.setSelectionBehavior(QTableWidget.SelectRows)
        self._table.setSelectionMode(QTableWidget.SingleSelection)
        h = self._table.horizontalHeader()
        h.setSectionResizeMode(COL_ON, QHeaderView.ResizeToContents)
        h.setSectionResizeMode(COL_KIND, QHeaderView.Fixed)
        self._table.setColumnWidth(COL_KIND, 235)
        h.setSectionResizeMode(COL_TEXT, QHeaderView.Stretch)
        h.setSectionResizeMode(COL_AUDIO, QHeaderView.ResizeToContents)

        add_btn = QPushButton("+ Dodaj tekst")
        add_btn.clicked.connect(self._add)
        del_btn = QPushButton("Usuń zaznaczony")
        del_btn.clicked.connect(self._delete)
        reset_btn = QPushButton("Przywróć domyślne…")
        reset_btn.clicked.connect(self._reset)
        row1 = QHBoxLayout()
        for b in (add_btn, del_btn, reset_btn):
            row1.addWidget(b)
        row1.addStretch(1)

        self._interval = QSpinBox()
        self._interval.setRange(2, 480)
        self._interval.setSuffix(" min")
        self._interval.setValue(int(content.settings.get("interval_minutes", 25)))
        self._voice = QCheckBox("Odtwarzaj głos")
        self._voice.setChecked(bool(content.settings.get("voice_enabled", True)))
        self._volume = QSlider(Qt.Horizontal)
        self._volume.setRange(0, 100)
        self._volume.setValue(int(content.settings.get("volume", 70)))
        self._volume.setFixedWidth(130)
        row2 = QHBoxLayout()
        row2.addWidget(QLabel("Odzywaj się co około:"))
        row2.addWidget(self._interval)
        row2.addSpacing(18)
        row2.addWidget(self._voice)
        row2.addWidget(QLabel("Głośność:"))
        row2.addWidget(self._volume)
        row2.addStretch(1)

        self._idle = QSpinBox()
        self._idle.setRange(0, 240)
        self._idle.setSpecialValueText("nigdy")
        self._idle.setSuffix(" min")
        self._idle.setValue(int(content.settings.get("idle_minutes", 10)))
        hour = int(content.settings.get("summary_hour", 16))
        self._summary_on = QCheckBox("Podsumowanie dnia od godz.:")
        self._summary_on.setChecked(hour < 24)
        self._summary = QSpinBox()
        self._summary.setRange(8, 23)
        self._summary.setValue(min(23, max(8, hour)))
        self._summary.setEnabled(hour < 24)
        self._summary_on.toggled.connect(self._summary.setEnabled)
        self._gap = QSpinBox()
        self._gap.setRange(1, 480)
        self._gap.setSuffix(" min")
        self._gap.setValue(int(content.settings.get("min_gap_minutes", 30)))
        row2b = QHBoxLayout()
        row2b.addWidget(QLabel("Zasypiaj po:"))
        row2b.addWidget(self._idle)
        row2b.addSpacing(18)
        row2b.addWidget(self._summary_on)
        row2b.addWidget(self._summary)
        row2b.addSpacing(18)
        row2b.addWidget(QLabel("Odstęp między podpowiedziami:"))
        row2b.addWidget(self._gap)
        row2b.addStretch(1)

        save_btn = QPushButton("Zapisz")
        save_btn.setObjectName("primary")
        save_btn.setDefault(True)
        save_btn.clicked.connect(self._save)
        cancel_btn = QPushButton("Anuluj")
        cancel_btn.clicked.connect(self.reject)
        row3 = QHBoxLayout()
        row3.addStretch(1)
        row3.addWidget(cancel_btn)
        row3.addWidget(save_btn)

        root = QVBoxLayout(self)
        root.addWidget(hint)
        root.addLayout(row1)
        root.addWidget(self._table, 1)
        root.addLayout(row2)
        root.addLayout(row2b)
        root.addLayout(row3)
        self._render()

    # ------------------------------------------------------------------ tabela

    def _render(self) -> None:
        t = self._table
        t.blockSignals(True)
        t.setRowCount(0)
        t.setRowCount(len(self._entries))
        for i, e in enumerate(self._entries):
            chk = QCheckBox()
            chk.setChecked(bool(e.get("enabled", True)))
            chk.toggled.connect(lambda v, ent=e: ent.__setitem__("enabled", bool(v)))
            holder = QWidget()
            hl = QHBoxLayout(holder)
            hl.setContentsMargins(10, 0, 0, 0)
            hl.addWidget(chk)
            t.setCellWidget(i, COL_ON, holder)

            if e["kind"] in KIND_LABELS:
                combo = QComboBox()
                for k, label in KIND_LABELS.items():
                    combo.addItem(label, k)
                combo.setCurrentIndex(combo.findData(e["kind"]))
                combo.currentIndexChanged.connect(lambda _=0, c=combo, ent=e: ent.__setitem__("kind", c.currentData()))
                t.setCellWidget(i, COL_KIND, combo)
            else:
                item = QTableWidgetItem(_kind_label(e["kind"]))
                item.setFlags(Qt.ItemIsEnabled)
                t.setItem(i, COL_KIND, item)

            t.setItem(i, COL_TEXT, QTableWidgetItem(e["text"]))
            t.setCellWidget(i, COL_AUDIO, self._audio_cell(e))
            t.setRowHeight(i, 58)
        t.blockSignals(False)

    def _audio_cell(self, entry: dict) -> QWidget:
        w = QWidget()
        lay = QHBoxLayout(w)
        lay.setContentsMargins(4, 2, 4, 2)
        name = entry.get("audio") or ""
        pending = self._new_audio.get(entry["id"])
        label = QLabel(pending.name if pending else (name or "— brak —"))
        label.setMinimumWidth(110)
        upload = QPushButton("Wgraj…")
        upload.clicked.connect(lambda _=False, ent=entry: self._upload(ent))
        play = QPushButton("▶")
        play.setFixedWidth(34)
        play.setEnabled(bool(pending or name))
        play.clicked.connect(lambda _=False, ent=entry: self._play(ent))
        clear = QPushButton("Usuń")
        clear.setEnabled(bool(pending or name))
        clear.clicked.connect(lambda _=False, ent=entry: self._clear_audio(ent))
        for widget in (label, upload, play, clear):
            lay.addWidget(widget)
        return w

    def _sync_texts(self) -> None:
        for i, e in enumerate(self._entries):
            item = self._table.item(i, COL_TEXT)
            if item is not None:
                e["text"] = item.text()

    def _row_entry(self) -> tuple[int, dict] | None:
        rows = self._table.selectionModel().selectedRows()
        if not rows:
            return None
        return rows[0].row(), self._entries[rows[0].row()]

    # ------------------------------------------------------------------ akcje

    def _add(self) -> None:
        self._sync_texts()
        self._entries.append(AssistantContent._new("tip", "Nowy tekst — kliknij dwukrotnie, aby edytować."))
        self._render()
        self._table.selectRow(len(self._entries) - 1)
        self._table.scrollToBottom()

    def _delete(self) -> None:
        sel = self._row_entry()
        if sel is None:
            return
        self._sync_texts()
        idx, entry = sel
        if entry["kind"].startswith(("event:", "tab:")):
            if QMessageBox.question(self, "Usuń", "To tekst systemowy (zdarzenie/zakładka). Usunąć go? "
                                    "Asystentka nie będzie wtedy reagować na to zdarzenie.") != QMessageBox.Yes:
                return
        if entry.get("audio"):
            self._removed_audio.add(entry["audio"])
        self._new_audio.pop(entry["id"], None)
        del self._entries[idx]
        self._render()

    def _reset(self) -> None:
        if QMessageBox.question(self, "Przywróć domyślne", "Zastąpić wszystkie teksty domyślnymi? "
                                "Twoje zmiany i wgrane nagrania zostaną usunięte.") != QMessageBox.Yes:
            return
        for e in self._entries:
            if e.get("audio"):
                self._removed_audio.add(e["audio"])
        self._new_audio.clear()
        self._entries = self._content.defaults(self._tab_tips)
        self._render()

    def _upload(self, entry: dict) -> None:
        self._sync_texts()
        filt = "Nagrania (" + " ".join("*" + e for e in AUDIO_EXT) + ")"
        path, _ = QFileDialog.getOpenFileName(self, "Wybierz nagranie", "", filt)
        if not path:
            return
        if Path(path).suffix.lower() not in AUDIO_EXT:
            QMessageBox.warning(self, "Nagranie", "Nieobsługiwany format pliku.")
            return
        self._new_audio[entry["id"]] = Path(path)
        self._render_keep_selection()

    def _clear_audio(self, entry: dict) -> None:
        self._sync_texts()
        if entry.get("audio"):
            self._removed_audio.add(entry["audio"])
            entry["audio"] = ""
        self._new_audio.pop(entry["id"], None)
        self._render_keep_selection()

    def _render_keep_selection(self) -> None:
        row = self._table.currentRow()
        self._render()
        if row >= 0:
            self._table.selectRow(row)

    def _play(self, entry: dict) -> None:
        path = self._new_audio.get(entry["id"]) or self._content.audio_path(entry)
        if path and self._assistant is not None:
            self._assistant.play_audio(path, force=True, volume=self._volume.value())

    # ------------------------------------------------------------------ zapis

    def _save(self) -> None:
        self._sync_texts()
        entries = [e for e in self._entries if e["text"].strip()]
        for e in entries:
            src = self._new_audio.get(e["id"])
            if src is not None:
                try:
                    if e.get("audio"):
                        self._removed_audio.discard(e["audio"])
                    e["audio"] = AssistantContent.import_audio(src, e["id"])
                except (OSError, ValueError) as exc:
                    QMessageBox.warning(self, "Nagranie", f"Nie udało się wgrać pliku:\n{exc}")
        keep = {e.get("audio") for e in entries}
        for name in self._removed_audio - keep:
            if name:
                AssistantContent.remove_audio(name)
        self._content.entries = entries
        self._content.settings.update(interval_minutes=self._interval.value(), voice_enabled=self._voice.isChecked(),
                                      volume=self._volume.value(), idle_minutes=self._idle.value(),
                                      summary_hour=self._summary.value() if self._summary_on.isChecked() else 24, min_gap_minutes=self._gap.value())
        self._content.save()
        self.accept()
