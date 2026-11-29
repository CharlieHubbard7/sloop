// In-browser Sloop for the static demo (Vercel, claude.ai). No server needed.
//
// It replays a night recorded by Sloop's real Python sleep stager (data/tape.json) on an
// accelerated clock, and runs a line-for-line port of the wake policy
// (sloop/science/decision.py) live over it. The night is scripted so that you are in deep
// sleep when the wake window opens, so you can watch Sloop hold off until it passes.

const DEMO_SPEED = { idle: 1, winddown: 1, night: 480, window: 24, rising: 1, guard: 8, morning: 1 };
const LADDER = [[0, 1], [90, 2], [180, 3], [300, 3]];
const STATES = ["wake", "light", "deep", "rem"];
const REASON = {
  stirring: "You were already stirring, the easiest moment to surface.",
  light: "You were in light sleep, so you should wake up clear-headed.",
  rem_end: "You were finishing a REM phase late in your window.",
  cycle_end: "Your sleep cycle was predicted to end here.",
  deadline: "Your wake window closed, so Sloop woke you at your wake time.",
  grace_end: "You were still in deep sleep at your wake time, so Sloop gave you a few extra minutes first.",
  manual: "You started the morning yourself.",
};
const GOOD = new Set(["stirring", "light", "rem_end", "cycle_end"]);

