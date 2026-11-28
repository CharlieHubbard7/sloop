"""Ways to vibrate the strap on your wrist.

* ``noop_shortcut`` (macOS): NOOP keeps the strap bonded and publishes a **Buzz Strap** action to
  Apple Shortcuts. Sloop runs a one-step shortcut that calls it, so NOOP and Sloop share the strap
  with no Bluetooth tug-of-war.
* ``whoop_direct``: Sloop owns the Bluetooth link to a WHOOP 5.0/MG or 4.0 and drives the motor itself,
  and also arms the strap's firmware alarm at your deadline as a backstop.
* ``simulated``: records buzzes for the demo and tests.
"""

from __future__ import annotations

import asyncio
import logging
import shutil
import time
from dataclasses import dataclass, field
from typing import Optional

log = logging.getLogger(__name__)


@dataclass
class BuzzResult:
    ok: bool
    detail: str = ""


class Buzzer:
    name = "none"
    label = "No strap buzz"

    async def buzz(self, strength: int = 1) -> BuzzResult:
        """``strength`` 1 (a nudge) to 3 (insistent)."""
        return BuzzResult(False, "No buzzer configured")

    async def arm_backstop(self, deadline_ts: int) -> bool:
        return False

    async def disarm_backstop(self) -> None:
        return None

    def status(self) -> dict:
        return {"ok": False, "title": self.label, "detail": "Pick how Sloop reaches your strap."}


class NoopShortcutBuzzer(Buzzer):
    name = "noop_shortcut"
    label = "NOOP Buzz Strap (Shortcuts)"

    def __init__(self, shortcut_name: str = "Sloop Buzz"):
        self.shortcut_name = shortcut_name
        self.last_error: Optional[str] = None
        self._lock = asyncio.Lock()

    @staticmethod
    def available() -> bool:
        return shutil.which("shortcuts") is not None

    async def _run(self, *args: str, timeout: float = 25.0) -> tuple[int, str]:
        proc = await asyncio.create_subprocess_exec(
            "shortcuts", *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            return 124, "Shortcut timed out"
        return proc.returncode or 0, out.decode(errors="replace").strip()

    async def shortcut_exists(self) -> bool:
        if not self.available():
            return False
        code, out = await self._run("list", timeout=15)
        return code == 0 and self.shortcut_name in out.splitlines()

    async def buzz(self, strength: int = 1) -> BuzzResult:
        if not self.available():
            return BuzzResult(False, "Apple Shortcuts is only available on macOS.")
        async with self._lock:
            for i in range(max(1, min(strength, 3))):
                code, out = await self._run("run", self.shortcut_name)
                if code != 0:
                    self.last_error = out or f"shortcuts exited with {code}"
                    return BuzzResult(False, self.last_error)
                if i < strength - 1:
                    await asyncio.sleep(3.5)
        self.last_error = None
        return BuzzResult(True)

    def status(self) -> dict:
        if not self.available():
            return {"ok": False, "title": self.label, "detail": "This needs macOS with NOOP installed."}
        if self.last_error:
            return {"ok": False, "title": self.label, "detail": self.last_error}
        return {"ok": True, "title": self.label, "detail": f'Runs the "{self.shortcut_name}" shortcut.'}


class WhoopBuzzer(Buzzer):
    """Buzzes a WHOOP 4.0 or 5.0/MG through a direct Bluetooth link, and arms its firmware alarm."""

    name = "whoop_direct"

    def __init__(self, link):
        self.link = link
        self.label = "WHOOP 5.0 / MG" if getattr(link, "model", "") == "whoop5" else "WHOOP 4.0"
        self.backstop_ts: Optional[int] = None

    async def buzz(self, strength: int = 1) -> BuzzResult:
        try:
            await self.link.buzz(loops={1: 2, 2: 3, 3: 5}.get(strength, 3))
            return BuzzResult(True)
        except Exception as exc:  # noqa: BLE001
            return BuzzResult(False, str(exc))

    async def arm_backstop(self, deadline_ts: int) -> bool:
        try:
            await self.link.arm_alarm(deadline_ts)
            self.backstop_ts = deadline_ts
            return True
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not arm strap alarm: %s", exc)
            return False

    async def disarm_backstop(self) -> None:
        if self.backstop_ts is None:
            return
        try:
            await self.link.disarm_alarm()
            self.backstop_ts = None
        except Exception as exc:  # noqa: BLE001
            log.warning("Could not disarm strap alarm: %s", exc)

    def status(self) -> dict:
        if self.link.connected and getattr(self.link, "bonded", True):
            bat = f" Battery {self.link.battery_pct:.0f}%." if self.link.battery_pct else ""
            return {"ok": True, "title": self.label, "detail": "Connected and paired." + bat}
        if self.link.connected:
            return {"ok": False, "title": self.label,
                    "detail": self.link.last_error or "Connected, finishing pairing. Tap the strap until it flashes blue."}
        return {"ok": False, "title": self.label,
                "detail": self.link.last_error or "Connecting. Keep the strap close and free from other apps."}


Whoop4Buzzer = WhoopBuzzer  # backwards-compatible name


@dataclass
class SimulatedBuzzer(Buzzer):
    name: str = "simulated"
    label: str = "Simulated strap"
    log: list[tuple[float, int]] = field(default_factory=list)
    backstop_ts: Optional[int] = None

    async def buzz(self, strength: int = 1) -> BuzzResult:
        self.log.append((time.time(), strength))
        return BuzzResult(True)

    async def arm_backstop(self, deadline_ts: int) -> bool:
        self.backstop_ts = deadline_ts
        return True

    async def disarm_backstop(self) -> None:
        self.backstop_ts = None

    def status(self) -> dict:
        return {"ok": True, "title": self.label, "detail": "Demo mode: buzzes show on screen."}
