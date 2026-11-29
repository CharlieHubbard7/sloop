import { S, $, $$, api, asDate, clock, dur, esc, haptic, longDate, mmss, refresh, STAGE, toast } from "../core.js";
import { I, chart } from "../components.js";
import { hypnoPoints, STAGE_LABELS, axisFor } from "./parts.js";

export function headline(m) {
  if (!m.wakeTs) return "Good morning.";
  if (m.reason === "manual") return "You got up on your own.";
  if (m.reason === "deadline") return "Up at your wake time.";
  const where = { stirring: "as you were stirring", light: "from light sleep", rem_end: "as a dream phase ended", cycle_end: "at the end of a cycle" }[m.reason] || "gently";
  return m.minutesEarly > 0 ? `Woken ${where}, ${m.minutesEarly} minutes early.` : `Woken ${where}.`;
}

export function briefBody(m, id = "m") {
  const sm = m.stageMin || {};
  const tot = Object.values(sm).reduce((a, b) => a + b, 0) || 1;
  const bars = ["deep", "light", "rem", "wake"].map((k) => `<div class="bar"><span class="muted">${STAGE[k].replace(" sleep", "")}</span>
    <span class="track"><span class="fill ${k === "deep" ? "deep" : ""}" style="width:${(100 * (sm[k] || 0)) / tot}%;display:block"></span></span>
    <span class="tnum" style="text-align:right">${dur(sm[k] || 0)}</span></div>`).join("");
  return `
    ${m.stageMin ? `<section class="card">
      <div class="chart-head"><div class="v" id="${id}-head">${dur(m.sleepMin)} asleep</div><div class="s" id="${id}-sub">${m.onsetTs ? `${clock(asDate(m.onsetTs))} to ${clock(asDate(m.wakeTs))}` : ""}</div></div>
      <div id="${id}-chart" style="margin-top:10px;padding-left:44px"></div>
    </section>` : ""}
    <section class="stats">
      <div class="stat"><div class="v">${m.cycles ?? "–"}</div><div class="l">Sleep cycles</div></div>
      <div class="stat"><div class="v">${m.upInS != null ? mmss(m.upInS) : "–"}</div><div class="l">To get up</div></div>
      <div class="stat"><div class="v">${dur(sm.deep)}</div><div class="l">Deep sleep (est.)</div></div>
      <div class="stat"><div class="v">${m.relapses || 0}</div><div class="l">Fell back asleep</div></div>
    </section>
    ${m.stageMin ? `<section class="card"><div class="label" style="margin-bottom:16px">Stages · estimated</div><div class="bars">${bars}</div></section>` : ""}`;
}

export function mountBrief(root, m, id = "m") {
  const el = $(`#${id}-chart`, root);
  if (!el || !m.hypnogram) return;
  const start = m.bedTs || (m.hypnogram[0] && m.hypnogram[0][0]);
  chart(el, {
    points: hypnoPoints(m.hypnogram), step: true, yMin: 0, yMax: 3, height: 120,
    bands: [{ from: m.windowStart, to: m.deadline }], marks: m.wakeTs ? [{ x: m.wakeTs }] : [],
    yLabels: STAGE_LABELS, axis: axisFor(start, Math.max(m.deadline, m.wakeTs || 0)),
    onScrub: (p) => {
      $(`#${id}-head`, root).textContent = p ? STAGE[p.stage] : `${dur(m.sleepMin)} asleep`;
      $(`#${id}-sub`, root).textContent = p ? `${clock(asDate(p.x))} – ${clock(asDate(p.x2))}` : (m.onsetTs ? `${clock(asDate(m.onsetTs))} to ${clock(asDate(m.wakeTs))}` : "");
    },
  });
  root.querySelectorAll(`#${id}-chart .ylab`).forEach((l) => (l.style.left = "-44px"));
}

export default {
  key: () => { const m = S.st.morning || {}; return `${m.id}|${m.feel}|${m.complete}`; },
  html() {
    const m = S.st.morning;
    if (!m) return `<div class="page"><div class="h1">Good morning.</div></div>`;
    const plan = S.st.plan;
    return `<div class="page">
      <div class="topbar"><div class="wordmark">${I.sail}Sloop</div>${S.st.demo ? `<span class="demo-tag">Demo</span>` : ""}</div>
      <header class="stack">
        <div class="label">${esc(longDate(asDate(m.wakeTs || S.st.now)))}</div>
        <h1 class="h1">${esc(headline(m))}</h1>
        <p class="body">${esc(m.reasonText || "")}</p>
      </header>
      ${briefBody(m)}
      <section class="card">
        <div class="h3">How do you feel?</div>
        <p class="small muted" style="margin:4px 0 16px">Over time, Sloop shows whether gentle wake-ups really feel better for you.</p>
        <div class="feel" id="feel">${[1, 2, 3, 4, 5].map((n) => `<button data-f="${n}" class="${m.feel === n ? "on" : ""}" aria-label="${n} of 5">${n}</button>`).join("")}</div>
        <div class="feel-ends"><span>Groggy</span><span>Sharp</span></div>
      </section>
      ${plan ? `<section class="card tight row"><span class="accent">${I.moon}</span><div class="grow"><div class="small muted">Tonight, lights out by</div>
        <div class="h3">${clock(plan.bedtime)}</div></div></section>` : ""}
      <button class="btn primary" data-act="done">Start my day</button>
    </div>`;
  },
  mount(root) {
    const m = S.st.morning;
    if (m) mountBrief(root, m);
    root.onclick = async (e) => {
      const f = e.target.closest("[data-f]");
      if (f) {
        haptic(8);
        $$("#feel button", root).forEach((b) => b.classList.toggle("on", b === f));
        await api("/api/feel", { id: m.id, feel: +f.dataset.f });
        toast("Noted");
        return;
      }
      if (e.target.closest("[data-act=done]")) { await api("/api/finish", {}); refresh(); }
    };
  },
};
