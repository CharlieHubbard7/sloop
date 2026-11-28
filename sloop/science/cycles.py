"""Sleep need, sleep debt, cycle length, and the "when should I go to bed" plan.

A night is a sequence of ~90-minute NREM-REM cycles (range roughly 70-120 min, Feinberg & Floyd
1979). Waking at the end of a cycle, when sleep is lightest, is what reduces sleep inertia; waking
out of deep N3 sleep produces the worst grogginess (Tassi & Muzet 2000). So the bedtime plan
counts whole cycles back from the wake window, and the live wake policy looks for the end of a
cycle inside that window.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import datetime, timedelta
from statistics import median
from typing import Iterable, Optional

DEFAULT_CYCLE_MIN = 90.0
DEFAULT_NEED_MIN = 480.0
DEFAULT_LATENCY_MIN = 15.0
MIN_NEED_MIN, MAX_NEED_MIN = 420.0, 570.0


@dataclass(frozen=True)
class Night:
    """One historical night, from NOOP or from Sloop's own records."""

    start_ts: int
    end_ts: int
    total_sleep_min: Optional[float] = None
    stages: tuple[tuple[int, int, str], ...] = ()

    @property
    def asleep_min(self) -> float:
        if self.total_sleep_min:
            return self.total_sleep_min
        if self.stages:
            return sum((e - s) / 60 for s, e, st in self.stages if st != "wake")
        return (self.end_ts - self.start_ts) / 60


def parse_stages_json(raw: Optional[str]) -> tuple[tuple[int, int, str], ...]:
    """Parse NOOP's ``[{start,end,stage}]`` hypnogram string; tolerate junk by returning ()."""
    if not raw:
        return ()
    try:
        items = json.loads(raw)
        out = []
        for it in items:
            s, e, st = int(it["start"]), int(it["end"]), str(it["stage"]).lower()
            if e > s:
                out.append((s, e, st))
        return tuple(sorted(out))
    except (ValueError, TypeError, KeyError):
        return ()


def cycle_length_from_stages(stages: Iterable[tuple[int, int, str]]) -> list[float]:
    """Cycle lengths (minutes) measured between the ends of consecutive REM episodes.

    REM segments separated by under 15 minutes are merged into one episode, since REM is often
    briefly interrupted. Implausible gaps are discarded.
    """
    episodes: list[list[int]] = []
    for s, e, st in stages:
        if st != "rem":
            continue
        if episodes and s - episodes[-1][1] < 15 * 60:
            episodes[-1][1] = e
        else:
            episodes.append([s, e])
    ends = [e for _, e in episodes]
    lengths = [(b - a) / 60 for a, b in zip(ends, ends[1:])]
    return [x for x in lengths if 60 <= x <= 130]


@dataclass(frozen=True)
class SleepProfile:
    need_min: float
    cycle_min: float
    debt_min: float
    nights_used: int
    typical_onset_latency_min: float = DEFAULT_LATENCY_MIN
    resting_hr: Optional[float] = None
    rmssd: Optional[float] = None

    @property
    def personalized(self) -> bool:
        return self.nights_used >= 7

    def to_json(self) -> dict:
        return {
            "needMin": round(self.need_min),
            "cycleMin": round(self.cycle_min),
            "debtMin": round(self.debt_min),
            "nightsUsed": self.nights_used,
            "personalized": self.personalized,
            "latencyMin": round(self.typical_onset_latency_min),
            "restingHr": self.resting_hr,
            "rmssd": self.rmssd,
        }


