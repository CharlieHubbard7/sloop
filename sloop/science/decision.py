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
    "deadline": "Your wake window closed, so Sloop woke you at your wake time.",
    "grace_end": "You were still in deep sleep at your wake time, so Sloop gave you a few extra minutes first.",
    "manual": "You started the morning yourself.",
}
DEEP_HOLD = 0.5          # P(deep) at or above this means "you're in deep sleep, don't wake"
LAST_KNOWN_S = 20 * 60   # how long a stale deep-sleep reading still blocks the blind fallback


@dataclass
class WakePolicy:
    """Decides, minute by minute, whether *now* is a good moment to wake you.

    It reads your current sleep state, not a forecast. Prediction (cycle timing) is used only when
    live data has gone stale, and never when your last reading was deep sleep.
    """

    window_start_ts: int
    deadline_ts: int
    debt_min: float = 0.0
    debt_aware: bool = True
    cycle_ends: list[int] = field(default_factory=list)
    deep_grace_s: int = 0
    _light_run: int = 0
    _last_counted_ts: Optional[int] = None
    _last_known: Optional[StageEstimate] = None

    @property
    def effective_start_ts(self) -> int:
        """With real sleep debt, only the latter half of the window is used, buying extra sleep."""
        if self.debt_aware and self.debt_min >= 60:
            return self.deadline_ts - (self.deadline_ts - self.window_start_ts) // 2
        return self.window_start_ts

    @property
    def hard_deadline_ts(self) -> int:
        """The absolute latest wake: your wake time plus any deep-sleep grace you allowed."""
        return self.deadline_ts + max(0, self.deep_grace_s)

    def _count_light(self, est: StageEstimate) -> int:
        if est.ts != self._last_counted_ts:
            self._last_counted_ts = est.ts
            self._light_run += 1
        return self._light_run

    def evaluate(self, now_ts: int, est: Optional[StageEstimate], data_age_s: Optional[float]) -> WakeDecision:
        if est is not None and est.has_signal:
            self._last_known = est
        fresh = est is not None and est.has_signal and data_age_s is not None and data_age_s <= FRESH_DATA_S

        # --- at or past your wake time -----------------------------------------------------
        if now_ts >= self.deadline_ts:
            if now_ts >= self.hard_deadline_ts:
                return WakeDecision(True, "grace_end" if self.deep_grace_s and now_ts > self.deadline_ts else "deadline",
                                    REASON_TEXT["grace_end" if self.deep_grace_s and now_ts > self.deadline_ts else "deadline"])
            if fresh and est.probs[DEEP] >= DEEP_HOLD:
                left = max(1, round((self.hard_deadline_ts - now_ts) / 60))
                return WakeDecision(False, HOLD, f"You're in deep sleep. Sloop is giving you up to {left} more "
                                                 f"minute{'s' if left != 1 else ''} so you don't wake up groggy.")
            if fresh and est.stirring:
                return WakeDecision(True, "stirring", REASON_TEXT["stirring"])
            if fresh and est.probs[DEEP] < DEEP_HOLD and self.deep_grace_s and now_ts > self.deadline_ts:
                return WakeDecision(True, "light", "You came up out of deep sleep, so now is the moment.")
            return WakeDecision(True, "deadline", REASON_TEXT["deadline"])

        # --- before the window -------------------------------------------------------------
        start = self.effective_start_ts
        if now_ts < start:
            self._light_run = 0
            if now_ts >= self.window_start_ts:
                return WakeDecision(False, HOLD, "Protecting extra sleep because you are short on it.")
            return WakeDecision(False, HOLD, "Window not open yet.")

        # --- inside the window, with live data: read the current state ---------------------
        if fresh:
            assert est is not None
            p = est.probs
            if est.stirring:
                return WakeDecision(True, "stirring", REASON_TEXT["stirring"])
            if p[DEEP] < 0.2 and p[LIGHT] + p[WAKE] >= 0.55:
                if self._count_light(est) >= 2:
                    return WakeDecision(True, "light", REASON_TEXT["light"])
                return WakeDecision(False, HOLD, "Light sleep detected, confirming.")
            self._light_run = 0
            elapsed = (now_ts - start) / max(1, self.deadline_ts - start)
            if elapsed >= 0.6 and p[DEEP] < 0.1 and p[REM] + p[LIGHT] + p[WAKE] >= 0.85:
                return WakeDecision(True, "rem_end", REASON_TEXT["rem_end"])
            if p[DEEP] >= DEEP_HOLD:
                return WakeDecision(False, HOLD, "You're in deep sleep. Sloop won't wake you until it passes.")
            return WakeDecision(False, HOLD, "Watching for a lighter moment.")

        # --- no live data: fall back to cycle timing, but never over a known deep sleep ----
        self._light_run = 0
        lk = self._last_known
        if lk is not None and now_ts - (lk.ts + 60) <= LAST_KNOWN_S and lk.probs[DEEP] >= DEEP_HOLD:
            return WakeDecision(False, HOLD, "Your last reading was deep sleep, so Sloop is waiting for fresh data.")
        for end in self.cycle_ends:
            if start <= end and abs(now_ts - end) <= 4 * 60:
                return WakeDecision(True, "cycle_end", REASON_TEXT["cycle_end"])
        return WakeDecision(False, HOLD, "No live data right now, so Sloop is following your cycle timing.")
