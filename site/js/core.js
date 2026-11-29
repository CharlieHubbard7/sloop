// Core: live state, API, formatting, haptics, toasts and bottom sheets.

export const S = {
  st: null, recvAt: 0, tab: "tonight", setup: null, history: null, science: null,
  forceSetup: false, audio: null, audioOn: false, listeners: new Set(),
};

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));
export const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

// ------------------------------------------------------------------ api + live stream
export async function api(path, body) {
  if (window.SLOOP_DEMO) return window.SLOOP_DEMO.api(path, body);
  const opts = body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) };
  try {
    const r = await fetch(path, opts);
    const data = await r.json().catch(() => ({}));
    if (!r.ok && data.ok === undefined) data.ok = false;
    return data;
  } catch {
    return { ok: false, message: "Can't reach Sloop. Is it running?" };
  }
}

export function onState(fn) { S.listeners.add(fn); return () => S.listeners.delete(fn); }

function setState(st) {
  const prev = S.st;
  S.st = st;
  S.recvAt = Date.now();
  S.listeners.forEach((fn) => fn(st, prev));
}

export async function refresh() {
  const st = await api("/api/state");
  if (st && st.phase) setState(st);
}

export function connect() {
  if (window.SLOOP_DEMO) { window.SLOOP_DEMO.subscribe(setState); return; }
  let es;
  const open = () => {
    es = new EventSource("/api/stream");
    es.onmessage = (e) => setState(JSON.parse(e.data));
    es.onerror = () => { es.close(); setTimeout(open, 2000); refresh(); };
  };
  open();
  refresh();
  document.addEventListener("visibilitychange", () => document.visibilityState === "visible" && refresh());
}

// ------------------------------------------------------------------ time
export const nowMs = () => (S.st ? S.st.now * 1000 + (Date.now() - S.recvAt) * (S.st.speed || 1) : Date.now());
export const asDate = (v) => (v instanceof Date ? v : typeof v === "number" ? new Date(v * 1000) : new Date(v));
export function hm(v) {
  const d = asDate(v);
  return `${d.getHours() % 12 || 12}:${String(d.getMinutes()).padStart(2, "0")}`;
}
export const ampm = (v) => (asDate(v).getHours() >= 12 ? "PM" : "AM");
export const clock = (v) => `${hm(v)} ${ampm(v)}`;
export function dur(min) {
  if (min == null || isNaN(min)) return "–";
  min = Math.round(min);
  const h = Math.floor(min / 60), m = min % 60;
  return h ? `${h}h ${String(m).padStart(2, "0")}m` : `${m}m`;
}
export function mmss(s) {
  s = Math.max(0, Math.round(s));
  return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
}
export function dayWord(v) {
  const d = asDate(v), t = new Date(nowMs());
  const a = new Date(t.getFullYear(), t.getMonth(), t.getDate());
  const b = new Date(d.getFullYear(), d.getMonth(), d.getDate());
  const diff = Math.round((b - a) / 864e5);
  if (diff === 0) return "today";
  if (diff === 1) return "tomorrow";
  if (diff === -1) return "yesterday";
  return d.toLocaleDateString(undefined, { weekday: "long" });
}
export const longDate = (v) => asDate(v).toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" });

export const STAGE = { deep: "Deep sleep", light: "Light sleep", rem: "REM sleep", wake: "Awake", none: "No signal" };

// ------------------------------------------------------------------ feedback
export function haptic(pattern = 8) {
  try { navigator.vibrate && navigator.vibrate(pattern); } catch { /* unsupported */ }
}

let toastEl;
export function toast(msg, bad = false) {
  if (!toastEl) { toastEl = document.createElement("div"); toastEl.className = "toast"; toastEl.setAttribute("role", "status"); document.body.append(toastEl); }
  toastEl.textContent = msg;
  toastEl.className = "toast" + (bad ? " bad" : "");
  requestAnimationFrame(() => toastEl.classList.add("on"));
  clearTimeout(toastEl._t);
  toastEl._t = setTimeout(() => toastEl.classList.remove("on"), 2800);
  if (bad) haptic([20, 40, 20]);
}

