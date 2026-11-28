"""Turns the weekly schedule plus any one-off change for tonight into the next wake deadline."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Optional

from ..config import DAYS


@dataclass(frozen=True)
class Alarm:
    deadline: datetime  # local, naive
    window_min: int
    one_off: bool = False

    @property
    def window_start(self) -> datetime:
        return self.deadline - timedelta(minutes=self.window_min)

    def to_json(self) -> dict:
        return {"deadline": self.deadline.isoformat(), "windowStart": self.window_start.isoformat(),
                "windowMin": self.window_min, "oneOff": self.one_off}


def parse_hhmm(s: str) -> time:
    h, m = s.split(":")
    return time(int(h) % 24, int(m) % 60)


def next_alarm(schedule: dict, tonight: Optional[dict], now: datetime) -> Optional[Alarm]:
    """The next deadline strictly after ``now``.

    ``tonight`` is ``{"for_date": "YYYY-MM-DD", "time": "HH:MM" | None, "skip": bool}`` and only
    changes the morning it names. A past ``for_date`` is ignored.
    """
    window = int(schedule.get("window_min", 30))
    days = schedule.get("days", {})
    override_day: Optional[date] = None
    if tonight and tonight.get("for_date"):
        try:
            override_day = date.fromisoformat(tonight["for_date"])
        except ValueError:
            override_day = None
    for offset in range(0, 9):
        d = (now + timedelta(days=offset)).date()
        if override_day == d:
            if tonight.get("skip"):  # type: ignore[union-attr]
                continue
            if tonight.get("time"):  # type: ignore[union-attr]
                dl = datetime.combine(d, parse_hhmm(tonight["time"]))  # type: ignore[index]
                if dl > now:
                    return Alarm(dl, window, one_off=True)
                continue
        cfg = days.get(DAYS[d.weekday()], {})
        if not cfg.get("on"):
            continue
        dl = datetime.combine(d, parse_hhmm(cfg.get("time", "07:00")))
        if dl > now:
            return Alarm(dl, window)
    return None
