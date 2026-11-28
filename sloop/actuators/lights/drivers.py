"""Concrete light drivers and their discovery and pairing helpers."""

from __future__ import annotations

import asyncio
import json
import socket
import uuid
from typing import Any, Optional

import aiohttp

from .base import LightDriver, LightState

TIMEOUT = aiohttp.ClientTimeout(total=8)


def _session(d: LightDriver) -> aiohttp.ClientSession:
    if d.session is None or d.session.closed:
        raise RuntimeError("No HTTP session")
    return d.session


async def _check(r: aiohttp.ClientResponse) -> Any:
    text = await r.text()
    if r.status >= 300:
        raise RuntimeError(f"HTTP {r.status}: {text[:160]}")
    try:
        return json.loads(text) if text else None
    except ValueError:
        return text


# --------------------------------------------------------------------------------------------
# Philips Hue (local bridge, API v1)
# --------------------------------------------------------------------------------------------
class HueDriver(LightDriver):
    kind = "hue"
    label = "Philips Hue"
    native_transitions = True
    min_interval_s = 1.0

    def __init__(self, bridge: str, username: str, lights: Optional[list[str]] = None,
                 group: Optional[str] = None, name: str = ""):
        super().__init__(name or "Philips Hue")
        self.bridge, self.username = bridge, username
        self.lights = lights or []
        self.group = group

    def config(self) -> dict:
        return {"bridge": self.bridge, "username": self.username, "lights": self.lights, "group": self.group}

    @staticmethod
    def body(state: LightState, transition_s: float) -> dict:
        tt = max(0, min(65535, round(transition_s * 10)))
        if not state.on:
            return {"on": False, "transitiontime": tt}
        return {"on": True, "bri": max(1, min(254, round(state.brightness * 2.54))),
                "ct": max(153, min(500, round(1_000_000 / max(state.kelvin, 1)))), "transitiontime": tt}

    async def apply(self, state: LightState, transition_s: float) -> None:
        base = f"http://{self.bridge}/api/{self.username}"
        targets = [f"{base}/groups/{self.group}/action"] if self.group else \
            [f"{base}/lights/{lid}/state" for lid in self.lights]
        body = self.body(state, transition_s)
        for url in targets:
            async with _session(self).put(url, json=body, timeout=TIMEOUT) as r:
                result = await _check(r)
                errors = [e["error"]["description"] for e in (result or []) if isinstance(e, dict) and "error" in e
                          and e["error"].get("type") not in (6, 201)]  # 6/201: attribute unsupported or off
                if errors:
                    raise RuntimeError(errors[0])

    @staticmethod
    async def discover(session: aiohttp.ClientSession) -> list[dict]:
        try:
            async with session.get("https://discovery.meethue.com/", timeout=TIMEOUT) as r:
                data = await _check(r)
                return [{"id": b.get("id"), "ip": b.get("internalipaddress")} for b in data or []]
        except Exception:  # noqa: BLE001 - discovery is best effort
            return []

    @staticmethod
    async def pair(session: aiohttp.ClientSession, bridge: str) -> dict:
        """Call after the user presses the bridge's link button."""
        async with session.post(f"http://{bridge}/api", json={"devicetype": "sloop#bedside"}, timeout=TIMEOUT) as r:
            data = await _check(r)
        item = (data or [{}])[0]
        if "success" in item:
            return {"ok": True, "username": item["success"]["username"]}
        desc = item.get("error", {}).get("description", "Unknown error")
        if item.get("error", {}).get("type") == 101:
            desc = "Press the round button on your Hue Bridge, then try again within 30 seconds."
        return {"ok": False, "error": desc}

    @staticmethod
    async def list_lights(session: aiohttp.ClientSession, bridge: str, username: str) -> dict:
        base = f"http://{bridge}/api/{username}"
        async with session.get(f"{base}/lights", timeout=TIMEOUT) as r:
            lights = await _check(r) or {}
        async with session.get(f"{base}/groups", timeout=TIMEOUT) as r:
            groups = await _check(r) or {}
        return {"lights": [{"id": k, "name": v.get("name")} for k, v in lights.items()],
                "groups": [{"id": k, "name": v.get("name"), "type": v.get("type")} for k, v in groups.items()
                           if v.get("type") in ("Room", "Zone", "LightGroup")]}


