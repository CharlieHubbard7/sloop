"""The nightly state machine.

    idle ─▶ winddown ─▶ night ─▶ window ─▶ rising ─▶ guard ─▶ morning ─▶ idle
                          ▲                    ▲         │
                          └─ restart resumes ──┘◀────────┘ relapse (missed check-in or fell back asleep)

Design rules, in priority order:

1. **The deadline always fires.** Smart logic only ever moves the wake earlier. When the strap
   supports it, its firmware alarm is armed at the deadline as an independent backstop, and the
   phone escalation is independent of the strap.
2. **No snooze, by your choice.** The evidence on snoozing is mixed (Ogawa 2022 vs Sundelin 2023, see
   ``science/evidence.py``); Sloop omits it because the goal is never drifting back to sleep. The gentle
   start and staged buzz already surface you from light rather than deep sleep. The alarm ends only when
   you pass the wake check.
3. **Make sure you stay up.** After the check, a guard period keeps the lights bright and checks in
   a few times. Missing a check-in, or the strap seeing you drift back to sleep, restarts the wake.
4. **Never get stuck.** Every external action (lights, strap, phone) is isolated, so one failing
   integration cannot stop the others or the clock.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta
from enum import Enum
from typing import Any, Callable, Optional

from ..actuators.haptics import Buzzer
from ..actuators.lights.base import LightController, LightState
from ..actuators.notify import Notifier
from ..config import Config
from ..db import Database
from ..science.cycles import BedtimePlan, SleepProfile, build_profile, plan_bedtime, predicted_cycle_ends
from ..science.decision import REASON_TEXT, WakePolicy
from ..science.signals import EpochBuilder
from ..science.stager import DEEP, LIGHT, REM, STATES, WAKE, OnlineStager
from ..sources.base import SignalSource
from . import curves
from .challenge import ChallengeBook
from .clock import Clock, SimClock
from .schedule import Alarm, next_alarm

log = logging.getLogger(__name__)

TICK_S = 5.0
# Rising ladder: (seconds after the wake starts, strap strength, phone priority or 0)
LADDER = [(0, 1, 3), (90, 2, 0), (180, 3, 5), (300, 3, 5)]
REPEAT_AFTER_S = 300
REPEAT_EVERY_S = 60
CHECKIN_GRACE_S = 120
GOOD_REASONS = {"stirring", "light", "rem_end", "cycle_end"}


class Phase(str, Enum):
    IDLE = "idle"
    WINDDOWN = "winddown"
    NIGHT = "night"
    WINDOW = "window"
    RISING = "rising"
    GUARD = "guard"
    MORNING = "morning"


DEMO_SPEED = {Phase.IDLE: 1, Phase.WINDDOWN: 1, Phase.NIGHT: 480, Phase.WINDOW: 24, Phase.RISING: 1,
              Phase.GUARD: 8, Phase.MORNING: 1}


@dataclass
class NightState:
    deadline_ts: int
    window_start_ts: int
    window_min: int
    started_ts: int
    bed_ts: Optional[int] = None
    wake_ts: Optional[int] = None
    wake_reason: Optional[str] = None
    wake_stage: Optional[str] = None
    wake_probs: Optional[dict] = None
    wake_data_age_s: Optional[int] = None
    rise_started_ts: Optional[int] = None
    level: int = 0
    repeats: int = 0
    dismissed_ts: Optional[int] = None
    relapses: int = 0
    checkins: list = field(default_factory=list)  # due timestamps
    checkins_done: int = 0
    checkin_open_until: Optional[int] = None
    backstop_armed: bool = False
    morning_id: Optional[int] = None
    effective_start_ts: Optional[int] = None


class Engine:
    def __init__(self, config: Config, db: Database, clock: Clock, source: SignalSource, buzzer: Buzzer,
                 lights: LightController, notifier: Notifier, demo: bool = False,
                 base_url: Callable[[], str] = lambda: "http://localhost:7878"):
        self.config, self.db, self.clock = config, db, clock
        self.source, self.buzzer, self.lights, self.notifier = source, buzzer, lights, notifier
        self.demo = demo
        self.base_url = base_url
        self.phase = Phase.IDLE
        self.night: Optional[NightState] = None
        self.challenges = ChallengeBook()
        self.events: list[dict] = []
        self.listeners: set[asyncio.Queue] = set()
        self._profile: Optional[SleepProfile] = None
        self._profile_at = 0.0
        self._reset_night_models()
        self._task: Optional[asyncio.Task] = None
        self._lock = asyncio.Lock()
        self._restore()

    # ------------------------------------------------------------------------------------------
    # lifecycle
    # ------------------------------------------------------------------------------------------
    def _reset_night_models(self) -> None:
        self.builder = EpochBuilder()
        self.stager = OnlineStager()
        self.policy: Optional[WakePolicy] = None
        self._seen: dict[str, dict[int, int]] = {"hr": {}, "rr": {}, "g": {}}
        self._fetched_until: Optional[int] = None
        self._fetch_no = 0
        self._evaluated = 0
        self._rise_from: Optional[LightState] = None
        self.last_decision: Optional[dict] = None

    def _restore(self) -> None:
        saved = self.db.get_kv("engine.state")
        if not saved or self.demo:
            return
        try:
            self.phase = Phase(saved["phase"])
            self.night = NightState(**saved["night"]) if saved.get("night") else None
        except (KeyError, TypeError, ValueError):
            self.phase, self.night = Phase.IDLE, None
        if self.night and self.phase != Phase.IDLE and self.now() > self.night.deadline_ts + 3 * 3600:
            self.phase, self.night = Phase.IDLE, None
        if self.night and self.phase in (Phase.NIGHT, Phase.WINDOW):
            self._prepare_policy()

    def _persist(self) -> None:
        if self.demo:
            return
        self.db.set_kv("engine.state", {"phase": self.phase.value,
                                        "night": asdict(self.night) if self.night else None})

    async def start(self) -> None:
        await self.source.start()
        self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task:
            self._task.cancel()
            try:
                await self._task
            except (asyncio.CancelledError, Exception):  # noqa: BLE001
                pass
        await self.source.stop()

    async def _run(self) -> None:
        while True:
            try:
                await self.tick()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - the loop must survive anything
                log.exception("Engine tick failed")
            await self.clock.sleep(TICK_S)

    # ------------------------------------------------------------------------------------------
    # helpers
    # ------------------------------------------------------------------------------------------
    def now(self) -> int:
        return int(self.clock.now())

    def _dt(self, ts: float) -> datetime:
        return datetime.fromtimestamp(ts)

    def emit(self, kind: str, text: str, **extra: Any) -> None:
        ev = {"ts": self.now(), "kind": kind, "text": text, **extra}
        self.events = (self.events + [ev])[-60:]
        log.info("%s: %s", kind, text)
        self.notify_listeners()

    def notify_listeners(self) -> None:
        for q in list(self.listeners):
            if q.qsize() < 3:
                q.put_nowait(True)

    def _set_phase(self, phase: Phase) -> None:
        if phase == self.phase:
            return
        self.phase = phase
        if self.demo and isinstance(self.clock, SimClock):
            self.clock.set_speed(DEMO_SPEED[phase])
        self._persist()
        self.notify_listeners()

    def profile(self) -> SleepProfile:
        if self._profile is None or time.monotonic() - self._profile_at > 3600:
            now = self.now()
            nights = self.source.nights(now)
            rhr, hrv = self.source.baselines(now)
            self._profile = build_profile(nights, now, rhr, hrv)
            self._profile_at = time.monotonic()
        return self._profile

    def upcoming_alarm(self) -> Optional[Alarm]:
        if self.night and self.phase in (Phase.NIGHT, Phase.WINDOW, Phase.RISING, Phase.GUARD):
            return Alarm(self._dt(self.night.deadline_ts), self.night.window_min)
        return self.next_alarm(self.now())

    def next_alarm(self, now: int) -> Optional[Alarm]:
        """The next scheduled deadline, skipping any morning you have already been woken on.

        Without this, a one-off 6:45 wake followed by a regular 7:00 weekday alarm would wake you twice.
        """
        done = self.db.get_kv("engine.wokenDays", [])
        at = self._dt(now)
        for _ in range(4):
            alarm = next_alarm(self.config["schedule"], self.config.get("tonight"), at)
            if alarm is None or alarm.deadline.strftime("%Y-%m-%d") not in done:
                return alarm
            at = alarm.deadline
        return None

    def _mark_woken(self, ts: int) -> None:
        day = self._dt(ts).strftime("%Y-%m-%d")
        days = [d for d in self.db.get_kv("engine.wokenDays", []) if d != day][-6:] + [day]
        self.db.set_kv("engine.wokenDays", days)

    def plan(self, alarm: Optional[Alarm] = None) -> Optional[BedtimePlan]:
        alarm = alarm or self.upcoming_alarm()
        if alarm is None:
            return None
        return plan_bedtime(alarm.deadline, alarm.window_min, self.profile(),
                            int(self.config["wake"].get("winddown_min", 45)))

    async def _safe(self, coro, what: str):
        try:
            return await asyncio.wait_for(coro, timeout=40)
        except Exception as exc:  # noqa: BLE001
            log.warning("%s failed: %s", what, exc)
            return None

    def _fire(self, coro, what: str) -> None:
        """Run an action in the background so a slow device never delays the clock."""
        task = asyncio.create_task(self._safe(coro, what))
        task.add_done_callback(lambda t: None)

    async def _lights(self, state: LightState, transition_s: float = TICK_S, force: bool = False) -> None:
        if self.lights.drivers:
            self._fire(self.lights.set(state, transition_s, force), "lights")
        else:
            self.lights.current = state

    def _buzz(self, strength: int) -> None:
        async def run():
            res = await self.buzzer.buzz(strength)
            if res and not res.ok:
                self.emit("warning", f"Strap buzz failed: {res.detail}")
        self._fire(run(), "buzz")
        self.emit("buzz", f"Strap buzz, strength {strength}", strength=strength)

    def _phone(self, title: str, message: str, priority: int, path: str = "/#rise") -> None:
        if self.notifier.enabled and self.config["wake"].get("phone_escalation", True):
            self._fire(self.notifier.send(title, message, priority, self.base_url() + path, "sunrise"), "phone")

    # ------------------------------------------------------------------------------------------
    # the tick
    # ------------------------------------------------------------------------------------------
    async def tick(self) -> None:
        async with self._lock:
            await self._tick()
        self.notify_listeners()

    async def _tick(self) -> None:
        now = self.now()
        wake = self.config["wake"]

        if self.phase in (Phase.IDLE, Phase.WINDDOWN, Phase.MORNING):
            if self.phase == Phase.MORNING and self.night and now - (self.night.wake_ts or now) > 3 * 3600:
                self._set_phase(Phase.IDLE)
            alarm = self.next_alarm(now)
            if alarm is None:
                if self.phase == Phase.WINDDOWN:
                    self._set_phase(Phase.IDLE)
                return
            plan = self.plan(alarm)
            assert plan is not None
            ws = alarm.window_start.timestamp()
            night_at = min(plan.bedtime.timestamp(), ws - 5 * 3600)
            if self.demo:
                night_at = ws - 3600  # in the demo, the night starts when you tap "I'm going to bed"
            if now >= night_at and self.phase != Phase.MORNING:
                await self._start_night(alarm, bed_ts=None)
                return
            if (self.phase in (Phase.IDLE, Phase.WINDDOWN) and wake.get("winddown") and self.lights.drivers
                    and plan.wind_down_at.timestamp() <= now < plan.bedtime.timestamp()):
                if self.phase != Phase.WINDDOWN:
                    self._set_phase(Phase.WINDDOWN)
                    self.emit("winddown", "Wind-down started. Lights are going warm and dim.")
                span = (plan.bedtime - plan.wind_down_at).total_seconds()
                await self._lights(curves.winddown((now - plan.wind_down_at.timestamp()) / span), 30)
            elif self.phase == Phase.WINDDOWN:
                self._set_phase(Phase.IDLE)
            return

        assert self.night is not None
        n = self.night
        if self.phase in (Phase.NIGHT, Phase.WINDOW, Phase.GUARD):
            await self._collect(now)

        if self.phase == Phase.NIGHT:
            if n.bed_ts is None and self.lights.current and self.lights.current.on and \
                    now - n.started_ts > 45 * 60:
                await self._lights(LightState.off(), 60, force=True)
            if self.policy and now >= self.policy.effective_start_ts:
                self._set_phase(Phase.WINDOW)
                self.emit("window", "Wake window open. Watching for a light moment.")
            else:
                return

        if self.phase == Phase.WINDOW:
            assert self.policy is not None
            if wake.get("sunrise") and self.lights.drivers:
                start = self.policy.effective_start_ts
                await self._lights(curves.dawn((now - start) / max(60, n.deadline_ts - start)), 20)
            decision = self._evaluate(now)
            if decision and decision.fire:
                await self._begin_rise(decision.reason)
            return

        if self.phase == Phase.RISING:
            await self._rising(now)
            return

        if self.phase == Phase.GUARD:
            await self._guard(now)

    # ------------------------------------------------------------------------------------------
    # night
    # ------------------------------------------------------------------------------------------
    async def _start_night(self, alarm: Alarm, bed_ts: Optional[int]) -> None:
        now = self.now()
        self._reset_night_models()
        self.night = NightState(deadline_ts=int(alarm.deadline.timestamp()),
                                window_start_ts=int(alarm.window_start.timestamp()), window_min=alarm.window_min,
                                started_ts=now, bed_ts=bed_ts)
        if hasattr(self.source, "begin_night"):
            self.source.begin_night(bed_ts or now)  # type: ignore[attr-defined]
        self._prepare_policy()
        self._set_phase(Phase.NIGHT)
        when = alarm.deadline.strftime("%-I:%M %p")
        self.emit("night", f"Night started. Sloop will have you up by {when}.")
        backstop_ts = (self.policy.hard_deadline_ts if self.policy else self.night.deadline_ts) + 120
        armed = await self._safe(self.buzzer.arm_backstop(backstop_ts), "strap backstop")
        self.night.backstop_armed = bool(armed)
        if armed:
            self.emit("backstop", "Strap alarm armed at your deadline as a backup.")
        self._persist()

    def _prepare_policy(self) -> None:
        assert self.night is not None
        p = self.profile()
        self.stager.resting_hr_hint = p.resting_hr
        self.stager.rmssd_hint = p.rmssd
        self.policy = WakePolicy(self.night.window_start_ts, self.night.deadline_ts, debt_min=p.debt_min,
                                 debt_aware=bool(self.config["wake"].get("debt_aware", True)),
                                 deep_grace_s=60 * int(self.config["wake"].get("deep_grace_min", 10)))
        self.night.effective_start_ts = self.policy.effective_start_ts

    async def _collect(self, now: int) -> None:
        assert self.night is not None
        floor = self.night.started_ts - 600
        if self._fetched_until is None:
            since = floor
        else:
            # Re-read a trailing span: some sources (NOOP) deliver samples minutes after they happen.
            late = int(getattr(self.source, "late_data_s", 900))
            since = max(floor, min(self._fetched_until, (self.builder.latest_ts or self._fetched_until)) - late)
        batch = await self._safe(self.source.fetch(since, now), "fetch")
        self._fetched_until = now
        self._fetch_no += 1
        if not batch:
            return
        hr = [s for s in batch.hr if self._first("hr", s.ts)]
        rr_ts = {s.ts for s in batch.rr if self._first("rr", s.ts)}
        rr = [s for s in batch.rr if s.ts in rr_ts]
        grav = [s for s in batch.gravity if self._first("g", s.ts)]
        self.builder.add(hr, rr, grav)
        for epoch in self.builder.epochs():
            self.stager.update(epoch)
        if self.stager.onset_ts and self.policy and not self.policy.cycle_ends:
            self.policy.cycle_ends = predicted_cycle_ends(self.stager.onset_ts, self.profile().cycle_min,
                                                          self.night.deadline_ts)
        cutoff = now - 3600
        for k in self._seen:
            if len(self._seen[k]) > 8000:
                self._seen[k] = {t: v for t, v in self._seen[k].items() if t >= cutoff}

    def _first(self, kind: str, ts: int) -> bool:
        seen = self._seen[kind]
        if ts in seen:
            return seen[ts] == self._batch_marker
        seen[ts] = self._batch_marker
        return True

    @property
    def _batch_marker(self) -> int:
        return self._fetch_no

    def data_age(self, now: int) -> Optional[int]:
        return None if not self.builder.latest_ts else max(0, now - self.builder.latest_ts)

    def _evaluate(self, now: int):
        assert self.policy is not None
        hist = self.stager.history
        new = hist[self._evaluated:]
        self._evaluated = len(hist)
        age = self.data_age(now)
        decision = None
        for est in new:
            decision = self.policy.evaluate(now, est, now - (est.ts + 60))
            if decision.fire:
                break
        if not new:
            # No new minute yet: re-read the latest state (the policy never double-counts it).
            decision = self.policy.evaluate(now, hist[-1] if hist else None, age)
        if decision:
            self.last_decision = decision.to_json()
        return decision

    # ------------------------------------------------------------------------------------------
    # morning
    # ------------------------------------------------------------------------------------------
    async def _begin_rise(self, reason: str) -> None:
        assert self.night is not None
        n, now = self.night, self.now()
        last = self.stager.history[-1] if self.stager.history else None
        n.wake_ts = now
        n.wake_reason = reason
        n.wake_stage = last.stage if last else None
        n.wake_probs = {k: round(v, 3) for k, v in last.probs.items()} if last else None
        n.wake_data_age_s = self.data_age(now)
        n.rise_started_ts = now
        n.level = 0
        n.repeats = 0
        self._rise_from = self.lights.current
        self._set_phase(Phase.RISING)
        self.emit("wake", REASON_TEXT.get(reason, "Time to get up."), reason=reason)
        n.morning_id = self.db.add_morning(self._dt(now).strftime("%Y-%m-%d"), self._morning_record())
        self._mark_woken(n.deadline_ts)
        await self._rising(now)

    async def _rising(self, now: int) -> None:
        n = self.night
        assert n is not None and n.rise_started_ts is not None
        t = now - n.rise_started_ts
        while n.level < len(LADDER) and t >= LADDER[n.level][0]:
            _, strength, prio = LADDER[n.level]
            n.level += 1
            self._buzz(strength)
            if prio:
                text = "Good morning. Open Sloop to start your day." if n.level == 1 else \
                    "Still in bed? Open Sloop and pass the wake check."
                self._phone("Good morning" if n.level == 1 else "Time to get up", text, prio)
            self._persist()
        if t >= REPEAT_AFTER_S:
            due = REPEAT_AFTER_S + (n.repeats + 1) * REPEAT_EVERY_S
            if t >= due:
                n.repeats += 1
                self._buzz(3)
                if n.repeats % 2 == 0:
                    self._phone("Time to get up", "Your alarm is still going.", 5)
        if self.lights.drivers:
            if t >= REPEAT_AFTER_S:
                await self._lights(curves.alarm_pulse(t), 2)
            else:
                await self._lights(curves.rise(t, self._rise_from), TICK_S)

    def new_challenge(self) -> dict:
        kind = self.config["wake"].get("challenge", "tiles")
        return self.challenges.issue(kind).public()

    async def dismiss(self, token: str, answer) -> dict:
        async with self._lock:
            if self.phase != Phase.RISING:
                return {"ok": True, "message": "Already up.", "phase": self.phase.value}
            ok, msg = self.challenges.check(token, answer)
            if not ok:
                return {"ok": False, "message": msg, "challenge": self.new_challenge()}
            await self._enter_guard()
            return {"ok": True, "message": msg}

    async def _enter_guard(self) -> None:
        n = self.night
        assert n is not None
        now = self.now()
        if n.dismissed_ts is None:
            n.dismissed_ts = now
        if hasattr(self.source, "wake_person"):
            self.source.wake_person(now)  # type: ignore[attr-defined]
        g = int(self.config["wake"].get("guard_min", 20)) * 60
        n.checkins = [now + int(g * f) for f in (0.25, 0.55, 0.85)] if g >= 300 else []
        n.checkin_open_until = None
        self._set_phase(Phase.GUARD)
        self._fire(self.buzzer.disarm_backstop(), "disarm backstop")
        n.backstop_armed = False
        await self._lights(curves.GUARD, 3, force=True)
        mins = g // 60
        self.emit("guard", f"Nice. Lights stay bright for {mins} minutes and Sloop will check in on you.")
        self._update_morning()
        self._persist()

    async def _guard(self, now: int) -> None:
        n = self.night
        assert n is not None and n.dismissed_ts is not None
        g = int(self.config["wake"].get("guard_min", 20)) * 60
        await self._lights(curves.GUARD, 3)
        if self.demo and isinstance(self.clock, SimClock):
            self.clock.set_speed(1 if n.checkin_open_until else DEMO_SPEED[Phase.GUARD])
        if n.checkin_open_until is not None and now > n.checkin_open_until:
            await self._relapse("You missed a check-in, so the alarm is back on.")
            return
        if n.checkins and now >= n.checkins[0] and n.checkin_open_until is None:
            n.checkins.pop(0)
            n.checkin_open_until = now + CHECKIN_GRACE_S
            self._buzz(1)
            self._phone("Still up?", "Tap to confirm you're awake.", 4, "/#guard")
            self.emit("checkin", "Check-in: tap \"I'm up\" within two minutes.")
            self._persist()
        if self._fell_back_asleep(now):
            await self._relapse("Your strap says you drifted back to sleep, so the alarm is back on.")
            return
        if now >= n.dismissed_ts + g and n.checkin_open_until is None:
            await self._finish_morning()

    def _fell_back_asleep(self, now: int) -> bool:
        n = self.night
        assert n is not None
        age = self.data_age(now)
        if age is None or age > 180:
            return False
        recent = [e for e in self.stager.history if e.ts >= (n.dismissed_ts or now) + 120 and e.has_signal]
        if len(recent) < 4:
            return False
        last = recent[-4:]
        return all(e.probs[WAKE] < 0.15 and not e.stirring for e in last)

    async def checkin(self) -> dict:
        async with self._lock:
            if self.phase != Phase.GUARD or not self.night:
                return {"ok": True}
            if self.night.checkin_open_until is not None:
                self.night.checkin_open_until = None
                self.night.checkins_done += 1
                self.emit("checkin_ok", "Checked in. Keep going.")
                self._persist()
            return {"ok": True}

    async def _relapse(self, text: str) -> None:
        n = self.night
        assert n is not None
        n.relapses += 1
        n.checkin_open_until = None
        n.rise_started_ts = self.now() - LADDER[1][0]
        self._rise_from = curves.GUARD
        n.level = 1
        n.repeats = 0
        self._set_phase(Phase.RISING)
        self.emit("relapse", text)
        self._update_morning()
        await self._rising(self.now())

    async def _finish_morning(self) -> None:
        n = self.night
        assert n is not None
        self._set_phase(Phase.MORNING)
        self.emit("morning", "Guard complete. Have a great day.")
        self._update_morning(complete=True)
        for action in self.config.get("routine", {}).get("morning", []):
            self._fire(self._run_routine(action), "morning routine")
        tonight = self.config.get("tonight")
        if tonight and tonight.get("for_date", "") <= self._dt(self.now()).strftime("%Y-%m-%d"):
            self.config.set("tonight", None)
        self._persist()

    async def _run_routine(self, action: dict) -> None:
        from ..actuators.routines import run_action
        await run_action(action, self.lights.session)

    def _morning_record(self, complete: bool = False) -> dict:
        n = self.night
        assert n is not None
        hist = [e for e in self.stager.history if e.has_signal]
        onset = self.stager.onset_ts
        wake = n.wake_ts or self.now()
        asleep = [e for e in hist if onset and onset <= e.ts < wake]
        mins = {s: 0 for s in STATES}
        for e in asleep:
            mins[e.stage] += 1
        sleep_min = sum(v for k, v in mins.items() if k != WAKE)
        cycle = self.profile().cycle_min
        return {
            "deadline": n.deadline_ts, "windowStart": n.window_start_ts, "windowMin": n.window_min,
            "bedTs": n.bed_ts, "onsetTs": onset, "wakeTs": n.wake_ts, "reason": n.wake_reason,
            "reasonText": REASON_TEXT.get(n.wake_reason or "", ""), "goodWake": n.wake_reason in GOOD_REASONS,
            "minutesEarly": round((n.deadline_ts - wake) / 60) if n.wake_ts else 0,
            "stageAtWake": n.wake_stage, "probsAtWake": n.wake_probs, "dataAgeS": n.wake_data_age_s,
            "sleepMin": sleep_min if asleep else None, "stageMin": mins if asleep else None,
            "cycles": round(sleep_min / cycle, 1) if asleep else None,
            "dismissedTs": n.dismissed_ts,
            "upInS": (n.dismissed_ts - n.wake_ts) if n.dismissed_ts and n.wake_ts else None,
            "level": n.level, "relapses": n.relapses, "checkinsDone": n.checkins_done,
            "complete": complete, "hypnogram": self.hypnogram(),
        }

    def _update_morning(self, complete: bool = False) -> None:
        n = self.night
        if not n or n.morning_id is None:
            return
        old = self.db.morning(n.morning_id) or {}
        rec = self._morning_record(complete)
        if "feel" in old:
            rec["feel"] = old["feel"]
        self.db.update_morning(n.morning_id, rec)

    # ------------------------------------------------------------------------------------------
    # user actions
    # ------------------------------------------------------------------------------------------
    async def go_to_bed(self) -> dict:
        async with self._lock:
            now = self.now()
            if self.phase in (Phase.RISING, Phase.GUARD):
                return {"ok": False, "message": "It's morning! Finish waking up first."}
            alarm = self.next_alarm(now)
            if alarm is None:
                return {"ok": False, "message": "No alarm is set. Set a wake time first."}
            if self.phase in (Phase.NIGHT, Phase.WINDOW) and self.night:
                self.night.bed_ts = now
            else:
                await self._start_night(alarm, bed_ts=now)
            await self._lights(LightState.off(), 60, force=True)
            hours = (alarm.deadline.timestamp() - now) / 3600
            self.emit("bed", f"Sleep well. {hours:.1f} hours until your deadline.")
            self._persist()
            return {"ok": True}

    async def wake_now(self) -> dict:
        """You woke up on your own: skip the alarm and go straight to the stay-awake guard."""
        async with self._lock:
            if self.phase not in (Phase.NIGHT, Phase.WINDOW) or not self.night:
                return {"ok": False, "message": "Nothing to wake up from."}
            n, now = self.night, self.now()
            last = self.stager.history[-1] if self.stager.history else None
            n.wake_ts, n.wake_reason = now, "manual"
            n.wake_stage = last.stage if last else None
            n.wake_probs = {k: round(v, 3) for k, v in last.probs.items()} if last else None
            n.morning_id = self.db.add_morning(self._dt(now).strftime("%Y-%m-%d"), self._morning_record())
            self._mark_woken(n.deadline_ts)
            self.emit("wake", REASON_TEXT["manual"], reason="manual")
            await self._enter_guard()
            return {"ok": True}

    async def cancel_night(self) -> dict:
        """Called when the user skips the coming alarm."""
        async with self._lock:
            if self.phase in (Phase.RISING, Phase.GUARD):
                return {"ok": False, "message": "Pass the wake check to stop the alarm."}
            alarm = self.upcoming_alarm()
            if alarm:
                self.config.set("tonight", {"for_date": alarm.deadline.strftime("%Y-%m-%d"), "skip": True})
            if self.night:
                self._fire(self.buzzer.disarm_backstop(), "disarm backstop")
            self.night = None
            self._reset_night_models()
            self._set_phase(Phase.IDLE)
            self._persist()
            return {"ok": True}

    async def finish_now(self) -> dict:
        """End the morning view early."""
        async with self._lock:
            if self.phase == Phase.MORNING:
                self._set_phase(Phase.IDLE)
            return {"ok": True}

    def set_feel(self, morning_id: int, feel: int) -> bool:
        rec = self.db.morning(morning_id)
        if not rec:
            return False
        rec["feel"] = max(1, min(5, int(feel)))
        rec.pop("id", None)
        rec.pop("day", None)
        self.db.update_morning(morning_id, rec)
        self.notify_listeners()
        return True

    # ------------------------------------------------------------------------------------------
    # read model for the UI
    # ------------------------------------------------------------------------------------------
    def hypnogram(self) -> list[list]:
        """Compressed stage runs: [[start_ts, end_ts, stage], ...] for the last 14 hours."""
        out: list[list] = []
        cutoff = self.now() - 14 * 3600
        for e in self.stager.history:
            if e.ts < cutoff:
                continue
            st = e.stage if e.has_signal else "none"
            if out and out[-1][2] == st and out[-1][1] == e.ts:
                out[-1][1] = e.ts + 60
            else:
                out.append([e.ts, e.ts + 60, st])
        return out

    def snapshot(self) -> dict:
        now = self.now()
        alarm = self.upcoming_alarm()
        plan = self.plan(alarm) if alarm else None
        prof = self.profile()
        n = self.night
        night: Optional[dict] = None
        if n and self.phase not in (Phase.IDLE, Phase.WINDDOWN):
            last = self.stager.history[-1] if self.stager.history else None
            g = int(self.config["wake"].get("guard_min", 20)) * 60
            night = {
                **asdict(n),
                "onsetTs": self.stager.onset_ts,
                "estimate": last.to_json() if last else None,
                "dataAgeS": self.data_age(now),
                "decision": self.last_decision,
                "hypnogram": self.hypnogram(),
                "guardEndsTs": (n.dismissed_ts + g) if n.dismissed_ts else None,
                "nextCheckinTs": n.checkins[0] if n.checkins else None,
                "cycleEnds": self.policy.cycle_ends if self.policy else [],
                "hardDeadlineTs": self.policy.hard_deadline_ts if self.policy else n.deadline_ts,
                "graceMin": int(self.config["wake"].get("deep_grace_min", 10)),
            }
        morning = None
        if self.phase == Phase.MORNING and n and n.morning_id:
            morning = self.db.morning(n.morning_id)
        return {
            "now": now, "phase": self.phase.value, "demo": self.demo,
            "speed": getattr(self.clock, "speed", 1.0),
            "onboarded": bool(self.config.get("onboarded")),
            "alarm": alarm.to_json() if alarm else None,
            "tonight": self.config.get("tonight"),
            "plan": plan.to_json() if plan else None,
            "profile": prof.to_json(),
            "night": night,
            "morning": morning,
            "lights": self.lights.current.to_json() if self.lights.current else None,
            "events": self.events[-12:],
            "integrations": self.integrations(now),
            "challengeKind": self.config["wake"].get("challenge", "tiles"),
            "graceMin": int(self.config["wake"].get("deep_grace_min", 10)),
        }

    def integrations(self, now: int) -> dict:
        return {
            "source": {"kind": self.source.name, "label": self.source.label,
                       **self.source.status(now).to_json(now)},
            "buzzer": {"kind": self.buzzer.name, **self.buzzer.status()},
            "lights": self.lights.status(),
            "phone": self.notifier.status(),
        }
