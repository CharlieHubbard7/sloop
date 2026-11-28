"""Light state, the driver interface, and a controller that fans out to every configured light."""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass, field
from typing import Optional

import aiohttp

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class LightState:
    on: bool
    brightness: float = 0.0  # percent, 0..100
    kelvin: int = 2700

    @staticmethod
    def off() -> "LightState":
        return LightState(False, 0.0, 2200)

    def to_json(self) -> dict:
        return {"on": self.on, "brightness": round(self.brightness, 1), "kelvin": self.kelvin}

    def differs(self, other: Optional["LightState"]) -> bool:
        if other is None or self.on != other.on:
            return True
        if not self.on:
            return False
        return abs(self.brightness - other.brightness) >= 0.5 or abs(self.kelvin - other.kelvin) >= 50


class LightDriver:
    kind = "base"
    label = "Light"
    native_transitions = False  # can the bulb fade by itself over a duration?
    min_interval_s = 2.0  # rate limit between commands

    def __init__(self, name: str = "") -> None:
        self.name = name or self.label
        self.session: Optional[aiohttp.ClientSession] = None
        self.last_error: Optional[str] = None
        self.last_state: Optional[LightState] = None
        self.last_sent_at = 0.0

    async def apply(self, state: LightState, transition_s: float) -> None:
        raise NotImplementedError

    def config(self) -> dict:
        return {}

    def status(self) -> dict:
        return {"kind": self.kind, "name": self.name, "ok": self.last_error is None, "error": self.last_error,
                "state": self.last_state.to_json() if self.last_state else None,
                "smooth": self.native_transitions}


@dataclass
class LightController:
    drivers: list[LightDriver] = field(default_factory=list)
    session: Optional[aiohttp.ClientSession] = None
    current: Optional[LightState] = None

    async def set(self, state: LightState, transition_s: float = 1.0, force: bool = False) -> None:
        self.current = state
        if not self.drivers:
            return
        await asyncio.gather(*(self._apply_one(d, state, transition_s, force) for d in self.drivers))

    async def _apply_one(self, d: LightDriver, state: LightState, transition_s: float, force: bool) -> None:
        now = time.monotonic()
        if not force:
            if not state.differs(d.last_state):
                return
            if now - d.last_sent_at < d.min_interval_s:
                return
        d.session = self.session
        try:
            await asyncio.wait_for(d.apply(state, transition_s if d.native_transitions else 0.0), timeout=12)
            d.last_state = state
            d.last_error = None
        except Exception as exc:  # noqa: BLE001 - one bad bulb must never stop the wake
            d.last_error = str(exc) or exc.__class__.__name__
            log.warning("Light %s failed: %s", d.name, d.last_error)
        finally:
            d.last_sent_at = now

    async def flash(self) -> list[dict]:
        """A quick visible test: warm 60 % for two seconds, then back off."""
        await self.set(LightState(True, 60, 3000), 0.4, force=True)
        await asyncio.sleep(2.0)
        await self.set(LightState.off(), 0.4, force=True)
        return [d.status() for d in self.drivers]

    def status(self) -> list[dict]:
        return [d.status() for d in self.drivers]
