"""Postać asystentki zależy od wyglądu: dziewczyna mówi jako asystentka (rodzaj żeński, bez psich
zwrotów), pies jako Pieseł (rodzaj męski, łapki, aport)."""
from __future__ import annotations

import json
import random

import pytest

from mini_erp.assistant_brain import ASSISTANT, DOG, Persona

DOG_WORDS = ("🐾", "🐕", "🐶", "ogon", "aport", "węsz", "wywęsz", "pieseł", "spacer", "kość", "wuf")
MASC = ("znalazłem", "zrozumiałem", "poszukałem", "zapomniałem", "gotowy", "pewien", "milczał?", "tęskniłem")


def _all_texts(p: Persona) -> list[str]:
    return [t for pool in p.POOLS.values() for t in pool] + p.JOKES_BY_KIND[p.kind]


def test_asystentka_bez_psich_zwrotow_i_w_rodzaju_zenskim():
    p = Persona(kind=ASSISTANT)
    for t in _all_texts(p):
        low = t.lower()
        assert not any(w in low for w in DOG_WORDS), t
        assert not any(w in low for w in MASC), t
    assert p.g("znalazłem", "znalazłam") == "znalazłam" and p.paw == "" and p.NAME == "Asystentka"


def test_piesel_zostaje_psem():
    p = Persona(kind=DOG)
    assert p.g("znalazłem", "znalazłam") == "znalazłem" and "🐾" in p.paw and p.NAME == "Pieseł"
    assert any("ogon" in t.lower() for t in _all_texts(p))


def test_domyslnie_asystentka():
    assert Persona().kind == ASSISTANT
    assert Persona(kind="cos-dziwnego").kind == ASSISTANT


@pytest.mark.parametrize("kind, expect, avoid", [
    (ASSISTANT, "asystentką", "Pieseł"),
    (DOG, "Pieseł", "asystentką"),
])
def test_przedstawia_sie_wedlug_postaci(db, kind, expect, avoid):
    from mini_erp.assistant_brain import Brain
    b = Brain(Persona(kind=kind, rng=random.Random(1)))
    who = b.ask("kim jesteś").text
    assert expect in who and avoid not in who
    miss = b.ask("stan zupełnie nieistniejącej rzeczy xyzq").text
    for t in (miss, b.suggest_fix("cokolwiek").text):
        low = t.lower()
        if kind == ASSISTANT:
            assert "🐾" not in t and "łem" not in low.replace("pomógłem", "")
        else:
            assert "ałam" not in low


def _preset(root, name, files=("idle.png",), meta=None):
    d = root / name
    d.mkdir(parents=True)
    for f in files:
        (d / f).write_bytes(b"x")
    if meta is not None:
        (d / "preset.json").write_text(json.dumps(meta), encoding="utf-8")
    return name


def test_postac_wedlug_presetu(tmp_path, monkeypatch):
    from ui_qt import assistant as A
    monkeypatch.setattr(A, "PRESET_DIR", tmp_path)
    assert A.preset_persona(_preset(tmp_path, "Kasia")) == ASSISTANT
    assert A.preset_persona(_preset(tmp_path, "Reksio", files=("idle.png", "tail_sheet.png"))) == DOG     # ma ogon
    assert A.preset_persona(_preset(tmp_path, "Pies-Burek")) == DOG                                       # nazwa
    assert A.preset_persona(_preset(tmp_path, "X1", meta={"name": "Pieseł w kapeluszu"})) == DOG
    assert A.preset_persona(_preset(tmp_path, "Ola", meta={"persona": "piesel"})) == DOG                 # jawnie
    assert A.preset_persona(_preset(tmp_path, "Psiak2", meta={"persona": "asystentka"})) == ASSISTANT    # jawnie wygrywa
    assert A.preset_persona(A.BUILTIN) == ASSISTANT


def test_obecne_stroje_to_asystentka():
    from ui_qt import assistant as A
    for pid, _name in A.list_presets():
        if pid.startswith(("Gotycka", "Biala")):
            assert A.preset_persona(pid) == ASSISTANT


def test_teksty_dymkow_wedlug_postaci(tmp_path):
    from ui_qt.assistant_content import AssistantContent
    c = AssistantContent(tmp_path / "messages.json")       # brak pliku -> domyślne teksty
    texts = lambda: {e["text"] for e in c._pool(("fun", "tip", "event:welcome_back"))}
    c.persona = ASSISTANT
    assert not any("Pieseł" in t or "Tęskniłem" in t or "milczał?" in t for t in texts())
    assert any("Tęskniłam" in t for t in texts())
    c.persona = DOG
    assert any("Pieseł" in t for t in texts()) and not any("Tęskniłam" in t for t in texts())


def test_migracja_oznacza_psie_teksty(tmp_path):
    from ui_qt.assistant_content import AssistantContent
    f = tmp_path / "messages.json"
    f.write_text(json.dumps({"settings": {"defaults_version": 3}, "entries": [
        {"kind": "fun", "text": "Pieseł nie prosi o podwyżkę. Pieseł prosi o chrupka. 🦴"},
        {"kind": "tip", "text": "Kliknij mnie i wybierz „Zapytaj pieseła…” — to szybkie wyszukiwanie klientów, faktur i pozycji."},
        {"kind": "fun", "text": "Mój własny tekst"},
    ]}), encoding="utf-8")
    c = AssistantContent(f)
    by_text = {e["text"]: e for e in c.entries}
    assert by_text["Pieseł nie prosi o podwyżkę. Pieseł prosi o chrupka. 🦴"]["persona"] == DOG
    assert "Kliknij mnie i wybierz „Zapytaj…” — to szybkie wyszukiwanie klientów, faktur i pozycji." in by_text
    assert "persona" not in by_text["Mój własny tekst"]
    assert any(e.get("persona") == ASSISTANT for e in c.entries)
