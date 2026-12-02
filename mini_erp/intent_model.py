"""Mikro-model Pieseła: klasyfikator intencji (regresja softmax na cechach slow, bigramow i n-gramow znakow).
Odporny na literowki i odmiane, ~1 MB, czysty Python (bez numpy), douczalny lokalnie z Twoich poprawek.
Dwie glowy: 'intent' (o co pytasz) i 'tab' (ktory modul, gdy intencja = otworz)."""
from __future__ import annotations

import base64
import gzip
import json
import math
import random
import re
import unicodedata
from collections import Counter


def _fold(s: str) -> str:
    s = (s or "").lower().replace("ł", "l")
    return "".join(c for c in unicodedata.normalize("NFKD", s) if not unicodedata.combining(c))


def features(text: str) -> dict[str, float]:
    words = re.findall(r"[a-z0-9]+", _fold(text))
    f: list[str] = []
    for w in words:
        f.append("w:" + w)
        if len(w) >= 3:
            p = f"^{w}$"
            for n in (3, 4):
                f.extend("c:" + p[i:i + n] for i in range(len(p) - n + 1))
    f.extend(f"b:{a}_{b}" for a, b in zip(words, words[1:]))
    if not f:
        return {}
    c = Counter(f)
    norm = 1.0 / math.sqrt(sum(v * v for v in c.values()))
    return {k: v * norm for k, v in c.items()}


class Head:
    def __init__(self, labels: list[str]) -> None:
        self.labels = list(labels)
        self.W: dict[str, list[float]] = {}
        self.b = [0.0] * len(labels)

    def _logits(self, x: dict[str, float]) -> list[float]:
        z = list(self.b)
        for f, v in x.items():
            w = self.W.get(f)
            if w:
                for k in range(len(z)):
                    z[k] += v * w[k]
        return z

    @staticmethod
    def _softmax(z: list[float]) -> list[float]:
        m = max(z)
        e = [math.exp(a - m) for a in z]
        s = sum(e)
        return [a / s for a in e]

    def proba(self, x: dict[str, float]) -> list[float]:
        return self._softmax(self._logits(x))

    def rank(self, text: str) -> list[tuple[str, float]]:
        p = self.proba(features(text))
        return sorted(zip(self.labels, p), key=lambda t: -t[1])

    def train(self, data: list[tuple[dict[str, float], str]], epochs: int = 10, lr: float = 0.6, lr_end: float = 0.05,
              min_count: int = 2, seed: int = 1, grow: bool = True) -> None:
        """grow=True dodaje nowe cechy z danych (pierwszy trening); False tylko douczanie istniejacych."""
        idx = {l: i for i, l in enumerate(self.labels)}
        K = len(self.labels)
        if grow:
            cnt = Counter(f for x, _ in data for f in x)
            for f, c in cnt.items():
                if c >= min_count and f not in self.W:
                    self.W[f] = [0.0] * K
        rng = random.Random(seed)
        order = list(range(len(data)))
        for ep in range(epochs):
            rate = lr + (lr_end - lr) * (ep / max(1, epochs - 1))
            rng.shuffle(order)
            for i in order:
                x, y = data[i]
                p = self.proba(x)
                yi = idx[y]
                g = [p[k] - (1.0 if k == yi else 0.0) for k in range(K)]
                for k in range(K):
                    self.b[k] -= rate * g[k] * 0.2
                for f, v in x.items():
                    w = self.W.get(f)
                    if w is None:
                        continue
                    for k in range(K):
                        w[k] -= rate * g[k] * v

    def prune(self, eps: float = 0.02) -> None:
        self.W = {f: [round(a, 3) for a in w] for f, w in self.W.items() if max(abs(a) for a in w) > eps}
        self.b = [round(a, 3) for a in self.b]

    def to_dict(self) -> dict:
        return {"labels": self.labels, "b": self.b, "W": self.W}

    @classmethod
    def from_dict(cls, d: dict) -> "Head":
        h = cls(d["labels"]); h.b = d["b"]; h.W = d["W"]
        return h


class IntentModel:
    def __init__(self, intent: Head, tab: Head) -> None:
        self.intent, self.tab = intent, tab

    def predict(self, text: str) -> tuple[str, float, list[tuple[str, float]]]:
        r = self.intent.rank(text)
        return r[0][0], r[0][1], r

    def predict_tab(self, text: str) -> tuple[str, float]:
        r = self.tab.rank(text)
        return r[0]

    # --- trening
    @classmethod
    def fit(cls, examples: list[tuple[str, str, str]], intents: list[str], tabs: list[str], epochs: int = 10) -> "IntentModel":
        """examples: (tekst, intencja, modul_lub_'')."""
        m = cls(Head(intents), Head(tabs))
        m.intent.train([(features(t), i) for t, i, _ in examples], epochs=epochs)
        m.tab.train([(features(t), tb) for t, i, tb in examples if i == "open" and tb], epochs=epochs + 4, min_count=1)
        m.intent.prune(); m.tab.prune()
        return m

    def finetune(self, user: list[tuple[str, str, str]], replay: list[tuple[str, str, str]], epochs: int = 4) -> None:
        """Douczanie z poprawek uzytkownika (z mieszanka starych przykladow, zeby nic nie zapomniec). Poprawki liczone 3x."""
        data = [(features(t), i) for t, i, _ in replay] + [(features(t), i) for t, i, _ in user] * 3
        self.intent.train(data, epochs=epochs, lr=0.35, lr_end=0.05, min_count=1, grow=True)
        tabs = [(features(t), tb) for t, i, tb in user + replay if i == "open" and tb]
        if tabs:
            self.tab.train(tabs, epochs=epochs, lr=0.35, lr_end=0.05, min_count=1, grow=True)

    # --- zapis
    def to_json(self) -> str:
        return json.dumps({"intent": self.intent.to_dict(), "tab": self.tab.to_dict()}, ensure_ascii=False, separators=(",", ":"))

    @classmethod
    def from_json(cls, s: str) -> "IntentModel":
        d = json.loads(s)
        return cls(Head.from_dict(d["intent"]), Head.from_dict(d["tab"]))

    def to_b64(self) -> str:
        return base64.b64encode(gzip.compress(self.to_json().encode("utf-8"), 9)).decode("ascii")

    @classmethod
    def from_b64(cls, s: str) -> "IntentModel":
        return cls.from_json(gzip.decompress(base64.b64decode(s)).decode("utf-8"))
