/* Sloop phone app. Plain JavaScript, no build step, works offline on your home network. */
(() => {
  "use strict";

  // ---------------------------------------------------------------------------------------------
  // State, networking, helpers
  // ---------------------------------------------------------------------------------------------
  const S = {
    st: null, recvAt: 0, tab: "tonight", key: "", sheet: null, setup: null, history: null,
    wizard: { step: 0 }, bedside: false, wakeLock: null, audio: null, audioOn: false, chimeTimer: null,
    challenge: null, picked: [], lastHypnoLen: -1, settingsLoaded: false,
  };
  const app = document.getElementById("app");
  const tabs = document.getElementById("tabs");
  const sheetRoot = document.getElementById("sheet-root");

  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const $ = (sel, root = document) => root.querySelector(sel);
  const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

  async function api(path, body) {
    const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
    try {
      const r = await fetch(path, opts);
      const data = await r.json().catch(() => ({}));
      if (!r.ok && data.ok === undefined) data.ok = false;
      return data;
    } catch (e) {
      return { ok: false, message: "Can't reach Sloop. Is it still running?" };
    }
  }

  function toast(msg, bad = false) {
    const t = document.getElementById("toast");
    t.textContent = msg;
    t.className = "show" + (bad ? " bad" : "");
    clearTimeout(t._h);
    t._h = setTimeout(() => (t.className = ""), 3200);
  }

  const nowMs = () => {
    if (!S.st) return Date.now();
    return S.st.now * 1000 + (Date.now() - S.recvAt) * (S.st.speed || 1);
  };
  const ts2date = (ts) => new Date(ts * 1000);
  const iso2date = (s) => new Date(s);
  function fmtTime(d, withAmPm = true) {
    if (!(d instanceof Date)) d = typeof d === "number" ? ts2date(d) : iso2date(d);
    let h = d.getHours(), m = d.getMinutes();
    const ap = h >= 12 ? "PM" : "AM";
    h = h % 12 || 12;
    return `${h}:${String(m).padStart(2, "0")}${withAmPm ? " " + ap : ""}`;
  }
  const ampm = (d) => ((d instanceof Date ? d : iso2date(d)).getHours() >= 12 ? "PM" : "AM");
  function fmtDur(min) {
    if (min == null) return "–";
    min = Math.round(min);
    const h = Math.floor(min / 60), m = min % 60;
    return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
  }
  function fmtSecs(s) {
    s = Math.max(0, Math.round(s));
    return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
  }
  function dayName(d) {
    const today = new Date(nowMs());
    const t0 = new Date(today.getFullYear(), today.getMonth(), today.getDate());
    const diff = Math.round((new Date(d.getFullYear(), d.getMonth(), d.getDate()) - t0) / 86400000);
    if (diff === 0) return "today";
    if (diff === 1) return "tomorrow";
    return d.toLocaleDateString(undefined, { weekday: "long" });
  }
  const STAGE = { deep: "Deep sleep", light: "Light sleep", rem: "REM sleep", wake: "Awake", none: "No signal" };
  const ICON = {
    moon: '<svg class="fill" viewBox="0 0 24 24"><path d="M20 14.5A8.5 8.5 0 1 1 9.5 4a7 7 0 0 0 10.5 10.5Z"/></svg>',
    sun: '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M4.9 4.9l1.4 1.4m11.4 11.4 1.4 1.4M2 12h2m16 0h2M4.9 19.1l1.4-1.4m11.4-11.4 1.4-1.4"/></svg>',
    check: '<svg viewBox="0 0 24 24"><path d="m5 12 5 5 9-10"/></svg>',
    wave: '<svg viewBox="0 0 24 24"><path d="M2 12c2-4 4-4 6 0s4 4 6 0 4-4 6 0"/></svg>',
    bulb: '<svg viewBox="0 0 24 24"><path d="M9 18h6m-5 3h4M12 3a6 6 0 0 0-3.5 10.9c.6.5 1 1.2 1 2.1h5c0-.9.4-1.6 1-2.1A6 6 0 0 0 12 3Z"/></svg>',
  };

  // ---------------------------------------------------------------------------------------------
  // Live connection
  // ---------------------------------------------------------------------------------------------
  function connect() {
    let es;
    const open = () => {
      es = new EventSource("/api/stream");
      es.onmessage = (e) => setState(JSON.parse(e.data));
      es.onerror = () => { es.close(); setTimeout(open, 2500); poll(); };
    };
    open();
    poll();
  }
  async function poll() {
    const st = await api("/api/state");
    if (st && st.phase) setState(st);
  }
  function setState(st) {
    const prevPhase = S.st && S.st.phase;
    S.st = st;
    S.recvAt = Date.now();
    if (prevPhase && prevPhase !== st.phase) onPhaseChange(prevPhase, st.phase);
    render();
  }
  function onPhaseChange(from, to) {
    if (["rising", "guard", "morning"].includes(to)) { S.tab = "tonight"; closeSheet(); }
    if (to === "rising") startChime();
    if (from === "rising") stopChime();
    if (!["night", "window"].includes(to)) setBedside(false);
    if (to === "morning") S.history = null;
  }

  // ---------------------------------------------------------------------------------------------
  // Router
  // ---------------------------------------------------------------------------------------------
  function screenName() {
    const st = S.st;
    if (!st) return "loading";
    if (S.forceWizard || (!st.onboarded && !st.demo)) return "wizard";
    if (st.phase === "rising") return "rise";
    if (st.phase === "guard") return "guard";
    if (S.tab === "tonight") {
      if (st.phase === "morning") return "morning";
      if (st.phase === "night" || st.phase === "window") return "night";
      return "tonight";
    }
    return S.tab;
  }

  const SCREENS = {};
  function render() {
    const name = screenName();
    document.body.className = `screen-${name}${S.bedside ? " bedside" : ""}`;
    const fullScreen = ["rise", "guard", "wizard", "loading"].includes(name) || S.bedside;
    tabs.hidden = fullScreen;
    $$("#tabs button").forEach((b) => b.classList.toggle("on", b.dataset.tab === S.tab));
    const scr = SCREENS[name];
    const key = name + "|" + (scr.key ? scr.key() : "");
    if (key !== S.key) {
      S.key = key;
      app.innerHTML = scr.html();
      scr.mount && scr.mount();
      window.scrollTo({ top: 0 });
    }
    scr.update && scr.update();
  }
  setInterval(() => { if (S.st) { const n = screenName(); SCREENS[n].update && SCREENS[n].update(); } }, 1000);

  tabs.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-tab]");
    if (!b) return;
    S.tab = b.dataset.tab;
    if (S.tab === "history") S.history = null;
    if (S.tab === "settings") S.setup = null;
    render();
  });

  SCREENS.loading = { html: () => `<section class="screen center narrow"><img src="/static/icon.svg" width="64" class="logo-lg" alt=""><p class="muted">Connecting to Sloop…</p></section>` };

  // ---------------------------------------------------------------------------------------------
  // Shared fragments
  // ---------------------------------------------------------------------------------------------
  function header(right = "") {
    const demo = S.st && S.st.demo ? `<span class="demo-pill">Demo${S.st.speed > 1 ? ` · ${Math.round(S.st.speed)}×` : ""}</span>` : "";
    return `<div class="top"><div class="brand"><img src="/static/icon.svg" alt="">Sloop</div><div class="row">${demo}${right}</div></div>`;
  }

  function statusStrip() {
    const i = S.st.integrations;
    const lightsOk = i.lights.length > 0 && i.lights.every((l) => l.ok);
    const cells = [
      ["Sleep data", i.source.ok && (i.source.ageS == null || i.source.ageS < 4 * 3600) ? "ok" : "warn"],
      ["Strap buzz", i.buzzer.ok ? "ok" : "warn"],
      ["Lights", lightsOk ? "ok" : i.lights.length ? "warn" : ""],
      ["Phone", i.phone.ok ? "ok" : ""],
    ];
    return `<button class="status-strip" data-go="settings" style="background:none;border:0;padding:0;width:100%">${cells
      .map(([l, c]) => `<div class="status ${c}"><b></b>${l}</div>`).join("")}</button>`;
  }

  function hypnoSVG(runs, opts = {}) {
    const w = 600, h = 92;
    if (!runs || !runs.length) return `<div class="empty small">Sloop will draw your night here as it happens.</div>`;
    const t0 = opts.start || runs[0][0];
    const t1 = Math.max(opts.end || 0, runs[runs.length - 1][1]);
    const span = Math.max(60, t1 - t0);
    const lvl = { wake: 0, rem: 1, light: 2, deep: 3, none: 0 };
    const col = { wake: "var(--awake)", rem: "var(--rem)", light: "var(--light)", deep: "var(--deep)", none: "rgba(255,255,255,0.08)" };
    const x = (t) => ((t - t0) / span) * w;
    let shapes = "";
    if (opts.windowStart && opts.deadline) {
      shapes += `<rect x="${x(opts.windowStart)}" y="0" width="${Math.max(2, x(opts.deadline) - x(opts.windowStart))}" height="${h}" fill="rgba(255,196,107,0.10)"/>`;
      shapes += `<line x1="${x(opts.deadline)}" x2="${x(opts.deadline)}" y1="0" y2="${h}" stroke="rgba(255,196,107,0.6)" stroke-dasharray="3 4"/>`;
    }
    for (const [a, b, st] of runs) {
      const y = 6 + lvl[st] * 21;
      shapes += `<rect x="${x(a).toFixed(1)}" y="${y}" width="${Math.max(1.5, x(b) - x(a)).toFixed(1)}" height="${st === "none" ? 4 : 16}" rx="3" fill="${col[st]}"/>`;
    }
    if (opts.wakeTs) shapes += `<circle cx="${x(opts.wakeTs)}" cy="8" r="6" fill="#ffc46b"/>`;
    const axis = `<div class="hypno-axis"><span>${fmtTime(ts2date(t0))}</span><span>${fmtTime(ts2date(t0 + span / 2))}</span><span>${fmtTime(ts2date(t1))}</span></div>`;
    return `<svg class="hypno" viewBox="0 0 ${w} ${h}" preserveAspectRatio="none" role="img" aria-label="Sleep stages through the night">${shapes}</svg>${axis}`;
  }
  const legend = `<div class="legend"><span><i class="stage-dot st-deep"></i>Deep</span><span><i class="stage-dot st-light"></i>Light</span><span><i class="stage-dot st-rem"></i>REM</span><span><i class="stage-dot st-wake"></i>Awake</span></div>`;

  document.addEventListener("click", (e) => {
    const go = e.target.closest("[data-go]");
    if (go) { S.tab = go.dataset.go; S.setup = null; S.history = null; render(); }
    unlockAudio();
  });

  // ---------------------------------------------------------------------------------------------
  // Tonight
  // ---------------------------------------------------------------------------------------------
  SCREENS.tonight = {
    key() {
      const st = S.st;
      const i = st.integrations;
      return JSON.stringify([st.phase, st.alarm, st.plan && st.plan.bedtime, st.plan && st.plan.cycles, st.tonight,
        i.source.ok, i.buzzer.ok, i.phone.ok, i.lights.map((l) => l.ok), st.profile.debtMin]);
    },
    html() {
      const st = S.st;
      if (!st.alarm) {
        return `<section class="screen">${header()}<div class="card hero stack center">
          <h2>No alarm set</h2><p class="muted">Turn on a day in your schedule or set a wake time for tomorrow.</p>
          <button class="btn primary" data-act="pick-time">${ICON.sun}Set a wake time</button></div>${statusStrip()}</section>`;
      }
      const dl = iso2date(st.alarm.deadline), ws = iso2date(st.alarm.windowStart);
      const p = st.plan, prof = st.profile;
      const latPct = Math.max(0.12, prof.latencyMin / prof.cycleMin);
      const cyc = p ? `<div class="cycles" aria-hidden="true"><i class="latency"></i>${Array.from({ length: p.cycles }, (_, k) => `<i style="height:${70 + ((k * 13) % 30)}%"></i>`).join("")}</div>
        <div class="cycles-legend"><span>${fmtTime(p.bedtime)}</span><span>${p.cycles} cycles · ${fmtDur(p.sleepMin)}</span><span>${fmtTime(p.aimWake)}</span></div>` : "";
      const skipped = st.tonight && st.tonight.skip ? iso2date(st.tonight.for_date + "T12:00:00") : null;
      const winddown = st.phase === "winddown" ? `<div class="banner info"><span class="ico">🌙</span><div><b>Wind-down is on.</b> Your lights are drifting warm and dim to help melatonin do its job.</div></div>` : "";
      const debt = prof.debtMin >= 60 && st.alarm && !skipped ? `<div class="banner"><span class="ico">⚖️</span><div>You're about <b>${fmtDur(prof.debtMin)}</b> short on sleep this week. Sloop will use only the back half of your window to give you more rest.</div></div>` : "";
      return `<section class="screen">
        ${header()}
        ${winddown}
        <div class="card hero">
          <div class="wake-label">Up by ${esc(dayName(dl))}${st.alarm.oneOff ? " · just this once" : ""}</div>
          <button class="wake-time" data-act="pick-time" aria-label="Change wake time">${fmtTime(dl, false)}<small>${ampm(dl)}</small></button>
          <div class="window-line"><span>${ICON.wave.replace("<svg", '<svg width="18" height="18" style="vertical-align:-4px;fill:none;stroke:currentColor;stroke-width:2"')} Gentle wake from ${fmtTime(ws)}</span></div>
          <button class="edit-hint" data-act="pick-time">Change</button>
        </div>
        ${debt}
        ${skipped ? `<div class="banner info"><span class="ico">😴</span><div class="grow">No alarm ${esc(dayName(skipped))}. Enjoy the lie-in.</div><button class="btn small ghost" data-act="unskip">Undo</button></div>` : ""}
        ${p ? `<div class="card">
          <div class="plan"><div class="moon">${ICON.moon}</div>
          <div><div class="muted small">For your best morning, be in bed by</div><div class="bedtime">${fmtTime(p.bedtime)}</div></div></div>
          ${cyc}
          <p class="small muted" style="margin-top:12px">${esc(p.note)}</p>
        </div>` : ""}
        <button class="btn primary" data-act="bed">${ICON.moon}I'm going to bed</button>
        ${statusStrip()}
        <button class="btn quiet" data-act="skip">Skip ${esc(dayName(dl))}'s alarm</button>
      </section>`;
    },
  };
  app.addEventListener("click", tonightClicks);
  async function tonightClicks(e) {
    const a = e.target.closest("[data-act]");
    if (!a || screenName() !== "tonight") return;
    const act = a.dataset.act;
    if (act === "pick-time") openTimeSheet();
    if (act === "bed") goToBed();
    if (act === "unskip") { await api("/api/tonight", { clear: true }); poll(); }
    if (act === "skip") {
      const st = S.st;
      openSheet(`<h2>Skip ${esc(dayName(iso2date(st.alarm.deadline)))}'s alarm?</h2>
        <p class="muted" style="margin:8px 0 18px">Sloop won't wake you that morning. Your schedule stays the same after that.</p>
        <div class="stack"><button class="btn sun" data-sheet="skip-yes">Skip it</button><button class="btn ghost" data-sheet="close">Keep my alarm</button></div>`,
        async (act) => {
          if (act === "skip-yes") { const r = await api("/api/skip", {}); closeSheet(); toast(r.ok ? "Alarm skipped. Enjoy the lie-in." : r.message, !r.ok); poll(); }
        });
    }
  }

  async function goToBed() {
    unlockAudio();
    const r = await api("/api/bed", {});
    if (!r.ok) return toast(r.message || "Couldn't start the night", true);
    S.tab = "tonight";
    setBedside(true);
    poll();
  }

  function openTimeSheet() {
    const st = S.st;
    const cur = st.alarm ? iso2date(st.alarm.deadline) : new Date(nowMs() + 9 * 3600e3);
    const hh = String(cur.getHours()).padStart(2, "0"), mm = String(cur.getMinutes()).padStart(2, "0");
    const win = st.alarm ? st.alarm.windowMin : 30;
    openSheet(`<h2>Wake time</h2>
      <p class="muted small" style="margin:6px 0 16px">This is the latest you'll be woken. Sloop looks for a light moment in the window before it.</p>
      <div class="stack">
        <input class="input" type="time" id="t-time" value="${hh}:${mm}" aria-label="Wake time">
        <div class="field"><label>Gentle wake window</label>
          <div class="seg" id="t-win">${[20, 30, 45].map((w) => `<button data-w="${w}" class="${w === win ? "on" : ""}">${w} min</button>`).join("")}</div></div>
        <button class="btn primary" data-sheet="save-once">Save for ${esc(dayName(cur))}</button>
        <button class="btn ghost" data-sheet="schedule">Edit my weekly schedule</button>
        ${st.tonight ? `<button class="btn quiet" data-sheet="reset">Use my normal schedule</button>` : ""}
      </div>`, async (act, root) => {
      if (act === "save-once") {
        const t = $("#t-time", root).value;
        const w = +($(".on", $("#t-win", root)) || { dataset: { w: 30 } }).dataset.w;
        if (w !== win) await api("/api/schedule", { window_min: w });
        const [h, m] = t.split(":").map(Number);
        const base = new Date(nowMs());
        const target = new Date(base.getFullYear(), base.getMonth(), base.getDate(), h, m);
        if (target <= base) target.setDate(target.getDate() + 1);
        const for_date = `${target.getFullYear()}-${String(target.getMonth() + 1).padStart(2, "0")}-${String(target.getDate()).padStart(2, "0")}`;
        const r = await api("/api/tonight", { time: t, for_date });
        closeSheet();
        toast(r.ok ? `Set. Up by ${fmtTime(target)} ${dayName(target)}.` : r.message, !r.ok);
        poll();
      }
      if (act === "schedule") { closeSheet(); S.tab = "settings"; S.setup = null; render(); }
      if (act === "reset") { await api("/api/tonight", { clear: true }); closeSheet(); poll(); }
    }, (root) => {
      $("#t-win", root).addEventListener("click", (e) => {
        const b = e.target.closest("button"); if (!b) return;
        $$("#t-win button", root).forEach((x) => x.classList.toggle("on", x === b));
      });
    });
  }

  // ---------------------------------------------------------------------------------------------
  // Night (bedside)
  // ---------------------------------------------------------------------------------------------
  SCREENS.night = {
    key: () => S.st.phase + (S.bedside ? "b" : ""),
    html() {
      const st = S.st, n = st.night;
      const dl = ts2date(n.deadline_ts);
      return `<section class="screen night">
        <div class="stack">
          ${S.bedside ? "" : header(`<button class="btn small ghost" data-n="bedside">Bedside mode</button>`)}
          <div class="night-clock tnum" id="n-clock">--:--</div>
          <div class="night-sub" id="n-sub">Up by ${fmtTime(dl)}</div>
          <div class="center" style="display:flex;justify-content:center"><span class="stage-pill" id="n-stage"><i class="stage-dot st-none"></i>Waiting for data</span></div>
        </div>
        <div class="stack">
          <div class="card" id="n-card">
            <div class="row between" style="margin-bottom:10px"><h3 style="margin:0">Tonight</h3><span class="small faint" id="n-age"></span></div>
            <div id="n-hyp"></div>
            <div style="margin-top:10px">${legend}</div>
            <p class="small muted" id="n-decision" style="margin-top:12px"></p>
          </div>
          <div id="n-audio"></div>
          <div class="btn-row">
            <button class="btn ghost" data-n="wake">${ICON.sun}I'm up</button>
            <button class="btn ghost" data-n="${S.bedside ? "exit" : "skip"}">${S.bedside ? "Exit bedside" : "Skip alarm"}</button>
          </div>
        </div>
      </section>`;
    },
    mount() {
      S.lastHypnoLen = -1;
      app.querySelectorAll("[data-n]").forEach((b) => b.addEventListener("click", async () => {
        const a = b.dataset.n;
        if (a === "bedside") setBedside(true);
        if (a === "exit") setBedside(false);
        if (a === "wake") {
          const r = await api("/api/wake-now", {});
          if (!r.ok) toast(r.message, true);
          poll();
        }
        if (a === "skip") {
          openSheet(`<h2>Cancel this alarm?</h2><p class="muted" style="margin:8px 0 18px">Sloop won't wake you this morning.</p>
            <div class="stack"><button class="btn sun" data-sheet="yes">Cancel alarm</button><button class="btn ghost" data-sheet="close">Keep it</button></div>`,
            async (act) => { if (act === "yes") { await api("/api/skip", {}); closeSheet(); setBedside(false); poll(); } });
        }
      }));
    },
    update() {
      const st = S.st, n = st.night;
      if (!n) return;
      const clock = $("#n-clock");
      if (!clock) return;
      clock.textContent = fmtTime(new Date(nowMs()), false);
      const est = n.estimate;
      const stg = $("#n-stage");
      const sleepingYet = !!n.onsetTs;
      if (est && n.dataAgeS != null && n.dataAgeS < 600) {
        const label = !sleepingYet && est.stage === "wake" ? "Drifting off" : STAGE[est.stage];
        stg.innerHTML = `<i class="stage-dot st-${est.stage}"></i>${label}`;
      } else {
        stg.innerHTML = `<i class="stage-dot st-none"></i>${n.dataAgeS == null ? "Waiting for your strap" : "Following your cycles"}`;
      }
      const sub = $("#n-sub");
      const ws = ts2date(n.effective_start_ts || n.window_start_ts);
      sub.textContent = st.phase === "window"
        ? `Wake window open · up by ${fmtTime(ts2date(n.deadline_ts))}`
        : `Up by ${fmtTime(ts2date(n.deadline_ts))} · gentle wake from ${fmtTime(ws)}`;
      const age = $("#n-age");
      age.textContent = n.dataAgeS == null ? "no data yet" : n.dataAgeS < 120 ? "live" : `data ${Math.round(n.dataAgeS / 60)} min old`;
      const dec = $("#n-decision");
      dec.textContent = st.phase === "window" && n.decision ? n.decision.detail
        : sleepingYet ? `Asleep since ${fmtTime(ts2date(n.onsetTs))}. Sloop is watching your sleep cycles.`
          : "Sloop will notice when you fall asleep.";
      if (n.hypnogram.length !== S.lastHypnoLen || (n.hypnogram.length && n.hypnogram[n.hypnogram.length - 1][1] !== S.lastHypnoEnd)) {
        S.lastHypnoLen = n.hypnogram.length;
        S.lastHypnoEnd = n.hypnogram.length ? n.hypnogram[n.hypnogram.length - 1][1] : 0;
        $("#n-hyp").innerHTML = hypnoSVG(n.hypnogram, { start: n.bed_ts || n.started_ts, end: n.deadline_ts, windowStart: n.effective_start_ts || n.window_start_ts, deadline: n.deadline_ts });
      }
      const au = $("#n-audio");
      if (au) au.innerHTML = S.audioOn ? "" : `<div class="banner info small"><span class="ico">🔔</span><div>Tap anywhere to let this phone play a gentle wake sound too. Keep it plugged in with the screen on.</div></div>`;
    },
  };

  async function setBedside(on) {
    if (S.bedside === on) return;
    S.bedside = on;
    if (on) {
      try { if ("wakeLock" in navigator) S.wakeLock = await navigator.wakeLock.request("screen"); } catch (e) { /* optional */ }
    } else if (S.wakeLock) {
      try { await S.wakeLock.release(); } catch (e) { /* ignore */ }
      S.wakeLock = null;
    }
    render();
  }
  document.addEventListener("visibilitychange", async () => {
    if (S.bedside && document.visibilityState === "visible" && "wakeLock" in navigator) {
      try { S.wakeLock = await navigator.wakeLock.request("screen"); } catch (e) { /* ignore */ }
    }
  });

  // ---------------------------------------------------------------------------------------------
  // Sound: a soft pentatonic chime that grows with the alarm level
  // ---------------------------------------------------------------------------------------------
  function unlockAudio() {
    if (S.audioOn) return;
    try {
      S.audio = S.audio || new (window.AudioContext || window.webkitAudioContext)();
      S.audio.resume().then(() => { S.audioOn = S.audio.state === "running"; });
    } catch (e) { /* no audio */ }
  }
  function chime(level) {
    if (!S.audio || S.audio.state !== "running") return;
    const ctx = S.audio, t = ctx.currentTime;
    const notes = [523.25, 659.25, 783.99, 880.0, 1046.5];
    const vol = [0.05, 0.12, 0.25, 0.45][Math.min(3, Math.max(0, level - 1))];
    notes.forEach((f, i) => {
      const o = ctx.createOscillator(), g = ctx.createGain();
      o.type = "sine"; o.frequency.value = f;
      g.gain.setValueAtTime(0, t + i * 0.32);
      g.gain.linearRampToValueAtTime(vol, t + i * 0.32 + 0.04);
      g.gain.exponentialRampToValueAtTime(0.0001, t + i * 0.32 + 1.6);
      o.connect(g).connect(ctx.destination);
      o.start(t + i * 0.32); o.stop(t + i * 0.32 + 1.7);
    });
    if (navigator.vibrate && level >= 2) navigator.vibrate([300, 200, 300]);
  }
  function startChime() {
    stopChime();
    const tick = () => chime((S.st && S.st.night && S.st.night.level) || 1);
    tick();
    S.chimeTimer = setInterval(tick, 4500);
  }
  function stopChime() { clearInterval(S.chimeTimer); S.chimeTimer = null; }

  // ---------------------------------------------------------------------------------------------
  // Rise: good morning + the wake check
  // ---------------------------------------------------------------------------------------------
  SCREENS.rise = {
    key: () => String(S.st.night && S.st.night.rise_started_ts),
    html() {
      const n = S.st.night;
      const why = n.wake_reason === "deadline" ? "It's your deadline. Time to start the day." : reasonText(n.wake_reason);
      return `<section class="screen rise">
        <div class="sun-orb" aria-hidden="true"></div>
        <h1>Good morning</h1>
        <p class="why">${esc(why)}</p>
        <div class="level-dots" id="r-level" aria-label="Alarm level"></div>
        <div class="challenge" id="r-ch"><p class="muted">Loading your wake check…</p></div>
        <p class="small" style="color:rgba(255,255,255,0.75)">No snooze, on purpose. Snoozing chops up your lightest sleep and leaves you groggier.</p>
      </section>`;
    },
    async mount() {
      if (!S.chimeTimer) startChime();
      S.challenge = await api("/api/challenge");
      drawChallenge();
    },
    update() {
      const n = S.st.night;
      const el = $("#r-level");
      if (el && n) el.innerHTML = [1, 2, 3, 4].map((l) => `<i class="${l <= n.level ? "on" : ""}"></i>`).join("");
    },
  };
  function reasonText(r) {
    return ({ stirring: "You were already stirring, the easiest moment to surface.", light: "You're in light sleep right now, so this is the clear-headed moment to get up.",
      rem_end: "You're finishing a dream phase late in your window, a good moment to surface.", cycle_end: "Your sleep cycle should be ending right about now.", manual: "You're up on your own." })[r] || "Time to get up.";
  }
  function drawChallenge() {
    const box = $("#r-ch");
    const ch = S.challenge;
    if (!box || !ch) return;
    S.picked = [];
    if (ch.kind === "math") {
      box.innerHTML = `<p class="instruction">Quick one to prove you're up</p><div class="math-q">${esc(ch.question)} = ?</div>
        <input class="math-in" id="r-ans" inputmode="numeric" autocomplete="off" aria-label="Answer"><button class="btn sun" id="r-go">I'm up</button>`;
      const go = async () => submit($("#r-ans").value);
      $("#r-go").onclick = go;
      $("#r-ans").addEventListener("keydown", (e) => e.key === "Enter" && go());
      setTimeout(() => $("#r-ans") && $("#r-ans").focus(), 300);
    } else if (ch.kind === "hold") {
      box.innerHTML = `<p class="instruction">Press and hold for 3 seconds</p><button class="btn sun hold-btn" id="r-hold"><span class="fill"></span><span style="position:relative">Hold to start your day</span></button>`;
      const b = $("#r-hold"), fill = $(".fill", b);
      let t0 = 0, raf;
      const step = () => { const p = Math.min(1, (performance.now() - t0) / 3000); fill.style.transform = `scaleX(${p})`; if (p >= 1) { submit(true); return; } raf = requestAnimationFrame(step); };
      const start = (e) => { e.preventDefault(); t0 = performance.now(); raf = requestAnimationFrame(step); };
      const end = () => { cancelAnimationFrame(raf); fill.style.transform = "scaleX(0)"; };
      b.addEventListener("pointerdown", start); b.addEventListener("pointerup", end); b.addEventListener("pointerleave", end);
    } else {
      const cells = Array(9).fill(null);
      ch.tiles.forEach((t) => (cells[t.cell] = t));
      box.innerHTML = `<p class="instruction">${esc(ch.instruction)}</p><div class="tiles">${cells.map((t) => t
        ? `<button class="tile" data-id="${t.id}" data-n="${t.label}" aria-label="${t.label}">${t.label}</button>`
        : `<div class="tile empty"></div>`).join("")}</div>`;
      $$(".tile[data-id]", box).forEach((b) => b.addEventListener("click", () => {
        const sorted = ch.tiles.map((t) => t.label).sort((a, c) => a - c);
        const expected = sorted[S.picked.length];
        if (+b.dataset.n !== expected) {
          b.classList.remove("wrong"); void b.offsetWidth; b.classList.add("wrong");
          if (navigator.vibrate) navigator.vibrate(80);
          return;
        }
        S.picked.push(b.dataset.id);
        b.classList.add("done");
        if (S.picked.length === ch.tiles.length) submit(S.picked);
      }));
    }
  }
  async function submit(answer) {
    const r = await api("/api/dismiss", { token: S.challenge.token, answer });
    if (r.ok) {
      stopChime();
      toast("You're up. Nice work.");
      poll();
    } else {
      toast(r.message || "Try again", true);
      if (r.challenge) { S.challenge = r.challenge; drawChallenge(); }
    }
  }

  // ---------------------------------------------------------------------------------------------
  // Guard: stay up
  // ---------------------------------------------------------------------------------------------
  SCREENS.guard = {
    key: () => String(!!(S.st.night && S.st.night.checkin_open_until)),
    html() {
      const open = S.st.night.checkin_open_until;
      return `<section class="screen" style="padding-top:4vh">
        <div class="center stack tight"><h1 style="color:#fff">${open ? "Still up?" : "You're up. Stay up."}</h1>
          <p style="color:rgba(255,255,255,0.85)">${open ? "Tap below so Sloop knows you didn't drift back to sleep." : "Lights stay bright while your body clock catches up. Sloop will check in a couple of times."}</p></div>
        <div class="ring-wrap"><svg viewBox="0 0 120 120"><circle class="ring-bg" cx="60" cy="60" r="52" fill="none" stroke-width="8"/>
          <circle class="ring-fg" id="g-ring" cx="60" cy="60" r="52" fill="none" stroke-width="8" stroke-dasharray="326.7" stroke-dashoffset="0"/></svg>
          <div class="ring-label"><div><b id="g-left">--:--</b><span class="small" style="opacity:0.8" id="g-cap">${open ? "to check in" : "until you're done"}</span></div></div></div>
        ${open ? `<button class="btn sun checkin-btn" id="g-check">${ICON.check}I'm still up</button>` : `<div class="tips">
          <div class="tip"><span>💧</span><span>Drink a glass of water. You lost about half a litre overnight.</span></div>
          <div class="tip"><span>🪟</span><span>Open the curtains or step outside. Daylight is the strongest wake signal there is.</span></div>
          <div class="tip"><span>🚶</span><span>Get moving. Two minutes on your feet clears grogginess faster than coffee.</span></div></div>
          <p class="center small" style="color:rgba(255,255,255,0.8)" id="g-next"></p>`}
      </section>`;
    },
    mount() {
      const b = $("#g-check");
      if (b) b.onclick = async () => { await api("/api/checkin", {}); toast("Great, keep going."); poll(); };
      if (S.st.night.checkin_open_until) chime(2);
    },
    update() {
      const n = S.st.night;
      if (!n || !$("#g-left")) return;
      const now = nowMs() / 1000;
      let left, total;
      if (n.checkin_open_until) { left = n.checkin_open_until - now; total = 120; }
      else { left = (n.guardEndsTs || now) - now; total = Math.max(1, (n.guardEndsTs || now) - (n.dismissed_ts || now)); }
      $("#g-left").textContent = fmtSecs(left);
      $("#g-ring").style.strokeDashoffset = String(326.7 * (1 - Math.max(0, Math.min(1, left / total))));
      const nx = $("#g-next");
      if (nx) nx.textContent = n.nextCheckinTs ? `Next check-in around ${fmtTime(ts2date(n.nextCheckinTs))}` : "";
    },
  };

  // ---------------------------------------------------------------------------------------------
  // Morning brief
  // ---------------------------------------------------------------------------------------------
  function morningCard(m, plan) {
    const wake = m.wakeTs ? ts2date(m.wakeTs) : null;
    const early = m.minutesEarly > 0 && m.reason !== "deadline" ? `${m.minutesEarly} min before your deadline` : "at your deadline";
    const stageMin = m.stageMin || {};
    const tot = Object.values(stageMin).reduce((a, b) => a + b, 0) || 1;
    const bar = ["deep", "light", "rem", "wake"].map((k) => `<i class="st-${k}" style="width:${(100 * (stageMin[k] || 0)) / tot}%"></i>`).join("");
    return `
      <div class="card hero stack tight">
        <div class="wake-label">${m.goodWake ? "Woke you gently" : m.reason === "manual" ? "You got up on your own" : "Woke you at your deadline"}</div>
        <div class="big-stat">${wake ? fmtTime(wake) : "–"}</div>
        <p class="muted">${esc(m.reasonText || "")} ${wake ? "That was " + early + "." : ""}</p>
      </div>
      <div class="stats">
        <div class="stat"><div class="v">${fmtDur(m.sleepMin)}</div><div class="l">Asleep</div></div>
        <div class="stat"><div class="v">${m.cycles ?? "–"}</div><div class="l">Sleep cycles</div></div>
        <div class="stat"><div class="v">${m.upInS != null ? fmtSecs(m.upInS) : "–"}</div><div class="l">To get up</div></div>
        <div class="stat"><div class="v">${m.relapses ? m.relapses : "0"}</div><div class="l">Fell back asleep</div></div>
      </div>
      ${m.stageMin ? `<div class="card stack tight"><h3 style="margin:0">Your night</h3>${hypnoSVG(m.hypnogram, { start: m.bedTs || undefined, windowStart: m.windowStart, deadline: m.deadline, wakeTs: m.wakeTs })}
        <div class="stagebar" style="margin-top:6px">${bar}</div>
        <div class="legend">${["deep", "light", "rem", "wake"].map((k) => `<span><i class="stage-dot st-${k}"></i>${STAGE[k].replace(" sleep", "")} ${fmtDur(stageMin[k] || 0)}</span>`).join("")}</div></div>` : ""}`;
  }
  SCREENS.morning = {
    key: () => { const m = S.st.morning || {}; return `${m.id}|${m.feel}|${m.complete}`; },
    html() {
      const m = S.st.morning;
      if (!m) return `<section class="screen">${header()}<div class="card">Good morning!</div></section>`;
      const plan = S.st.plan;
      return `<section class="screen">
        ${header()}
        <h1>Good morning ☀️</h1>
        ${morningCard(m, plan)}
        <div class="card stack"><h3 style="margin:0">How do you feel?</h3>
          <div class="feel" id="m-feel">${["😵", "🥱", "🙂", "😊", "🤩"].map((f, i) => `<button data-f="${i + 1}" class="${m.feel === i + 1 ? "on" : ""}" aria-label="Feeling ${i + 1} of 5">${f}</button>`).join("")}</div>
          <p class="small muted">Sloop learns which wake-ups leave you feeling best.</p></div>
        ${plan ? `<div class="card plan"><div class="moon">${ICON.moon}</div><div><div class="muted small">Tonight, aim for bed by</div><div class="bedtime">${fmtTime(plan.bedtime)}</div></div></div>` : ""}
        <button class="btn ghost" id="m-done">Done</button>
      </section>`;
    },
    mount() {
      $("#m-feel") && $("#m-feel").addEventListener("click", async (e) => {
        const b = e.target.closest("button[data-f]"); if (!b) return;
        await api("/api/feel", { id: S.st.morning.id, feel: +b.dataset.f });
        toast("Thanks. Noted.");
        poll();
      });
      $("#m-done") && ($("#m-done").onclick = async () => { await api("/api/finish", {}); poll(); });
    },
  };

  // ---------------------------------------------------------------------------------------------
  // History
  // ---------------------------------------------------------------------------------------------
  SCREENS.history = {
    key: () => (S.history ? "loaded" + S.history.mornings.length : "loading"),
    html() {
      if (!S.history) { loadHistory(); return `<section class="screen">${header()}<h1>Mornings</h1><p class="muted">Loading…</p></section>`; }
      const { stats, mornings } = S.history;
      const done = mornings.filter((m) => m.wakeTs);
      if (!done.length) {
        return `<section class="screen">${header()}<h1>Mornings</h1><div class="card empty">${ICON.sun.replace("<svg", '<svg width="40" height="40" style="fill:none;stroke:var(--sun-2);stroke-width:1.5"')}
          <p style="margin-top:10px">Your mornings will show up here. After a week, Sloop will show you what's working.</p></div></section>`;
      }
      const feelLine = stats.feelSmart && stats.feelDeadline
        ? `<div class="banner good"><span class="ico">📈</span><div>On light-sleep wake-ups you rate your mornings <b>${stats.feelSmart}</b> out of 5, versus <b>${stats.feelDeadline}</b> on deadline wake-ups.</div></div>` : "";
      return `<section class="screen">${header()}<h1>Mornings</h1>
        <div class="stats">
          <div class="stat"><div class="v">${stats.goodWakePct ?? "–"}%</div><div class="l">Woken in light sleep</div></div>
          <div class="stat"><div class="v">${stats.avgUpS != null ? fmtSecs(stats.avgUpS) : "–"}</div><div class="l">Average time to get up</div></div>
          <div class="stat"><div class="v">${stats.streak}</div><div class="l">Mornings up first time</div></div>
          <div class="stat"><div class="v">${fmtDur(stats.avgSleepMin)}</div><div class="l">Average sleep</div></div>
        </div>
        ${feelLine}
        <div class="card flush list">${done.map((m) => {
          const d = ts2date(m.wakeTs);
          const badge = m.goodWake ? `<span class="badge good">${m.minutesEarly} min early</span>` : m.reason === "manual" ? `<span class="badge">On your own</span>` : `<span class="badge warn">Deadline</span>`;
          return `<button class="list-row" data-m="${m.id}"><div class="meta"><div class="title">${d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })} · ${fmtTime(d)}</div>
            <div class="sub">${m.sleepMin ? fmtDur(m.sleepMin) + " asleep · " : ""}${m.relapses ? m.relapses + " relapse · " : ""}${m.feel ? ["😵", "🥱", "🙂", "😊", "🤩"][m.feel - 1] : ""}</div></div>${badge}<span class="chev">›</span></button>`;
        }).join("")}</div></section>`;
    },
    mount() {
      $$("[data-m]").forEach((b) => b.addEventListener("click", async () => {
        const r = await api(`/api/morning/${b.dataset.m}`);
        if (r.ok) openSheet(`<div class="stack">${morningCard(r.morning)}<button class="btn ghost" data-sheet="close">Close</button></div>`);
      }));
    },
  };
  async function loadHistory() {
    const r = await api("/api/history");
    if (r.ok) { S.history = r; render(); }
  }

  // ---------------------------------------------------------------------------------------------
  // Settings
  // ---------------------------------------------------------------------------------------------
  const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
  const DAYL = ["M", "T", "W", "T", "F", "S", "S"];
  SCREENS.settings = {
    key: () => (S.setup ? "loaded:" + S.setupVersion : "loading"),
    html() {
      if (!S.setup) { loadSetup(); return `<section class="screen">${header()}<h1>Settings</h1><p class="muted">Loading…</p></section>`; }
      const su = S.setup, cfg = su.settings, w = cfg.wake, i = S.st.integrations;
      const days = cfg.schedule.days;
      return `<section class="screen">${header()}<h1>Settings</h1>
        <div class="card stack"><h3 style="margin:0">Weekly schedule</h3>
          <div class="days" id="s-days">${DAYS.map((d, k) => `<button class="day ${days[d].on ? "on" : ""}" data-d="${d}">${DAYL[k]}<small>${days[d].on ? esc(days[d].time) : "off"}</small></button>`).join("")}</div>
          <p class="small muted">Tap a day to change its time or turn it off.</p>
          <div class="field"><label>Gentle wake window</label><div class="seg" id="s-win">${[20, 30, 45].map((m) => `<button data-w="${m}" class="${cfg.schedule.window_min === m ? "on" : ""}">${m} min</button>`).join("")}</div></div>
        </div>

        <div class="card stack"><h3 style="margin:0">Waking up</h3>
          ${toggleRow("sunrise", "Sunrise", "Lights rise slowly through your wake window", w.sunrise)}
          ${toggleRow("winddown", "Evening wind-down", "Lights go warm and dim before bed", w.winddown)}
          ${toggleRow("debt_aware", "Protect short nights", "When you're behind on sleep, wake you later in the window", w.debt_aware)}
          <div class="field"><label>Wake check</label><div class="seg" id="s-ch">${[["tiles", "Number tiles"], ["math", "Quick sum"], ["hold", "Hold button"]].map(([k, l]) => `<button data-c="${k}" class="${w.challenge === k ? "on" : ""}">${l}</button>`).join("")}</div></div>
          <div class="field"><label>Stay-awake guard</label><div class="seg" id="s-guard">${[[0, "Off"], [10, "10 min"], [20, "20 min"], [30, "30 min"]].map(([k, l]) => `<button data-g="${k}" class="${w.guard_min === k ? "on" : ""}">${l}</button>`).join("")}</div></div>
        </div>

        <div class="card flush list"><div style="padding:14px 18px 4px"><h3 style="margin:0">Connections</h3></div>
          ${connRow("src", "Sleep data", i.source.title, i.source.ok)}
          ${connRow("buzz", "Strap buzz", i.buzzer.detail || i.buzzer.title, i.buzzer.ok)}
          ${connRow("lights", "Lights", i.lights.length ? i.lights.map((l) => l.name).join(", ") : "None yet", i.lights.length && i.lights.every((l) => l.ok))}
          ${connRow("phone", "Phone backup alarm", i.phone.ok ? "On" : "Off", i.phone.ok)}
          ${connRow("pair", "Pair another phone", "Show a QR code", true)}
          ${connRow("routine", "Morning routine", (cfg.routine.morning || []).length ? "On" : "Off", (cfg.routine.morning || []).length > 0)}
        </div>
        <div class="btn-row"><button class="btn ghost" id="s-tbuzz">Test buzz</button><button class="btn ghost" id="s-tlights">Test lights</button></div>
        <button class="btn quiet" id="s-wizard">Run setup again</button>
        <p class="center small faint">Sloop is not a medical device. Sleep stages are estimates.</p>
      </section>`;
    },
    mount() {
      if (!S.setup) return;
      $("#s-days").addEventListener("click", (e) => { const b = e.target.closest("[data-d]"); if (b) openDaySheet(b.dataset.d); });
      segHandler("#s-win", "w", async (v) => { await api("/api/schedule", { window_min: +v }); refreshSetup(); });
      segHandler("#s-ch", "c", async (v) => { await api("/api/settings", { wake: { challenge: v } }); refreshSetup(); });
      segHandler("#s-guard", "g", async (v) => { await api("/api/settings", { wake: { guard_min: +v } }); refreshSetup(); });
      $$("[data-tog]").forEach((inp) => inp.addEventListener("change", async () => {
        await api("/api/settings", { wake: { [inp.dataset.tog]: inp.checked } }); refreshSetup(true);
      }));
      $$("[data-conn]").forEach((b) => b.addEventListener("click", () => openConn(b.dataset.conn)));
      $("#s-tbuzz").onclick = async () => { const r = await api("/api/test/buzz", {}); toast(r.message, !r.ok); };
      $("#s-tlights").onclick = async () => { toast("Blinking your lights…"); const r = await api("/api/test/lights", {}); toast(r.message, !r.ok); };
      $("#s-wizard").onclick = () => { S.wizard = { step: 0 }; S.forceWizard = true; render(); };
    },
  };
  function toggleRow(key, title, sub, on) {
    return `<label class="row between"><div class="grow"><div style="font-weight:600">${title}</div><div class="small muted">${sub}</div></div>
      <span class="switch"><input type="checkbox" data-tog="${key}" ${on ? "checked" : ""}><span></span></span></label>`;
  }
  function connRow(key, title, sub, ok) {
    return `<button class="list-row" data-conn="${key}"><span class="stage-dot" style="background:${ok ? "var(--good)" : "var(--faint)"}"></span>
      <div class="meta"><div class="title">${title}</div><div class="sub">${esc(sub)}</div></div><span class="chev">›</span></button>`;
  }
  function segHandler(sel, attr, fn) {
    const el = $(sel);
    el.addEventListener("click", (e) => {
      const b = e.target.closest(`[data-${attr}]`); if (!b) return;
      $$("button", el).forEach((x) => x.classList.toggle("on", x === b));
      fn(b.dataset[attr]);
    });
  }
  async function loadSetup() {
    const r = await api("/api/setup");
    if (r.ok) { S.setup = r; S.setupVersion = (S.setupVersion || 0) + 1; render(); }
  }
  async function refreshSetup(quiet) {
    const r = await api("/api/setup");
    if (r.ok) { S.setup = r; if (!quiet) { S.setupVersion = (S.setupVersion || 0) + 1; render(); } }
    poll();
  }
  function openDaySheet(d) {
    const cur = S.setup.settings.schedule.days[d];
    const full = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" }[d];
    openSheet(`<h2>${full}</h2><div class="stack" style="margin-top:14px">
      <label class="row between"><span style="font-weight:600">Alarm on</span><span class="switch"><input type="checkbox" id="d-on" ${cur.on ? "checked" : ""}><span></span></span></label>
      <input class="input" type="time" id="d-time" value="${esc(cur.time)}">
      <label class="row"><input type="checkbox" id="d-all"> <span class="small muted">Apply this time to every weekday</span></label>
      <button class="btn primary" data-sheet="save">Save</button></div>`, async (act, root) => {
      if (act !== "save") return;
      const days = JSON.parse(JSON.stringify(S.setup.settings.schedule.days));
      const t = $("#d-time", root).value, on = $("#d-on", root).checked;
      days[d] = { on, time: t };
      if ($("#d-all", root).checked) ["mon", "tue", "wed", "thu", "fri"].forEach((k) => (days[k] = { on: true, time: t }));
      const r = await api("/api/schedule", { days });
      closeSheet();
      toast(r.ok ? "Schedule saved." : r.message, !r.ok);
      refreshSetup();
    });
  }

  // ---------------------------------------------------------------------------------------------
  // Connections (shared by Settings and the setup wizard)
  // ---------------------------------------------------------------------------------------------
  function openConn(which) {
    if (which === "src" || which === "buzz") return openSourceSheet();
    if (which === "lights") return openLightsSheet();
    if (which === "phone") return openPhoneSheet();
    if (which === "pair") return openPairSheet();
    if (which === "routine") return openRoutineSheet();
  }

  const SOURCES = [
    { kind: "noop_db", haptics: "noop_shortcut", ic: "🖥️", t: "NOOP on this Mac", rec: "Best on a Mac",
      d: "NOOP keeps your strap connected. Sloop reads its data and buzzes your wrist through NOOP's Buzz Strap shortcut." },
    { kind: "noop_push", haptics: "none", ic: "🤖", t: "NOOP on Android", d: "NOOP pushes your night to Sloop after each sync. Buzzing happens through your phone." },
    { kind: "whoop4", haptics: "whoop4_direct", ic: "📡", t: "WHOOP 4.0 directly", rec: "Raspberry Pi or Linux",
      d: "Sloop connects to the strap itself over Bluetooth, with live data, buzz, and the strap's own backup alarm. The strap must be free of other apps." },
    { kind: "hr_broadcast", haptics: "noop_shortcut", ic: "💓", t: "Heart-rate broadcast", d: "Live heart rate over Bluetooth while NOOP keeps the bond. No motion data." },
    { kind: "demo", haptics: "simulated", ic: "🧪", t: "Demo", d: "A simulated sleeper, simulated strap and lights. Nothing real is touched." },
  ];
  function sourceChoices(current) {
    return SOURCES.map((s) => `<button class="choice ${current === s.kind ? "on" : ""}" data-src="${s.kind}"><span class="ic">${s.ic}</span>
      <span><span class="t">${s.t}</span> ${s.rec ? `<span class="rec">· ${s.rec}</span>` : ""}<div class="d">${s.d}</div></span></button>`).join("");
  }
  function sourceDetails(kind) {
    const su = S.setup;
    if (kind === "noop_db") {
      return `<div class="stack tight">
        ${su.noopDb ? `<div class="banner good"><span class="ico">✅</span><div>Found NOOP's data on this Mac.</div></div>` : `<div class="banner"><span class="ico">🔎</span><div>NOOP's database wasn't found yet. Open NOOP on this Mac and connect your strap. If macOS asks, give Sloop's terminal Full Disk Access.</div></div>`}
        <p style="font-weight:600;margin-top:6px">One-time: let Sloop buzz your strap through NOOP</p>
        <ol class="steps small"><li>Open the <b>Shortcuts</b> app and create a new shortcut.</li><li>Add NOOP's <b>Buzz Strap</b> action. It's the only step.</li>
          <li>Name it <b>${esc(su.shortcutName)}</b>.</li></ol>
        ${su.shortcutExists ? `<div class="banner good"><span class="ico">✅</span><div>Shortcut found.</div></div>` : su.shortcuts ? `<p class="small muted">Sloop hasn't found that shortcut yet.</p>` : `<p class="small muted">Shortcuts needs macOS, so this step will work once Sloop runs on your Mac.</p>`}
        <p class="small muted">Also turn on NOOP's own smart alarm for a couple of minutes after your Sloop deadline. It's a free extra backup on the strap itself.</p></div>`;
    }
    if (kind === "noop_push") {
      return `<div class="stack tight"><p class="small">In NOOP: <b>Settings → Experimental → Push export</b>. Paste:</p>
        <div class="copy"><code>${esc(su.pushUrl)}</code><button class="btn small ghost" data-copy="${esc(su.pushUrl)}">Copy</button></div>
        <div class="copy"><code>${esc(su.pushToken)}</code><button class="btn small ghost" data-copy="${esc(su.pushToken)}">Copy</button></div>
        <p class="small muted">Then tap "Test connection" in NOOP. Turn on the phone backup alarm here too, because Sloop can't buzz a strap that's paired to your phone.</p></div>`;
    }
    if (kind === "whoop4") {
      return `<div class="stack tight">${su.bluetooth ? "" : `<div class="banner"><span class="ico">📦</span><div>Install Bluetooth support first: <code>pip install 'sloop[bluetooth]'</code></div></div>`}
        <p class="small muted">Close NOOP and the WHOOP app on every device, keep the strap within a few metres, and Sloop will find it. Optional: paste its Bluetooth address.</p>
        <input class="input" id="src-addr" placeholder="Bluetooth address (optional)"></div>`;
    }
    if (kind === "hr_broadcast") {
      return `<p class="small muted">Turn on heart-rate broadcast for your strap in NOOP. Sloop listens without taking the strap away from NOOP. Buzzing still goes through the NOOP shortcut on a Mac.</p>`;
    }
    return `<p class="small muted">Perfect for a test drive. Switch to your real strap whenever you're ready.</p>`;
  }
  function openSourceSheet(onDone) {
    const cur = S.st.integrations.source.kind;
    let pick = cur;
    openSheet(`<h2>Your strap</h2><p class="muted small" style="margin:6px 0 14px">How should Sloop see your sleep and buzz your wrist?</p>
      <div class="stack" id="src-list">${sourceChoices(cur)}</div><div id="src-detail" style="margin-top:14px">${sourceDetails(cur)}</div>
      <div class="stack" style="margin-top:16px"><button class="btn primary" data-sheet="save">Use this</button><button class="btn ghost" data-sheet="buzz">Test buzz</button></div>`,
      async (act, root) => {
        if (act === "buzz") { const r = await api("/api/test/buzz", {}); toast(r.message, !r.ok); }
        if (act === "save") {
          const s = SOURCES.find((x) => x.kind === pick);
          const addr = $("#src-addr", root);
          const r = await api("/api/setup/source", { kind: pick, haptics: s.haptics, address: addr ? addr.value.trim() : undefined });
          toast(r.ok ? "Saved." : r.message, !r.ok);
          closeSheet(); refreshSetup(); onDone && onDone();
        }
      }, (root) => {
        $("#src-list", root).addEventListener("click", (e) => {
          const b = e.target.closest("[data-src]"); if (!b) return;
          pick = b.dataset.src;
          $$("[data-src]", root).forEach((x) => x.classList.toggle("on", x === b));
          $("#src-detail", root).innerHTML = sourceDetails(pick);
        });
      });
  }

  // --- lights ------------------------------------------------------------------------------------
  const BRANDS = [
    ["hue", "Philips Hue", "Smooth sunrise. Talks to your bridge on your Wi-Fi."],
    ["alexa", "Alexa (any light)", "For lights that only live in the Alexa app. Uses Alexa Routines."],
    ["wiz", "WiZ", "Philips WiZ and other WiZ bulbs, on your Wi-Fi."],
    ["homeassistant", "Home Assistant", "Anything Home Assistant can control: Kasa, Sengled, Nanoleaf, more."],
    ["lifx", "LIFX", "Smooth sunrise through the LIFX cloud."],
    ["govee", "Govee", "Through the Govee developer API."],
  ];
  function openLightsSheet(onDone) {
    const lights = S.setup.settings.lights || [];
    openSheet(`<h2>Lights</h2><p class="muted small" style="margin:6px 0 14px">Add the lights by your bed. Sloop turns them into a sunrise.</p>
      ${lights.length ? `<div class="card flush list" style="margin-bottom:14px">${lights.map((l) => `<div class="list-row"><div class="meta"><div class="title">${esc(l.name || l.kind)}</div><div class="sub">${esc(BRANDS.find((b) => b[0] === l.kind)?.[1] || l.kind)}</div></div>
        <button class="btn small ghost" data-del="${esc(l.id)}">Remove</button></div>`).join("")}</div>` : ""}
      <div class="stack tight">${BRANDS.map(([k, t, d]) => `<button class="choice" data-brand="${k}"><span class="ic">${ICON.bulb.replace("<svg", '<svg width="26" height="26" style="fill:none;stroke:var(--sun-2);stroke-width:1.8"')}</span><span><span class="t">${t}</span><div class="d">${d}</div></span></button>`).join("")}</div>
      <button class="btn ghost" data-sheet="close" style="margin-top:14px">Done</button>`,
      async (act) => { if (act === "close") onDone && onDone(); },
      (root) => {
        root.addEventListener("click", async (e) => {
          const del = e.target.closest("[data-del]");
          if (del) { await api("/api/setup/lights/remove", { id: del.dataset.del }); await refreshSetup(true); openLightsSheet(onDone); return; }
          const b = e.target.closest("[data-brand]");
          if (b) openBrandSheet(b.dataset.brand, onDone);
        });
      });
  }
  function openBrandSheet(kind, onDone) {
    const forms = {
      hue: `<div class="stack tight"><button class="btn ghost" data-sheet="hue-find">Find my Hue Bridge</button><div id="hue-out"></div>
        <div class="field"><label>Bridge address</label><input class="input" id="hue-ip" placeholder="192.168.1.20"></div>
        <p class="small muted">Press the round button on top of the bridge, then tap Pair within 30 seconds.</p>
        <button class="btn primary" data-sheet="hue-pair">Pair</button><div id="hue-rooms"></div></div>`,
      alexa: `<div class="stack tight"><ol class="steps small">
          <li>Create a free account at <b>voicemonkey.io</b> and enable the Voice Monkey skill in the Alexa app.</li>
          <li>In Voice Monkey, create these devices (exact names):<br>${S.setup.alexaScenes.map((s) => `<code>sloop-${esc(s.id)}</code>`).join(" ")}</li>
          <li>In the Alexa app, make one Routine per device: <i>When</i> that Voice Monkey device is pressed, <i>set</i> your bedroom lights:<br>
          ${S.setup.alexaScenes.map((s) => `<span class="small"><code>sloop-${esc(s.id)}</code> → ${esc(s.how)}</span>`).join("<br>")}</li>
          <li>Paste your Voice Monkey API token below.</li></ol>
        <div class="field"><label>Voice Monkey token</label><input class="input" id="vm-token" autocomplete="off"></div>
        <p class="small muted">Alexa-only lights change in steps, not a smooth fade. Hue, WiZ or LIFX give a smoother sunrise if you have them.</p></div>`,
      wiz: `<div class="stack tight"><button class="btn ghost" data-sheet="wiz-find">Find WiZ bulbs</button><div id="wiz-out"></div>
        <div class="field"><label>Bulb addresses (comma separated)</label><input class="input" id="wiz-ips" placeholder="192.168.1.40, 192.168.1.41"></div></div>`,
      homeassistant: `<div class="stack tight"><div class="field"><label>Home Assistant URL</label><input class="input" id="ha-url" placeholder="http://homeassistant.local:8123"></div>
        <div class="field"><label>Long-lived access token</label><input class="input" id="ha-token" autocomplete="off"></div>
        <button class="btn ghost" data-sheet="ha-load">Load my lights</button><div id="ha-out"></div></div>`,
      lifx: `<div class="stack tight"><div class="field"><label>LIFX token (cloud.lifx.com → Personal access tokens)</label><input class="input" id="lifx-token" autocomplete="off"></div>
        <div class="field"><label>Which lights</label><input class="input" id="lifx-sel" value="all" placeholder="group:Bedroom"></div></div>`,
      govee: `<div class="stack tight"><div class="field"><label>Govee API key (Govee Home app → Profile → Apply for API key)</label><input class="input" id="gv-key" autocomplete="off"></div>
        <button class="btn ghost" data-sheet="gv-load">Load my lights</button><div id="gv-out"></div></div>`,
    };
    const name = BRANDS.find((b) => b[0] === kind)[1];
    const st = { hue: {} };
    openSheet(`<h2>${esc(name)}</h2><div style="margin-top:14px">${forms[kind]}</div>
      <div class="field" style="margin-top:12px"><label>Name</label><input class="input" id="l-name" value="Bedroom"></div>
      <div class="btn-row" style="margin-top:14px"><button class="btn ghost" data-sheet="test">Test</button><button class="btn primary" data-sheet="add">Add light</button></div>`,
      async (act, root) => {
        const v = (id) => ($("#" + id, root) ? $("#" + id, root).value.trim() : "");
        const spec = () => {
          const nm = v("l-name") || name;
          if (kind === "hue") return { kind, name: nm, bridge: v("hue-ip"), username: st.hue.username || "", group: st.hue.group || null, lights: st.hue.lights || [] };
          if (kind === "alexa") return { kind, name: nm, token: v("vm-token") };
          if (kind === "wiz") return { kind, name: nm, hosts: v("wiz-ips").split(",").map((x) => x.trim()).filter(Boolean) };
          if (kind === "homeassistant") return { kind, name: nm, url: v("ha-url"), token: v("ha-token"), entities: $$("input[data-ent]:checked", root).map((x) => x.dataset.ent) };
          if (kind === "lifx") return { kind, name: nm, token: v("lifx-token"), selector: v("lifx-sel") || "all" };
          if (kind === "govee") return { kind, name: nm, api_key: v("gv-key"), devices: $$("input[data-gv]:checked", root).map((x) => JSON.parse(x.dataset.gv)) };
        };
        if (act === "hue-find") {
          const r = await api("/api/setup/discover", { kind: "hue" });
          const found = (r.found || []);
          $("#hue-out", root).innerHTML = found.length ? found.map((b) => `<button class="chip" data-ip="${esc(b.ip)}">${esc(b.ip)}</button>`).join(" ") : `<p class="small muted">No bridge found automatically. Type its address from the Hue app (Settings → Bridges).</p>`;
          $$("[data-ip]", root).forEach((c) => (c.onclick = () => ($("#hue-ip", root).value = c.dataset.ip)));
          if (found.length === 1) $("#hue-ip", root).value = found[0].ip;
        }
        if (act === "hue-pair") {
          const r = await api("/api/setup/hue/pair", { bridge: v("hue-ip") });
          if (!r.ok) return toast(r.error || r.message, true);
          st.hue.username = r.username;
          const l = await api("/api/setup/hue/list", { bridge: v("hue-ip"), username: r.username });
          if (!l.ok) return toast(l.message, true);
          $("#hue-rooms", root).innerHTML = `<div class="field"><label>Which room?</label><div class="chips">${l.groups.map((g) => `<button class="chip" data-g="${esc(g.id)}">${esc(g.name)}</button>`).join("")}</div></div>`;
          $$("[data-g]", root).forEach((c) => (c.onclick = () => { st.hue.group = c.dataset.g; $$("[data-g]", root).forEach((x) => x.classList.toggle("on", x === c)); $("#l-name", root).value = c.textContent; }));
          toast("Paired with your bridge.");
        }
        if (act === "wiz-find") {
          const r = await api("/api/setup/discover", { kind: "wiz" });
          const ips = (r.found || []).map((b) => b.ip);
          $("#wiz-out", root).innerHTML = ips.length ? `<p class="small">Found ${ips.length} bulb(s).</p>` : `<p class="small muted">None found. Enter addresses from the WiZ app.</p>`;
          if (ips.length) $("#wiz-ips", root).value = ips.join(", ");
        }
        if (act === "ha-load") {
          const r = await api("/api/setup/ha/list", { url: v("ha-url"), token: v("ha-token") });
          if (!r.ok) return toast(r.message, true);
          $("#ha-out", root).innerHTML = r.lights.map((l) => `<label class="row"><input type="checkbox" data-ent="${esc(l.id)}"> ${esc(l.name)}</label>`).join("") || "<p class='small muted'>No lights found.</p>";
        }
        if (act === "gv-load") {
          const r = await api("/api/setup/govee/list", { api_key: v("gv-key") });
          if (!r.ok) return toast(r.message, true);
          $("#gv-out", root).innerHTML = r.devices.map((d) => `<label class="row"><input type="checkbox" data-gv='${esc(JSON.stringify({ sku: d.sku, device: d.device }))}'> ${esc(d.name || d.sku)}</label>`).join("") || "<p class='small muted'>No lights found.</p>";
        }
        if (act === "test") {
          toast("Testing…");
          const r = await api("/api/setup/lights/test", { spec: spec() });
          toast(r.message, !r.ok);
        }
        if (act === "add") {
          const r = await api("/api/setup/lights/add", { spec: spec() });
          if (!r.ok) return toast(r.message, true);
          toast("Light added.");
          await refreshSetup(true);
          openLightsSheet(onDone);
        }
      });
  }

  function openPhoneSheet() {
    const p = S.setup.settings.phone;
    const suggested = p.topic || "sloop-" + Math.random().toString(36).slice(2, 10);
    openSheet(`<h2>Phone backup alarm</h2><p class="muted small" style="margin:6px 0 14px">If you sleep through the strap and lights, your phone rings too. It also carries the stay-awake check-ins.</p>
      <ol class="steps small"><li>Install the free <b>ntfy</b> app (App Store or Google Play).</li><li>Subscribe to the topic below.</li>
      <li>In ntfy settings, allow it to alert loudly for <b>max priority</b> and to break through Focus / Do Not Disturb.</li></ol>
      <div class="field" style="margin-top:12px"><label>Topic (keep it unguessable)</label><input class="input" id="ph-topic" value="${esc(suggested)}"></div>
      <div class="field"><label>Server</label><input class="input" id="ph-server" value="${esc(p.server || "https://ntfy.sh")}"></div>
      <div class="btn-row" style="margin-top:14px"><button class="btn ghost" data-sheet="off">Turn off</button><button class="btn primary" data-sheet="save">Save & test</button></div>`,
      async (act, root) => {
        if (act === "off") { await api("/api/settings", { phone: { topic: "" } }); closeSheet(); refreshSetup(); }
        if (act === "save") {
          await api("/api/settings", { phone: { topic: $("#ph-topic", root).value.trim(), server: $("#ph-server", root).value.trim() } });
          const r = await api("/api/test/phone", {});
          toast(r.message, !r.ok);
          closeSheet(); refreshSetup();
        }
      });
  }
  function openPairSheet() {
    openSheet(`<h2>Pair your phone</h2><p class="muted small" style="margin:6px 0 14px">Scan with your phone's camera while it's on the same Wi-Fi. Then use <b>Share → Add to Home Screen</b>.</p>
      <div class="qr"><img src="/api/setup/qr.svg" alt="Pairing QR code"></div>
      <div class="copy" style="margin-top:14px"><code>${esc(S.setup.pairUrl)}</code><button class="btn small ghost" data-copy="${esc(S.setup.pairUrl)}">Copy</button></div>
      <button class="btn ghost" data-sheet="close" style="margin-top:14px">Done</button>`);
  }
  function openRoutineSheet() {
    const cur = (S.setup.settings.routine.morning || [])[0] || {};
    openSheet(`<h2>Morning routine</h2><p class="muted small" style="margin:6px 0 14px">When your stay-awake guard finishes, Sloop can kick off an Alexa Routine: play the news, start the coffee, read the weather.</p>
      <div class="field"><label>Voice Monkey token</label><input class="input" id="ro-token" value="${esc(cur.token || "")}" autocomplete="off"></div>
      <div class="field"><label>Voice Monkey device</label><input class="input" id="ro-dev" value="${esc(cur.device || "sloop-morning")}"></div>
      <p class="small muted">In the Alexa app, create a Routine that runs when this Voice Monkey device is pressed.</p>
      <div class="btn-row" style="margin-top:14px"><button class="btn ghost" data-sheet="off">Turn off</button><button class="btn primary" data-sheet="save">Save</button></div>`,
      async (act, root) => {
        const morning = act === "save" ? [{ type: "alexa", token: $("#ro-token", root).value.trim(), device: $("#ro-dev", root).value.trim() }] : [];
        await api("/api/settings", { routine: { morning } });
        closeSheet(); refreshSetup();
      });
  }

  // ---------------------------------------------------------------------------------------------
  // Setup wizard
  // ---------------------------------------------------------------------------------------------
  const WIZ = ["welcome", "strap", "lights", "phone", "schedule"];
  SCREENS.wizard = {
    key: () => `${S.wizard.step}|${S.setup ? S.setupVersion : "x"}`,
    html() {
      if (!S.setup) { loadSetup(); return SCREENS.loading.html(); }
      const step = WIZ[S.wizard.step];
      const prog = `<div class="progress">${WIZ.map((_, k) => `<i class="${k <= S.wizard.step ? "on" : ""}"></i>`).join("")}</div>`;
      const nav = (next = "Continue", skip = true) => `<div class="stack" style="margin-top:8px"><button class="btn primary" data-w="next">${next}</button>${skip ? `<button class="btn quiet" data-w="next">Skip for now</button>` : ""}</div>`;
      const i = S.st.integrations;
      const body = {
        welcome: `<div class="center stack" style="padding-top:4vh"><img src="/static/icon.svg" width="88" height="88" class="logo-lg" alt="">
          <h1>Wake up on the right side of your sleep</h1>
          <p class="muted">Sloop watches your sleep through your WHOOP, wakes you in a light moment with a sunrise and a gentle buzz, then makes sure you stay up.</p></div>
          <div class="card stack tight small">
            <div class="row"><span>🌗</span><span>Finds light sleep inside your wake window, never later than your deadline</span></div>
            <div class="row"><span>🌅</span><span>Turns your bedroom lights into a slow sunrise</span></div>
            <div class="row"><span>⌚</span><span>Buzzes your wrist, gently, then more firmly</span></div>
            <div class="row"><span>🧠</span><span>A quick wake check and a stay-awake guard, so you don't drift back</span></div></div>
          ${nav("Let's set it up", false)}`,
        strap: `<h1>Connect your strap</h1><p class="muted">Pick how Sloop reaches your WHOOP. You can change this any time.</p>
          <div class="card row between"><div><div style="font-weight:650">${esc(i.source.label)}</div><div class="small muted">${esc(i.source.title)}</div></div>
          <button class="btn small ghost" data-w="source">Change</button></div>
          <div class="card row between"><div><div style="font-weight:650">Strap buzz</div><div class="small muted">${esc(i.buzzer.detail || i.buzzer.title)}</div></div>
          <button class="btn small ghost" data-w="buzz">Test</button></div>${nav()}`,
        lights: `<h1>Your lights</h1><p class="muted">Add the lights near your bed. Hue, WiZ, LIFX, Govee, Home Assistant, and any light in Alexa.</p>
          <div class="card row between"><div><div style="font-weight:650">${i.lights.length ? i.lights.map((l) => esc(l.name)).join(", ") : "No lights yet"}</div><div class="small muted">${i.lights.length ? "Ready for sunrise" : "Sloop works without lights, but the sunrise is the best part"}</div></div>
          <button class="btn small ghost" data-w="lights">${i.lights.length ? "Edit" : "Add"}</button></div>${nav()}`,
        phone: `<h1>Your phone</h1><p class="muted">Open Sloop on your phone and add it to your home screen. A loud phone backup alarm is a good idea for the first few weeks.</p>
          <div class="qr"><img src="/api/setup/qr.svg" alt="Pairing QR code"></div>
          <div class="card row between"><div><div style="font-weight:650">Phone backup alarm</div><div class="small muted">${i.phone.ok ? "On" : "Off"}</div></div>
          <button class="btn small ghost" data-w="phone">${i.phone.ok ? "Edit" : "Set up"}</button></div>${nav()}`,
        schedule: `<h1>When do you get up?</h1><p class="muted">Set your weekday deadline. Sloop will look for a light moment in the half hour before it.</p>
          <input class="input" type="time" id="w-time" value="${esc(S.setup.settings.schedule.days.mon.time)}">
          <div class="field"><label>On these days</label><div class="days" id="w-days">${DAYS.map((d, k) => `<button class="day ${S.setup.settings.schedule.days[d].on ? "on" : ""}" data-d="${d}">${DAYL[k]}</button>`).join("")}</div></div>
          ${nav("Finish", false)}`,
      }[step];
      return `<section class="screen">${prog}${body}</section>`;
    },
    mount() {
      $$("#w-days [data-d]").forEach((b) => (b.onclick = () => b.classList.toggle("on")));
      $$("[data-w]").forEach((b) => b.addEventListener("click", async () => {
        const a = b.dataset.w;
        if (a === "source") openSourceSheet(() => render());
        if (a === "buzz") { const r = await api("/api/test/buzz", {}); toast(r.message, !r.ok); }
        if (a === "lights") openLightsSheet(() => render());
        if (a === "phone") openPhoneSheet();
        if (a === "next") {
          if (WIZ[S.wizard.step] === "schedule") {
            const t = $("#w-time").value;
            const days = {};
            $$("#w-days [data-d]").forEach((x) => (days[x.dataset.d] = { on: x.classList.contains("on"), time: ["sat", "sun"].includes(x.dataset.d) ? S.setup.settings.schedule.days[x.dataset.d].time : t }));
            await api("/api/schedule", { days });
            await api("/api/setup/complete", {});
            S.forceWizard = false;
            S.tab = "tonight";
            toast("All set. Sleep well tonight.");
            S.setup = null;
            poll();
            return;
          }
          S.wizard.step++;
          render();
        }
      }));
    },
  };

  // ---------------------------------------------------------------------------------------------
  // Bottom sheet
  // ---------------------------------------------------------------------------------------------
  function openSheet(html, onAct, onMount) {
    closeSheet();
    sheetRoot.innerHTML = `<div class="sheet-backdrop"></div><div class="sheet" role="dialog" aria-modal="true"><div class="grab"></div>${html}</div>`;
    const root = $(".sheet", sheetRoot);
    S.sheet = root;
    $(".sheet-backdrop", sheetRoot).onclick = closeSheet;
    root.addEventListener("click", async (e) => {
      const cp = e.target.closest("[data-copy]");
      if (cp) { try { await navigator.clipboard.writeText(cp.dataset.copy); toast("Copied."); } catch (err) { toast("Select and copy it manually."); } return; }
      const b = e.target.closest("[data-sheet]");
      if (!b) return;
      if (b.dataset.sheet === "close" && !onAct) return closeSheet();
      if (onAct) {
        b.disabled = true;
        try { await onAct(b.dataset.sheet, root); } finally { b.disabled = false; }
        if (b.dataset.sheet === "close") closeSheet();
      }
    });
    onMount && onMount(root);
  }
  function closeSheet() { sheetRoot.innerHTML = ""; S.sheet = null; }
  document.addEventListener("keydown", (e) => e.key === "Escape" && closeSheet());

  // ---------------------------------------------------------------------------------------------
  // Boot
  // ---------------------------------------------------------------------------------------------
  if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});
  connect();
})();
