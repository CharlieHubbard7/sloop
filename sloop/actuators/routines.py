"""Morning routine hooks, fired once the stay-awake guard completes.

Each action is a small dict saved in the config:

* ``{"type": "alexa", "token": "...", "device": "sloop-morning"}``: trigger a Voice Monkey device,
  which can start any Alexa Routine (play the news, start the coffee maker, read the weather).
* ``{"type": "homeassistant", "url": "...", "token": "...", "service": "script.turn_on",
  "entity_id": "script.good_morning"}``
* ``{"type": "webhook", "url": "https://..."}``: a plain POST.
"""

from __future__ import annotations

from typing import Optional

import aiohttp

from .lights.drivers import VoiceMonkeyDriver

TIMEOUT = aiohttp.ClientTimeout(total=10)


async def run_action(action: dict, session: Optional[aiohttp.ClientSession]) -> None:
    own = session is None or session.closed
    s = aiohttp.ClientSession() if own else session
    try:
        kind = action.get("type")
        if kind == "alexa":
            params = {"token": action["token"], "device": action["device"]}
            async with s.get(action.get("api", VoiceMonkeyDriver.API), params=params, timeout=TIMEOUT) as r:
                r.raise_for_status()
        elif kind == "homeassistant":
            domain, service = action["service"].split(".", 1)
            async with s.post(f"{action['url'].rstrip('/')}/api/services/{domain}/{service}",
                              json={"entity_id": action["entity_id"]},
                              headers={"Authorization": f"Bearer {action['token']}"}, timeout=TIMEOUT) as r:
                r.raise_for_status()
        elif kind == "webhook":
            async with s.post(action["url"], json={"event": "sloop.morning"}, timeout=TIMEOUT) as r:
                r.raise_for_status()
    finally:
        if own:
            await s.close()
