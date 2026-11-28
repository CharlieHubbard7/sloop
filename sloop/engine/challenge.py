"""The "prove you are up" check. Short, but it needs a working brain and open eyes.

Grogginess fades fastest when you do something mildly demanding, and a challenge stops the
half-asleep reflex of hitting a button and rolling over. Each challenge is single use and expires.
"""

from __future__ import annotations

import random
import secrets
import time
from dataclasses import dataclass, field

TTL_S = 600


@dataclass
class Challenge:
    token: str
    kind: str
    issued: float
    prompt: dict
    answer: list | int | None

    def public(self) -> dict:
        return {"token": self.token, "kind": self.kind, **self.prompt}


@dataclass
class ChallengeBook:
    rng: random.Random = field(default_factory=random.SystemRandom)
    _open: dict[str, Challenge] = field(default_factory=dict)

    def issue(self, kind: str) -> Challenge:
        token = secrets.token_urlsafe(12)
        if kind == "math":
            a, b = self.rng.randint(12, 49), self.rng.randint(12, 49)
            ch = Challenge(token, kind, time.time(), {"question": f"{a} + {b}"}, a + b)
        elif kind == "hold":
            ch = Challenge(token, kind, time.time(), {"holdMs": 3000}, None)
        else:
            cells = self.rng.sample(range(9), 4)
            numbers = self.rng.sample(range(1, 10), 4)
            tiles = [{"id": f"t{i}", "cell": c, "label": n} for i, (c, n) in enumerate(zip(cells, numbers))]
            order = [t["id"] for t in sorted(tiles, key=lambda t: t["label"])]
            ch = Challenge(token, "tiles", time.time(),
                           {"tiles": tiles, "instruction": "Tap the numbers from smallest to largest"}, order)
        self._open = {k: v for k, v in self._open.items() if time.time() - v.issued < TTL_S}
        self._open[token] = ch
        return ch

    def check(self, token: str, answer) -> tuple[bool, str]:
        ch = self._open.get(token)
        if ch is None or time.time() - ch.issued > TTL_S:
            return False, "That check expired. Here is a fresh one."
        if ch.kind == "math":
            try:
                ok = int(str(answer).strip()) == ch.answer
            except ValueError:
                ok = False
        elif ch.kind == "hold":
            ok = time.time() - ch.issued >= 2.5
        else:
            ok = list(answer or []) == ch.answer
        if ok:
            self._open.pop(token, None)
            return True, "You're up."
        return False, "Not quite. Try again."
