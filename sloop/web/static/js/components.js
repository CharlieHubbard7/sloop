// Reusable interactive components: icons, slide-to-confirm, segmented control, keypad,
// rolling numerals, a scrubbable chart, and a hold-to-confirm button.
import { $, $$, esc, haptic } from "./core.js";

const P = (d, extra = "") => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" ${extra}>${d}</svg>`;
export const I = {
  moon: P('<path d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5a8.5 8.5 0 1 0 10.7 10.7Z"/>'),
  moonFill: `<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5a8.5 8.5 0 1 0 10.7 10.7Z"/></svg>`,
  sun: P('<circle cx="12" cy="12" r="4"/><path d="M12 2.5v2M12 19.5v2M4.6 4.6 6 6m12 12 1.4 1.4M2.5 12h2m15 0h2M4.6 19.4 6 18M18 6l1.4-1.4"/>'),
  chev: P('<path d="m9 6 6 6-6 6"/>', 'class="chev"'),
  back: P('<path d="m15 6-6 6 6 6"/>'),
  close: P('<path d="M6 6l12 12M18 6 6 18"/>'),
  check: P('<path d="m5 12.5 4.5 4.5L19 7.5"/>'),
  strap: P('<rect x="7" y="3" width="10" height="18" rx="3.5"/><path d="M10 9.5h4M10 12h4"/>'),
  bulb: P('<path d="M9 18h6m-5 3h4M12 3a6 6 0 0 0-3.6 10.8c.6.5 1 1.2 1 2.2h5.2c0-1 .4-1.7 1-2.2A6 6 0 0 0 12 3Z"/>'),
  phone: P('<rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/>'),
  gear: P('<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-1.8-.3 1.7 1.7 0 0 0-1 1.5V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-1.1-1.5 1.7 1.7 0 0 0-1.8.3l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0 .3-1.8 1.7 1.7 0 0 0-1.5-1H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.5-1.1 1.7 1.7 0 0 0-.3-1.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 1.8.3H9a1.7 1.7 0 0 0 1-1.5V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 1 1.5 1.7 1.7 0 0 0 1.8-.3l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0-.3 1.8V9a1.7 1.7 0 0 0 1.5 1H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1Z"/>'),
  chart: P('<path d="M3 17l5-5 4 3 8-8"/><path d="M15 7h5v5"/>'),
  book: P('<path d="M4 4.5A2.5 2.5 0 0 1 6.5 2H20v17H6.5A2.5 2.5 0 0 0 4 21.5v-17Z"/><path d="M4 19.5A2.5 2.5 0 0 1 6.5 17H20"/>'),
  wave: P('<path d="M2 12c2.5-5 4.5-5 7 0s4.5 5 7 0 4.5-5 6 0"/>'),
  lab: P('<path d="M9 3h6M10 3v6l-5.5 9.5A2 2 0 0 0 6.2 21h11.6a2 2 0 0 0 1.7-2.5L14 9V3"/>'),
  bolt: P('<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>'),
  link: P('<path d="M10 14a4.5 4.5 0 0 0 6.4 0l3-3a4.5 4.5 0 0 0-6.4-6.4l-1 1"/><path d="M14 10a4.5 4.5 0 0 0-6.4 0l-3 3a4.5 4.5 0 0 0 6.4 6.4l1-1"/>'),
  monitor: P('<rect x="2.5" y="4" width="19" height="13" rx="2"/><path d="M8 21h8M12 17v4"/>'),
  android: P('<rect x="5" y="8" width="14" height="11" rx="2.5"/><path d="M8 8a4 4 0 0 1 8 0M9 4.5 8 3m7 1.5L16 3M9.5 12.5h.01M14.5 12.5h.01"/>'),
  radio: P('<circle cx="12" cy="12" r="2"/><path d="M16.2 7.8a6 6 0 0 1 0 8.4M7.8 16.2a6 6 0 0 1 0-8.4M19 5a10 10 0 0 1 0 14M5 19A10 10 0 0 1 5 5"/>'),
  heart: P('<path d="M20.8 8.6a5 5 0 0 0-8.8-3.2 5 5 0 0 0-8.8 3.2c0 5.4 8.8 11 8.8 11s8.8-5.6 8.8-11Z"/>'),
  flask: P('<path d="M9 3h6M10 3v5.5L4.8 18A2 2 0 0 0 6.6 21h10.8a2 2 0 0 0 1.8-3L14 8.5V3"/><path d="M7.5 15h9"/>'),
  qr: P('<rect x="3" y="3" width="7" height="7" rx="1.5"/><rect x="14" y="3" width="7" height="7" rx="1.5"/><rect x="3" y="14" width="7" height="7" rx="1.5"/><path d="M14 14h3v3h-3zM20 14v.01M14 20h.01M17 20h4v-3"/>'),
  sparkle: P('<path d="M12 3v4M12 17v4M3 12h4M17 12h4M6 6l2.5 2.5M15.5 15.5 18 18M6 18l2.5-2.5M15.5 8.5 18 6"/>'),
  sail: `<svg viewBox="0 0 24 24" aria-hidden="true"><path fill="currentColor" d="M12.6 2.5v15h7.2L12.6 2.5Z"/><path fill="currentColor" opacity=".6" d="M11.4 5.5v12H5.6l5.8-12Z"/><path fill="currentColor" d="M3.5 18.6h17l-2 3H5.5z"/></svg>`,
};

