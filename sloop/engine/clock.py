"""Wall clock, plus an adjustable-speed clock for the demo and for tests."""

from __future__ import annotations

import asyncio
import time


class Clock:
    speed = 1.0

    def now(self) -> float:
        return time.time()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class SimClock(Clock):
    """Simulated time that can run faster than real time. ``set_speed`` keeps time continuous."""

    def __init__(self, start: float, speed: float = 1.0):
        self._base_sim = start
        self._base_real = time.monotonic()
        self.speed = speed

    def now(self) -> float:
        return self._base_sim + (time.monotonic() - self._base_real) * self.speed

    def set_speed(self, speed: float) -> None:
        if speed == self.speed:
            return
        self._base_sim = self.now()
        self._base_real = time.monotonic()
        self.speed = speed

    def jump_to(self, ts: float) -> None:
        self._base_sim = ts
        self._base_real = time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds / self.speed)


class ManualClock(Clock):
    """A clock that only moves when told to. For deterministic tests."""

    def __init__(self, start: float):
        self.t = start

    def now(self) -> float:
        return self.t

    def advance(self, seconds: float) -> None:
        self.t += seconds

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(0)
