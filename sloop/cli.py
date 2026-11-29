"""Command line: ``sloop`` (start), ``sloop demo``, ``sloop doctor``, ``sloop pair``, ``sloop install-service``."""

from __future__ import annotations

import argparse
import asyncio
import logging
import os
import platform
import shutil
import signal
import subprocess
import sys
import tempfile
import time
import webbrowser
from pathlib import Path

from aiohttp import web

from . import __version__
from .app import App
from .config import home_dir

BANNER = r"""
   ⛵  Sloop {version}
   Wake up on the right side of your sleep.
"""


async def _serve(app: App, host: str, open_browser: bool, path: str = "/") -> None:
    from .web.server import build_web

    await app.start()
    runner = web.AppRunner(build_web(app), access_log=None)
    await runner.setup()
    site = web.TCPSite(runner, host, app.port)
    await site.start()
    local = f"http://localhost:{app.port}{path}"
    print(BANNER.format(version=__version__))
    print(f"   On this computer:  {local}")
    if host in ("0.0.0.0", "::"):
        print(f"   On your phone:     scan the QR code in Settings, or run `sloop pair`")
    if app.demo:
        print("   Demo mode: a simulated night with simulated lights and strap. Nothing real is touched.")
    print("   Press Ctrl+C to stop.\n")
    if open_browser:
        try:
            webbrowser.open(local)
        except Exception:  # noqa: BLE001
            pass
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover - Windows
            pass
    await stop.wait()
    print("\n   Stopping Sloop. Sleep well.")
    await runner.cleanup()
    await app.stop()


def cmd_start(args: argparse.Namespace) -> None:
    app = App(home=Path(args.home) if args.home else None, port=args.port)
    asyncio.run(_serve(app, args.host, not args.no_browser))


def cmd_demo(args: argparse.Namespace) -> None:
    home = Path(tempfile.mkdtemp(prefix="sloop-demo-"))
    app = App(home=home, port=args.port, demo=True, demo_start=args.start)
    asyncio.run(_serve(app, args.host, not args.no_browser))


def cmd_pair(args: argparse.Namespace) -> None:
    import segno

    app = App(home=Path(args.home) if args.home else None, port=args.port)
    print("\nScan this with your phone's camera (same Wi-Fi as this computer):\n")
    segno.make(app.pair_url, error="m").terminal(compact=True)
    print(f"\n{app.pair_url}\n")
    print("Then use Share > Add to Home Screen so Sloop opens like an app.\n")


def cmd_doctor(args: argparse.Namespace) -> None:
    async def run() -> int:
        app = App(home=Path(args.home) if args.home else None, port=args.port)
        await app.start()
        assert app.engine is not None
        link = getattr(app.engine.source, "link", None)
        if link is not None:
            print("   Looking for your strap over Bluetooth (up to 45 seconds)...")
            for _ in range(45):
                if link.connected and getattr(link, "bonded", True):
                    break
                await asyncio.sleep(1)
        else:
            await asyncio.sleep(3)
        now = app.engine.now()
        integ = app.engine.integrations(now)
        problems = 0

        def line(ok: bool, title: str, detail: str) -> None:
            nonlocal problems
            problems += 0 if ok else 1
            print(f"  {'✅' if ok else '⚠️ '} {title}\n      {detail}")

        print(BANNER.format(version=__version__))
        s = integ["source"]
        age = f" Latest data {s['ageS'] // 60} min old." if s.get("ageS") is not None else ""
        line(s["ok"], f"Sleep data: {s['label']}", s["detail"] + age)
        b = integ["buzzer"]
        if b.get("kind") == "noop_shortcut":
            buzzer = app.engine.buzzer
            exists = await buzzer.shortcut_exists()  # type: ignore[attr-defined]
            line(exists, "Strap buzz: NOOP Buzz Strap shortcut",
                 "Found." if exists else f'Create a shortcut named "{buzzer.shortcut_name}" '  # type: ignore[attr-defined]
                 "containing NOOP's Buzz Strap action.")
        else:
            line(b["ok"], f"Strap buzz: {b['title']}", b["detail"])
        if not integ["lights"]:
            line(False, "Lights", "No lights added. Sloop can still wake you with the strap and phone.")
        for l in integ["lights"]:
            line(l["ok"], f"Light: {l['name']}", "Ready." if l["ok"] else (l["error"] or ""))
        p = integ["phone"]
        line(p["ok"], "Phone backup alarm", p["detail"])
        alarm = app.engine.upcoming_alarm()
        line(alarm is not None, "Next alarm",
             alarm.deadline.strftime("%A %-I:%M %p") + f", window {alarm.window_min} min" if alarm else "None set.")
        await app.stop()
        print("\n  All good. Sleep well.\n" if problems == 0 else f"\n  {problems} thing(s) to look at.\n")
        return 0 if problems == 0 else 1

    sys.exit(asyncio.run(run()))


