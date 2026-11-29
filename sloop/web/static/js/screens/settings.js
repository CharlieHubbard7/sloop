import { S, $, $$, api, esc, refresh, sheet, closeSheet, toast } from "../core.js";
import { I, segmented } from "../components.js";
import { loadSetup, strapSheet, lightsSheet, phoneSheet, pairSheet, routineSheet } from "./connections.js";

const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const DAYL = ["M", "T", "W", "T", "F", "S", "S"];
const FULL = { mon: "Monday", tue: "Tuesday", wed: "Wednesday", thu: "Thursday", fri: "Friday", sat: "Saturday", sun: "Sunday" };
let version = 0;

const toggle = (key, t, s, on) => `<label class="list-row" style="cursor:pointer"><span class="grow"><div class="t">${t}</div><div class="s" style="white-space:normal">${s}</div></span>
  <span class="switch"><input type="checkbox" data-tog="${key}" ${on ? "checked" : ""}><span></span></span></label>`;
const nav = (act, ic, t, s, dot) => `<button class="list-row" data-open="${act}"><span class="faint" style="width:22px;display:grid;place-items:center">${ic}</span>
  <span class="grow"><div class="t">${t}</div><div class="s">${esc(s)}</div></span>${dot != null ? `<span class="dot ${dot}"></span>` : ""}${I.chev}</button>`;

async function reload() { await loadSetup(); version++; window.sloopGo("settings"); }

