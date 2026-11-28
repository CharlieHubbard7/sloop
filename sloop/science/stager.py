"""Online four-state sleep stager (wake, light, deep, REM) from heart rate, HRV and movement.

The stager is a hidden Markov model run as a forward filter, one step per one-minute epoch, so
every estimate uses only the past and is available the moment an epoch closes. That is what a
smart alarm needs: an honest "what is happening right now" rather than a hypnogram computed after
the fact.

Physiology behind the emission model (relative to the sleeper's own nightly reference):

* Deep (N3): heart rate at its nightly trough, very steady, RMSSD above the night's median, and
  no movement (Trinder 2001; Busek 2005).
* REM: heart rate several beats above the trough with irregular swings, RMSSD below median
  (sympathetic surges), and no movement because of muscle atonia (Somers 1993).
* Light (N1/N2): in between on every axis, with occasional posture shifts.
* Wake: highest heart rate, highest variability of HR, frequent movement.

Transitions encode typical bout lengths and the shape of a night: deep sleep is concentrated in
the first cycles and REM bouts lengthen towards morning (Carskadon & Dement, Principles and
Practice of Sleep Medicine). The stage estimates are approximations, not polysomnography, and the
wake policy treats them that way: the hard deadline never depends on them.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from statistics import median
from typing import Optional

from .signals import Epoch

WAKE, LIGHT, DEEP, REM = "wake", "light", "deep", "rem"
STATES = (WAKE, LIGHT, DEEP, REM)

# (mean, sd) per feature per state. Every feature is relative to the sleeper's own night, so the
# model does not depend on one person's absolute numbers or on a sensor's scale:
#   hr_rel   bpm above the nightly heart-rate trough
#   hrs_rel  log(5-min HR variability / its night median)
#   hrv_rel  log(RMSSD / its night median)
EMISSIONS = {
    WAKE: {"hr_rel": (11.0, 6.0), "hrs_rel": (0.8, 0.5), "hrv_rel": (-0.35, 0.35), "move": 0.65},
    LIGHT: {"hr_rel": (3.5, 2.2), "hrs_rel": (0.0, 0.35), "hrv_rel": (0.0, 0.2), "move": 0.10},
    DEEP: {"hr_rel": (0.3, 1.5), "hrs_rel": (-0.55, 0.4), "hrv_rel": (0.28, 0.2), "move": 0.02},
    REM: {"hr_rel": (6.0, 2.8), "hrs_rel": (0.65, 0.4), "hrv_rel": (-0.25, 0.2), "move": 0.04},
}

STAY = {WAKE: 0.80, LIGHT: 0.92, DEEP: 0.945, REM: 0.945}


def _gauss_logpdf(x: float, mu: float, sd: float) -> float:
    z = (x - mu) / sd
    return -0.5 * z * z - math.log(sd)


def transition_matrix(hours_asleep: float) -> dict[str, dict[str, float]]:
    """Per-minute transition probabilities, shaped by how long the person has been asleep."""
    deep_w = 0.15 + 0.85 * math.exp(-hours_asleep / 2.2)
    rem_w = 0.15 + 0.85 * (1.0 - math.exp(-hours_asleep / 2.5))
    if hours_asleep < 0.75:
        rem_w *= 0.15  # REM rarely starts in the first ~45 min after onset
    leave = {
        WAKE: {LIGHT: 0.92, DEEP: 0.02, REM: 0.06},
        LIGHT: {DEEP: deep_w, REM: rem_w, WAKE: 0.18},
        DEEP: {LIGHT: 0.88, WAKE: 0.08, REM: 0.04},
        REM: {LIGHT: 0.78, WAKE: 0.22, DEEP: 0.0},
    }
    m: dict[str, dict[str, float]] = {}
    for s in STATES:
        total = sum(leave[s].values())
        row = {t: (1 - STAY[s]) * leave[s].get(t, 0.0) / total for t in STATES}
        row[s] = STAY[s]
        m[s] = row
    return m


@dataclass(frozen=True)
class StageEstimate:
    ts: int
    probs: dict[str, float]
    stirring: bool
    has_signal: bool

    @property
    def stage(self) -> str:
        return max(self.probs, key=self.probs.get)  # type: ignore[arg-type]

    @property
    def p_deep(self) -> float:
        return self.probs[DEEP]

    @property
    def p_light_or_wake(self) -> float:
        return self.probs[LIGHT] + self.probs[WAKE]

    def to_json(self) -> dict:
        return {
            "ts": self.ts,
            "stage": self.stage,
            "probs": {k: round(v, 3) for k, v in self.probs.items()},
            "stirring": self.stirring,
            "hasSignal": self.has_signal,
        }


@dataclass
class OnlineStager:
    """Feed epochs in time order with :meth:`update`; read :attr:`history`."""

    resting_hr_hint: Optional[float] = None
    rmssd_hint: Optional[float] = None
    onset_ts: Optional[int] = None
    history: list[StageEstimate] = field(default_factory=list)
    _alpha: dict[str, float] = field(default_factory=lambda: {WAKE: 0.7, LIGHT: 0.28, DEEP: 0.01, REM: 0.01})
    _hrs: list[float] = field(default_factory=list)
    _rmssds: list[float] = field(default_factory=list)
    _hrstds: list[float] = field(default_factory=list)
    _acts: list[float] = field(default_factory=list)
    _still_run: int = 0

    # --- references -----------------------------------------------------------------------
    def hr_reference(self) -> Optional[float]:
        """The night's heart-rate trough: 10th percentile of epochs so far, blended with a hint."""
        if len(self._hrs) >= 20:
            s = sorted(self._hrs)
            trough = s[int(0.10 * (len(s) - 1))]
            if self.resting_hr_hint and len(self._hrs) < 90:
                w = len(self._hrs) / 90
                return w * trough + (1 - w) * self.resting_hr_hint
            return trough
        if self.resting_hr_hint:
            return self.resting_hr_hint
        if len(self._hrs) >= 5:
            return min(self._hrs) + 2.0
        return None

    def rmssd_reference(self) -> Optional[float]:
        if len(self._rmssds) >= 20:
            return median(self._rmssds)
        if self.rmssd_hint:
            return self.rmssd_hint
        if len(self._rmssds) >= 5:
            return median(self._rmssds)
        return None

    def moving(self, activity: Optional[float]) -> Optional[bool]:
        if activity is None:
            return None
        baseline = median(self._acts[-240:]) if len(self._acts) >= 10 else 0.0
        return activity > max(4.0 * baseline, 0.03)

    # --- filter ---------------------------------------------------------------------------
    def update(self, epoch: Epoch) -> StageEstimate:
        if epoch.hr is not None:
            self._hrs.append(epoch.hr)
        if epoch.rmssd is not None:
            self._rmssds.append(epoch.rmssd)
        if epoch.hr_std is not None:
            self._hrstds.append(max(epoch.hr_std, 0.05))
        moving = self.moving(epoch.activity)
        if epoch.activity is not None:
            self._acts.append(epoch.activity)

        if self.onset_ts is None and epoch.hr is not None:
            # Provisional onset: the first 10 still, low-HR minutes in a row.
            ref = self.hr_reference()
            calm = moving is not True and (ref is None or epoch.hr <= ref + 8)
            self._still_run = self._still_run + 1 if calm else 0
            if self._still_run >= 10:
                self.onset_ts = epoch.ts - 9 * 60

        hours = 0.0 if self.onset_ts is None else max(0.0, (epoch.ts - self.onset_ts) / 3600)
        tm = transition_matrix(hours)
        prior = {t: sum(self._alpha[s] * tm[s][t] for s in STATES) for t in STATES}

        loglik = self._emission(epoch, moving)
        mx = max(loglik.values())
        post = {s: prior[s] * math.exp(loglik[s] - mx) for s in STATES}
        z = sum(post.values()) or 1.0
        self._alpha = {s: max(post[s] / z, 1e-6) for s in STATES}
        z2 = sum(self._alpha.values())
        self._alpha = {s: v / z2 for s, v in self._alpha.items()}

        ref = self.hr_reference()
        stirring = False
        if epoch.hr is not None and ref is not None:
            if moving is not None:
                stirring = moving and epoch.hr >= ref + 6
            else:
                # No motion sensor (for example a WHOOP 5.0 over the bond-free profile): spontaneous
                # arousals still show as a sharp heart-rate surge (Sforza et al. 2000), so require a
                # large lift over the trough that also jumped from the previous minute.
                prev = self._hrs[-2] if len(self._hrs) >= 2 else None
                stirring = epoch.hr >= ref + 12 and prev is not None and epoch.hr - prev >= 5
        est = StageEstimate(ts=epoch.ts, probs=dict(self._alpha), stirring=stirring,
                            has_signal=epoch.has_signal)
        self.history.append(est)
        return est

    def _emission(self, e: Epoch, moving: Optional[bool]) -> dict[str, float]:
        out = {s: 0.0 for s in STATES}
        ref = self.hr_reference()
        rref = self.rmssd_reference()
        feats: dict[str, float] = {}
        if e.hr is not None and ref is not None:
            feats["hr_rel"] = e.hr - ref
        if e.hr_std is not None and len(self._hrstds) >= 10:
            feats["hrs_rel"] = math.log(max(e.hr_std, 0.05) / median(self._hrstds))
        if e.rmssd is not None and rref:
            feats["hrv_rel"] = math.log(max(e.rmssd, 1.0) / rref)
        for s in STATES:
            params = EMISSIONS[s]
            for k, x in feats.items():
                mu, sd = params[k]
                out[s] += _gauss_logpdf(x, mu, sd)
            if moving is not None:
                p = params["move"]
                out[s] += math.log(p if moving else 1 - p)
        return out

    def stage_minutes(self) -> dict[str, int]:
        counts = {s: 0 for s in STATES}
        for est in self.history:
            if est.has_signal:
                counts[est.stage] += 1
        return counts
