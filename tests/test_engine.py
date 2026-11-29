"""The nightly state machine, end to end, on a manual clock."""

import asyncio
from datetime import datetime

from helpers import SilentSource, advance, make_engine

from sloop.actuators.lights import SimulatedLight
from sloop.db import Database
from sloop.engine.orchestrator import Phase
from sloop.science.stager import DEEP

BED = datetime(2026, 11, 30, 22, 30)


def test_full_night_wakes_in_window_and_guard_completes(tmp_path):
    async def go():
        eng, clock, buzzer = make_engine(tmp_path, BED)
        assert (await eng.go_to_bed())["ok"]
        assert eng.phase == Phase.NIGHT and eng.night.backstop_armed
        assert await advance(eng, clock, 10 * 3600, until=lambda: eng.phase == Phase.RISING)
        n = eng.night
        assert n.window_start_ts <= n.wake_ts <= n.deadline_ts
        assert eng.source.night.stage_at(n.wake_ts) != DEEP
        assert len(buzzer.log) == 1
        # Escalation keeps going while nobody answers.
        await advance(eng, clock, 400)
        assert n.level == 4 and len(buzzer.log) >= 5
        assert eng.lights.current.brightness >= 60
        ch = eng.new_challenge()
        wrong = await eng.dismiss(ch["token"], ["nope"])
        assert not wrong["ok"] and eng.phase == Phase.RISING
        ch = wrong["challenge"]
        ok = await eng.dismiss(ch["token"], [t["id"] for t in sorted(ch["tiles"], key=lambda t: t["label"])])
        assert ok["ok"] and eng.phase == Phase.GUARD
        for _ in range(3):
            await asyncio.sleep(0)  # the disarm runs as a background task
        assert eng.buzzer.backstop_ts is None  # strap alarm disarmed once you're up
        assert eng.lights.current.brightness == 100
        for _ in range(400):
            await advance(eng, clock, 5)
            if eng.night.checkin_open_until:
                await eng.checkin()
            if eng.phase == Phase.MORNING:
                break
        assert eng.phase == Phase.MORNING
        m = eng.db.mornings()[0]
        assert m["complete"] and m["relapses"] == 0 and m["checkinsDone"] == 3 and m["sleepMin"] > 300
        assert eng.set_feel(m["id"], 4) and eng.db.mornings()[0]["feel"] == 4
    asyncio.run(go())


def test_deadline_fires_with_no_data_at_all(tmp_path):
    async def go():
        eng, clock, buzzer = make_engine(tmp_path, BED, source=SilentSource())
        await eng.go_to_bed()
        assert await advance(eng, clock, 10 * 3600, step=30, until=lambda: eng.phase == Phase.RISING)
        assert eng.night.wake_reason == "deadline"
        assert eng.night.wake_ts - eng.night.deadline_ts < 60
        assert buzzer.log
    asyncio.run(go())


def test_night_starts_automatically_without_bed_tap(tmp_path):
    async def go():
        eng, clock, _ = make_engine(tmp_path, datetime(2026, 11, 30, 20, 0))
        await advance(eng, clock, 4 * 3600, step=60, until=lambda: eng.phase == Phase.NIGHT)
        assert eng.phase == Phase.NIGHT
    asyncio.run(go())


def test_missed_checkin_restarts_the_alarm(tmp_path):
    async def go():
        eng, clock, buzzer = make_engine(tmp_path, BED)
        await eng.go_to_bed()
        await advance(eng, clock, 10 * 3600, until=lambda: eng.phase == Phase.RISING)
        ch = eng.new_challenge()
        await eng.dismiss(ch["token"], [t["id"] for t in sorted(ch["tiles"], key=lambda t: t["label"])])
        before = len(buzzer.log)
        assert await advance(eng, clock, 1200, until=lambda: eng.phase == Phase.RISING)
        assert eng.night.relapses == 1 and len(buzzer.log) > before
        assert any(e["kind"] == "relapse" for e in eng.events)
    asyncio.run(go())


