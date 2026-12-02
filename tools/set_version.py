"""Ustawia numer wersji w mini_erp/_version.py (jedyne zrodlo wersji).

Uzycie:
    python tools/set_version.py            -> wypisuje biezaca wersje
    python tools/set_version.py 1.2.0      -> ustawia wersje (musi byc wyzsza)
    python tools/set_version.py 1.2.0 --runtime   -> dodatkowo podbija __runtime__
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

VERSION_FILE = Path(__file__).resolve().parent.parent / "mini_erp" / "_version.py"


def _tuple(v: str) -> tuple[int, ...]:
    return tuple(int(p) for p in v.split("."))


def main(argv: list[str]) -> int:
    text = VERSION_FILE.read_text(encoding="utf-8")
    current = re.search(r'__version__\s*=\s*"([^"]+)"', text).group(1)
    if not argv:
        print(current)
        return 0
    new = argv[0].strip()
    if not re.fullmatch(r"\d+(\.\d+){1,3}", new):
        print(f"BLAD: '{new}' to nie jest numer wersji (np. 1.2.0)")
        return 1
    if _tuple(new) <= _tuple(current):
        print(f"BLAD: nowa wersja {new} musi byc wyzsza niz obecna {current}")
        return 1
    text = re.sub(r'__version__\s*=\s*"[^"]+"', f'__version__ = "{new}"', text)
    if "--runtime" in argv:
        rt = int(re.search(r"__runtime__\s*=\s*(\d+)", text).group(1)) + 1
        text = re.sub(r"__runtime__\s*=\s*\d+", f"__runtime__ = {rt}", text)
        print(f"__runtime__ -> {rt} (potrzebny nowy .exe)")
    VERSION_FILE.write_text(text, encoding="utf-8")
    print(f"Wersja: {current} -> {new}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
