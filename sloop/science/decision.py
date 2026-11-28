"""The wake decision: when, inside the window, to start waking someone up.

Safety rules come first and do not depend on any sensor:

1. Never before the window opens.
2. Always at the deadline. Smart logic can only move the wake earlier, never later.

Inside the window, in order of preference:

* **Stirring** (movement plus a heart-rate lift): the body is already surfacing, so this is the
  gentlest possible moment.
* **Light sleep** held for two consecutive minutes with deep sleep unlikely.
* **REM ending late in the window**: waking from REM carries less inertia than waking from N3, so
  once most of the window has passed it is an acceptable moment.
* **Predicted cycle end** when live data is stale (for example, NOOP has not synced for a while):
  fall back to the cycle model.

Deep sleep is actively avoided; while it is likely, the policy waits, up to the deadline.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from .stager import DEEP, LIGHT, REM, WAKE, StageEstimate

FRESH_DATA_S = 240


@dataclass(frozen=True)
class WakeDecision:
    fire: bool
    reason: str
    detail: str

    def to_json(self) -> dict:
        return {"fire": self.fire, "reason": self.reason, "detail": self.detail}


HOLD = "hold"
REASON_TEXT = {
    "stirring": "You were already stirring, the easiest moment to surface.",
    "light": "You were in light sleep, so you should wake up clear-headed.",
    "rem_end": "You were finishing a REM phase late in your window.",
    "cycle_end": "Your sleep cycle was predicted to end here.",
    "deadline": "Your wake window closed, so Sloop woke you at your deadline.",
    "manual": "You started the morning yourself.",
}


@dataclass
class WakePolicy:
    window_start_ts: int
    deadline_ts: int
    debt_min: float = 0.0
    debt_aware: bool = True
    cycle_ends: list[int] = field(default_factory=list)
    _light_run: int = 0

    @property
    def effective_start_ts(self) -> int:
        """With real sleep debt, only the latter half of the window is used, buying extra sleep."""
        if self.debt_aware and self.debt_min >= 60:
            return self.deadline_ts - (self.deadline_ts - self.window_start_ts) // 2
        return self.window_start_ts

    def evaluate(self, now_ts: int, est: Optional[StageEstimate], data_age_s: Optional[float]) -> WakeDecision:
        if now_ts >= self.deadline_ts:
            return WakeDecision(True, "deadline", REASON_TEXT["deadline"])
        start = self.effective_start_ts
        if now_ts < start:
            self._light_run = 0
            if now_ts >= self.window_start_ts:
                return WakeDecision(False, HOLD, "Protecting extra sleep because you are short on it.")
            return WakeDecision(False, HOLD, "Window not open yet.")

        fresh = est is not None and est.has_signal and data_age_s is not None and data_age_s <= FRESH_DATA_S
        if fresh:
            assert est is not None
            p = est.probs
            if est.stirring:
                return WakeDecision(True, "stirring", REASON_TEXT["stirring"])
            if p[DEEP] < 0.2 and p[LIGHT] + p[WAKE] >= 0.55:
                self._light_run += 1
                if self._light_run >= 2:
                    return WakeDecision(True, "light", REASON_TEXT["light"])
                return WakeDecision(False, HOLD, "Light sleep detected, confirming.")
            self._light_run = 0
            elapsed = (now_ts - start) / max(1, self.deadline_ts - start)
            if elapsed >= 0.6 and p[DEEP] < 0.1 and p[REM] + p[LIGHT] + p[WAKE] >= 0.85:
                return WakeDecision(True, "rem_end", REASON_TEXT["rem_end"])
            if p[DEEP] >= 0.5:
                return WakeDecision(False, HOLD, "Deep sleep, waiting for it to pass.")
            return WakeDecision(False, HOLD, "Watching for a lighter moment.")

        self._light_run = 0
        for end in self.cycle_ends:
            if start <= end and abs(now_ts - end) <= 4 * 60:
                return WakeDecision(True, "cycle_end", REASON_TEXT["cycle_end"])
        return WakeDecision(False, HOLD, "No live data right now, so Sloop is following your cycle timing.")