def test_wake_now_skips_alarm_but_keeps_guard(tmp_path):
    async def go():
        eng, clock, buzzer = make_engine(tmp_path, BED)
        await eng.go_to_bed()
        await advance(eng, clock, 7 * 3600, step=30)
        assert (await eng.wake_now())["ok"]
        assert eng.phase == Phase.GUARD and eng.night.wake_reason == "manual"
    asyncio.run(go())


def test_skip_cancels_and_does_not_restart(tmp_path):
    async def go():
        eng, clock, _ = make_engine(tmp_path, BED)
        await eng.go_to_bed()
        assert (await eng.cancel_night())["ok"]
        await advance(eng, clock, 9 * 3600, step=60)
        assert eng.phase != Phase.RISING
        assert eng.config["tonight"]["skip"]
    asyncio.run(go())


class BrokenLight(SimulatedLight):
    async def apply(self, state, transition_s):
        raise RuntimeError("bulb unplugged")


def test_broken_light_never_blocks_the_wake(tmp_path):
    async def go():
        eng, clock, buzzer = make_engine(tmp_path, BED, lights=[BrokenLight("Lamp")])
        await eng.go_to_bed()
        assert await advance(eng, clock, 10 * 3600, until=lambda: eng.phase == Phase.RISING)
        await advance(eng, clock, 30)
        assert buzzer.log
        assert eng.lights.drivers[0].last_error == "bulb unplugged"
    asyncio.run(go())


def test_sunrise_only_brightens_through_the_window(tmp_path):
    async def go():
        light = SimulatedLight()
        eng, clock, _ = make_engine(tmp_path, BED, lights=[light], source=SilentSource())
        await eng.go_to_bed()
        await advance(eng, clock, 10 * 3600, step=30, until=lambda: eng.phase == Phase.RISING)
        lit = [s.brightness for s in light.history if s.on]
        assert lit and lit == sorted(lit)
        assert lit[0] < 5
    asyncio.run(go())


def test_restart_mid_night_resumes(tmp_path):
    async def go():
        db = Database(tmp_path / "s.db")
        eng, clock, _ = make_engine(tmp_path, BED, db=db, source=SilentSource())
        await eng.go_to_bed()
        await advance(eng, clock, 3600, step=60)
        eng2, clock2, _ = make_engine(tmp_path, datetime.fromtimestamp(clock.now()), db=db, source=SilentSource())
        assert eng2.phase == Phase.NIGHT and eng2.night.deadline_ts == eng.night.deadline_ts
        assert await advance(eng2, clock2, 10 * 3600, step=60, until=lambda: eng2.phase == Phase.RISING)
    asyncio.run(go())


def test_snapshot_is_serializable(tmp_path):
    import json

    async def go():
        eng, clock, _ = make_engine(tmp_path, BED)
        json.dumps(eng.snapshot())
        await eng.go_to_bed()
        await advance(eng, clock, 3600)
        snap = eng.snapshot()
        json.dumps(snap)
        assert snap["night"]["hypnogram"] and snap["plan"]["cycles"] >= 4
    asyncio.run(go())


def test_one_off_alarm_does_not_double_wake_with_regular_schedule(tmp_path):
    """A 6:45 one-off on a day whose regular alarm is 7:00 must wake you once, not twice."""
    async def go():
        eng, clock, buzzer = make_engine(tmp_path, BED, deadline="07:00", guard=0)
        eng.config.set("tonight", {"for_date": "2026-12-01", "time": "06:45"})
        await eng.go_to_bed()
        assert eng.night.deadline_ts == datetime(2026, 12, 1, 6, 45).timestamp()
        assert await advance(eng, clock, 10 * 3600, until=lambda: eng.phase == Phase.RISING)
        ch = eng.new_challenge()
        await eng.dismiss(ch["token"], [t["id"] for t in sorted(ch["tiles"], key=lambda t: t["label"])])
        await advance(eng, clock, 60)
        assert eng.phase == Phase.MORNING
        await eng.finish_now()
        wakes = sum(1 for e in eng.events if e["kind"] == "wake")
        await advance(eng, clock, 3 * 3600, step=30)
        assert sum(1 for e in eng.events if e["kind"] == "wake") == wakes == 1
        nxt = eng.upcoming_alarm()
        assert nxt.deadline.date() == datetime(2026, 12, 2).date()
    asyncio.run(go())
