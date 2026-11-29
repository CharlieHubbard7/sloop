"""Settings, stored as JSON in ``~/.sloop/config.json`` (override with ``SLOOP_HOME``)."""

from __future__ import annotations

import copy
import json
import os
import secrets
import threading
from pathlib import Path
from typing import Any

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def home_dir() -> Path:
    return Path(os.environ.get("SLOOP_HOME", Path.home() / ".sloop"))


def defaults() -> dict:
    return {
        "version": 1,
        "onboarded": False,
        "source": {"kind": "demo"},
        "haptics": {"kind": "simulated", "shortcut": "Sloop Buzz"},
        "lights": [],
        "phone": {"server": "https://ntfy.sh", "topic": ""},
        "schedule": {
            "days": {d: {"on": d not in ("sat", "sun"), "time": "07:00" if d not in ("sat", "sun") else "08:30"}
                     for d in DAYS},
            "window_min": 30,
        },
        "tonight": None,
        "wake": {
            "sunrise": True,
            "winddown": True,
            "winddown_min": 45,
            "challenge": "tiles",
            "guard_min": 20,
            "debt_aware": True,
            "deep_grace_min": 10,
            "phone_escalation": True,
        },
        "routine": {"morning": []},
        "secrets": {"ui_key": secrets.token_urlsafe(18), "push_token": secrets.token_urlsafe(24)},
    }


def _merge(base: dict, override: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict) and k not in ("days",):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Config:
    def __init__(self, path: Path | None = None):
        self.path = path or home_dir() / "config.json"
        self._lock = threading.Lock()
        self.data = defaults()
        if self.path.exists():
            try:
                self.data = _merge(self.data, json.loads(self.path.read_text()))
            except (ValueError, OSError):
                backup = self.path.with_suffix(".broken.json")
                self.path.replace(backup)
        else:
            self.save()

    def __getitem__(self, key: str) -> Any:
        return self.data[key]

    def get(self, key: str, default: Any = None) -> Any:
        return self.data.get(key, default)

    def update(self, patch: dict) -> None:
        with self._lock:
            self.data = _merge(self.data, patch)
        self.save()

    def set(self, key: str, value: Any) -> None:
        with self._lock:
            self.data[key] = value
        self.save()

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, indent=2))
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass
        tmp.replace(self.path)

    def public(self) -> dict:
        """Settings safe to show in the UI (secrets for light APIs are masked)."""
        out = copy.deepcopy(self.data)
        out.pop("secrets", None)
        for light in out.get("lights", []):
            for k in ("token", "api_key", "username"):
                if light.get(k):
                    light[k] = "••••" + str(light[k])[-4:]
        return out
