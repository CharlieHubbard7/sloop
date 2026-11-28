import asyncio
from datetime import datetime

from sloop.actuators.haptics import SimulatedBuzzer
from sloop.actuators.lights import LightController, SimulatedLight
from sloop.actuators.notify import Notifier
from sloop.config import Config
from sloop.db import Database
from sloop.engine.clock import ManualClock
from sloop.engine.orchestrator import Engine
from sloop.sources.base import Batch, SignalSource, SourceStatus
from sloop.sources.demo import DemoSource

ALL_DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class SilentSource(SignalSource):
    """A strap that never delivers anything: the deadline must still fire."""

    name, label = "silent", "Silent"

    async def fetch(self, since_ts, until_ts):
        return Batch()

    def status(self, now_ts):
        return SourceStatus(False, "Silent", "")


def make_engine(tmp_path, start: datetime, deadline="07:00", window=30, guard=20, lights=None, source=None,
                db=None, seed=11):
    cfg = Config(tmp_path / "config.json")
    cfg.update({"schedule": {"days": {d: {"on": True, "time": deadline} for d in ALL_DAYS}, "window_min": window},
                "wake": {"guard_min": guard}})
    db = db or Database(":memory:")
    clock = ManualClock(start.timestamp())
    src = source or DemoSource(clock.now, seed=seed)
    buzzer = SimulatedBuzzer()
    ctl = LightController(lights if lights is not None else [SimulatedLight()])
    eng = Engine(cfg, db, clock, src, buzzer, ctl, Notifier(), demo=False)
    return eng, clock, buzzer


async def advance(eng, clock, seconds, step=5, until=None):
    t = 0
    while t < seconds:
        clock.advance(step)
        t += step
        await eng.tick()
        await asyncio.sleep(0)
        if until is not None and until():
            return True
    return until is None