def build_profile(nights: list[Night], now_ts: int, resting_hr: Optional[float] = None,
                  rmssd: Optional[float] = None) -> SleepProfile:
    """Derive need, cycle length and debt from up to 28 recent nights."""
    recent = sorted((n for n in nights if now_ts - 28 * 86400 <= n.end_ts <= now_ts and n.asleep_min >= 180),
                    key=lambda n: n.end_ts)
    durations = [n.asleep_min for n in recent]

    if len(durations) >= 7:
        s = sorted(durations)
        # Habitual sleep underestimates need by about an hour on average (Kitamura 2016), so the
        # 75th percentile of recent nights stands in for "sleep when nothing cuts it short". The
        # 7-hour floor is the AASM/SRS adult minimum (Watson 2015). This estimator is a heuristic.
        need = s[int(0.75 * (len(s) - 1))]
        need = min(max(need, MIN_NEED_MIN), MAX_NEED_MIN)
    else:
        need = DEFAULT_NEED_MIN

    cycles: list[float] = []
    for n in recent:
        cycles.extend(cycle_length_from_stages(n.stages))
    cycle = median(cycles) if len(cycles) >= 5 else DEFAULT_CYCLE_MIN
    cycle = min(max(cycle, 75.0), 115.0)

    debt = 0.0
    for age, n in enumerate(reversed(recent[-7:])):
        weight = 0.85 ** age
        delta = need - n.asleep_min
        debt += weight * (delta if delta > 0 else delta * 0.5)  # surplus repays at half rate
    debt = min(max(debt, 0.0), 600.0)
    return SleepProfile(need_min=need, cycle_min=cycle, debt_min=debt, nights_used=len(recent),
                        resting_hr=resting_hr, rmssd=rmssd)


@dataclass(frozen=True)
class BedtimePlan:
    bedtime: datetime
    wind_down_at: datetime
    cycles: int
    sleep_min: float
    aim_wake: datetime
    deadline: datetime
    note: str

    def to_json(self) -> dict:
        return {
            "bedtime": self.bedtime.isoformat(),
            "windDownAt": self.wind_down_at.isoformat(),
            "cycles": self.cycles,
            "sleepMin": round(self.sleep_min),
            "aimWake": self.aim_wake.isoformat(),
            "deadline": self.deadline.isoformat(),
            "note": self.note,
        }


def plan_bedtime(deadline: datetime, window_min: int, profile: SleepProfile,
                 wind_down_min: int = 45) -> BedtimePlan:
    """Choose a bedtime that lands the end of a whole cycle inside the wake window.

    The target is the sleep need plus a gentle repayment of up to 45 minutes of debt. We count
    whole cycles to reach it and aim the final cycle end at one third of the way into the window
    from the deadline, so the smart wake has room on both sides.
    """
    cycle = profile.cycle_min
    target = profile.need_min + min(profile.debt_min * 0.25, 45.0)
    k = max(4, round(target / cycle))
    if k * cycle < target - 35:  # nearest whole cycle, unless it leaves you clearly short
        k += 1
    aim_wake = deadline - timedelta(minutes=window_min / 3)
    sleep_min = k * cycle
    bedtime = aim_wake - timedelta(minutes=sleep_min + profile.typical_onset_latency_min)
    bedtime = bedtime.replace(second=0, microsecond=0)
    if profile.debt_min >= 60:
        note = (f"You are carrying about {round(profile.debt_min / 60, 1)} h of sleep debt, so this plan "
                f"adds a little extra and Sloop will protect the back half of your window.")
    elif not profile.personalized:
        note = "Sloop is using standard sleep science until it has a week of your nights to learn from."
    else:
        note = f"Based on your last {profile.nights_used} nights and your {round(cycle)}-minute cycles."
    return BedtimePlan(bedtime=bedtime, wind_down_at=bedtime - timedelta(minutes=wind_down_min), cycles=k,
                       sleep_min=sleep_min, aim_wake=aim_wake, deadline=deadline, note=note)


def predicted_cycle_ends(onset_ts: int, cycle_min: float, until_ts: int) -> list[int]:
    """Expected cycle boundaries after sleep onset. The first cycle runs a little shorter."""
    ends = []
    t = onset_ts + int((cycle_min - 5) * 60)
    while t <= until_ts:
        ends.append(t)
        t += int(cycle_min * 60)
    return ends