// ------------------------------------------------------------------ sheets
let current = null;
export function sheet(html, { onAction, onMount, onClose } = {}) {
  closeSheet(true);
  const scrim = document.createElement("div");
  scrim.className = "scrim";
  const el = document.createElement("div");
  el.className = "sheet";
  el.setAttribute("role", "dialog");
  el.setAttribute("aria-modal", "true");
  el.innerHTML = `<div class="grab" aria-hidden="true"></div>${html}`;
  document.body.append(scrim, el);
  current = { el, scrim, onClose };
  requestAnimationFrame(() => { scrim.classList.add("on"); el.classList.add("on"); });
  scrim.addEventListener("click", () => closeSheet());
  el.addEventListener("click", async (e) => {
    const copy = e.target.closest("[data-copy]");
    if (copy) {
      try { await navigator.clipboard.writeText(copy.dataset.copy); toast("Copied"); } catch { toast("Press and hold to copy"); }
      return;
    }
    const b = e.target.closest("[data-act]");
    if (!b) return;
    if (b.dataset.act === "close") return closeSheet();
    if (onAction) {
      b.disabled = true;
      try { await onAction(b.dataset.act, el, b); } finally { b.disabled = false; }
    }
  });
  dragToDismiss(el);
  onMount && onMount(el);
  haptic(6);
  return el;
}

export function closeSheet(instant = false) {
  if (!current) return;
  const { el, scrim, onClose } = current;
  current = null;
  el.classList.remove("on");
  scrim.classList.remove("on");
  setTimeout(() => { el.remove(); scrim.remove(); }, instant ? 0 : 420);
  onClose && onClose();
}
document.addEventListener("keydown", (e) => e.key === "Escape" && closeSheet());

function dragToDismiss(el) {
  let y0 = null, dy = 0;
  const grab = el.querySelector(".grab");
  const start = (e) => {
    if (el.scrollTop > 0 && e.target !== grab) return;
    y0 = (e.touches ? e.touches[0] : e).clientY; dy = 0; el.style.transition = "none";
  };
  const move = (e) => {
    if (y0 == null) return;
    dy = Math.max(0, (e.touches ? e.touches[0] : e).clientY - y0);
    if (dy > 4) el.style.transform = `translateY(${dy}px)`;
  };
  const end = () => {
    if (y0 == null) return;
    el.style.transition = "";
    el.style.transform = "";
    if (dy > 110) closeSheet();
    y0 = null;
  };
  el.addEventListener("touchstart", start, { passive: true });
  el.addEventListener("touchmove", move, { passive: true });
  el.addEventListener("touchend", end);
}

// ------------------------------------------------------------------ sound (a soft pentatonic chime)
export function unlockAudio() {
  if (S.audioOn) return;
  try {
    S.audio = S.audio || new (window.AudioContext || window.webkitAudioContext)();
    S.audio.resume().then(() => { S.audioOn = S.audio.state === "running"; });
  } catch { /* no audio */ }
}
document.addEventListener("pointerdown", unlockAudio, { passive: true });

export function chime(level = 1) {
  const ctx = S.audio;
  if (!ctx || ctx.state !== "running") return;
  const t = ctx.currentTime;
  const notes = [523.25, 659.25, 783.99, 987.77, 1046.5];
  const vol = [0.05, 0.11, 0.22, 0.4][Math.min(3, Math.max(0, level - 1))];
  notes.forEach((f, i) => {
    const o = ctx.createOscillator(), g = ctx.createGain(), at = t + i * 0.28;
    o.type = "sine"; o.frequency.value = f;
    g.gain.setValueAtTime(0, at);
    g.gain.linearRampToValueAtTime(vol, at + 0.03);
    g.gain.exponentialRampToValueAtTime(0.0001, at + 1.8);
    o.connect(g).connect(ctx.destination);
    o.start(at); o.stop(at + 1.9);
  });
  if (level >= 2) haptic([280, 180, 280]);
}
