"""Phone notifications through ntfy (https://ntfy.sh or your own ntfy server).

Install the ntfy app, subscribe to the topic Sloop shows you, and turn on "Keep alerting for
highest priority" so the phone can act as a loud backup alarm and as the stay-awake check-in.
"""

from __future__ import annotations

import logging
from typing import Optional

import aiohttp

log = logging.getLogger(__name__)


class Notifier:
    def __init__(self, server: str = "https://ntfy.sh", topic: str = "", session: Optional[aiohttp.ClientSession] = None):
        self.server = server.rstrip("/")
        self.topic = topic
        self._session = session
        self.last_error: Optional[str] = None

    @property
    def enabled(self) -> bool:
        return bool(self.topic)

    async def send(self, title: str, message: str, priority: int = 3, click: Optional[str] = None,
                   tags: str = "") -> bool:
        if not self.enabled:
            return False
        headers = {"Title": title, "Priority": str(priority)}
        if click:
            headers["Click"] = click
            headers["Actions"] = f"view, Open Sloop, {click}"
        if tags:
            headers["Tags"] = tags
        session = self._session or aiohttp.ClientSession()
        try:
            async with session.post(f"{self.server}/{self.topic}", data=message.encode(), headers=headers,
                                    timeout=aiohttp.ClientTimeout(total=10)) as r:
                ok = r.status < 300
                self.last_error = None if ok else f"ntfy answered {r.status}"
                return ok
        except (aiohttp.ClientError, TimeoutError) as exc:
            self.last_error = str(exc) or "Could not reach ntfy"
            log.warning("ntfy failed: %s", self.last_error)
            return False
        finally:
            if self._session is None:
                await session.close()

    def status(self) -> dict:
        if not self.enabled:
            return {"ok": False, "title": "Phone backup alarm", "detail": "Off"}
        if self.last_error:
            return {"ok": False, "title": "Phone backup alarm", "detail": self.last_error}
        return {"ok": True, "title": "Phone backup alarm", "detail": f"ntfy topic {self.topic}"}