// ------------------------------------------------------------------ slide to confirm
export function slideToConfirm(el, { label, icon = I.moonFill, onConfirm }) {
  el.classList.add("slide");
  el.innerHTML = `<div class="track-fill"></div><div class="track-label">${esc(label)}</div>
    <button class="thumb" aria-label="${esc(label)}">${icon}</button>`;
  const thumb = $(".thumb", el), fill = $(".track-fill", el), lab = $(".track-label", el);
  let x0 = null, x = 0, max = 0, done = false;
  const set = (v) => {
    x = Math.max(0, Math.min(max, v));
    thumb.style.transform = `translateX(${x}px)`;
    fill.style.width = `${x + 64}px`;
    lab.style.opacity = String(1 - x / max);
  };
  const down = (e) => {
    if (done) return;
    max = el.clientWidth - 64;
    x0 = e.clientX - x;
    thumb.setPointerCapture(e.pointerId);
    el.classList.remove("done");
    haptic(5);
  };
  const move = (e) => { if (x0 != null) set(e.clientX - x0); };
  const up = async () => {
    if (x0 == null) return;
    x0 = null;
    el.classList.add("done");
    if (x > max * 0.86) {
      done = true;
      set(max);
      haptic([12, 40, 24]);
      await onConfirm();
      setTimeout(() => { done = false; set(0); }, 600);
    } else {
      set(0);
    }
  };
  thumb.addEventListener("pointerdown", down);
  thumb.addEventListener("pointermove", move);
  thumb.addEventListener("pointerup", up);
  thumb.addEventListener("pointercancel", up);
  thumb.addEventListener("keydown", async (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); await onConfirm(); } });
}

// ------------------------------------------------------------------ segmented control
export function segmented(el, options, value, onChange) {
  el.classList.add("seg");
  el.innerHTML = `<i class="knob"></i>${options.map(([v, l]) => `<button data-v="${esc(v)}" class="${String(v) === String(value) ? "on" : ""}">${esc(l)}</button>`).join("")}`;
  const knob = $(".knob", el);
  const place = () => {
    const on = $("button.on", el) || $("button", el);
    knob.style.width = `${on.offsetWidth}px`;
    knob.style.transform = `translateX(${on.offsetLeft - 4}px)`;
  };
  requestAnimationFrame(place);
  el.addEventListener("click", (e) => {
    const b = e.target.closest("button[data-v]");
    if (!b || b.classList.contains("on")) return;
    $$("button", el).forEach((x) => x.classList.toggle("on", x === b));
    place();
    haptic(6);
    onChange(b.dataset.v);
  });
}

// ------------------------------------------------------------------ rolling numerals
export function roll(text) {
  return `<span class="roll" aria-label="${esc(text)}">${[...text].map((ch) => /\d/.test(ch)
    ? `<span class="d"><span style="transform:translateY(-${+ch}em)">${[...Array(10).keys()].map((n) => `<i>${n}</i>`).join("")}</span></span>`
    : `<span>${esc(ch)}</span>`).join("")}</span>`;
}
export function rollTo(el, text) {
  const ds = $$(".d > span", el);
  const digits = [...text].filter((c) => /\d/.test(c));
  if (ds.length !== digits.length) { el.outerHTML = roll(text); return; }
  ds.forEach((s, i) => (s.style.transform = `translateY(-${+digits[i]}em)`));
}

