"""Raw biometric samples in, one-minute feature epochs out.

The epoch features are the inputs the stager needs:

* mean heart rate in the epoch, which sits at its nightly trough in deep sleep and rises in REM
  and on arousals;
* heart-rate variability over the trailing five minutes (standard deviation of HR, which is high
  and irregular in REM), and RMSSD from cleaned R-R intervals, which is a parasympathetic marker
  that peaks in deep (N3) sleep (Task Force 1996; Trinder et al. 2001);
* movement, from successive changes of the gravity vector. Muscle atonia keeps REM still, deep
  sleep is still, and wake and light sleep carry most of the body movement.
"""

from __future__ import annotations

import math
from bisect import bisect_left
from dataclasses import dataclass, field
from statistics import median
from typing import Iterable, Optional

EPOCH_S = 60
FEATURE_WINDOW_S = 300


@dataclass(frozen=True, slots=True)
class HR:
    ts: int
    bpm: int


@dataclass(frozen=True, slots=True)
class RR:
    ts: int
    ms: int


@dataclass(frozen=True, slots=True)
class Gravity:
    ts: int
    x: float
    y: float
    z: float


@dataclass(frozen=True, slots=True)
class Epoch:
    """Features for the minute that starts at ``ts``."""

    ts: int
    hr: Optional[float]
    hr_std: Optional[float]
    rmssd: Optional[float]
    activity: Optional[float]
    hr_count: int = 0
    rr_count: int = 0

    @property
    def has_signal(self) -> bool:
        return self.hr is not None


def clean_rr(intervals: Iterable[int]) -> list[int]:
    """Drop physiologically impossible beats and ectopic/artifact beats.

    Keeps 300..2000 ms (30..200 bpm) and rejects any beat that differs by more than 20 % from the
    median of the five accepted beats before it, which is the usual Malik-style artifact filter.
    """
    out: list[int] = []
    for rr in intervals:
        if rr is None or rr < 300 or rr > 2000:
            continue
        if len(out) >= 3:
            ref = median(out[-5:])
            if abs(rr - ref) > 0.2 * ref:
                continue
        out.append(int(rr))
    return out


def rmssd(intervals: list[int]) -> Optional[float]:
    if len(intervals) < 10:
        return None
    diffs = [(b - a) ** 2 for a, b in zip(intervals, intervals[1:])]
    return math.sqrt(sum(diffs) / len(diffs))


def _std(values: list[float]) -> Optional[float]:
    if len(values) < 5:
        return None
    m = sum(values) / len(values)
    return math.sqrt(sum((v - m) ** 2 for v in values) / (len(values) - 1))


@dataclass
class EpochBuilder:
    """Accumulates samples and emits completed one-minute epochs.

    Samples may arrive late and out of order (NOOP offloads history in chunks), so the builder
    keeps a trailing buffer and only closes an epoch once ``close_after_s`` has passed beyond it,
    or when ``flush`` is called.
    """

    close_after_s: int = 90
    _hr: list[HR] = field(default_factory=list)
    _rr: list[RR] = field(default_factory=list)
    _grav: list[Gravity] = field(default_factory=list)
    _next_epoch: Optional[int] = None
    _latest_ts: int = 0

    @property
    def latest_ts(self) -> int:
        return self._latest_ts

    def add(self, hr: Iterable[HR] = (), rr: Iterable[RR] = (), gravity: Iterable[Gravity] = ()) -> None:
        for s in hr:
            if 25 <= s.bpm <= 230:
                self._hr.append(s)
                self._latest_ts = max(self._latest_ts, s.ts)
        for s in rr:
            self._rr.append(s)
            self._latest_ts = max(self._latest_ts, s.ts)
        for s in gravity:
            self._grav.append(s)
            self._latest_ts = max(self._latest_ts, s.ts)
        if self._next_epoch is None:
            stamps = [b[0].ts for b in (self._hr, self._rr, self._grav) if b]
            if stamps:
                first = min(min(s.ts for s in b) for b in (self._hr, self._rr, self._grav) if b)
                self._next_epoch = first - first % EPOCH_S

    def epochs(self, now_ts: Optional[int] = None, flush: bool = False) -> list[Epoch]:
        """Return every epoch that can be closed. ``now_ts`` defaults to the newest sample."""
        if self._next_epoch is None:
            return []
        horizon = (now_ts if now_ts is not None else self._latest_ts)
        limit = horizon if flush else horizon - self.close_after_s
        self._hr.sort(key=lambda s: s.ts)
        self._rr.sort(key=lambda s: s.ts)
        self._grav.sort(key=lambda s: s.ts)
        out: list[Epoch] = []
        while True:
            start = self._next_epoch
            if start + EPOCH_S <= limit or (flush and start <= horizon):
                out.append(self._build(start))
                self._next_epoch = start + EPOCH_S
            else:
                break
        self._trim(self._next_epoch - FEATURE_WINDOW_S - EPOCH_S)
        return out

    def _slice(self, buf: list, start: int, end: int) -> list:
        keys = [s.ts for s in buf]
        return buf[bisect_left(keys, start):bisect_left(keys, end)]

    def _build(self, start: int) -> Epoch:
        end = start + EPOCH_S
        win_start = end - FEATURE_WINDOW_S
        hr_now = self._slice(self._hr, start, end)
        hr_win = self._slice(self._hr, win_start, end)
        rr_win = self._slice(self._rr, win_start, end)
        rr_now = self._slice(self._rr, start, end)
        grav = self._slice(self._grav, start - 1, end)

        hr_mean = sum(s.bpm for s in hr_now) / len(hr_now) if len(hr_now) >= 5 else None
        # HR variability: standard deviation of per-10-s means across the 5-min window. Using
        # short means rather than raw 1 Hz samples suppresses sensor jitter.
        buckets: dict[int, list[int]] = {}
        for s in hr_win:
            buckets.setdefault(s.ts // 10, []).append(s.bpm)
        hr_std = _std([sum(v) / len(v) for v in buckets.values()])
        rr_clean = clean_rr(s.ms for s in rr_win)
        activity = None
        if len(grav) >= 2:
            activity = 0.0
            for a, b in zip(grav, grav[1:]):
                activity += math.sqrt((b.x - a.x) ** 2 + (b.y - a.y) ** 2 + (b.z - a.z) ** 2)
        return Epoch(
            ts=start,
            hr=hr_mean,
            hr_std=hr_std,
            rmssd=rmssd(rr_clean),
            activity=activity,
            hr_count=len(hr_now),
            rr_count=len(rr_now),
        )

    def _trim(self, before: int) -> None:
        self._hr = [s for s in self._hr if s.ts >= before]
        self._rr = [s for s in self._rr if s.ts >= before]
        self._grav = [s for s in self._grav if s.ts >= before]
