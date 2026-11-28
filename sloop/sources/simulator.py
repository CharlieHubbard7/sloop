"""A physiologically shaped synthetic night, used for the demo mode and for tests.

It builds a hypnogram with the classic architecture (deep-heavy early cycles, REM-heavy late
cycles, brief arousals between cycles) and then renders 1 Hz heart rate, beat-to-beat R-R
intervals and a gravity vector that respond to each stage the way the literature describes.
Ground truth is kept, so tests can measure how well the stager and the wake policy do.
"""

from __future__ import annotations

import math
import random
from dataclasses import dataclass, field

from ..science.signals import HR, RR, Gravity
from ..science.stager import DEEP, LIGHT, REM, WAKE


@dataclass
class SimulatedNight:
    bed_ts: int
    seed: int = 7
    resting_hr: float = 54.0
    base_rmssd: float = 48.0
    cycle_min: float = 92.0
    latency_min: float = 14.0
    hours: float = 9.0
    hypnogram: list[tuple[int, int, str]] = field(default_factory=list)
    awake_from: int | None = None
    _rng: random.Random = field(init=False, repr=False)

    def __post_init__(self) -> None:
        self._rng = random.Random(self.seed)
        if not self.hypnogram:
            self.hypnogram = self._build_hypnogram()

    @property
    def onset_ts(self) -> int:
        return self.bed_ts + int(self.latency_min * 60)

    def _build_hypnogram(self) -> list[tuple[int, int, str]]:
        r = self._rng
        segs: list[tuple[int, int, str]] = []
        t = self.bed_ts
        end = self.bed_ts + int(self.hours * 3600)

        def push(stage: str, minutes: float) -> None:
            nonlocal t
            dur = max(60, int(minutes * 60))
            segs.append((t, min(t + dur, end), stage))
            t += dur

        push(WAKE, self.latency_min)
        cycle = 0
        while t < end:
            length = self.cycle_min * r.uniform(0.9, 1.1) - (6 if cycle == 0 else 0)
            deep = max(0.0, (38 - cycle * 11) * r.uniform(0.8, 1.2))
            rem = min(length * 0.45, (8 + cycle * 7) * r.uniform(0.8, 1.2))
            light = max(10.0, length - deep - rem)
            push(LIGHT, light * 0.55)
            if deep > 3:
                push(DEEP, deep)
            push(LIGHT, light * 0.45)
            push(REM, rem)
            if r.random() < 0.6:
                push(WAKE, r.uniform(1, 3))  # brief arousal at the cycle boundary
            cycle += 1
        return [s for s in segs if s[0] < end]

    def stage_at(self, ts: int) -> str:
        if self.awake_from is not None and ts >= self.awake_from:
            return WAKE
        for s, e, st in self.hypnogram:
            if s <= ts < e:
                return st
        return WAKE

    def samples(self, start_ts: int, end_ts: int) -> tuple[list[HR], list[RR], list[Gravity]]:
        """Render 1 Hz samples between ``start_ts`` and ``end_ts``. Deterministic per second."""
        hrs: list[HR] = []
        rrs: list[RR] = []
        grav: list[Gravity] = []
        posture = (0.1, -0.2, 0.97)
        for ts in range(start_ts, end_ts):
            r = random.Random(self.seed * 1_000_003 + ts)
            st = self.stage_at(ts)
            slow = math.sin(ts / 97.0) + 0.5 * math.sin(ts / 23.0)
            hours = max(0.0, (ts - self.onset_ts) / 3600)
            drift = -2.0 * min(hours, 4) / 4 + 1.0 * max(0.0, hours - 6) / 3  # trough mid-night
            if st == DEEP:
                bpm, jitter, hrv = self.resting_hr + 0.5, 0.4, 1.35
            elif st == LIGHT:
                bpm, jitter, hrv = self.resting_hr + 4.0 + 0.8 * slow, 1.0, 1.0
            elif st == REM:
                bpm, jitter, hrv = self.resting_hr + 7.0 + 3.0 * slow, 2.2, 0.75
            else:
                bpm, jitter, hrv = self.resting_hr + 15.0 + 3.0 * slow, 3.0, 0.6
            bpm = bpm + drift
            hrs.append(HR(ts, int(round(bpm + r.gauss(0, jitter)))))
            mean_rr = 60000.0 / bpm
            beats = max(1, int(round(bpm / 60)))
            for _ in range(beats):
                rrs.append(RR(ts, int(round(mean_rr + r.gauss(0, self.base_rmssd * hrv / 1.41)))))
            moving = (st == WAKE and r.random() < 0.25) or (st == LIGHT and r.random() < 0.006)
            if moving:
                posture = (posture[0] + r.gauss(0, 0.15), posture[1] + r.gauss(0, 0.15), posture[2])
            noise = 0.002
            grav.append(Gravity(ts, posture[0] + r.gauss(0, noise), posture[1] + r.gauss(0, noise),
                                posture[2] + r.gauss(0, noise)))
        return hrs, rrs, grav