// ------------------------------------------------------------------ keypad time entry
export function keypad(el, { initial, onChange }) {
  let digits = "";
  let pm = initial.getHours() >= 12;
  const parse = () => {
    if (!digits) return null;
    let h, m;
    if (digits.length <= 2) { h = +digits; m = 0; } else { h = +digits.slice(0, -2); m = +digits.slice(-2); }
    if (h < 1 || h > 12 || m > 59) return { invalid: true };
    return { h: (h % 12) + (pm ? 12 : 0), m };
  };
  const view = () => {
    const v = parse();
    let txt;
    if (!digits) txt = `<span class="placeholder">${initial.getHours() % 12 || 12}:${String(initial.getMinutes()).padStart(2, "0")}</span>`;
    else if (digits.length <= 2) txt = `${digits}<span class="placeholder">:00</span>`;
    else txt = `${digits.slice(0, -2)}:${digits.slice(-2)}`;
    $(".kp-display .display", el).innerHTML = `${txt}<span class="ampm">${pm ? "PM" : "AM"}</span>`;
    $(".kp-display .display", el).style.color = v && v.invalid ? "var(--neg)" : "";
    onChange(v && !v.invalid ? v : digits ? null : { h: initial.getHours() % 12 + (pm ? 12 : 0), m: initial.getMinutes() });
  };
  el.innerHTML = `<div class="kp-display"><div class="display tnum"></div></div>
    <div class="keypad">${[1, 2, 3, 4, 5, 6, 7, 8, 9].map((n) => `<button data-k="${n}">${n}</button>`).join("")}
    <button class="fn" data-k="ampm">AM / PM</button><button data-k="0">0</button><button class="fn" data-k="del" aria-label="Delete">⌫</button></div>`;
  el.addEventListener("click", (e) => {
    const b = e.target.closest("[data-k]");
    if (!b) return;
    const k = b.dataset.k;
    haptic(4);
    if (k === "del") digits = digits.slice(0, -1);
    else if (k === "ampm") pm = !pm;
    else if (digits.length < 4) digits = (digits + k).replace(/^0+/, "");
    view();
  });
  view();
}

// ------------------------------------------------------------------ hold to confirm
export function holdButton(btn, ms, onDone) {
  let t0 = 0, raf = 0;
  const fill = document.createElement("span");
  fill.style.cssText = "position:absolute;inset:0;background:currentColor;opacity:.14;transform-origin:left;transform:scaleX(0);border-radius:inherit;pointer-events:none";
  btn.style.position = "relative";
  btn.style.overflow = "hidden";
  btn.append(fill);
  const step = () => {
    const p = Math.min(1, (performance.now() - t0) / ms);
    fill.style.transform = `scaleX(${p})`;
    if (p >= 1) { haptic([10, 30, 30]); cancel(); onDone(); return; }
    raf = requestAnimationFrame(step);
  };
  const start = (e) => { e.preventDefault(); t0 = performance.now(); haptic(5); raf = requestAnimationFrame(step); };
  const cancel = () => { cancelAnimationFrame(raf); fill.style.transform = "scaleX(0)"; };
  btn.addEventListener("pointerdown", start);
  btn.addEventListener("pointerup", cancel);
  btn.addEventListener("pointerleave", cancel);
  btn.addEventListener("pointercancel", cancel);
}

