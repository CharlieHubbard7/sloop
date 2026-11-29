"""The static demo build: it must be self-contained and must demonstrate the deep-sleep hold."""

import json

from sloop.webdemo import build, tape


def test_tape_puts_deep_sleep_on_the_window_start():
    t = tape()
    start = t["start"][0] * 60 + t["start"][1]
    by_clock = {((start + m["t"] // 60) % 1440): m for m in t["minutes"]}
    window_open = by_clock[6 * 60 + 20]  # 6:20, five minutes into a 6:15-6:45 window
    assert window_open["s"] == "deep" and window_open["p"][2] > 0.9
    assert by_clock[6 * 60 + 40]["s"] in ("light", "wake")  # and it lightens before the wake time


def test_static_build_is_self_contained(tmp_path):
    out = tmp_path / "site"
    build(out)
    for f in ["index.html", "artifact.html", "js/main.js", "js/demo-engine.js", "css/sloop.css",
              "fonts/newsreader.woff2", "data/tape.json", "data/science.json"]:
        assert (out / f).exists(), f
    html = (out / "index.html").read_text()
    assert "SLOOP_STATIC" in html and 'href="/' not in html and 'src="/' not in html  # relative paths only
    assert json.loads((out / "data" / "science.json").read_text())
