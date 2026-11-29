import { S, $, api, asDate, clock, dayWord, dur, esc, hm, ampm, nowMs, refresh, sheet, closeSheet, toast, haptic } from "../core.js";
import { I, keypad, segmented, slideToConfirm, holdButton } from "../components.js";
import { openEvidence } from "./science.js";
import { readiness } from "./parts.js";

function cyclesSVG(plan, prof) {
  const W = 600, H = 54, top = 6;
  const total = prof.latencyMin + plan.sleepMin;
  const x = (min) => (min / total) * W;
  let d = `M0,${top} H${x(prof.latencyMin).toFixed(1)}`;
  const c = plan.sleepMin / plan.cycles;
  for (let i = 0; i < plan.cycles; i++) {
    const a = prof.latencyMin + i * c, b = a + c;
    const depth = (H - top - 4) * Math.max(0.28, 1 - i * 0.17); // deep sleep shrinks across the night
    const xa = x(a), xb = x(b), w = xb - xa;
    d += ` C${(xa + w * 0.18).toFixed(1)},${top + depth} ${(xa + w * 0.42).toFixed(1)},${top + depth} ${(xa + w * 0.55).toFixed(1)},${top + depth * 0.82}`;
    d += ` S${(xa + w * 0.86).toFixed(1)},${top} ${xb.toFixed(1)},${top}`;
  }
  return `<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" aria-hidden="true">
    <defs><linearGradient id="cyc" x1="0" x2="0" y1="0" y2="1"><stop offset="0" stop-color="var(--accent)" stop-opacity=".2"/>
    <stop offset="1" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>
    <path d="${d} V${H} H0 Z" fill="url(#cyc)"/><path d="${d}" fill="none" stroke="var(--accent)" stroke-width="2" vector-effect="non-scaling-stroke" stroke-linecap="round"/>
    </svg><span class="end"></span>`;
}

