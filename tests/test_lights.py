"""Every light driver, against a fake device or cloud that records exactly what it was sent."""

import asyncio
import json

import aiohttp
from aiohttp import web
from aiohttp.test_utils import TestServer

from sloop.actuators.lights import (GoveeDriver, HomeAssistantDriver, HueDriver, LifxDriver, LightController,
                                    LightState, VoiceMonkeyDriver, WizDriver)
from sloop.engine import curves


async def recording_server(routes):
    seen = []

    async def handler(request):
        body = await request.text()
        seen.append({"method": request.method, "path": request.path, "query": dict(request.query),
                     "headers": dict(request.headers), "json": json.loads(body) if body else None})
        return web.json_response(routes.get(request.path, {"ok": True}))

    app = web.Application()
    app.router.add_route("*", "/{tail:.*}", handler)
    server = TestServer(app)
    await server.start_server()
    return server, seen


def run(coro):
    return asyncio.run(coro)


def test_hue_group_body_and_pairing():
    async def go():
        server, seen = await recording_server({"/api": [{"success": {"username": "abc"}}],
                                               "/api/abc/groups/3/action": [{"success": {}}]})
        host = f"{server.host}:{server.port}"
        async with aiohttp.ClientSession() as s:
            assert (await HueDriver.pair(s, host)) == {"ok": True, "username": "abc"}
            d = HueDriver(host, "abc", group="3")
            await LightController([d], s).set(LightState(True, 50, 2700), 20)
        await server.close()
        body = seen[-1]["json"]
        assert seen[-1]["path"] == "/api/abc/groups/3/action" and seen[-1]["method"] == "PUT"
        assert body == {"on": True, "bri": 127, "ct": 370, "transitiontime": 200}
    run(go())


def test_hue_reports_bridge_errors():
    async def go():
        server, _ = await recording_server({"/api/abc/lights/1/state": [{"error": {"type": 3, "description": "resource not available"}}]})
        async with aiohttp.ClientSession() as s:
            d = HueDriver(f"{server.host}:{server.port}", "abc", lights=["1"])
            await LightController([d], s).set(LightState(True, 10, 2200))
        await server.close()
        assert d.last_error == "resource not available"
    run(go())


def test_home_assistant_on_and_off():
    async def go():
        server, seen = await recording_server({})
        async with aiohttp.ClientSession() as s:
            d = HomeAssistantDriver(f"http://{server.host}:{server.port}", "tok", ["light.bedroom"])
            c = LightController([d], s)
            await c.set(LightState(True, 42.4, 3000), 5, force=True)
            await c.set(LightState.off(), 60, force=True)
        await server.close()
        assert seen[0]["path"] == "/api/services/light/turn_on" and seen[0]["headers"]["Authorization"] == "Bearer tok"
        assert seen[0]["json"] == {"entity_id": ["light.bedroom"], "brightness_pct": 42, "color_temp_kelvin": 3000,
                                   "transition": 5}
        assert seen[1]["path"] == "/api/services/light/turn_off"
    run(go())


def test_lifx_body(monkeypatch):
    async def go():
        server, seen = await recording_server({})
        async with aiohttp.ClientSession() as s:
            d = LifxDriver("tok", "group:Bedroom")
            d.session = s
            orig = s.put

            def put(url, **kw):
                return orig(url.replace("https://api.lifx.com", f"http://{server.host}:{server.port}"), **kw)
            monkeypatch.setattr(s, "put", put)
            await d.apply(LightState(True, 80, 4000), 3)
        await server.close()
        assert seen[0]["path"] == "/v1/lights/group:Bedroom/state"
        assert seen[0]["json"] == {"duration": 3, "power": "on", "brightness": 0.8, "color": "kelvin:4000"}
    run(go())


def test_voice_monkey_triggers_only_on_scene_change():
    async def go():
        server, seen = await recording_server({})
        async with aiohttp.ClientSession() as s:
            d = VoiceMonkeyDriver("tok", api=f"http://{server.host}:{server.port}/trigger")
            d.session = s
            for p in (0.0, 0.05, 0.1, 0.5, 0.8, 1.0):
                await d.apply(curves.dawn(p), 0)
            await d.apply(LightState(True, 100, 5000), 0)
            await d.apply(LightState.off(), 0)
        await server.close()
        devices = [x["query"]["device"] for x in seen]
        assert devices[0] == "sloop-dawn-1" and devices[-2:] == ["sloop-day", "sloop-off"]
        assert len(devices) == len(set(devices))  # no duplicate triggers
        assert all(x["query"]["token"] == "tok" for x in seen)
    run(go())


def test_alexa_scene_mapping():
    assert VoiceMonkeyDriver.scene_for(LightState(True, 25, 2200)) == "winddown"
    assert VoiceMonkeyDriver.scene_for(LightState(True, 100, 5500)) == "day"
    assert VoiceMonkeyDriver.scene_for(LightState(False)) == "off"


def test_govee_sequence(monkeypatch):
    async def go():
        server, seen = await recording_server({})
        async with aiohttp.ClientSession() as s:
            monkeypatch.setattr(GoveeDriver, "BASE", f"http://{server.host}:{server.port}/router/api/v1")
            d = GoveeDriver("key", [{"sku": "H6008", "device": "AA:BB"}])
            d.session = s
            await d.apply(LightState(True, 30, 2700), 0)
        await server.close()
        caps = [x["json"]["payload"]["capability"] for x in seen]
        assert [c["instance"] for c in caps] == ["powerSwitch", "brightness", "colorTemperatureK"]
        assert caps[1]["value"] == 30 and seen[0]["headers"]["Govee-API-Key"] == "key"
    run(go())


def test_wiz_udp_message_and_reply():
    async def go():
        loop = asyncio.get_running_loop()
        got = []

        class Bulb(asyncio.DatagramProtocol):
            def connection_made(self, t):
                self.t = t

            def datagram_received(self, data, addr):
                got.append(json.loads(data))
                self.t.sendto(b'{"method":"setPilot","result":{"success":true}}', addr)

        transport, _ = await loop.create_datagram_endpoint(Bulb, local_addr=("127.0.0.1", 0))
        port = transport.get_extra_info("sockname")[1]
        d = WizDriver(["127.0.0.1"])
        d.PORT = port
        await d.apply(LightState(True, 5, 2000), 0)
        transport.close()
        assert got[0] == {"method": "setPilot", "params": {"state": True, "dimming": 10, "temp": 2200}}
    run(go())


def test_rate_limit_and_dedupe():
    async def go():
        calls = []

        class Counting(VoiceMonkeyDriver):
            async def apply(self, state, t):
                calls.append(state)

        d = Counting("tok")
        c = LightController([d])
        await c.set(LightState(True, 10, 2200))
        await c.set(LightState(True, 50, 2200))  # within min interval: skipped
        await c.set(LightState(True, 50, 2200), force=True)
        assert len(calls) == 2
    run(go())


def test_curves_are_sane():
    assert curves.dawn(0).brightness == 1 and curves.dawn(1).brightness == 40
    assert curves.rise(0, curves.dawn(1)).brightness == 40 and curves.rise(180, None).brightness == 100
    assert curves.winddown(0).kelvin == 2700 and curves.winddown(1).kelvin == 2200
    assert 60 <= curves.alarm_pulse(1.3).brightness <= 100
