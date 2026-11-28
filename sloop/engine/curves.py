"""Light curves for wind-down, dawn, rise and the stay-awake guard.

* **Wind-down**: warm (2700 K falling to 2200 K) and dimming. Evening blue-rich light suppresses
  melatonin and delays sleep (Gooley et al. 2011), so the room shifts amber before bed.
* **Dawn**: a slow ramp that starts at 1 % deep amber and climbs on a perceptual curve so it never
  jumps. Dawn simulation lightens sleep towards morning and reduces sleep inertia
  (Giménez et al. 2010; Thompson et al. 2014).
* **Rise**: from wherever dawn reached to full brightness at 5000 K over three minutes, which is the
  alerting signal (Cajochen 2007).
* **Guard**: bright daylight-white held while you get going. Bright morning light keeps the
  alertness up and anchors the body clock.
"""

from __future__ import annotations

import math

from ..actuators.lights.base import LightState


def _ease(p: float) -> float:
    p = min(max(p, 0.0), 1.0)
    return 0.5 - 0.5 * math.cos(math.pi * p)


def _lerp(a: float, b: float, p: float) -> float:
    return a + (b - a) * min(max(p, 0.0), 1.0)


def winddown(progress: float) -> LightState:
    p = min(max(progress, 0.0), 1.0)
    return LightState(True, _lerp(40, 8, _ease(p)), int(_lerp(2700, 2200, p)))


def dawn(progress: float) -> LightState:
    """Brightness follows p^2.2, so perceived brightness rises roughly linearly."""
    p = min(max(progress, 0.0), 1.0)
    return LightState(True, 1 + 39 * p ** 2.2, int(_lerp(2000, 3200, p)))


RISE_S = 180.0


def rise(seconds: float, start: LightState | None) -> LightState:
    s0 = start if start and start.on else LightState(True, 1.0, 2200)
    p = _ease(seconds / RISE_S)
    return LightState(True, _lerp(s0.brightness, 100, p), int(_lerp(s0.kelvin, 5000, p)))


def alarm_pulse(seconds: float) -> LightState:
    """Escalated alarm: a slow breathing between 60 % and 100 %, impossible to sleep through."""
    phase = (math.sin(seconds * 2 * math.pi / 6.0) + 1) / 2
    return LightState(True, 60 + 40 * phase, 5500)


GUARD = LightState(True, 100, 5500)
