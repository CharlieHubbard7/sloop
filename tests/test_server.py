"""HTTP API: pairing security, core actions, validation, and the NOOP push endpoint over real HTTP."""

import asyncio
import gzip
import json
import uuid

from aiohttp.test_utils import TestClient, TestServer

from sloop.app import App
from sloop.web.server import build_web


async def client_for(tmp_path, demo=True):
    app = App(home=tmp_path, port=0, demo=demo)
    await app.start()
    client = TestClient(TestServer(build_web(app)))
    await client.start_server()
    return app, client


def run(coro):
    asyncio.run(coro)


def test_local_access_and_state(tmp_path):
    async def go():
        app, c = await client_for(tmp_path)
        r = await c.get("/api/state")
        st = await r.json()
        assert r.status == 200 and st["demo"] and st["alarm"]["deadline"]
        r = await c.get("/")
        assert "Sloop" in await r.text()
        await c.close()
        await app.stop()
    run(go())


def test_remote_devices_must_pair(tmp_path):
    async def go():
        app, c = await client_for(tmp_path)
        key = app.config["secrets"]["ui_key"]
        hdr = {"X-Forwarded-For": "x"}
        # Pretend to be a LAN device by patching the remote check.
        import sloop.web.server as srv
        srv.LOCAL.clear()
        try:
            r = await c.get("/api/state", headers=hdr)
            assert r.status == 401
            r = await c.get("/", headers=hdr)
            assert "Pair this phone" in await r.text()
            r = await c.get("/pair?key=wrong", allow_redirects=False)
            assert r.status == 200 and "Pair this phone" in await r.text()
            r = await c.get(f"/pair?key={key}", allow_redirects=False)
            assert r.status == 302 and "sloop_key" in r.cookies
            r = await c.get("/api/state", headers={"X-Sloop-Key": key})
            assert r.status == 200
            r = await c.get("/static/css/sloop.css")
            assert r.status == 200
        finally:
            srv.LOCAL.update({"127.0.0.1", "::1", "localhost"})
        await c.close()
        await app.stop()
    run(go())


def test_actions_and_validation(tmp_path):
    async def go():
        app, c = await client_for(tmp_path)
        r = await c.post("/api/schedule", json={"days": {"mon": {"on": True, "time": "25:99x"}}})
        assert r.status == 400
        r = await c.post("/api/schedule", json={"window_min": 45})
        assert (await r.json())["ok"] and app.config["schedule"]["window_min"] == 45
        r = await c.post("/api/settings", json={"wake": {"challenge": "math", "guard_min": 999, "evil": 1}})
        assert (await r.json())["ok"]
        assert app.config["wake"]["challenge"] == "math" and app.config["wake"]["guard_min"] == 60
        assert "evil" not in app.config["wake"]
        r = await c.get("/api/challenge")
        ch = await r.json()
        assert ch["kind"] == "math" and "answer" not in ch
        r = await c.post("/api/bed", json={})
        assert (await r.json())["ok"]
        r = await c.get("/api/history")
        assert (await r.json())["stats"]["mornings"] == 0
        r = await c.get("/api/settings")
        assert "secrets" not in (await r.json())["settings"]
        r = await c.get("/api/setup/qr.svg")
        assert r.status == 200 and "<svg" in await r.text()
        await c.close()
        await app.stop()
    run(go())


def test_push_endpoint_over_http(tmp_path):
    async def go():
        app, c = await client_for(tmp_path, demo=False)
        tok = app.config["secrets"]["push_token"]
        h = {"Authorization": f"Bearer {tok}", "NOOP-Push-Accept-Version": "1.0"}
        r = await c.get("/noop/push", headers=h)
        assert r.status == 200 and (await r.json())["type"] == "capabilities"
        header = {"type": "batch", "protocolVersion": "1.0", "batchId": str(uuid.uuid4()), "sourceId": str(uuid.uuid4()),
                  "deviceId": "d", "stream": "hrSample", "delivery": "append", "recordCount": 1, "startCursor": None,
                  "endCursor": {"rowId": 1, "keySha256": "a" * 64}}
        body = (json.dumps(header) + "\n" + json.dumps({"type": "record", "key": {"ts": 1}, "data": {"bpm": 60}}) + "\n").encode()
        r = await c.post("/noop/push", data=gzip.compress(body),
                         headers={**h, "Content-Encoding": "gzip", "Content-Type": "application/x-ndjson; charset=utf-8"})
        ack = await r.json()
        assert r.status == 200 and ack["status"] == "accepted", ack
        r = await c.get("/noop/push", headers={"Authorization": "Bearer nope"})
        assert r.status == 403
        await c.close()
        await app.stop()
    run(go())


def test_science_endpoint_matches_registry(tmp_path):
    async def go():
        from sloop.science.evidence import EVIDENCE

        app, c = await client_for(tmp_path)
        r = await c.get("/api/science")
        data = await r.json()
        assert r.status == 200 and data["ok"]
        assert [e["id"] for e in data["evidence"]] == [e.id for e in EVIDENCE]
        assert all(ref["url"].startswith("https://") for e in data["evidence"] for ref in e["refs"])
        snooze = next(e for e in data["evidence"] if e["id"] == "snooze")
        assert snooze["grade"] == "Mixed"  # the honest grade, not an overstated one
        await c.close()
        await app.stop()
    run(go())


def test_frontend_modules_are_served(tmp_path):
    async def go():
        app, c = await client_for(tmp_path)
        for path in ["/static/js/main.js", "/static/js/core.js", "/static/js/components.js",
                     "/static/js/screens/tonight.js", "/static/fonts/newsreader.woff2", "/static/fonts/inter.woff2"]:
            r = await c.get(path)
            assert r.status == 200, path
        await c.close()
        await app.stop()
    run(go())
