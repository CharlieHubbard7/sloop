import { S, $, $$, api, asDate, clock, dur, esc, mmss, nowMs, sheet } from "../core.js";
import { I, chart, roll, rollTo } from "../components.js";
import { headline, briefBody, mountBrief } from "./morning.js";

const RANGES = [["1W", 7], ["1M", 30], ["3M", 90], ["ALL", 3650]];
let range = 30;

async function load() {
  const r = await api("/api/history");
  if (r.ok) { S.history = r; window.sloopGo("history"); }
}

function windowed(mornings) {
  const cutoff = nowMs() / 1000 - range * 86400;
  return mornings.filter((m) => m.wakeTs && (range > 1000 || m.wakeTs >= cutoff)).slice().reverse();
}

function summary(list) {
  const good = list.filter((m) => m.goodWake).length;
  return list.length ? Math.round((100 * good) / list.length) : null;
}

export default {
  key: () => (S.history ? `h${S.history.mornings.length}` : "loading"),
  html() {
    const top = `<div class="topbar"><div class="wordmark">${I.sail}Sloop</div>${S.st.demo ? `<span class="demo-tag">Demo</span>` : ""}</div>`;
    if (!S.history) { load(); return `<div class="page">${top}<div class="skeleton" style="height:120px"></div><div class="skeleton" style="height:220px"></div></div>`; }
    const done = S.history.mornings.filter((m) => m.wakeTs);
    if (!done.length) {
      return `<div class="page">${top}<header class="stack"><div class="label">Mornings</div>
        <div class="h1">Your mornings will live here.</div>
        <p class="body">After a few nights you'll see how often Sloop catches you in light sleep, how fast you get up, and whether gentle wake-ups actually feel better for you.</p></header></div>`;
    }
    const st = S.history.stats;
    const feel = st.feelSmart && st.feelDeadline
      ? `<div class="note warm">${I.chart}<div>You rate gentle wake-ups <b>${st.feelSmart}</b> out of 5 and deadline wake-ups <b>${st.feelDeadline}</b>.</div></div>` : "";
    return `<div class="page">
      ${top}
      <header>
        <div class="label">Woken in light sleep</div>
        <div class="display tnum" id="h-big" style="font-size:84px;margin-top:8px">${roll(String(summary(windowed(done)) ?? 0))}<span class="ampm">%</span></div>
        <div class="meta" id="h-sub"></div>
      </header>
      <section>
        <div class="chart-head"><div class="v" id="h-head"></div><div class="s" id="h-hsub"></div></div>
        <div id="h-chart" style="margin-top:6px"></div>
        <div class="ranges" id="h-ranges">${RANGES.map(([l, d]) => `<button data-r="${d}" class="${d === range ? "on" : ""}">${l}</button>`).join("")}</div>
      </section>
      <section class="stats">
        <div class="stat"><div class="v">${dur(st.avgSleepMin)}</div><div class="l">Average sleep</div></div>
        <div class="stat"><div class="v">${st.avgUpS != null ? mmss(st.avgUpS) : "–"}</div><div class="l">Average time to get up</div></div>
        <div class="stat"><div class="v">${st.streak}</div><div class="l">Up first time, in a row</div></div>
        <div class="stat"><div class="v">${st.mornings}</div><div class="l">Mornings with Sloop</div></div>
      </section>
      ${feel}
      <section class="card flush">${done.map((m) => {
        const d = asDate(m.wakeTs);
        const tag = m.goodWake ? `<span class="chip" style="color:var(--accent);background:var(--accent-soft)">${m.minutesEarly} min early</span>`
          : `<span class="chip">${m.reason === "manual" ? "On your own" : "Wake time"}</span>`;
        return `<button class="list-row" data-m="${m.id}"><span class="grow"><div class="t">${d.toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })}
          <span class="faint" style="font-weight:400">· ${clock(d)}</span></div><div class="s">${m.sleepMin ? dur(m.sleepMin) + " asleep" : "No sleep data"}${m.feel ? ` · felt ${m.feel}/5` : ""}${m.relapses ? ` · ${m.relapses} relapse` : ""}</div></span>${tag}${I.chev}</button>`;
      }).join("")}</section>
    </div>`;
  },
  mount(root) {
    if (!S.history || !$("#h-chart", root)) return;
    draw(root);
    root.onclick = async (e) => {
      const r = e.target.closest("[data-r]");
      if (r) {
        range = +r.dataset.r;
        $$("#h-ranges button", root).forEach((b) => b.classList.toggle("on", b === r));
        draw(root);
        return;
      }
      const row = e.target.closest("[data-m]");
      if (row) {
        const res = await api(`/api/morning/${row.dataset.m}`);
        if (!res.ok) return;
        const m = res.morning;
        const el = sheet(`<div class="label">${esc(asDate(m.wakeTs).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" }))}</div>
          <div class="h2" style="margin:8px 0 18px">${esc(headline(m))}</div><div class="stack-lg">${briefBody(m, "d")}</div>`);
        mountBrief(el, m, "d");
      }
    };
  },
};

function draw(root) {
  const list = windowed(S.history.mornings);
  const pct = summary(list);
  const big = $("#h-big .roll", root);
  if (big) rollTo(big, String(pct ?? 0));
  $("#h-sub", root).innerHTML = `<span>${list.length} morning${list.length === 1 ? "" : "s"}</span><i class="sep"></i><span>${RANGES.find((r) => r[1] === range)[0] === "ALL" ? "all time" : "last " + RANGES.find((r) => r[1] === range)[0]}</span>`;
  const pts = list.filter((m) => m.upInS != null).map((m) => ({ x: m.wakeTs, y: m.upInS, m }));
  const defHead = () => {
    const avg = pts.length ? pts.reduce((a, p) => a + p.y, 0) / pts.length : null;
    $("#h-head", root).textContent = avg != null ? `${mmss(avg)} to get up` : "Time to get up";
    $("#h-hsub", root).textContent = "Average, from alarm to passing the wake check";
  };
  defHead();
  if (pts.length < 2) { $("#h-chart", root).innerHTML = `<p class="small faint" style="padding:30px 0;text-align:center">The trend appears after a couple of mornings.</p>`; return; }
  chart($("#h-chart", root), {
    points: pts, height: 150, yMin: 0,
    onScrub: (p) => {
      if (!p) return defHead();
      $("#h-head", root).textContent = `${mmss(p.y)} to get up`;
      $("#h-hsub", root).textContent = `${asDate(p.x).toLocaleDateString(undefined, { weekday: "short", month: "short", day: "numeric" })} · ${p.m.goodWake ? "gentle wake" : "wake time"}`;
    },
  });
}