export default {
  key() {
    const st = S.st, i = st.integrations;
    return JSON.stringify([st.phase, st.alarm, st.graceMin, st.plan && [st.plan.bedtime, st.plan.cycles], st.tonight, st.profile.debtMin >= 60,
      i.source.ok, i.buzzer.ok, i.phone.ok, i.lights.map((l) => l.ok)]);
  },
  html() {
    const st = S.st, a = st.alarm, p = st.plan, prof = st.profile;
    const top = `<div class="topbar"><div class="wordmark">${I.sail}Sloop</div>
      <div class="row">${st.demo ? `<span class="demo-tag">Demo</span>` : ""}<button class="iconbtn" data-go="science" aria-label="The science">${I.flask}</button></div></div>`;
    if (!a) {
      return `<div class="page">${top}<div class="hero"><div class="label">No alarm set</div>
        <div class="h1" style="margin:14px 0 10px">Sleep in. Or set a time.</div>
        <p class="body">Turn on a day in your schedule, or set a one-off wake time for tomorrow.</p></div>
        <button class="btn primary" data-act="time">Set a wake time</button>${readiness(st)}</div>`;
    }
    const dl = asDate(a.deadline), ws = asDate(a.windowStart);
    const grace = (S.st.graceMin ?? 10);
    const skipped = st.tonight && st.tonight.skip ? new Date(st.tonight.for_date + "T12:00:00") : null;
    const notes = [];
    if (st.phase === "winddown") notes.push(`<div class="note warm">${I.moon}<div><b>Wind-down is on.</b> Your lights are drifting warm and dim. Bright evening light delays melatonin by about 90 minutes.</div></div>`);
    if (prof.debtMin >= 60) notes.push(`<div class="note">${I.sparkle}<div>You're about <b>${dur(prof.debtMin)}</b> behind on sleep this week, so Sloop will only use the back half of your window and give you that time back.</div></div>`);
    if (skipped) notes.push(`<div class="note"><div class="grow">No alarm ${esc(dayWord(skipped))}. Enjoy the lie-in.</div><button class="link" data-act="unskip">Undo</button></div>`);
    return `<div class="page">
      ${top}
      <section class="hero">
        <div class="label">Wake by · ${esc(dayWord(dl))}${a.oneOff ? " · one time" : ""}</div>
        <button class="display tnum" data-act="time" aria-label="Wake time ${clock(dl)}. Tap to change.">${hm(dl)}<span class="ampm">${ampm(dl)}</span></button>
        <div class="meta"><span>Gentle wake from ${clock(ws)}</span><i class="sep"></i><span>${a.windowMin}-minute window</span></div>
        ${grace ? `<p class="small faint" style="margin-top:8px">If you're in deep sleep at ${clock(dl)}, Sloop waits up to ${grace} more minutes for it to pass.</p>` : ""}
      </section>
      ${notes.join("")}
      ${p ? `<section class="card">
        <div class="row between"><span class="label">Tonight's plan</span><button class="link small" data-act="why">Why</button></div>
        <div class="h2" style="margin-top:10px">Lights out by ${clock(p.bedtime)}</div>
        <div class="plan-line">${cyclesSVG(p, prof)}</div>
        <div class="row between small faint"><span>${clock(p.bedtime)}</span><span>${p.cycles} cycles · ${dur(p.sleepMin)}</span><span>${clock(p.aimWake)}</span></div>
        <p class="body small" style="margin-top:14px">${esc(p.note)}</p>
      </section>` : ""}
      ${readiness(st)}
      <div class="dock">
        <div id="slide"></div>
        <button class="btn text" data-act="skip" style="align-self:center">Skip ${esc(dayWord(dl))}'s alarm</button>
      </div>
    </div>`;
  },
  mount(root) {
    const s = $("#slide", root);
    if (s) slideToConfirm(s, { label: "Slide to sleep", onConfirm: goToBed });
    root.onclick = async (e) => {
      const go = e.target.closest("[data-go]");
      if (go) return window.sloopGo(S.tab, go.dataset.go);
      const b = e.target.closest("[data-act]");
      if (!b) return;
      const act = b.dataset.act;
      if (act === "time") timeSheet();
      if (act === "why") openEvidence(["cycles", "latency", "need"]);
      if (act === "unskip") { await api("/api/tonight", { clear: true }); refresh(); }
      if (act === "skip") skipSheet();
      if (act === "conn") window.sloopGo("settings");
    };
  },
};

async function goToBed() {
  const r = await api("/api/bed", {});
  if (!r.ok) return toast(r.message || "Couldn't start the night", true);
  toast("Sleep well");
  refresh();
}

function skipSheet() {
  const dl = asDate(S.st.alarm.deadline);
  sheet(`<div class="h2">Skip ${esc(dayWord(dl))}?</div>
    <p class="body" style="margin:6px 0 22px">Sloop won't wake you ${esc(dayWord(dl))}. Your schedule picks up again the morning after.</p>
    <div class="stack"><button class="btn accent" id="hold-skip">Hold to skip</button><button class="btn text" data-act="close" style="align-self:center">Keep my alarm</button></div>`,
  { onMount: (el) => holdButton($("#hold-skip", el), 900, async () => {
    const r = await api("/api/skip", {});
    closeSheet();
    toast(r.ok ? "Alarm skipped" : r.message, !r.ok);
    refresh();
  }) });
}

export function timeSheet() {
  const st = S.st;
  const cur = st.alarm ? asDate(st.alarm.deadline) : new Date(nowMs() + 9 * 3600e3);
  let chosen = { h: cur.getHours(), m: cur.getMinutes() };
  let win = st.alarm ? st.alarm.windowMin : 30;
  sheet(`<div class="label" style="text-align:center">Wake by</div>
    <div id="kp"></div>
    <div class="field" style="margin-top:14px"><span>Gentle wake window</span><div id="win"></div></div>
    <p class="small faint" style="margin:10px 2px 18px">Sloop looks for a light moment in the window and never wakes you later than this time.</p>
    <div class="stack"><button class="btn primary" data-act="save">Set for tomorrow</button>
    <button class="btn text" data-act="weekly" style="align-self:center">Edit weekly schedule</button>
    ${st.tonight ? `<button class="btn text" data-act="reset" style="align-self:center">Use my normal schedule</button>` : ""}</div>`, {
    onMount: (el) => {
      keypad($("#kp", el), { initial: cur, onChange: (v) => { chosen = v; $("[data-act=save]", el).disabled = !v; } });
      segmented($("#win", el), [[20, "20 min"], [30, "30 min"], [45, "45 min"]], win, (v) => (win = +v));
    },
    onAction: async (act) => {
      if (act === "save" && chosen) {
        if (!st.alarm || win !== st.alarm.windowMin) await api("/api/schedule", { window_min: win });
        const base = new Date(nowMs());
        const t = new Date(base.getFullYear(), base.getMonth(), base.getDate(), chosen.h, chosen.m);
        if (t <= base) t.setDate(t.getDate() + 1);
        const pad = (n) => String(n).padStart(2, "0");
        const r = await api("/api/tonight", { time: `${pad(chosen.h)}:${pad(chosen.m)}`,
          for_date: `${t.getFullYear()}-${pad(t.getMonth() + 1)}-${pad(t.getDate())}` });
        closeSheet();
        haptic([8, 30, 8]);
        toast(r.ok ? `Up by ${clock(t)} ${dayWord(t)}` : r.message, !r.ok);
        refresh();
      }
      if (act === "weekly") { closeSheet(); window.sloopGo("settings"); }
      if (act === "reset") { await api("/api/tonight", { clear: true }); closeSheet(); refresh(); }
    },
  });
}
