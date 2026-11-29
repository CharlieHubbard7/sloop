"""Build the static, server-free demo of Sloop (for Vercel or any static host).

    python -m sloop.webdemo --out site

The demo replays a night recorded by Sloop's real Python stager. The browser runs a port of
the wake policy live over that replay, so the deep-sleep hold is the real decision logic.
The night is scripted so you are in deep sleep when the wake window opens.
"""

from __future__ import annotations

import argparse
import json
import shutil
from datetime import datetime, timedelta
from pathlib import Path

from .science.evidence import registry
from .science.signals import EpochBuilder
from .science.stager import DEEP, LIGHT, REM, WAKE, OnlineStager
from .sources.simulator import SimulatedNight

STATIC = Path(__file__).parent / "web" / "static"
START = (22, 24)  # demo clock starts here; the tape is anchored to this moment


def _hypnogram(bed: int) -> list[tuple[int, int, str]]:
    """A realistic night whose last cycle puts deep sleep right on the 6:15 window start."""
    base = SimulatedNight(bed_ts=bed, seed=11).hypnogram
    at = lambda h, m: bed + int(((h - START[0]) % 24) * 3600 + (m - START[1]) * 60)  # noqa: E731
    cut = at(5, 30)
    segs = [s for s in base if s[0] < cut]
    if segs and segs[-1][1] > cut:
        segs[-1] = (segs[-1][0], cut, segs[-1][2])
    segs += [(cut, at(5, 52), LIGHT), (at(5, 52), at(6, 12), REM), (at(6, 12), at(6, 33), DEEP),
             (at(6, 33), at(7, 40), LIGHT)]
    return segs


def tape() -> dict:
    day = datetime(2026, 1, 5, *START)
    bed = int(day.timestamp())
    night = SimulatedNight(bed_ts=bed, seed=11, hypnogram=_hypnogram(bed))
    builder, stager = EpochBuilder(), OnlineStager(resting_hr_hint=54.0, rmssd_hint=48.0)
    end = bed + int(9.3 * 3600)
    for t in range(bed, end, 300):
        builder.add(*night.samples(t, t + 300))
        for e in builder.epochs():
            stager.update(e)
    minutes = [{"t": e.ts - bed, "p": [round(e.probs[s], 3) for s in (WAKE, LIGHT, DEEP, REM)],
                "s": e.stage, "x": int(e.stirring)} for e in stager.history if e.has_signal]
    return {"start": list(START), "onset": (stager.onset_ts or bed) - bed, "minutes": minutes}


SAMPLE_MORNINGS = [  # example history so the Mornings screen has something to show
    (1, 438, "light", 12, 41, 4), (2, 452, "stirring", 7, 28, 5), (3, 401, "deadline", 0, 96, 2),
    (4, 466, "light", 18, 35, 4), (5, 429, "rem_end", 4, 52, 3), (6, 470, "light", 9, 22, 5),
]


def build(out: Path) -> None:
    if out.exists():
        shutil.rmtree(out)
    shutil.copytree(STATIC, out, ignore=shutil.ignore_patterns("pair.html", "sw.js", "manifest.webmanifest"))
    (out / "data").mkdir(exist_ok=True)
    (out / "data" / "tape.json").write_text(json.dumps(tape(), separators=(",", ":")))
    (out / "data" / "science.json").write_text(json.dumps(registry(), separators=(",", ":")))
    (out / "data" / "samples.json").write_text(json.dumps(SAMPLE_MORNINGS))
    page = """<!doctype html>
<html lang="en" data-sloop="night">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">
  <meta name="theme-color" content="#000000">
  <meta name="apple-mobile-web-app-capable" content="yes">
  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">
  <meta name="apple-mobile-web-app-title" content="Sloop">
  <title>Sloop</title>
  <link rel="icon" href="icon.svg" type="image/svg+xml">
  <link rel="apple-touch-icon" href="icon-180.png">
  <link rel="stylesheet" href="css/sloop.css">
</head>
<body>
  <div id="root"></div>
  <script>window.SLOOP_STATIC = true;</script>
  <script type="module" src="js/main.js"></script>
</body>
</html>
"""
    (out / "index.html").write_text(page)
    # The same page without a document shell, for hosts that add their own (claude.ai artifacts).
    (out / "artifact.html").write_text("""<title>Sloop</title>
<meta name="theme-color" content="#000000">
<link rel="stylesheet" href="css/sloop.css">
<style>:root { --safe-t: 0px; } html { background: #000; }</style>
<div id="root"></div>
<script>window.SLOOP_STATIC = true; document.documentElement.dataset.sloop = "night";</script>
<script type="module" src="js/main.js"></script>
""")


def main() -> None:
    ap = argparse.ArgumentParser(description="Build the static Sloop demo site")
    ap.add_argument("--out", default="site")
    args = ap.parse_args()
    build(Path(args.out))
    print(f"Built static demo in {args.out}/")


if __name__ == "__main__":  # pragma: no cover
    main()
