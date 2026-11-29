"""HTTP API, live event stream, the NOOP push endpoint, and the phone web app."""

from __future__ import annotations

import asyncio
import hmac
import json
import logging
import platform
import time
from pathlib import Path
from statistics import mean
from typing import Any, Awaitable, Callable

import aiohttp
from aiohttp import web

from ..actuators.haptics import NoopShortcutBuzzer
from ..actuators.lights import (GoveeDriver, HomeAssistantDriver, HueDriver, LightController, WizDriver,
                                build_driver)
from ..actuators.lights.drivers import ALEXA_SCENES
from ..actuators.notify import Notifier
from ..app import App
from ..config import DAYS
from ..sources.bluetooth import bleak_available
from ..sources.noop_db import find_database

log = logging.getLogger(__name__)
STATIC = Path(__file__).parent / "static"
LOCAL = {"127.0.0.1", "::1", "localhost"}


def _ok(data: Any = None, **kw: Any) -> web.Response:
    body = {"ok": True, **(data or {}), **kw} if isinstance(data, dict) or data is None else data
    return web.json_response(body)


def _err(message: str, status: int = 400) -> web.Response:
    return web.json_response({"ok": False, "message": message}, status=status)


async def _json(request: web.Request) -> dict:
    try:
        data = await request.json()
        return data if isinstance(data, dict) else {}
    except (ValueError, aiohttp.ContentTypeError):
        return {}