# --------------------------------------------------------------------------------------------
# WiZ (local UDP)
# --------------------------------------------------------------------------------------------
class _UDP(asyncio.DatagramProtocol):
    def __init__(self) -> None:
        self.replies: list[tuple[str, dict]] = []

    def datagram_received(self, data: bytes, addr) -> None:  # noqa: ANN001
        try:
            self.replies.append((addr[0], json.loads(data)))
        except ValueError:
            pass


class WizDriver(LightDriver):
    kind = "wiz"
    label = "WiZ"
    native_transitions = False
    min_interval_s = 1.0
    PORT = 38899

    def __init__(self, hosts: list[str], name: str = ""):
        super().__init__(name or "WiZ")
        self.hosts = hosts

    def config(self) -> dict:
        return {"hosts": self.hosts}

    @staticmethod
    def message(state: LightState) -> dict:
        if not state.on or state.brightness < 1:
            return {"method": "setPilot", "params": {"state": False}}
        return {"method": "setPilot", "params": {"state": True, "dimming": max(10, min(100, round(state.brightness))),
                                                 "temp": max(2200, min(6500, state.kelvin))}}

    async def apply(self, state: LightState, transition_s: float) -> None:
        loop = asyncio.get_running_loop()
        transport, proto = await loop.create_datagram_endpoint(_UDP, local_addr=("0.0.0.0", 0))
        try:
            payload = json.dumps(self.message(state)).encode()
            for _ in range(2):  # UDP: send twice, it is idempotent
                for h in self.hosts:
                    transport.sendto(payload, (h, self.PORT))
                await asyncio.sleep(0.15)
            await asyncio.sleep(0.4)
            answered = {ip for ip, _ in proto.replies}
            missing = [h for h in self.hosts if h not in answered]
            if missing and len(missing) == len(self.hosts):
                raise RuntimeError(f"No reply from {', '.join(missing)}")
        finally:
            transport.close()

    @staticmethod
    async def discover(timeout: float = 2.0) -> list[dict]:
        loop = asyncio.get_running_loop()
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
        sock.bind(("0.0.0.0", 0))
        transport, proto = await loop.create_datagram_endpoint(_UDP, sock=sock)
        try:
            msg = json.dumps({"method": "getPilot", "params": {}}).encode()
            transport.sendto(msg, ("255.255.255.255", WizDriver.PORT))
            await asyncio.sleep(timeout)
        finally:
            transport.close()
        seen: dict[str, dict] = {}
        for ip, data in proto.replies:
            seen[ip] = {"ip": ip, "mac": (data.get("result") or {}).get("mac")}
        return list(seen.values())


