// Router: picks the screen from the live state, sets the theme, runs the tab bar.
import { $, $$, S, connect, nowMs, onState, closeSheet } from "./core.js";
import { I } from "./components.js";
import tonight from "./screens/tonight.js";
import night from "./screens/night.js";
import rise from "./screens/rise.js";
import guard from "./screens/guard.js";
import morning from "./screens/morning.js";
import history from "./screens/history.js";
import settings from "./screens/settings.js";
import science from "./screens/science.js";
import setup from "./screens/setup.js";

const SCREENS = { tonight, night, rise, guard, morning, history, settings, science, setup };
const root = document.getElementById("root");
let mounted = { name: null, key: null, api: null };

export function go(tab, sub = null) {
  S.tab = tab;
  S.sub = sub;
  closeSheet(true);
  render(true);
}
window.sloopGo = go;

function screenName() {
  const st = S.st;
  if (!st) return null;
  if (S.forceSetup || (!st.onboarded && !st.demo)) return "setup";
  if (st.phase === "rising") return "rise";
  if (st.phase === "guard") return "guard";
  if (S.sub) return S.sub;
  if (S.tab === "tonight") {
    if (st.phase === "morning") return "morning";
    if (st.phase === "night" || st.phase === "window") return "night";
    return "tonight";
  }
  return S.tab;
}

function themeFor(name) {
  if (["guard", "morning"].includes(name)) return "day";
  if (["night", "rise", "setup"].includes(name)) return "night";
  const h = new Date(nowMs()).getHours();
  return h >= 7 && h < 19 ? "day" : "night";
}

const tabbar = document.createElement("nav");
tabbar.className = "tabbar";
tabbar.innerHTML = `<div class="inner">
  <button data-tab="tonight">${I.moon}<span>Tonight</span></button>
  <button data-tab="history">${I.chart}<span>Mornings</span></button>
  <button data-tab="settings">${I.gear}<span>Settings</span></button></div>`;
document.body.append(tabbar);
tabbar.addEventListener("click", (e) => {
  const b = e.target.closest("[data-tab]");
  if (!b) return;
  if (b.dataset.tab === "history") S.history = null;
  if (b.dataset.tab === "settings") S.setup = null;
  go(b.dataset.tab);
});

export function render(force = false) {
  const name = screenName();
  if (!name) return;
  const scr = SCREENS[name];
  const theme = themeFor(name);
  if (document.documentElement.dataset.sloop !== theme) {
    document.documentElement.dataset.sloop = theme;
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = theme === "day" ? "#f3f0e8" : "#000000";
  }
  const hideTabs = ["rise", "guard", "setup", "night", "science"].includes(name);
  tabbar.classList.toggle("hide", hideTabs);
  $$("[data-tab]", tabbar).forEach((b) => b.classList.toggle("on", b.dataset.tab === S.tab));
  const key = scr.key ? scr.key() : "";
  if (force || name !== mounted.name || key !== mounted.key) {
    mounted.api && mounted.api.unmount && mounted.api.unmount();
    root.innerHTML = scr.html();
    const page = root.firstElementChild;
    if (name !== mounted.name && page) page.classList.add("enter");
    mounted = { name, key, api: scr };
    scr.mount && scr.mount(root);
    if (name !== mounted.prev) window.scrollTo({ top: 0 });
  }
  scr.update && scr.update(root);
}

onState((st, prev) => {
  if (prev && prev.phase !== st.phase && ["rising", "guard", "morning"].includes(st.phase)) {
    S.tab = "tonight"; S.sub = null; closeSheet(true);
  }
  render();
});
setInterval(() => { if (S.st && mounted.api && mounted.api.update) mounted.api.update(root); }, 1000);

root.innerHTML = `<div class="page center"><div class="skeleton" style="height:220px"></div><div class="skeleton" style="height:120px"></div></div>`;
if (window.SLOOP_STATIC) {
  // Static demo (Vercel, claude.ai): the whole engine runs in the browser.
  const demo = await import("./demo-engine.js");
  await demo.install();
} else if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch(() => {});
}
connect();
