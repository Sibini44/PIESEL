"""Kod kreskowy Code 128 (zestawy B i C) - czysty Python, bez dodatkowych bibliotek.
encode(text) -> lista szerokosci modulow (naprzemiennie kreska, przerwa, kreska... zaczynajac od kreski);
modules(text) -> lista 0/1 dla kazdego modulu; Code C uzywany automatycznie dla dlugich ciagow cyfr."""
from __future__ import annotations

import unicodedata

# wzorce 0..106: szerokosci kolejnych elementow (kreska, przerwa, kreska, przerwa, kreska, przerwa); 106 = STOP (7 elementow)
_PATTERNS = (
    "212222 222122 222221 121223 121322 131222 122213 122312 132212 221213 221312 231212 112232 122132 122231 113222 "
    "123122 123221 223211 221132 221231 213212 223112 312131 311222 321122 321221 312212 322112 322211 212123 212321 "
    "232121 111323 131123 131321 112313 132113 132311 211313 231113 231311 112133 112331 132131 113123 113321 133121 "
    "313121 211331 231131 213113 213311 213131 311123 311321 331121 312113 312311 332111 314111 221411 431111 111224 "
    "111422 121124 121421 141122 141221 112214 112412 122114 122411 142112 142211 241211 221114 413111 241112 134111 "
    "111242 121142 121241 114212 124112 124211 411212 421112 421211 212141 214121 412121 111143 111341 131141 114113 "
    "114311 411113 411311 113141 114131 311141 411131 211412 211214 211232 2331112"
).split()
START_B, START_C, CODE_C, CODE_B, STOP = 104, 105, 99, 100, 106


def clean(text: str) -> str:
    """Zamienia znaki spoza ASCII 32..126 (np. polskie ogonki) na odpowiedniki ASCII; reszte pomija."""
    text = text.replace("ł", "l").replace("Ł", "L")
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if 32 <= ord(ch) <= 126)


def _values(text: str) -> list[int]:
    text = clean(text)
    if not text:
        raise ValueError("Pusty tekst kodu kreskowego.")
    # same cyfry, parzysta liczba, min. 4 -> caly kod w zestawie C (2 cyfry na znak)
    if text.isdigit() and len(text) >= 4 and len(text) % 2 == 0:
        return [START_C] + [int(text[i:i + 2]) for i in range(0, len(text), 2)]
    out, i, mode = [START_B], 0, "B"
    while i < len(text):
        run = 0
        while i + run < len(text) and text[i + run].isdigit():
            run += 1
        if mode == "B" and run >= 6:
            n = run - run % 2
            out.append(CODE_C); mode = "C"
            for k in range(0, n, 2):
                out.append(int(text[i + k:i + k + 2]))
            i += n
            continue
        if mode == "C":
            if run >= 2:
                out.append(int(text[i:i + 2])); i += 2
                continue
            out.append(CODE_B); mode = "B"
        out.append(ord(text[i]) - 32); i += 1
    return out


def encode(text: str) -> list[int]:
    vals = _values(text)
    checksum = (vals[0] + sum(v * i for i, v in enumerate(vals[1:], 1))) % 103
    vals += [checksum, STOP]
    widths: list[int] = []
    for v in vals:
        widths += [int(c) for c in _PATTERNS[v]]
    return widths


def modules(text: str) -> list[int]:
    out, bar = [], 1
    for w in encode(text):
        out += [bar] * w
        bar ^= 1
    return out