# --------------------------------------------------------------------------------------------
# Home Assistant (REST)
# --------------------------------------------------------------------------------------------
class HomeAssistantDriver(LightDriver):
    kind = "homeassistant"
    label = "Home Assistant"
    native_transitions = True
    min_interval_s = 1.0

    def __init__(self, url: str, token: str, entities: list[str], name: str = ""):
        super().__init__(name or "Home Assistant")
        self.url, self.token, self.entities = url.rstrip("/"), token, entities

    def config(self) -> dict:
        return {"url": self.url, "token": self.token, "entities": self.entities}

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.token}"}

    async def apply(self, state: LightState, transition_s: float) -> None:
        if state.on and state.brightness >= 0.5:
            service, body = "turn_on", {"entity_id": self.entities, "brightness_pct": max(1, round(state.brightness)),
                                        "color_temp_kelvin": state.kelvin, "transition": round(transition_s, 1)}
        else:
            service, body = "turn_off", {"entity_id": self.entities, "transition": round(transition_s, 1)}
        async with _session(self).post(f"{self.url}/api/services/light/{service}", json=body,
                                       headers=self._headers(), timeout=TIMEOUT) as r:
            await _check(r)

    async def call_service(self, domain: str, service: str, data: dict) -> None:
        async with _session(self).post(f"{self.url}/api/services/{domain}/{service}", json=data,
                                       headers=self._headers(), timeout=TIMEOUT) as r:
            await _check(r)

    @staticmethod
    async def list_lights(session: aiohttp.ClientSession, url: str, token: str) -> list[dict]:
        async with session.get(f"{url.rstrip('/')}/api/states", headers={"Authorization": f"Bearer {token}"},
                               timeout=TIMEOUT) as r:
            states = await _check(r) or []
        return [{"id": s["entity_id"], "name": s.get("attributes", {}).get("friendly_name", s["entity_id"])}
                for s in states if s.get("entity_id", "").startswith("light.")]


# --------------------------------------------------------------------------------------------
# Govee (Developer Platform cloud API)
# --------------------------------------------------------------------------------------------
class GoveeDriver(LightDriver):
    kind = "govee"
    label = "Govee"
    native_transitions = False
    min_interval_s = 15.0  # Govee rate-limits per device
    BASE = "https://openapi.api.govee.com/router/api/v1"

    def __init__(self, api_key: str, devices: list[dict], name: str = ""):
        super().__init__(name or "Govee")
        self.api_key, self.devices = api_key, devices  # devices: [{"sku": ..., "device": ...}]

    def config(self) -> dict:
        return {"api_key": self.api_key, "devices": self.devices}

    async def _control(self, dev: dict, cap_type: str, instance: str, value: Any) -> None:
        body = {"requestId": str(uuid.uuid4()), "payload": {"sku": dev["sku"], "device": dev["device"],
                "capability": {"type": cap_type, "instance": instance, "value": value}}}
        async with _session(self).post(f"{self.BASE}/device/control", json=body,
                                       headers={"Govee-API-Key": self.api_key}, timeout=TIMEOUT) as r:
            await _check(r)

    async def apply(self, state: LightState, transition_s: float) -> None:
        for dev in self.devices:
            if not state.on or state.brightness < 1:
                await self._control(dev, "devices.capabilities.on_off", "powerSwitch", 0)
                continue
            await self._control(dev, "devices.capabilities.on_off", "powerSwitch", 1)
            await self._control(dev, "devices.capabilities.range", "brightness", max(1, round(state.brightness)))
            await self._control(dev, "devices.capabilities.color_setting", "colorTemperatureK",
                                max(2000, min(9000, state.kelvin)))

    @staticmethod
    async def list_devices(session: aiohttp.ClientSession, api_key: str) -> list[dict]:
        async with session.get(f"{GoveeDriver.BASE}/user/devices", headers={"Govee-API-Key": api_key},
                               timeout=TIMEOUT) as r:
            data = await _check(r) or {}
        return [{"sku": d.get("sku"), "device": d.get("device"), "name": d.get("deviceName")}
                for d in data.get("data", []) if str(d.get("type", "")).endswith("light")]


# --------------------------------------------------------------------------------------------
# LIFX (cloud HTTP API)
# --------------------------------------------------------------------------------------------
class LifxDriver(LightDriver):
    kind = "lifx"
    label = "LIFX"
    native_transitions = True
    min_interval_s = 1.5

    def __init__(self, token: str, selector: str = "all", name: str = ""):
        super().__init__(name or "LIFX")
        self.token, self.selector = token, selector

    def config(self) -> dict:
        return {"token": self.token, "selector": self.selector}

    async def apply(self, state: LightState, transition_s: float) -> None:
        body: dict[str, Any] = {"duration": round(transition_s, 1)}
        if state.on and state.brightness >= 0.5:
            body.update(power="on", brightness=round(state.brightness / 100, 3),
                        color=f"kelvin:{max(1500, min(9000, state.kelvin))}")
        else:
            body.update(power="off")
        async with _session(self).put(f"https://api.lifx.com/v1/lights/{self.selector}/state", json=body,
                                      headers={"Authorization": f"Bearer {self.token}"}, timeout=TIMEOUT) as r:
            await _check(r)


