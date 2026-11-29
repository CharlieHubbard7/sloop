// Shared fragments used by several screens.
import { esc, clock, asDate } from "../core.js";
import { I } from "../components.js";

export function readiness(st) {
  const i = st.integrations;
  const fresh = i.source.ok && (i.source.ageS == null || i.source.ageS < 4 * 3600);
  const lightsOk = i.lights.length > 0 && i.lights.every((l) => l.ok);
  const rows = [
    [I.strap, "Strap", fresh ? i.source.label : i.source.title, fresh && i.buzzer.ok ? "ok" : "warn"],
    [I.bulb, "Lights", i.lights.length ? i.lights.map((l) => l.name).join(", ") : "Not connected", lightsOk ? "ok" : i.lights.length ? "warn" : ""],
    [I.phone, "Phone alarm", i.phone.ok ? "Backup alarm on" : "Off", i.phone.ok ? "ok" : ""],
  ];
  return `<section class="card flush">${rows.map(([ic, t, s, cls]) => `
    <button class="list-row" data-act="conn"><span class="faint" style="width:22px;display:grid;place-items:center">${ic}</span>
      <span class="grow"><div class="t">${t}</div><div class="s">${esc(s)}</div></span><span class="dot ${cls}"></span></button>`).join("")}
  </section>`;
}

export const STAGE_Y = { wake: 3, rem: 2, light: 1, deep: 0, none: 0 };
export const STAGE_LABELS = [{ y: 3, text: "Awake" }, { y: 2, text: "REM" }, { y: 1, text: "Light" }, { y: 0, text: "Deep" }];

export function hypnoPoints(runs) {
  return (runs || []).filter((r) => r[2] !== "none").map(([a, b, st]) => ({ x: a, x2: b, y: STAGE_Y[st], stage: st }));
}

export function axisFor(a, b) {
  if (!a || !b) return [];
  return [clock(asDate(a)), clock(asDate(a + (b - a) / 2)), clock(asDate(b))];
}
