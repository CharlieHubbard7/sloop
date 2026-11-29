"""Builds the running system from the saved configuration, and rebuilds it when setup changes."""

from __future__ import annotations

import logging
import socket
import time
from datetime import datetime, timedelta
from pathlib import Path
from typing import Optional

import aiohttp

from .actuators.haptics import Buzzer, NoopShortcutBuzzer, SimulatedBuzzer, WhoopBuzzer
from .actuators.lights import LightController, SimulatedLight, build_driver
from .actuators.notify import Notifier
from .config import Config, home_dir
from .db import Database
from .engine.clock import Clock, SimClock
from .engine.orchestrator import Engine
from .sources.base import SignalSource
from .sources.bluetooth import HeartRateBroadcastSource, WhoopDirectSource, make_link
from .sources.demo import DemoSource
from .sources.noop_db import NoopDatabaseSource
from .sources.noop_push import NoopPushSource, PushReceiver

log = logging.getLogger(__name__)


def lan_ip() -> str:
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))  # no packet is sent; this just picks the LAN interface
            return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"


class App:
    def __init__(self, home: Optional[Path] = None, port: int = 7878, demo: bool = False, demo_start: str = "22:24"):
        self.home = home or home_dir()
        self.port = port
        self.demo = demo
        self.config = Config(self.home / "config.json")
        self.db = Database(self.home / "sloop.db")
        self.receiver = PushReceiver(self.db, self.config["secrets"]["push_token"])
        self.session: Optional[aiohttp.ClientSession] = None
        self.clock: Clock = Clock()
        if demo:
            hh, mm = (int(x) for x in demo_start.split(":"))
            start = datetime.now().replace(hour=hh, minute=mm, second=0, microsecond=0)
            self.clock = SimClock(start.timestamp(), 1.0)
            wake = (start + timedelta(days=1)).replace(hour=6, minute=45)
            self.config.update({"tonight": {"for_date": wake.strftime("%Y-%m-%d"), "time": "06:45"},
                                "onboarded": True})
        self.engine: Optional[Engine] = None
        self.started_at = time.time()

    @property
    def base_url(self) -> str:
        return f"http://{lan_ip()}:{self.port}"

    @property
    def pair_url(self) -> str:
        return f"{self.base_url}/pair?key={self.config['secrets']['ui_key']}"

    @property
    def push_url(self) -> str:
        return f"{self.base_url}/noop/push"

    # --- component factories ---------------------------------------------------------------
    def _source(self) -> SignalSource:
        spec = self.config["source"]
        kind = "demo" if self.demo else spec.get("kind", "demo")
        if kind == "noop_db":
            return NoopDatabaseSource(spec.get("path"))
        if kind == "noop_push":
            return NoopPushSource(self.db)
        if kind in ("whoop_direct", "whoop4"):
            model = "whoop4" if kind == "whoop4" else spec.get("model", "whoop5")
            return WhoopDirectSource(self.db, model, spec.get("address"))
        if kind == "hr_broadcast":
            return HeartRateBroadcastSource(self.db, spec.get("address"))
        return DemoSource(self.clock.now)

    def _buzzer(self, source: SignalSource) -> Buzzer:
        spec = self.config["haptics"]
        kind = "simulated" if self.demo else spec.get("kind", "simulated")
        if kind == "noop_shortcut":
            return NoopShortcutBuzzer(spec.get("shortcut") or "Sloop Buzz")
        if kind in ("whoop_direct", "whoop4_direct"):
            if isinstance(source, WhoopDirectSource):
                return WhoopBuzzer(source.link)
            src = self.config["source"]
            model = spec.get("model") or src.get("model") or ("whoop4" if kind == "whoop4_direct" else "whoop5")
            buzzer = WhoopBuzzer(make_link(model, src.get("address"), None))
            buzzer._own_link = True  # type: ignore[attr-defined]
            return buzzer
        if kind == "none":
            return Buzzer()
        return SimulatedBuzzer()

    def _lights(self) -> LightController:
        drivers = []
        for spec in self.config["lights"]:
            try:
                drivers.append(build_driver(spec))
            except Exception as exc:  # noqa: BLE001 - a broken saved light must not stop startup
                log.warning("Skipping light %s: %s", spec.get("name"), exc)
        if self.demo and not drivers:
            drivers.append(SimulatedLight())
        return LightController(drivers, self.session)

    def _notifier(self) -> Notifier:
        phone = self.config["phone"]
        return Notifier(phone.get("server") or "https://ntfy.sh", phone.get("topic") or "", self.session)

    # --- lifecycle -------------------------------------------------------------------------
    async def start(self) -> None:
        self.session = aiohttp.ClientSession()
        await self.build()

    async def build(self) -> None:
        if self.engine is not None:
            await self.engine.stop()
            own = getattr(self.engine.buzzer, "_own_link", False)
            if own:
                await self.engine.buzzer.link.stop()  # type: ignore[attr-defined]
        source = self._source()
        buzzer = self._buzzer(source)
        if getattr(buzzer, "_own_link", False):
            await buzzer.link.start()  # type: ignore[attr-defined]
        self.engine = Engine(self.config, self.db, self.clock, source, buzzer, self._lights(), self._notifier(),
                             demo=self.demo, base_url=lambda: self.base_url)
        await self.engine.start()

    async def stop(self) -> None:
        if self.engine:
            await self.engine.stop()
        if self.session:
            await self.session.close()
        self.db.close()
