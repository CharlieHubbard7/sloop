import { S, $, api, asDate, clock, hm, nowMs, refresh, sheet, closeSheet, toast, STAGE } from "../core.js";
import { I, chart, holdButton } from "../components.js";
import { hypnoPoints, STAGE_LABELS, axisFor } from "./parts.js";
import { openEvidence } from "./science.js";

let idle = null, wakeLock = null, lastChartKey = "";

function poke() {
  document.body.classList.remove("dim");
  clearTimeout(idle);
  idle = setTimeout(() => document.body.classList.add("dim"), 12000);
}

async function lock() {
  try { if ("wakeLock" in navigator && !wakeLock) wakeLock = await navigator.wakeLock.request("screen"); } catch { /* optional */ }
}

function headFor(p, n) {
  if (!p) {
    const est = n.estimate;
    const fresh = est && n.dataAgeS != null && n.dataAgeS < 600;
    const title = !fresh ? (n.dataAgeS == null ? "Waiting for your strap" : "Following your cycles")
      : !n.onsetTs && est.stage === "wake" ? "Drifting off" : STAGE[est.stage];
    const sub = fresh ? `Now · estimated from heart rate${n.estimate && n.estimate.hasSignal ? ", HRV" : ""} and movement`
      : n.dataAgeS == null ? "Sloop starts drawing your night as soon as data arrives" : `Last data ${Math.round(n.dataAgeS / 60)} min ago`;
    return { title, sub };
  }
  return { title: STAGE[p.stage], sub: `${clock(asDate(p.x))} – ${clock(asDate(p.x2))} · estimate` };
}

export default {
  key: () => S.st.phase,
  html() {
    const n = S.st.night;
    return `<div class="page full night-wrap" style="gap:0">
      <div class="topbar dimmable"><div class="wordmark">${I.sail}Sloop</div>${S.st.demo ? `<span class="demo-tag">Demo · ${Math.round(S.st.speed)}×</span>` : ""}</div>
      <div style="flex:1;display:flex;flex-direction:column;justify-content:center;gap:18px;padding:6vh 0 3vh">
        <div class="night-clock" id="n-clock">--:--</div>
        <div style="text-align:center" class="dimmable">
          <div class="stage-now" id="n-now"><span class="pulse"></span><span>Listening</span></div>
          <div class="small faint" style="margin-top:8px" id="n-sub"></div>
        </div>
      </div>
      <div class="stack-lg dimmable">
        <section class="card">
          <div class="chart-head"><div class="v" id="n-head">—</div><div class="s" id="n-headsub"></div></div>
          <div id="n-chart" style="margin-top:10px;padding-left:44px"></div>
          <p class="small muted" id="n-decision" style="margin-top:14px"></p>
          <button class="link small" data-act="why" style="margin-top:10px">How Sloop reads your sleep</button>
        </section>
        <div id="n-audio"></div>
        <div class="row">
          <button class="btn outline grow" data-act="up">${I.sun}I'm up</button>
          <button class="btn secondary grow" data-act="cancel">Cancel alarm</button>
        </div>
      </div>
    </div>`;
  },
  mount(root) {
    lastChartKey = "";
    lock();
    poke();
    ["pointerdown", "keydown"].forEach((ev) => document.addEventListener(ev, poke, { passive: true }));
    root.onclick = async (e) => {
      const b = e.target.closest("[data-act]");
      if (!b) return;
      if (b.dataset.act === "why") openEvidence(["autonomic", "wearable-staging", "deep-sleep-inertia", "arousal"]);
      if (b.dataset.act === "up") {
        const r = await api("/api/wake-now", {});
        if (!r.ok) toast(r.message, true);
        refresh();
      }
      if (b.dataset.act === "cancel") {
        sheet(`<div class="h2">Cancel this alarm?</div><p class="body" style="margin:6px 0 22px">Sloop won't wake you this morning.</p>
          <div class="stack"><button class="btn accent" id="hold-cancel">Hold to cancel</button><button class="btn text" data-act="close" style="align-self:center">Keep it</button></div>`,
        { onMount: (el) => holdButton($("#hold-cancel", el), 900, async () => { await api("/api/skip", {}); closeSheet(); refresh(); }) });
      }
    };
  },
  unmount() {
    clearTimeout(idle);
    document.body.classList.remove("dim");
    ["pointerdown", "keydown"].forEach((ev) => document.removeEventListener(ev, poke));
    if (wakeLock) { wakeLock.release().catch(() => {}); wakeLock = null; }
  },
  update(root) {
    const st = S.st, n = st.night;
    if (!n || !$("#n-clock", root)) return;
    $("#n-clock", root).textContent = hm(new Date(nowMs()));
    const ws = n.effective_start_ts || n.window_start_ts;
    $("#n-sub", root).textContent = st.phase === "window"
      ? `Wake window open · up by ${clock(asDate(n.deadline_ts))}`
      : `Up by ${clock(asDate(n.deadline_ts))} · gentle from ${clock(asDate(ws))}`;
    const h = headFor(null, n);
    $("#n-now", root).innerHTML = `<span class="pulse"></span><span>${h.title}</span>`;
    if (!$("#n-head", root)._scrub) { $("#n-head", root).textContent = h.title; $("#n-headsub", root).textContent = h.sub; }
    const dec = n.decision && st.phase === "window" ? n.decision.detail
      : n.onsetTs ? `Asleep since ${clock(asDate(n.onsetTs))}. Sloop watches for the end of a cycle.`
        : "Sloop will notice when you fall asleep.";
    $("#n-decision", root).textContent = dec;
    const runs = n.hypnogram || [];
    const ck = runs.length + ":" + (runs.length ? runs[runs.length - 1][1] : 0);
    if (ck !== lastChartKey) {
      lastChartKey = ck;
      const start = n.bed_ts || n.started_ts;
      chart($("#n-chart", root), {
        points: hypnoPoints(runs), step: true, yMin: 0, yMax: 3, height: 120, live: true,
        bands: [{ from: ws, to: n.deadline_ts }], marks: [{ x: n.deadline_ts }], yLabels: STAGE_LABELS.map((l) => ({ ...l })),
        axis: axisFor(start, n.deadline_ts),
        onScrub: (p) => {
          const el = $("#n-head", root);
          el._scrub = !!p;
          const hh = headFor(p, n);
          el.textContent = hh.title;
          $("#n-headsub", root).textContent = hh.sub;
        },
      });
      // keep the y labels inside the padded area
      root.querySelectorAll("#n-chart .ylab").forEach((l) => (l.style.left = "-44px"));
    }
    $("#n-audio", root).innerHTML = S.audioOn ? "" : `<div class="note">${I.sparkle}<div>Tap anywhere so this phone can play a gentle wake sound too. Keep it charging with the screen on.</div></div>`;
  },
};