LAUNCHD = """<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>Label</key><string>com.sloop.bedside</string>
  <key>ProgramArguments</key>
  <array><string>{exe}</string><string>-m</string><string>sloop</string><string>start</string><string>--no-browser</string></array>
  <key>RunAtLoad</key><true/>
  <key>KeepAlive</key><true/>
  <key>StandardOutPath</key><string>{log}</string>
  <key>StandardErrorPath</key><string>{log}</string>
</dict>
</plist>
"""

SYSTEMD = """[Unit]
Description=Sloop smart wake
After=network-online.target bluetooth.target

[Service]
ExecStart={exe} -m sloop start --no-browser
Restart=always
RestartSec=5

[Install]
WantedBy=default.target
"""


def cmd_install_service(_args: argparse.Namespace) -> None:
    exe = sys.executable
    home_dir().mkdir(parents=True, exist_ok=True)
    if platform.system() == "Darwin":
        path = Path.home() / "Library/LaunchAgents/com.sloop.bedside.plist"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(LAUNCHD.format(exe=exe, log=home_dir() / "sloop.log"))
        subprocess.run(["launchctl", "unload", str(path)], capture_output=True)
        subprocess.run(["launchctl", "load", str(path)], check=False)
        print(f"Installed {path}. Sloop now starts when you log in.")
        print("Tip: keep the Mac from sleeping overnight (System Settings > Battery > Options, or `caffeinate`).")
    elif shutil.which("systemctl"):
        path = Path.home() / ".config/systemd/user/sloop.service"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(SYSTEMD.format(exe=exe))
        subprocess.run(["systemctl", "--user", "daemon-reload"], check=False)
        subprocess.run(["systemctl", "--user", "enable", "--now", "sloop.service"], check=False)
        print(f"Installed {path} and started it. Run `loginctl enable-linger {os.environ.get('USER', '')}` "
              "so it keeps running when you log out.")
    else:
        print("Automatic install supports macOS (launchd) and Linux (systemd). Run `sloop start` from your own "
              "startup script instead.")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(prog="sloop", description="Smart wake for WHOOP + NOOP, with your lights.")
    parser.add_argument("--version", action="version", version=f"sloop {__version__}")
    sub = parser.add_subparsers(dest="cmd")

    def common(p: argparse.ArgumentParser, port: int = 7878) -> None:
        p.add_argument("--port", type=int, default=int(os.environ.get("SLOOP_PORT", port)))
        p.add_argument("--home", default=None, help="Settings folder (default ~/.sloop)")

    p = sub.add_parser("start", help="Run Sloop (default)")
    common(p)
    p.add_argument("--host", default="0.0.0.0", help="Interface to listen on (0.0.0.0 lets your phone connect)")
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_start)

    p = sub.add_parser("demo", help="Try a simulated night, fast-forwarded")
    p.add_argument("--port", type=int, default=7879)
    p.add_argument("--start", default="22:24", help="Simulated clock time to start at, HH:MM (default 22:24)")
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--no-browser", action="store_true")
    p.set_defaults(func=cmd_demo)

    p = sub.add_parser("doctor", help="Check every integration")
    common(p)
    p.set_defaults(func=cmd_doctor)

    p = sub.add_parser("pair", help="Show the QR code that pairs your phone")
    common(p)
    p.set_defaults(func=cmd_pair)

    p = sub.add_parser("install-service", help="Start Sloop automatically at login")
    p.set_defaults(func=cmd_install_service)

    args = parser.parse_args(argv)
    logging.basicConfig(level=os.environ.get("SLOOP_LOG", "INFO"),
                        format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("aiohttp.access").setLevel(logging.WARNING)
    if not getattr(args, "cmd", None):
        args = parser.parse_args(["start", *(argv or sys.argv[1:])])
    args.func(args)


if __name__ == "__main__":  # pragma: no cover
    main()