def build_web(app: App) -> web.Application:
    key = app.config["secrets"]["ui_key"]

    def authorized(request: web.Request) -> bool:
        if request.remote in LOCAL:
            return True
        supplied = request.cookies.get("sloop_key") or request.headers.get("X-Sloop-Key", "")
        return bool(supplied) and hmac.compare_digest(supplied.encode(), key.encode())

    @web.middleware
    async def guard(request: web.Request, handler: Callable[[web.Request], Awaitable[web.StreamResponse]]):
        path = request.path
        if path.startswith(("/noop/push", "/static/")) or path in ("/pair", "/manifest.webmanifest", "/sw.js"):
            return await handler(request)
        if not authorized(request):
            if path.startswith("/api/"):
                return _err("This device isn't paired with Sloop yet.", 401)
            return web.FileResponse(STATIC / "pair.html")
        resp = await handler(request)
        if path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    web_app = web.Application(middlewares=[guard], client_max_size=5 * 1024 * 1024)
    r = web_app.router
    eng = lambda: app.engine  # noqa: E731

    # --- pages -------------------------------------------------------------------------------
    async def index(_):
        return web.FileResponse(STATIC / "index.html", headers={"Cache-Control": "no-cache"})

    async def pair(request: web.Request):
        supplied = request.query.get("key", "")
        if not supplied or not hmac.compare_digest(supplied.encode(), key.encode()):
            return web.FileResponse(STATIC / "pair.html")
        resp = web.HTTPFound("/")
        resp.set_cookie("sloop_key", key, max_age=400 * 86400, httponly=True, samesite="Lax")
        raise resp

    async def manifest(_):
        return web.FileResponse(STATIC / "manifest.webmanifest",
                                headers={"Content-Type": "application/manifest+json"})

    async def sw(_):
        return web.FileResponse(STATIC / "sw.js", headers={"Content-Type": "text/javascript",
                                                            "Cache-Control": "no-cache"})

    r.add_get("/", index)
    r.add_get("/pair", pair)
    r.add_get("/manifest.webmanifest", manifest)
    r.add_get("/sw.js", sw)
    r.add_static("/static/", STATIC)

    # --- state ---------------------------------------------------------------------------------
    async def state(_):
        return web.json_response(eng().snapshot())

    async def stream(request: web.Request):
        resp = web.StreamResponse(headers={"Content-Type": "text/event-stream", "Cache-Control": "no-cache",
                                           "X-Accel-Buffering": "no"})
        await resp.prepare(request)
        last_sent = 0.0
        try:
            while True:
                engine = eng()
                q: asyncio.Queue = asyncio.Queue()
                engine.listeners.add(q)
                try:
                    try:
                        await asyncio.wait_for(q.get(), timeout=15)
                    except asyncio.TimeoutError:
                        pass
                finally:
                    engine.listeners.discard(q)
                wait = 0.35 - (time.monotonic() - last_sent)
                if wait > 0:
                    await asyncio.sleep(wait)
                payload = json.dumps(eng().snapshot())
                await resp.write(f"data: {payload}\n\n".encode())
                last_sent = time.monotonic()
        except (ConnectionResetError, asyncio.CancelledError, RuntimeError):
            pass
        return resp

    r.add_get("/api/state", state)
    r.add_get("/api/stream", stream)

    # --- night and morning actions ------------------------------------------------------------
    async def bed(_):
        return web.json_response(await eng().go_to_bed())

    async def wake_now(_):
        return web.json_response(await eng().wake_now())

    async def skip(_):
        return web.json_response(await eng().cancel_night())

    async def finish(_):
        return web.json_response(await eng().finish_now())

    async def challenge(_):
        return web.json_response(eng().new_challenge())

    async def dismiss(request):
        body = await _json(request)
        return web.json_response(await eng().dismiss(str(body.get("token", "")), body.get("answer")))

    async def checkin(_):
        return web.json_response(await eng().checkin())

    async def feel(request):
        body = await _json(request)
        try:
            ok = eng().set_feel(int(body["id"]), int(body["feel"]))
        except (KeyError, ValueError, TypeError):
            return _err("Pick how you feel from 1 to 5.")
        return _ok() if ok else _err("That morning wasn't found.", 404)

    for path, h in (("/api/bed", bed), ("/api/wake-now", wake_now), ("/api/skip", skip), ("/api/finish", finish),
                    ("/api/dismiss", dismiss), ("/api/checkin", checkin), ("/api/feel", feel)):
        r.add_post(path, h)
    r.add_get("/api/challenge", challenge)

    # --- history -------------------------------------------------------------------------------
    async def history(_):
        mornings = eng().db.mornings(90)
        done = [m for m in mornings if m.get("wakeTs")]
        good = [m for m in done if m.get("goodWake")]
        ups = [m["upInS"] for m in done if m.get("upInS") is not None]
        streak = 0
        for m in done:
            if m.get("relapses", 0) == 0 and m.get("dismissedTs"):
                streak += 1
            else:
                break
        feel_good = [m["feel"] for m in good if m.get("feel")]
        feel_deadline = [m["feel"] for m in done if m.get("feel") and m.get("reason") == "deadline"]
        stats = {
            "mornings": len(done),
            "goodWakePct": round(100 * len(good) / len(done)) if done else None,
            "avgUpS": round(mean(ups)) if ups else None,
            "streak": streak,
            "avgSleepMin": round(mean([m["sleepMin"] for m in done if m.get("sleepMin")]))
            if any(m.get("sleepMin") for m in done) else None,
            "feelSmart": round(mean(feel_good), 1) if feel_good else None,
            "feelDeadline": round(mean(feel_deadline), 1) if feel_deadline else None,
        }
        slim = [{k: v for k, v in m.items() if k != "hypnogram"} for m in mornings]
        return _ok({"mornings": slim, "stats": stats})

    async def morning(request):
        m = eng().db.morning(int(request.match_info["id"]))
        return _ok({"morning": m}) if m else _err("Not found", 404)

    async def science(_):
        from ..science.evidence import registry

        return _ok({"evidence": registry()})

    r.add_get("/api/science", science)
    r.add_get("/api/history", history)
    r.add_get("/api/morning/{id}", morning)

    # --- schedule and settings ------------------------------------------------------------------
    async def schedule(request):
        body = await _json(request)
        days = body.get("days")
        sched = dict(app.config["schedule"])
        if isinstance(days, dict):
            clean = {}
            for d in DAYS:
                v = days.get(d, sched["days"].get(d, {}))
                t = str(v.get("time", "07:00"))
                if len(t) != 5 or t[2] != ":" or not (t[:2] + t[3:]).isdigit():
                    return _err(f"Bad time for {d}: {t}")
                clean[d] = {"on": bool(v.get("on")), "time": t}
            sched["days"] = clean
        if "window_min" in body:
            sched["window_min"] = max(10, min(60, int(body["window_min"])))
        app.config.set("schedule", sched)
        eng().notify_listeners()
        return _ok()

    async def tonight(request):
        body = await _json(request)
        alarm = eng().upcoming_alarm()
        if body.get("clear"):
            app.config.set("tonight", None)
        else:
            t = body.get("time")
            for_date = body.get("for_date") or (alarm.deadline.strftime("%Y-%m-%d") if alarm else None)
            if for_date is None:
                return _err("No upcoming morning to change.")
            app.config.set("tonight", {"for_date": for_date, "time": t, "skip": bool(body.get("skip"))})
        eng().notify_listeners()
        return _ok()

    async def settings(request):
        body = await _json(request)
        patch = {}
        if isinstance(body.get("wake"), dict):
            allowed = {"sunrise", "winddown", "winddown_min", "challenge", "guard_min", "debt_aware",
                       "phone_escalation", "deep_grace_min"}
            w = {k: v for k, v in body["wake"].items() if k in allowed}
            if "challenge" in w and w["challenge"] not in ("tiles", "math", "hold"):
                return _err("Unknown wake check.")
            if "guard_min" in w:
                w["guard_min"] = max(0, min(60, int(w["guard_min"])))
            if "deep_grace_min" in w:
                w["deep_grace_min"] = max(0, min(15, int(w["deep_grace_min"])))
            patch["wake"] = w
        if isinstance(body.get("phone"), dict):
            patch["phone"] = {k: str(v).strip() for k, v in body["phone"].items() if k in ("server", "topic")}
        if isinstance(body.get("routine"), dict):
            patch["routine"] = body["routine"]
        app.config.update(patch)
        if "phone" in patch:
            eng().notifier = Notifier(app.config["phone"].get("server") or "https://ntfy.sh",
                                      app.config["phone"].get("topic", ""), app.session)
        eng().notify_listeners()
        return _ok()

    async def get_settings(_):
        return _ok({"settings": app.config.public()})

    r.add_post("/api/schedule", schedule)
    r.add_post("/api/tonight", tonight)
    r.add_post("/api/settings", settings)
    r.add_get("/api/settings", get_settings)

    # --- tests -----------------------------------------------------------------------------------
    async def test_buzz(_):
        res = await eng().buzzer.buzz(1)
        return web.json_response({"ok": res.ok, "message": "Did you feel it?" if res.ok else res.detail})

    async def test_lights(_):
        if not eng().lights.drivers:
            return _err("No lights added yet.")
        status = await eng().lights.flash()
        bad = [s for s in status if not s["ok"]]
        if bad:
            return web.json_response({"ok": False, "message": f"{bad[0]['name']}: {bad[0]['error']}",
                                      "lights": status})
        return _ok({"message": "Your lights should have blinked on and off.", "lights": status})

    async def test_phone(_):
        n = eng().notifier
        if not n.enabled:
            return _err("Add an ntfy topic first.")
        ok = await n.send("Sloop test", "This is how your backup alarm will reach you.", 4, app.base_url)
        return web.json_response({"ok": ok, "message": "Sent. Check your phone." if ok else n.last_error})

    r.add_post("/api/test/buzz", test_buzz)
    r.add_post("/api/test/lights", test_lights)
    r.add_post("/api/test/phone", test_phone)

    # --- setup ------------------------------------------------------------------------------------
    async def setup_info(_):
        db_path = find_database(app.config["source"].get("path"))
        shortcuts = NoopShortcutBuzzer.available()
        has_shortcut = False
        if shortcuts:
            has_shortcut = await NoopShortcutBuzzer(app.config["haptics"].get("shortcut") or "Sloop Buzz") \
                .shortcut_exists()
        return _ok({
            "platform": platform.system(),
            "demo": app.demo,
            "noopDb": str(db_path) if db_path else None,
            "shortcuts": shortcuts,
            "shortcutName": app.config["haptics"].get("shortcut") or "Sloop Buzz",
            "shortcutExists": has_shortcut,
            "bluetooth": bleak_available(),
            "pairUrl": app.pair_url,
            "baseUrl": app.base_url,
            "pushUrl": app.push_url,
            "pushToken": app.config["secrets"]["push_token"],
            "alexaScenes": [{"id": s, "brightness": b, "kelvin": k, "how": how} for s, b, k, how in ALEXA_SCENES],
            "settings": app.config.public(),
            "source": app.config["source"],
        })

    async def pair_qr(_):
        import segno

        qr = segno.make(app.pair_url, error="m")
        svg = qr.svg_inline(scale=6, dark="#0b1020", light="#ffffff", border=2)
        return web.Response(text=svg, content_type="image/svg+xml")

    async def set_source(request):
        body = await _json(request)
        kind = body.get("kind")
        if kind == "whoop4":
            kind, body["model"] = "whoop_direct", "whoop4"
        if kind not in ("noop_db", "noop_push", "whoop_direct", "hr_broadcast", "demo"):
            return _err("Unknown source.")
        spec = {"kind": kind}
        if kind == "whoop_direct":
            spec["model"] = body.get("model") if body.get("model") in ("whoop4", "whoop5") else "whoop5"
        for k in ("path", "address"):
            if body.get(k):
                spec[k] = str(body[k])
        app.config.set("source", spec)
        haptics = body.get("haptics")
        if haptics == "whoop4_direct":
            haptics = "whoop_direct"
        if haptics in ("noop_shortcut", "whoop_direct", "none", "simulated"):
            h = dict(app.config["haptics"])
            h["kind"] = haptics
            if body.get("shortcut"):
                h["shortcut"] = str(body["shortcut"])
            app.config.set("haptics", h)
        await app.build()
        return _ok({"integrations": eng().integrations(eng().now())})

    async def discover(request):
        body = await _json(request)
        kind = body.get("kind")
        if kind == "hue":
            return _ok({"found": await HueDriver.discover(app.session)})
        if kind == "wiz":
            return _ok({"found": await WizDriver.discover()})
        return _err("Discovery is available for Hue and WiZ.")

    async def hue_pair(request):
        body = await _json(request)
        try:
            return _ok(await HueDriver.pair(app.session, str(body["bridge"])))
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't reach the bridge: {exc}")

    async def hue_list(request):
        body = await _json(request)
        try:
            return _ok(await HueDriver.list_lights(app.session, str(body["bridge"]), str(body["username"])))
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't list Hue lights: {exc}")

    async def ha_list(request):
        body = await _json(request)
        try:
            return _ok({"lights": await HomeAssistantDriver.list_lights(app.session, str(body["url"]),
                                                                         str(body["token"]))})
        except Exception as exc:  # noqa: BLE001
            return _err(f"Couldn't reach Home Assistant: {exc}")

    async def govee_list(request):
        body = await _json(request)
        try:
            return _ok({"devices": await GoveeDriver.list_devices(app.session, str(body["api_key"]))})
        except Exception as exc:  # noqa: BLE001
            return _err(f"Govee said no: {exc}")

    async def light_test(request):
        spec = (await _json(request)).get("spec") or {}
        try:
            driver = build_driver(spec)
        except Exception as exc:  # noqa: BLE001
            return _err(f"That light setup is incomplete: {exc}")
        status = await LightController([driver], app.session).flash()
        s = status[0]
        return web.json_response({"ok": s["ok"], "message": "It blinked? You're set." if s["ok"] else s["error"]})

    async def light_add(request):
        spec = (await _json(request)).get("spec") or {}
        try:
            build_driver(spec)
        except Exception as exc:  # noqa: BLE001
            return _err(f"That light setup is incomplete: {exc}")
        spec["id"] = spec.get("id") or f"l{int(time.time() * 1000)}"
        lights = [s for s in app.config["lights"] if s.get("id") != spec["id"]] + [spec]
        app.config.set("lights", lights)
        await app.build()
        return _ok({"lights": app.config.public()["lights"]})

    async def light_remove(request):
        lid = (await _json(request)).get("id")
        app.config.set("lights", [s for s in app.config["lights"] if s.get("id") != lid])
        await app.build()
        return _ok({"lights": app.config.public()["lights"]})

    async def complete(_):
        app.config.set("onboarded", True)
        eng().notify_listeners()
        return _ok()

    r.add_get("/api/setup", setup_info)
    r.add_get("/api/setup/qr.svg", pair_qr)
    r.add_post("/api/setup/source", set_source)
    r.add_post("/api/setup/discover", discover)
    r.add_post("/api/setup/hue/pair", hue_pair)
    r.add_post("/api/setup/hue/list", hue_list)
    r.add_post("/api/setup/ha/list", ha_list)
    r.add_post("/api/setup/govee/list", govee_list)
    r.add_post("/api/setup/lights/test", light_test)
    r.add_post("/api/setup/lights/add", light_add)
    r.add_post("/api/setup/lights/remove", light_remove)
    r.add_post("/api/setup/complete", complete)

    # --- NOOP push receiver --------------------------------------------------------------------
    def _headers(request: web.Request) -> dict:
        return {k.lower(): v for k, v in request.headers.items()}

    async def push_get(request):
        status, body = app.receiver.capabilities(_headers(request))
        return web.json_response(body, status=status)

    async def push_post(request):
        raw = await request.content.read(5 * 1024 * 1024)
        headers = _headers(request)
        if headers.get("content-encoding", "").lower() == "gzip" and not raw.startswith(b"\x1f\x8b"):
            headers.pop("content-encoding")  # aiohttp already decoded the gzip body for us
        status, body = app.receiver.receive(headers, raw)
        if status == 200:
            eng().notify_listeners()
        return web.json_response(body, status=status)

    r.add_get("/noop/push", push_get)
    r.add_post("/noop/push", push_post)
    return web_app