# --------------------------------------------------------------------------------------------
# Alexa, through Alexa Routines triggered by Voice Monkey
# --------------------------------------------------------------------------------------------
ALEXA_SCENES = [
    # (scene id, brightness the routine should set, color temperature, what to set in the Alexa app)
    ("off", 0, 2200, "Turn the bedroom lights off"),
    ("winddown", 25, 2200, "Bedroom lights 25%, warm white"),
    ("dawn-1", 5, 2200, "Bedroom lights 5%, warm white"),
    ("dawn-2", 20, 2700, "Bedroom lights 20%, warm white"),
    ("dawn-3", 45, 3000, "Bedroom lights 45%, soft white"),
    ("dawn-4", 75, 4000, "Bedroom lights 75%, white"),
    ("day", 100, 5000, "Bedroom lights 100%, daylight"),
]


class VoiceMonkeyDriver(LightDriver):
    """Each Sloop light level is an Alexa Routine whose trigger is a Voice Monkey 'monkey'."""

    kind = "alexa"
    label = "Alexa (via Voice Monkey)"
    native_transitions = False
    min_interval_s = 20.0
    API = "https://api-v2.voicemonkey.io/trigger"

    def __init__(self, token: str, prefix: str = "sloop", name: str = "", api: Optional[str] = None):
        super().__init__(name or "Alexa lights")
        self.token, self.prefix = token, prefix
        self.api = api or self.API
        self.last_scene: Optional[str] = None

    def config(self) -> dict:
        return {"token": self.token, "prefix": self.prefix}

    def device_id(self, scene: str) -> str:
        return f"{self.prefix}-{scene}"

    @staticmethod
    def scene_for(state: LightState) -> str:
        """The routine closest to the requested level (brightness first, then warmth)."""
        if not state.on or state.brightness < 1:
            return "off"
        lit = [(sid, b, k) for sid, b, k, _ in ALEXA_SCENES if sid != "off"]
        return min(lit, key=lambda s: abs(s[1] - state.brightness) + abs(s[2] - state.kelvin) / 100)[0]

    async def trigger(self, device: str) -> None:
        async with _session(self).get(self.api, params={"token": self.token, "device": device},
                                      timeout=TIMEOUT) as r:
            await _check(r)

    async def apply(self, state: LightState, transition_s: float) -> None:
        scene = self.scene_for(state)
        if scene == self.last_scene:
            return
        await self.trigger(self.device_id(scene))
        self.last_scene = scene


# --------------------------------------------------------------------------------------------
# Simulated (demo and tests)
# --------------------------------------------------------------------------------------------
class SimulatedLight(LightDriver):
    kind = "simulated"
    label = "Simulated bedroom light"
    native_transitions = True
    min_interval_s = 0.0

    def __init__(self, name: str = ""):
        super().__init__(name or "Bedroom (demo)")
        self.history: list[LightState] = []

    async def apply(self, state: LightState, transition_s: float) -> None:
        self.history.append(state)


DRIVERS = {
    "hue": HueDriver, "wiz": WizDriver, "homeassistant": HomeAssistantDriver, "govee": GoveeDriver,
    "lifx": LifxDriver, "alexa": VoiceMonkeyDriver, "simulated": SimulatedLight,
}


def build_driver(spec: dict) -> LightDriver:
    """Create a driver from its saved config: ``{"kind": "hue", "name": ..., **options}``."""
    spec = dict(spec)
    kind = spec.pop("kind")
    cls = DRIVERS[kind]
    spec.pop("id", None)
    return cls(**spec)