export default {
  key: () => (S.setup ? `v${version}` : "loading"),
  html() {
    if (!S.setup) { loadSetup().then(() => { version++; window.sloopGo("settings"); }); return `<div class="page"><div class="skeleton" style="height:280px"></div></div>`; }
    const cfg = S.setup.settings, w = cfg.wake, i = S.st.integrations, days = cfg.schedule.days;
    const lightsOk = i.lights.length && i.lights.every((l) => l.ok);
    return `<div class="page">
      <div class="topbar"><div class="wordmark">${I.sail}Sloop</div>${S.st.demo ? `<span class="demo-tag">Demo</span>` : ""}</div>
      <h1 class="h1">Settings</h1>
      <section class="stack">
        <div class="label">Schedule</div>
        <div class="days" id="days">${DAYS.map((d, k) => `<button class="day ${days[d].on ? "on" : ""}" data-d="${d}">${DAYL[k]}<small>${days[d].on ? esc(days[d].time) : "Off"}</small></button>`).join("")}</div>
        <div class="field" style="margin-top:6px"><span>Gentle wake window</span><div id="win"></div></div>
      </section>
      <section class="stack">
        <div class="label">Waking up</div>
        <div class="card flush">
          ${toggle("sunrise", "Sunrise", "Lights brighten slowly through your wake window", w.sunrise)}
          ${toggle("winddown", "Evening wind-down", "Lights go dim and warm before your bedtime", w.winddown)}
          ${toggle("debt_aware", "Protect short nights", "When you're behind on sleep, wake later in the window", w.debt_aware)}
        </div>
        <div class="field"><span>If I'm in deep sleep at my wake time, wait up to</span><div id="grace"></div></div>
        <div class="field"><span>Wake check</span><div id="chk"></div></div>
        <div class="field"><span>Stay-awake guard</span><div id="grd"></div></div>
      </section>
      <section class="stack">
        <div class="label">Connections</div>
        <div class="card flush">
          ${nav("strap", I.strap, "Strap", i.source.label, i.source.ok && i.buzzer.ok ? "ok" : "warn")}
          ${nav("lights", I.bulb, "Lights", i.lights.length ? i.lights.map((l) => l.name).join(", ") : "None yet", lightsOk ? "ok" : i.lights.length ? "warn" : "")}
          ${nav("phone", I.phone, "Phone backup alarm", i.phone.ok ? "On" : "Off", i.phone.ok ? "ok" : "")}
          ${nav("routine", I.sparkle, "Morning routine", (cfg.routine.morning || []).length ? "On" : "Off", null)}
          ${nav("pair", I.qr, "Open on your phone", "Show the pairing code", null)}
        </div>
        <div class="row"><button class="btn secondary grow" data-act="buzz">Test buzz</button><button class="btn secondary grow" data-act="lights">Test lights</button></div>
      </section>
      <section class="stack">
        <div class="label">About</div>
        <div class="card flush">
          ${nav("science", I.flask, "The science", "What Sloop does and how strong the evidence is", null)}
          ${nav("setup", I.sparkle, "Run setup again", "Walk through every step", null)}
        </div>
      </section>
      <p class="small faint" style="text-align:center">Sloop is not a medical device. Sleep stages are estimates.</p>
    </div>`;
  },
  mount(root) {
    if (!S.setup) return;
    const w = S.setup.settings.wake;
    segmented($("#win", root), [[20, "20 min"], [30, "30 min"], [45, "45 min"]], S.setup.settings.schedule.window_min,
      async (v) => { await api("/api/schedule", { window_min: +v }); loadSetup(); refresh(); });
    segmented($("#grace", root), [[0, "Don't wait"], [5, "5 min"], [10, "10 min"], [15, "15 min"]], w.deep_grace_min ?? 10,
      async (v) => { await api("/api/settings", { wake: { deep_grace_min: +v } }); loadSetup(); refresh(); });
    segmented($("#chk", root), [["tiles", "Number tiles"], ["math", "Quick sum"], ["hold", "Hold"]], w.challenge,
      async (v) => { await api("/api/settings", { wake: { challenge: v } }); loadSetup(); });
    segmented($("#grd", root), [[0, "Off"], [10, "10 min"], [20, "20 min"], [30, "30 min"]], w.guard_min,
      async (v) => { await api("/api/settings", { wake: { guard_min: +v } }); loadSetup(); });
    $$("[data-tog]", root).forEach((inp) => inp.addEventListener("change", async () => {
      await api("/api/settings", { wake: { [inp.dataset.tog]: inp.checked } });
      loadSetup(); refresh();
    }));
    root.onclick = async (e) => {
      const d = e.target.closest("[data-d]");
      if (d) return daySheet(d.dataset.d);
      const o = e.target.closest("[data-open]");
      if (o) {
        const k = o.dataset.open;
        if (k === "strap") strapSheet(reload);
        if (k === "lights") lightsSheet(reload);
        if (k === "phone") phoneSheet(reload);
        if (k === "pair") pairSheet();
        if (k === "routine") routineSheet();
        if (k === "science") window.sloopGo("settings", "science");
        if (k === "setup") { S.forceSetup = true; window.sloopGo("tonight"); }
        return;
      }
      const a = e.target.closest("[data-act]");
      if (a && a.dataset.act === "buzz") { const r = await api("/api/test/buzz", {}); toast(r.message, !r.ok); }
      if (a && a.dataset.act === "lights") { toast("Blinking your lights"); const r = await api("/api/test/lights", {}); toast(r.message, !r.ok); }
    };
  },
};

function daySheet(d) {
  const cur = S.setup.settings.schedule.days[d];
  sheet(`<div class="h2">${FULL[d]}</div>
    <div class="stack" style="margin-top:16px">
      <label class="list-row card" style="border-radius:18px"><span class="grow t">Alarm on</span><span class="switch"><input type="checkbox" id="d-on" ${cur.on ? "checked" : ""}><span></span></span></label>
      <label class="field"><span>Wake by</span><input class="input tnum" type="time" id="d-time" value="${esc(cur.time)}" style="font-size:24px;height:60px"></label>
      <label class="row small muted"><input type="checkbox" id="d-all"> Use this time every weekday</label>
      <button class="btn primary" data-act="save">Save</button></div>`, {
    onAction: async (act, el) => {
      if (act !== "save") return;
      const days = JSON.parse(JSON.stringify(S.setup.settings.schedule.days));
      const t = $("#d-time", el).value;
      days[d] = { on: $("#d-on", el).checked, time: t };
      if ($("#d-all", el).checked) ["mon", "tue", "wed", "thu", "fri"].forEach((k) => (days[k] = { on: true, time: t }));
      const r = await api("/api/schedule", { days });
      closeSheet();
      toast(r.ok ? "Schedule saved" : r.message, !r.ok);
      refresh();
      reload();
    },
  });
}
