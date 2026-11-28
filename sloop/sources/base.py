"""Common shape for everything that supplies biometric data to Sloop."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional

from ..science.cycles import Night
from ..science.signals import HR, RR, Gravity


@dataclass
class Batch:
    hr: list[HR] = field(default_factory=list)
    rr: list[RR] = field(default_factory=list)
    gravity: list[Gravity] = field(default_factory=list)

    def __len__(self) -> int:
        return len(self.hr) + len(self.rr) + len(self.gravity)


@dataclass
class SourceStatus:
    ok: bool
    title: str
    detail: str
    latest_ts: Optional[int] = None
    has_motion: bool = False
    has_rr: bool = False

    def to_json(self, now_ts: int) -> dict:
        age = None if self.latest_ts is None else max(0, now_ts - self.latest_ts)
        return {"ok": self.ok, "title": self.title, "detail": self.detail, "latestTs": self.latest_ts,
                "ageS": age, "hasMotion": self.has_motion, "hasRr": self.has_rr}


class SignalSource:
    """Base class. Sources are pulled: the engine asks for samples in a time range."""

    name = "source"
    label = "Source"

    async def start(self) -> None:  # pragma: no cover - trivial
        return None

    async def stop(self) -> None:  # pragma: no cover - trivial
        return None

    async def fetch(self, since_ts: int, until_ts: int) -> Batch:
        raise NotImplementedError

    def nights(self, now_ts: int) -> list[Night]:
        return []

    def baselines(self, now_ts: int) -> tuple[Optional[float], Optional[float]]:
        """(resting heart rate, overnight RMSSD) from recent history, when known."""
        return None, None

    def status(self, now_ts: int) -> SourceStatus:
        raise NotImplementedError
