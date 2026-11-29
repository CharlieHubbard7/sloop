// First-run setup: one decision per screen.
import { S, $, $$, api, esc, refresh, toast } from "../core.js";
import { I } from "../components.js";
import { loadSetup, strapSheet, lightsSheet, phoneSheet } from "./connections.js";

const STEPS = ["welcome", "strap", "lights", "phone", "schedule"];
let step = 0, ver = 0;
const DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"];
const DAYL = ["M", "T", "W", "T", "F", "S", "S"];

async function again() { await loadSetup(); ver++; window.sloopGo(S.tab); }

const row = (act, ic, t, s, ok) => `<button class="list-row" data-w="${act}"><span class="faint" style="width:22px;display:grid;place-items:center">${ic}</span>
  <span class="grow"><div class="t">${t}</div><div class="s" style="white-space:normal">${esc(s)}</div></span><span class="dot ${ok ? "ok" : ""}"></span>${I.chev}</button>`;

export default {
  key: () => `${step}|${ver}|${S.setup ? 1 : 0}`,
  html() {
    if (!S.setup) { again(); return `<div class="page"><div class="skeleton" style="height:300px"></div></div>`; }
    const i = S.st.integrations;
    const prog = `<div class="progress">${STEPS.map((_, k) => `<i class="${k <= step ? "on" : ""}"></i>`).join("")}</div>`;
    const next = (label = "Continue", skip = true) => `<div class="stack" style="margin-top:auto"><button class="btn primary" data-w="next">${label}</button>
      ${skip ? `<button class="btn text" data-w="next" style="align-self:center">Skip for now</button>` : ""}</div>`;
    const body = {
      welcome: `<div class="stack-lg" style="padding-top:8vh">
          <div class="wordmark" style="font-size:28px">${I.sail}Sloop</div>
          <h1 class="h1" style="font-size:44px">Wake up on the right side of your sleep.</h1>
          <p class="body" style="font-size:17px">Sloop watches your sleep through your WHOOP and wakes you in a light moment, with a sunrise on your lights and a buzz on your wrist. Then it makes sure you stay up.</p>
        </div>
        <div class="card flush">
          ${[[I.wave, "Never from deep sleep", "Waking from deep sleep is what makes mornings groggy. Sloop waits it out, and never past your wake time."],
             [I.sun, "A real sunrise", "Your lights brighten through the last half hour, like dawn."],
             [I.check, "No drifting back", "A quick wake check, then check-ins until you're properly up."]]
            .map(([ic, t, s]) => `<div class="list-row"><span class="accent" style="width:22px">${ic}</span><span class="grow"><div class="t">${t}</div><div class="s" style="white-space:normal">${s}</div></span></div>`).join("")}
        </div>${next("Get started", false)}`,
      strap: `<div class="stack"><div class="label">Step 1 of 4</div><h1 class="h1">Connect your strap.</h1>
          <p class="body">Sloop works with WHOOP 5.0, MG and 4.0, directly over Bluetooth or alongside NOOP.</p></div>
        <div class="card flush">${row("strap", I.strap, i.source.label, i.source.title, i.source.ok)}
          ${row("buzz", I.bolt, "Test the buzz", i.buzzer.detail || i.buzzer.title, i.buzzer.ok)}</div>${next()}`,
      lights: `<div class="stack"><div class="label">Step 2 of 4</div><h1 class="h1">Your lights.</h1>
          <p class="body">Hue, WiZ, LIFX, Govee, Home Assistant, or any light in Alexa. Sloop works without lights, but the sunrise is the best part.</p></div>
        <div class="card flush">${row("lights", I.bulb, i.lights.length ? i.lights.map((l) => l.name).join(", ") : "Add lights", i.lights.length ? "Ready for sunrise" : "Not connected", i.lights.length)}</div>${next()}`,
      phone: `<div class="stack"><div class="label">Step 3 of 4</div><h1 class="h1">A backup on your phone.</h1>
          <p class="body">For the first few weeks, add a loud phone alarm in case you sleep through the strap and lights. It also carries the stay-awake check-ins.</p></div>
        <div class="card flush">${row("phone", I.phone, "Phone backup alarm", i.phone.ok ? "On" : "Off", i.phone.ok)}</div>${next()}`,
      schedule: `<div class="stack"><div class="label">Step 4 of 4</div><h1 class="h1">When do you need to be up?</h1>
          <p class="body">Your latest wake time. Sloop looks for a light moment in the half hour before it.</p></div>
        <input class="input tnum" type="time" id="w-time" value="${esc(S.setup.settings.schedule.days.mon.time)}" style="font-family:var(--serif);font-size:44px;height:88px;text-align:center">
        <div class="field"><span>On these days</span><div class="days" id="w-days">${DAYS.map((d, k) => `<button class="day ${S.setup.settings.schedule.days[d].on ? "on" : ""}" data-d="${d}">${DAYL[k]}</button>`).join("")}</div></div>
        ${next("Finish", false)}`,
    }[STEPS[step]];
    return `<div class="page full" style="min-height:100dvh">${step ? prog : ""}${body}</div>`;
  },
  mount(root) {
    $$("#w-days [data-d]", root).forEach((b) => (b.onclick = () => b.classList.toggle("on")));
    root.onclick = async (e) => {
      const b = e.target.closest("[data-w]");
      if (!b) return;
      const w = b.dataset.w;
      if (w === "strap") strapSheet(again);
      if (w === "buzz") { const r = await api("/api/test/buzz", {}); toast(r.message, !r.ok); }
      if (w === "lights") lightsSheet(again);
      if (w === "phone") phoneSheet(again);
      if (w !== "next") return;
      if (STEPS[step] === "schedule") {
        const t = $("#w-time", root).value;
        const days = {};
        $$("#w-days [data-d]", root).forEach((x) => (days[x.dataset.d] = { on: x.classList.contains("on"),
          time: ["sat", "sun"].includes(x.dataset.d) ? S.setup.settings.schedule.days[x.dataset.d].time : t }));
        await api("/api/schedule", { days });
        await api("/api/setup/complete", {});
        S.forceSetup = false;
        step = 0;
        toast("All set. Sleep well tonight.");
        await refresh();
        window.sloopGo("tonight");
        return;
      }
      step++;
      ver++;
      window.sloopGo(S.tab);
    };
  },
};
