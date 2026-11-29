import { S, $, api, asDate, clock, dur, hm, nowMs, refresh, sheet, closeSheet, toast, STAGE } from "../core.js";
import { I, chart, holdButton } from "../components.js";
import { hypnoPoints, STAGE_LABELS, axisFor } from "./parts.js";
import { openEvidence } from "./science.js";

let idle = null, wakeLock = null, lastChartKey = "";

const ORDER = [["deep", "Deep"], ["light", "Light"], ["rem", "REM"], ["wake", "Awake"]];

// The live verdict: what Sloop sees this minute, and what it is going to do about it.
function live(root, st, n) {
  const est = n.estimate;
  const fresh = est && est.hasSignal && n.dataAgeS != null && n.dataAgeS < 240;
  const now = nowMs() / 1000;
  const inWindow = st.phase === "window";
  const pastWake = now >= n.deadline_ts;
  let pill = "Watching", tone = "", verdict, sub;
  if (!fresh) {
    verdict = n.dataAgeS == null ? "Waiting for your strap" : "No fresh data";
    sub = n.decision && inWindow ? n.decision.detail
      : "Sloop never wakes you on a guess while your last reading was deep sleep. Your wake time still holds.";
    pill = "No signal";
  } else if (est.probs.deep >= 0.5) {
    pill = "Holding"; tone = "hold";
    verdict = "You're in deep sleep";
    sub = pastWake ? (n.decision ? n.decision.detail : "")
      : inWindow ? "Sloop won't wake you until it passes. Waking from deep sleep is what makes mornings groggy."
        : "Deep sleep is restoring you. Nothing to do.";
  } else if (est.stirring || est.probs.light + est.probs.wake >= 0.55) {
    pill = inWindow ? "Ready" : "Watching"; tone = inWindow ? "go" : "";
    verdict = est.stirring ? "You're stirring" : "You're in light sleep";
    sub = inWindow ? "A good moment to wake you. Sloop confirms over two minutes, then starts the sunrise."
      : `Your window opens at ${clock(asDate(n.effective_start_ts || n.window_start_ts))}.`;
  } else {
    verdict = "You're in REM sleep";
    sub = inWindow ? "Sloop prefers light sleep, and accepts the end of REM late in your window." : "Dreaming. Sloop is watching.";
  }
  if (n.decision && inWindow && fresh && tone !== "hold") sub = n.decision.detail;
  const pillEl = $("#n-pill", root);
  pillEl.textContent = pill;
  pillEl.className = `decision-pill ${tone}`;
  $("#n-verdict", root).textContent = verdict;
  $("#n-verdict-sub", root).textContent = sub;
  const probs = est && est.probs ? est.probs : null;
  $("#n-probs", root).innerHTML = ORDER.map(([k, l]) => {
    const v = probs && fresh ? Math.round(probs[k] * 100) : 0;
    return `<div class="prob"><span>${l}</span><span class="track"><i class="${k}" style="width:${v}%"></i></span><span class="tnum">${probs && fresh ? v + "%" : "–"}</span></div>`;
  }).join("");
}

function poke() {
  document.body.classList.remove("dim");
  clearTimeout(idle);
  idle = setTimeout(() => document.body.classList.add("dim"), 12000);
}

async function lock() {
  try { if ("wakeLock" in navigator && !wakeLock) wakeLock = await navigator.wakeLock.request("screen"); } catch { /* optional */ }
}

function nowLine(n) {
  const est = n.estimate;
  const fresh = est && n.dataAgeS != null && n.dataAgeS < 600;
  if (!fresh) return n.dataAgeS == null ? "Waiting for your strap" : "Following your cycles";
  return !n.onsetTs && est.stage === "wake" ? "Drifting off" : STAGE[est.stage];
}

function headFor(p, n, now) {
  if (p) return { title: STAGE[p.stage], sub: `${clock(asDate(p.x))} – ${clock(asDate(p.x2))} · estimate` };
  if (!n.onsetTs) return { title: "Not asleep yet", sub: "Sloop will notice when you drift off" };
  const mins = Math.max(0, Math.round((now - n.onsetTs) / 60));
  return { title: `${dur(mins)} asleep`, sub: n.dataAgeS != null && n.dataAgeS < 600 ? "Drag across the chart to see each stage"
    : `Last strap data ${Math.round((n.dataAgeS || 0) / 60)} min ago, so Sloop follows your cycle timing` };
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
        <section class="card" id="n-live">
          <div class="row between"><span class="label">Right now</span><span class="decision-pill" id="n-pill"></span></div>
          <div class="h2" id="n-verdict" style="margin:12px 0 4px"></div>
          <p class="small muted" id="n-verdict-sub"></p>
          <div class="probs" id="n-probs"></div>
        </section>
        <section class="card">
          <div class="chart-head"><div class="v" id="n-head">—</div><div class="s" id="n-headsub"></div></div>
          <div id="n-chart" style="margin-top:10px"></div>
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
    const h = headFor(null, n, nowMs() / 1000);
    $("#n-now", root).innerHTML = `<span class="pulse"></span><span>${nowLine(n)}</span>`;
    if (!$("#n-head", root)._scrub) { $("#n-head", root).textContent = h.title; $("#n-headsub", root).textContent = h.sub; }
    $("#n-decision", root).textContent = n.onsetTs ? `Asleep since ${clock(asDate(n.onsetTs))}.` : "Sloop will notice when you fall asleep.";
    live(root, st, n);
    const runs = n.hypnogram || [];
    const ck = runs.length + ":" + (runs.length ? runs[runs.length - 1][1] : 0);
    if (ck !== lastChartKey) {
      lastChartKey = ck;
      const start = n.bed_ts || n.started_ts;
      chart($("#n-chart", root), {
        points: hypnoPoints(runs), step: true, yMin: 0, yMax: 3, height: 120, live: true,
        bands: [{ from: ws, to: n.deadline_ts }], marks: [{ x: n.deadline_ts }], yLabels: STAGE_LABELS, gutter: 48,
        axis: axisFor(start, n.deadline_ts),
        onScrub: (p) => {
          const el = $("#n-head", root);
          el._scrub = !!p;
          const hh = headFor(p, n, nowMs() / 1000);
          el.textContent = hh.title;
          $("#n-headsub", root).textContent = hh.sub;
        },
      });
    }
    $("#n-audio", root).innerHTML = S.audioOn ? "" : `<div class="note">${I.sparkle}<div>Tap anywhere so this phone can play a gentle wake sound too. Keep it charging with the screen on.</div></div>`;
  },
};