// ------------------------------------------------------------------ scrubbable chart
// points: [{x: number, y: number, label?: any}], step: hypnogram-style step line.
export function chart(el, { points, step = false, yMin, yMax, height = 150, bands = [], marks = [], yLabels = [],
  axis = [], live = false, onScrub, gutter = 0 }) {
  el.classList.add("chart");
  if (!points.length) { el.innerHTML = `<div class="skeleton" style="height:${height}px"></div>`; return; }
  const W = 600, H = height, pad = 6;
  const xs = points.map((p) => p.x), x0 = Math.min(...xs, ...bands.flatMap((b) => [b.from, b.to]), ...marks.map((m) => m.x));
  const x1 = Math.max(...xs, ...bands.flatMap((b) => [b.from, b.to]), ...marks.map((m) => m.x));
  const lo = yMin ?? Math.min(...points.map((p) => p.y)), hi = yMax ?? Math.max(...points.map((p) => p.y));
  const X = (x) => ((x - x0) / Math.max(1, x1 - x0)) * W;
  const Y = (y) => pad + (1 - (y - lo) / Math.max(1e-9, hi - lo)) * (H - pad * 2);
  let d = `M${X(points[0].x).toFixed(1)},${Y(points[0].y).toFixed(1)}`;
  for (let i = 1; i < points.length; i++) {
    const p = points[i], q = points[i - 1];
    if (step) d += `H${X(p.x).toFixed(1)}V${Y(p.y).toFixed(1)}`;
    else {
      const cx = (X(q.x) + X(p.x)) / 2;
      d += `C${cx.toFixed(1)},${Y(q.y).toFixed(1)} ${cx.toFixed(1)},${Y(p.y).toFixed(1)} ${X(p.x).toFixed(1)},${Y(p.y).toFixed(1)}`;
    }
  }
  if (step && points.length) d += `H${X(points[points.length - 1].x2 ?? points[points.length - 1].x).toFixed(1)}`;
  const last = points[points.length - 1];
  const lastX = X(step ? (last.x2 ?? last.x) : last.x), lastY = Y(last.y);
  const id = `g${Math.random().toString(36).slice(2, 8)}`;
  el.innerHTML = `
    <div class="plot" style="position:relative;margin-left:${gutter}px">
    <svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="none" style="height:${H}px" role="img">
      <defs><linearGradient id="${id}" x1="0" x2="0" y1="0" y2="1">
        <stop offset="0" stop-color="var(--accent)" stop-opacity=".22"/><stop offset="1" stop-color="var(--accent)" stop-opacity="0"/></linearGradient></defs>
      ${bands.map((b) => `<rect x="${X(b.from)}" y="0" width="${Math.max(1, X(b.to) - X(b.from))}" height="${H}" fill="var(--accent)" opacity=".07" rx="4"/>`).join("")}
      ${yLabels.map((l) => `<line x1="0" x2="${W}" y1="${Y(l.y)}" y2="${Y(l.y)}" stroke="var(--line)" stroke-dasharray="2 5"/>`).join("")}
      <path d="${d} V${H} H${X(points[0].x)} Z" fill="url(#${id})"/>
      <path d="${d}" fill="none" stroke="var(--accent)" stroke-width="2.2" stroke-linejoin="round" stroke-linecap="round" vector-effect="non-scaling-stroke"/>
      ${marks.map((m) => `<line x1="${X(m.x)}" x2="${X(m.x)}" y1="0" y2="${H}" stroke="var(--ink-3)" stroke-dasharray="3 4" vector-effect="non-scaling-stroke"/>`).join("")}
      <line class="cursor" x1="0" x2="0" y1="0" y2="${H}" stroke="var(--ink-2)" stroke-width="1" vector-effect="non-scaling-stroke" opacity="0"/>
    </svg>
    <span class="cdot" style="position:absolute;width:12px;height:12px;border-radius:50%;background:var(--accent);border:2px solid var(--card);
      transform:translate(-50%,-50%);left:${(lastX / W) * 100}%;top:${lastY}px;${live ? "" : "display:none"}"></span>
    ${axis.length ? `<div class="axis">${axis.map((a) => `<span>${esc(a)}</span>`).join("")}</div>` : ""}
    </div>
    ${yLabels.map((l) => `<span class="ylab" style="top:${Y(l.y)}px">${esc(l.text)}</span>`).join("")}`;
  if (live) $(".cdot", el).classList.add("pulse");
  const svg = $("svg", el), cursor = $(".cursor", el), dot = $(".cdot", el);
  const nearest = (clientX) => {
    const r = svg.getBoundingClientRect();
    const x = x0 + ((clientX - r.left) / r.width) * (x1 - x0);
    let best = points[0];
    for (const p of points) if (p.x <= x) best = p;
    return best;
  };
  let active = false;
  const show = (e) => {
    const p = nearest(e.clientX);
    const r = svg.getBoundingClientRect();
    const px = Math.max(0, Math.min(1, (e.clientX - r.left) / r.width));
    cursor.setAttribute("x1", px * W); cursor.setAttribute("x2", px * W); cursor.setAttribute("opacity", "1");
    dot.style.display = "block"; dot.style.left = `${px * 100}%`; dot.style.top = `${Y(p.y)}px`;
    if (onScrub && p !== show.last) { haptic(3); show.last = p; onScrub(p); }
  };
  const hide = () => {
    active = false;
    cursor.setAttribute("opacity", "0");
    if (!live) dot.style.display = "none"; else { dot.style.left = `${(lastX / W) * 100}%`; dot.style.top = `${lastY}px`; }
    show.last = null;
    onScrub && onScrub(null);
  };
  el.addEventListener("pointerdown", (e) => { active = true; show(e); });
  el.addEventListener("pointermove", (e) => { if (active || e.pointerType === "mouse") show(e); });
  el.addEventListener("pointerup", hide);
  el.addEventListener("pointerleave", hide);
  el.addEventListener("pointercancel", hide);
}
