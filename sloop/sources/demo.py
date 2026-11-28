"""Demo source: serves a simulated night against Sloop's (possibly accelerated) clock."""

from __future__ import annotations

from typing import Callable, Optional

from ..science.cycles import Night
from .base import Batch, SignalSource, SourceStatus
from .simulator import SimulatedNight


class DemoSource(SignalSource):
    name = "demo"
    label = "Demo night (simulated)"
    late_data_s = 0

    def __init__(self, now: Callable[[], float], seed: int = 11):
        self._now = now
        self.seed = seed
        self.night: Optional[SimulatedNight] = None

    def begin_night(self, bed_ts: int) -> None:
        self.night = SimulatedNight(bed_ts=bed_ts - bed_ts % 60, seed=self.seed)
        self.seed += 1

    def wake_person(self, ts: int) -> None:
        """The simulated sleeper gets up when the wake check is passed."""
        if self.night is not None:
            self.night.awake_from = ts

    async def fetch(self, since_ts: int, until_ts: int) -> Batch:
        if self.night is None:
            return Batch()
        until_ts = min(until_ts, int(self._now()))
        start = max(since_ts + 1, self.night.bed_ts)
        if until_ts <= start:
            return Batch()
        hr, rr, grav = self.night.samples(start, until_ts + 1)
        return Batch(hr, rr, grav)

    def nights(self, now_ts: int) -> list[Night]:
        # Two weeks of plausible history so the planner has something to learn from.
        out = []
        for i in range(1, 15):
            end = now_ts - i * 86400
            dur = 450 + ((i * 37) % 60) - 30
            out.append(Night(end - dur * 60 - 900, end, float(dur)))
        return out

    def baselines(self, now_ts: int):
        return 54.0, 48.0

    def status(self, now_ts: int) -> SourceStatus:
        latest = int(self._now()) if self.night else None
        return SourceStatus(True, "Demo night", "Simulated heart rate, HRV and movement.", latest, True, True)