let TAPE, SCIENCE, SAMPLES;
const listeners = new Set();
const pad = (n) => String(n).padStart(2, "0");
const iso = (ts) => { const d = new Date(ts * 1000); return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:00`; };
const dayKey = (ts) => iso(ts).slice(0, 10);

// ------------------------------------------------------------------ clock
const clock = {
  base: 0, real: 0, speed: 1,
  now() { return this.base + ((performance.now() - this.real) / 1000) * this.speed; },
  set(speed) { this.base = this.now(); this.real = performance.now(); this.speed = speed; },
};

// ------------------------------------------------------------------ state
const E = {
  phase: "idle", night: null, events: [], mornings: [], nextId: 100,
  schedule: { window_min: 30, days: Object.fromEntries(["mon", "tue", "wed", "thu", "fri", "sat", "sun"].map((d) => [d, { on: true, time: "06:45" }])) },
  tonight: null,
  wake: { sunrise: true, winddown: true, winddown_min: 45, challenge: "tiles", guard_min: 20, debt_aware: true, deep_grace_min: 10 },
  phone: { server: "https://ntfy.sh", topic: "" }, routine: { morning: [] },
  challenges: new Map(), lights: { on: true, brightness: 28, kelvin: 2450 },
};
const profile = { needMin: 458, cycleMin: 90, debtMin: 46, nightsUsed: 14, personalized: true, latencyMin: 15, restingHr: 54, rmssd: 48 };

function emit(kind, text) { E.events = [...E.events, { ts: Math.floor(clock.now()), kind, text }].slice(-40); }
function setPhase(p) { if (E.phase !== p) { E.phase = p; clock.set(DEMO_SPEED[p]); } }

function nextAlarm(now) {
  const d = new Date(now * 1000);
  for (let off = 0; off < 9; off++) {
    const c = new Date(d.getFullYear(), d.getMonth(), d.getDate() + off);
    const key = `${c.getFullYear()}-${pad(c.getMonth() + 1)}-${pad(c.getDate())}`;
    if (E.woken && E.woken.includes(key)) continue;
    let time = null;
    if (E.tonight && E.tonight.for_date === key) { if (E.tonight.skip) continue; time = E.tonight.time; }
    const dow = ["sun", "mon", "tue", "wed", "thu", "fri", "sat"][c.getDay()];
    if (!time) { if (!E.schedule.days[dow].on) continue; time = E.schedule.days[dow].time; }
    const [h, m] = time.split(":").map(Number);
    const dl = new Date(c.getFullYear(), c.getMonth(), c.getDate(), h, m) / 1000;
    if (dl > now) return { deadline: dl, windowMin: E.schedule.window_min, oneOff: !!(E.tonight && E.tonight.for_date === key) };
  }
  return null;
}

function planFor(alarm) {
  const target = profile.needMin + Math.min(profile.debtMin * 0.25, 45);
  let k = Math.max(4, Math.round(target / profile.cycleMin));
  if (k * profile.cycleMin < target - 35) k++;
  const aim = alarm.deadline - (alarm.windowMin / 3) * 60;
  const bed = Math.floor((aim - (k * profile.cycleMin + profile.latencyMin) * 60) / 60) * 60;
  return { bedtime: iso(bed), windDownAt: iso(bed - E.wake.winddown_min * 60), cycles: k, sleepMin: k * profile.cycleMin,
    aimWake: iso(aim), deadline: iso(alarm.deadline), note: `Based on your last ${profile.nightsUsed} nights and your 90-minute cycles.` };
}

// ------------------------------------------------------------------ the tape (real stager output)
function tapeEstimates(upTo) {
  const n = E.night;
  return TAPE.minutes.map((m) => ({ ts: E.tapeBase + m.t, probs: Object.fromEntries(STATES.map((s, i) => [s, m.p[i]])), stage: m.s,
    stirring: !!m.x, hasSignal: true }))
    .filter((e) => e.ts >= n.bed_ts && e.ts + 60 <= upTo && (!E.awakeFrom || e.ts < E.awakeFrom));
}
function postWake(upTo) {
  if (!E.awakeFrom) return [];
  const out = [];
  for (let t = E.awakeFrom - (E.awakeFrom % 60); t + 60 <= upTo; t += 60) out.push({ ts: t, probs: { wake: 0.95, light: 0.05, deep: 0, rem: 0 }, stage: "wake", stirring: true, hasSignal: true });
  return out;
}

// ------------------------------------------------------------------ policy (port of decision.py)
function makePolicy(ws, dl, debt, graceS) {
  return { ws, dl, eff: profile.debtMin >= 60 && E.wake.debt_aware ? dl - (dl - ws) / 2 : ws, hard: dl + graceS, grace: graceS, run: 0, lastCounted: null };
}
function evaluate(P, now, est, age) {
  const fresh = est && age != null && age <= 240;
  if (now >= P.dl) {
    if (now >= P.hard) { const r = P.grace && now > P.dl ? "grace_end" : "deadline"; return { fire: true, reason: r, detail: REASON[r] }; }
    if (fresh && est.probs.deep >= 0.5) {
      const left = Math.max(1, Math.round((P.hard - now) / 60));
      return { fire: false, reason: "hold", detail: `You're in deep sleep. Sloop is giving you up to ${left} more minute${left === 1 ? "" : "s"} so you don't wake up groggy.` };
    }
    if (fresh && est.stirring) return { fire: true, reason: "stirring", detail: REASON.stirring };
    if (fresh && P.grace && now > P.dl) return { fire: true, reason: "light", detail: "You came up out of deep sleep, so now is the moment." };
    return { fire: true, reason: "deadline", detail: REASON.deadline };
  }
  if (now < P.eff) { P.run = 0; return { fire: false, reason: "hold", detail: "Window not open yet." }; }
  if (fresh) {
    const p = est.probs;
    if (est.stirring) return { fire: true, reason: "stirring", detail: REASON.stirring };
    if (p.deep < 0.2 && p.light + p.wake >= 0.55) {
      if (est.ts !== P.lastCounted) { P.lastCounted = est.ts; P.run++; }
      if (P.run >= 2) return { fire: true, reason: "light", detail: REASON.light };
      return { fire: false, reason: "hold", detail: "Light sleep detected, confirming." };
    }
    P.run = 0;
    const elapsed = (now - P.eff) / Math.max(1, P.dl - P.eff);
    if (elapsed >= 0.6 && p.deep < 0.1 && p.rem + p.light + p.wake >= 0.85) return { fire: true, reason: "rem_end", detail: REASON.rem_end };
    if (p.deep >= 0.5) return { fire: false, reason: "hold", detail: "You're in deep sleep. Sloop won't wake you until it passes." };
    return { fire: false, reason: "hold", detail: "Watching for a lighter moment." };
  }
  return { fire: false, reason: "hold", detail: "No live data right now, so Sloop is following your cycle timing." };
}

// ------------------------------------------------------------------ engine
function runs(ests) {
  const out = [];
  for (const e of ests) {
    const last = out[out.length - 1];
    if (last && last[2] === e.stage && last[1] === e.ts) last[1] = e.ts + 60;
    else out.push([e.ts, e.ts + 60, e.stage]);
  }
  return out;
}

function startNight(alarm, bedTs) {
  const n = { deadline_ts: alarm.deadline, window_start_ts: alarm.deadline - alarm.windowMin * 60, window_min: alarm.windowMin,
    started_ts: bedTs, bed_ts: bedTs, wake_ts: null, wake_reason: null, rise_started_ts: null, level: 0, repeats: 0,
    dismissed_ts: null, relapses: 0, checkins: [], checkins_done: 0, checkin_open_until: null, morning_id: null };
  E.night = n;
  E.policy = makePolicy(n.window_start_ts, n.deadline_ts, profile.debtMin, E.wake.deep_grace_min * 60);
  n.effective_start_ts = E.policy.eff;
  E.evaluated = 0; E.awakeFrom = null; E.decision = null;
  // Anchor the recorded night to the demo's clock so the scripted 6:15 deep sleep lands on 6:15.
  const d = new Date(bedTs * 1000);
  const anchor = new Date(d.getFullYear(), d.getMonth(), d.getDate(), TAPE.start[0], TAPE.start[1]) / 1000;
  E.tapeBase = anchor > bedTs + 6 * 3600 ? anchor - 86400 : anchor;
  setPhase("night");
  emit("night", `Night started. Up by ${hm(alarm.deadline)}.`);
}
const hm = (ts) => { const d = new Date(ts * 1000); return `${d.getHours() % 12 || 12}:${pad(d.getMinutes())} ${d.getHours() >= 12 ? "PM" : "AM"}`; };

function allEsts(now) { return [...tapeEstimates(now), ...postWake(now)]; }

function morningRecord(complete = false) {
  const n = E.night, wake = n.wake_ts || clock.now();
  const ests = allEsts(wake + 60);
  const onset = E.tapeBase + TAPE.onset;
  const asleep = ests.filter((e) => e.ts >= onset && e.ts < wake);
  const mins = { wake: 0, light: 0, deep: 0, rem: 0 };
  asleep.forEach((e) => mins[e.stage]++);
  const sleepMin = mins.light + mins.deep + mins.rem;
  return { id: n.morning_id, day: dayKey(wake), deadline: n.deadline_ts, windowStart: n.window_start_ts, windowMin: n.window_min,
    bedTs: n.bed_ts, onsetTs: onset, wakeTs: n.wake_ts, reason: n.wake_reason, reasonText: REASON[n.wake_reason] || "",
    goodWake: GOOD.has(n.wake_reason), minutesEarly: n.wake_ts ? Math.round((n.deadline_ts - n.wake_ts) / 60) : 0,
    sleepMin, stageMin: mins, cycles: Math.round((sleepMin / profile.cycleMin) * 10) / 10, dismissedTs: n.dismissed_ts,
    upInS: n.dismissed_ts && n.wake_ts ? n.dismissed_ts - n.wake_ts : null, level: n.level, relapses: n.relapses,
    checkinsDone: n.checkins_done, complete, hypnogram: runs(ests.filter((e) => e.ts >= n.bed_ts)), feel: (E.mornings.find((m) => m.id === n.morning_id) || {}).feel };
}
function saveMorning(complete = false) {
  const rec = morningRecord(complete);
  E.mornings = [rec, ...E.mornings.filter((m) => m.id !== rec.id)];
}

function beginRise(reason) {
  const n = E.night, now = Math.floor(clock.now());
  const last = allEsts(now).pop();
  Object.assign(n, { wake_ts: now, wake_reason: reason, wake_stage: last && last.stage, rise_started_ts: now, level: 0, repeats: 0, morning_id: E.nextId++ });
  E.woken = [...(E.woken || []), dayKey(n.deadline_ts)];
  setPhase("rising");
  emit("wake", REASON[reason]);
  saveMorning();
}

function enterGuard() {
  const n = E.night, now = Math.floor(clock.now());
  n.dismissed_ts = n.dismissed_ts || now;
  E.awakeFrom = now;
  const g = E.wake.guard_min * 60;
  n.checkins = g >= 300 ? [0.25, 0.55, 0.85].map((f) => now + Math.floor(g * f)) : [];
  n.checkin_open_until = null;
  setPhase("guard");
  E.lights = { on: true, brightness: 100, kelvin: 5500 };
  emit("guard", "Lights stay bright while you get going.");
  saveMorning();
}

function tick() {
  const now = clock.now();
  const n = E.night;
  if (E.phase === "idle" || E.phase === "winddown" || E.phase === "morning") return;
  if (E.phase === "night" && now >= E.policy.eff) { setPhase("window"); emit("window", "Wake window open."); }
  if (E.phase === "window") {
    const ests = tapeEstimates(now);
    const fresh = ests.slice(E.evaluated);
    E.evaluated = ests.length;
    let d = null;
    for (const e of fresh) { d = evaluate(E.policy, now, e, now - (e.ts + 60)); if (d.fire) break; }
    if (!fresh.length) { const last = ests[ests.length - 1]; d = evaluate(E.policy, now, last, last ? now - (last.ts + 60) : null); }
    if (d) E.decision = d;
    const p = Math.min(1, (now - E.policy.eff) / Math.max(60, n.deadline_ts - E.policy.eff));
    E.lights = { on: true, brightness: 1 + 39 * p ** 2.2, kelvin: Math.round(2000 + 1200 * p) };
    if (d && d.fire) beginRise(d.reason);
    return;
  }
  if (E.phase === "rising") {
    const t = now - n.rise_started_ts;
    while (n.level < LADDER.length && t >= LADDER[n.level][0]) { n.level++; emit("buzz", `Strap buzz, strength ${LADDER[n.level - 1][1]}`); }
    E.lights = { on: true, brightness: Math.min(100, 40 + (60 * t) / 180), kelvin: 5000 };
    return;
  }
  if (E.phase === "guard") {
    clock.speed !== (n.checkin_open_until ? 1 : 8) && clock.set(n.checkin_open_until ? 1 : 8);
    if (n.checkin_open_until && now > n.checkin_open_until) {
      n.relapses++; n.checkin_open_until = null; n.rise_started_ts = Math.floor(now) - 90; n.level = 1;
      setPhase("rising"); emit("relapse", "You missed a check-in, so the alarm is back on."); saveMorning(); return;
    }
    if (n.checkins.length && now >= n.checkins[0] && !n.checkin_open_until) { n.checkins.shift(); n.checkin_open_until = Math.floor(now) + 120; emit("checkin", "Check-in"); }
    if (now >= n.dismissed_ts + E.wake.guard_min * 60 && !n.checkin_open_until) {
      setPhase("morning"); emit("morning", "Guard complete. Have a great day."); saveMorning(true);
    }
  }
}

// ------------------------------------------------------------------ snapshot (same shape as the server's)
function snapshot() {
  const now = clock.now(), n = E.night;
  const alarm = n && ["night", "window", "rising", "guard"].includes(E.phase)
    ? { deadline: n.deadline_ts, windowMin: n.window_min, oneOff: false } : nextAlarm(now);
  let night = null;
  if (n && !["idle", "winddown"].includes(E.phase)) {
    const ests = allEsts(now);
    const last = ests[ests.length - 1] || null;
    const onset = E.tapeBase + TAPE.onset;
    night = { ...n, onsetTs: now >= onset + 600 ? onset : null,
      estimate: last ? { ts: last.ts, stage: last.stage, probs: last.probs, stirring: last.stirring, hasSignal: true } : null,
      dataAgeS: last ? Math.max(0, Math.round(now - (last.ts + 60))) : null, decision: E.decision, hypnogram: runs(ests),
      guardEndsTs: n.dismissed_ts ? n.dismissed_ts + E.wake.guard_min * 60 : null, nextCheckinTs: n.checkins[0] || null,
      hardDeadlineTs: E.policy.hard, graceMin: E.wake.deep_grace_min, cycleEnds: [] };
  }
  return {
    now, phase: E.phase, demo: true, speed: clock.speed, onboarded: true,
    alarm: alarm ? { deadline: iso(alarm.deadline), windowStart: iso(alarm.deadline - alarm.windowMin * 60), windowMin: alarm.windowMin, oneOff: alarm.oneOff } : null,
    tonight: E.tonight, plan: alarm ? planFor(alarm) : null, profile, night,
    morning: E.phase === "morning" && n ? E.mornings.find((m) => m.id === n.morning_id) || null : null,
    lights: E.lights, events: E.events.slice(-12), graceMin: E.wake.deep_grace_min, challengeKind: E.wake.challenge,
    integrations: {
      source: { kind: "demo", label: "Demo night", ok: true, title: "Demo night", detail: "A night recorded by Sloop's stager, replayed.", ageS: 0 },
      buzzer: { kind: "simulated", ok: true, title: "Simulated strap", detail: "Demo: buzzes are simulated." },
      lights: [{ kind: "simulated", name: "Bedroom (demo)", ok: true, state: E.lights }],
      phone: { ok: false, title: "Phone backup alarm", detail: "Off" },
    },
  };
}

// ------------------------------------------------------------------ challenge
function issueChallenge() {
  const token = Math.random().toString(36).slice(2);
  const kind = E.wake.challenge;
  let pub, answer;
  if (kind === "math") { const a = 12 + Math.floor(Math.random() * 38), b = 12 + Math.floor(Math.random() * 38); pub = { question: `${a} + ${b}` }; answer = a + b; }
  else if (kind === "hold") { pub = { holdMs: 3000 }; answer = null; }
  else {
    const cells = [...Array(9).keys()].sort(() => Math.random() - 0.5).slice(0, 4);
    const nums = [...Array(9).keys()].map((x) => x + 1).sort(() => Math.random() - 0.5).slice(0, 4);
    const tiles = cells.map((c, i) => ({ id: `t${i}`, cell: c, label: nums[i] }));
    pub = { tiles, instruction: "Tap the numbers from smallest to largest" };
    answer = [...tiles].sort((x, y) => x.label - y.label).map((t) => t.id);
  }
  E.challenges.set(token, { kind, answer, issued: performance.now() });
  return { token, kind, ...pub };
}

// ------------------------------------------------------------------ API
const ok = (x = {}) => ({ ok: true, ...x });
const notInDemo = (what) => ({ ok: false, message: `${what} works when Sloop runs on your own computer. This is the demo.` });

async function api(path, body) {
  const now = Math.floor(clock.now());
  const r = await (async () => {
    if (path === "/api/state") return snapshot();
    if (path === "/api/science") return ok({ evidence: SCIENCE });
    if (path === "/api/bed") {
      if (["rising", "guard"].includes(E.phase)) return { ok: false, message: "It's morning! Finish waking up first." };
      const a = nextAlarm(now);
      if (!a) return { ok: false, message: "No alarm is set." };
      if (E.phase === "night" || E.phase === "window") { E.night.bed_ts = now; return ok(); }
      startNight(a, now); E.lights = { on: false, brightness: 0, kelvin: 2200 }; return ok();
    }
    if (path === "/api/wake-now") {
      if (!["night", "window"].includes(E.phase)) return { ok: false, message: "Nothing to wake up from." };
      Object.assign(E.night, { wake_ts: now, wake_reason: "manual", morning_id: E.nextId++ });
      E.woken = [...(E.woken || []), dayKey(E.night.deadline_ts)]; saveMorning(); enterGuard(); return ok();
    }
    if (path === "/api/skip") {
      if (["rising", "guard"].includes(E.phase)) return { ok: false, message: "Pass the wake check to stop the alarm." };
      const a = E.night ? { deadline: E.night.deadline_ts } : nextAlarm(now);
      if (a) E.tonight = { for_date: dayKey(a.deadline), skip: true };
      E.night = null; setPhase("idle"); return ok();
    }
    if (path === "/api/finish") { if (E.phase === "morning") setPhase("idle"); return ok(); }
    if (path === "/api/challenge") return issueChallenge();
    if (path === "/api/dismiss") {
      if (E.phase !== "rising") return ok({ message: "Already up." });
      const c = E.challenges.get(body.token);
      let good = false;
      if (c) good = c.kind === "math" ? +String(body.answer).trim() === c.answer : c.kind === "hold" ? performance.now() - c.issued > 2500 : JSON.stringify(body.answer) === JSON.stringify(c.answer);
      if (!good) return { ok: false, message: c ? "Not quite. Try again." : "That check expired. Here is a fresh one.", challenge: issueChallenge() };
      E.challenges.delete(body.token); enterGuard(); return ok({ message: "You're up." });
    }
    if (path === "/api/checkin") { if (E.night && E.night.checkin_open_until) { E.night.checkin_open_until = null; E.night.checkins_done++; } return ok(); }
    if (path === "/api/feel") { const m = E.mornings.find((x) => x.id === body.id); if (m) m.feel = body.feel; return ok(); }
    if (path === "/api/history") {
      const done = E.mornings.filter((m) => m.wakeTs);
      const good = done.filter((m) => m.goodWake), ups = done.filter((m) => m.upInS != null).map((m) => m.upInS);
      const avg = (a) => (a.length ? a.reduce((x, y) => x + y, 0) / a.length : null);
      let streak = 0; for (const m of done) { if (!m.relapses && m.dismissedTs) streak++; else break; }
      const fs = good.filter((m) => m.feel).map((m) => m.feel), fd = done.filter((m) => m.feel && m.reason === "deadline").map((m) => m.feel);
      return ok({ mornings: done.map(({ hypnogram, ...m }) => m), stats: { mornings: done.length,
        goodWakePct: done.length ? Math.round((100 * good.length) / done.length) : null, avgUpS: ups.length ? Math.round(avg(ups)) : null,
        streak, avgSleepMin: Math.round(avg(done.map((m) => m.sleepMin).filter(Boolean))),
        feelSmart: fs.length ? Math.round(avg(fs) * 10) / 10 : null, feelDeadline: fd.length ? Math.round(avg(fd) * 10) / 10 : null } });
    }
    if (path.startsWith("/api/morning/")) { const m = E.mornings.find((x) => x.id === +path.split("/").pop()); return m ? ok({ morning: m }) : { ok: false }; }
    if (path === "/api/schedule") {
      if (body.days) E.schedule.days = body.days;
      if (body.window_min) E.schedule.window_min = Math.max(10, Math.min(60, +body.window_min));
      return ok();
    }
    if (path === "/api/tonight") { E.tonight = body.clear ? null : { for_date: body.for_date, time: body.time, skip: !!body.skip }; return ok(); }
    if (path === "/api/settings" && body) { Object.assign(E.wake, body.wake || {}); if (body.phone) Object.assign(E.phone, body.phone); if (body.routine) E.routine = body.routine; return ok(); }
    if (path === "/api/settings" || path === "/api/setup") {
      return ok({ settings: { schedule: E.schedule, wake: E.wake, phone: E.phone, routine: E.routine, lights: [{ id: "demo", kind: "simulated", name: "Bedroom (demo)" }] },
        source: { kind: "demo" }, platform: "Demo", demo: true, noopDb: null, shortcuts: false, shortcutName: "Sloop Buzz", shortcutExists: false,
        bluetooth: false, pairUrl: location.href, baseUrl: location.href, pushUrl: "http://your-hub:7878/noop/push", pushToken: "demo-token",
        alexaScenes: [["off", "Turn the bedroom lights off"], ["winddown", "Bedroom lights 25%, warm white"], ["dawn-1", "Bedroom lights 5%, warm white"],
          ["dawn-2", "Bedroom lights 20%, warm white"], ["dawn-3", "Bedroom lights 45%, soft white"], ["dawn-4", "Bedroom lights 75%, white"],
          ["day", "Bedroom lights 100%, daylight"]].map(([id, how]) => ({ id, how })) });
    }
    if (path === "/api/test/buzz") return ok({ message: "Demo: your strap would buzz now." });
    if (path === "/api/test/lights") return ok({ message: "Demo: your lights would blink now." });
    if (path.startsWith("/api/test/") || path.startsWith("/api/setup/")) return notInDemo("Connecting real devices");
    return { ok: false, message: "Not available in the demo." };
  })();
  tick();
  queueMicrotask(() => listeners.forEach((fn) => fn(snapshot())));
  return JSON.parse(JSON.stringify(r));
}

export async function install() {
  const get = (p) => fetch(new URL(`../data/${p}`, import.meta.url)).then((r) => r.json());
  [TAPE, SCIENCE, SAMPLES] = await Promise.all([get("tape.json"), get("science.json"), get("samples.json")]);
  const t = new Date();
  clock.base = new Date(t.getFullYear(), t.getMonth(), t.getDate(), 22, 24) / 1000;
  clock.real = performance.now();
  E.tonight = null;
  // Example past mornings so the Mornings screen has something to show.
  E.mornings = SAMPLES.map(([ago, sleep, reason, early, up, feel], i) => {
    const wake = clock.base - ago * 86400 + 8 * 3600 + 21 * 60 - early * 60;
    return { id: i + 1, day: dayKey(wake), wakeTs: wake, deadline: wake + early * 60, windowStart: wake + early * 60 - 1800, reason,
      reasonText: REASON[reason], goodWake: GOOD.has(reason), minutesEarly: early, sleepMin: sleep, upInS: up, relapses: 0,
      dismissedTs: wake + up, feel, cycles: Math.round((sleep / 90) * 10) / 10,
      stageMin: { deep: Math.round(sleep * 0.19), light: Math.round(sleep * 0.56), rem: sleep - Math.round(sleep * 0.19) - Math.round(sleep * 0.56), wake: 14 } };
  });
  window.SLOOP_DEMO = { api, subscribe: (fn) => { listeners.add(fn); fn(snapshot()); } };
  setInterval(() => { tick(); const s = snapshot(); listeners.forEach((fn) => fn(s)); }, 400);
}
