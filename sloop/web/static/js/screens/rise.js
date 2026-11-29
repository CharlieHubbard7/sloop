import { S, $, $$, api, chime, esc, haptic, refresh, toast } from "../core.js";

const WHY = {
  stirring: "You were already stirring. That's the gentlest moment to surface.",
  light: "You're in light sleep right now, the clear-headed moment to get up.",
  rem_end: "You're finishing a dream phase late in your window.",
  cycle_end: "Your sleep cycle should be ending about now.",
  deadline: "It's your wake time. Lights are up, let's go.",
  manual: "You're up on your own.",
};

let timer = null, challenge = null, picked = [];

export default {
  key: () => String(S.st.night && S.st.night.rise_started_ts),
  html() {
    const n = S.st.night;
    return `<div class="sunrise" aria-hidden="true"></div>
    <div class="page full rise-page" style="justify-content:space-between">
      <div class="stack-lg" style="padding-top:3vh">
        <div class="label">${new Date().toLocaleDateString(undefined, { weekday: "long", month: "long", day: "numeric" })}</div>
        <h1 class="rise-title">Good<br>morning.</h1>
        <p class="rise-why">${esc(WHY[n.wake_reason] || "Time to get up.")}</p>
        <div class="level" id="r-level" aria-label="Alarm level"><i></i><i></i><i></i><i></i></div>
      </div>
      <div class="glass" id="r-ch"><div class="skeleton" style="height:240px;opacity:.3"></div></div>
    </div>`;
  },
  async mount(root) {
    clearInterval(timer);
    const tick = () => chime((S.st.night && S.st.night.level) || 1);
    tick();
    timer = setInterval(tick, 4500);
    challenge = await api("/api/challenge");
    draw(root);
  },
  unmount() { clearInterval(timer); timer = null; },
  update(root) {
    const n = S.st.night;
    if (!n) return;
    $$("#r-level i", root).forEach((el, i) => el.classList.toggle("on", i < n.level));
  },
};

function draw(root) {
  const box = $("#r-ch", root);
  if (!box || !challenge) return;
  picked = [];
  if (challenge.kind === "math") {
    box.innerHTML = `<div class="label" style="margin-bottom:10px">Prove you're up</div>
      <div class="math-q">${esc(challenge.question)}</div>
      <input class="input" id="r-ans" inputmode="numeric" autocomplete="off" aria-label="Answer"
        style="text-align:center;font-size:28px;height:64px;margin:16px 0 12px;background:rgba(255,247,239,.12);color:#fff7ef">
      <button class="btn primary" id="r-go" style="background:#fff7ef;color:#1b0e08">I'm up</button>`;
    const go = () => submit(root, $("#r-ans", root).value);
    $("#r-go", root).onclick = go;
    $("#r-ans", root).addEventListener("keydown", (e) => e.key === "Enter" && go());
    setTimeout(() => $("#r-ans", root) && $("#r-ans", root).focus(), 400);
  } else if (challenge.kind === "hold") {
    const C = 2 * Math.PI * 58;
    box.innerHTML = `<div class="label" style="text-align:center">Press and hold for three seconds</div>
      <button class="hold-ring" id="r-hold" aria-label="Hold to start your day">
        <svg viewBox="0 0 132 132"><circle cx="66" cy="66" r="58" fill="none" stroke="rgba(255,247,239,.2)" stroke-width="4"/>
        <circle id="r-arc" cx="66" cy="66" r="58" fill="none" stroke="#fff7ef" stroke-width="4" stroke-linecap="round" stroke-dasharray="${C}" stroke-dashoffset="${C}"/></svg>
        <span style="font-family:var(--serif);font-size:20px">Hold</span></button>`;
    const btn = $("#r-hold", root), arc = $("#r-arc", root);
    let t0 = 0, raf = 0;
    const step = () => {
      const p = Math.min(1, (performance.now() - t0) / 3000);
      arc.style.strokeDashoffset = String(C * (1 - p));
      if (p >= 1) { haptic([10, 40, 40]); submit(root, true); return; }
      raf = requestAnimationFrame(step);
    };
    btn.addEventListener("pointerdown", (e) => { e.preventDefault(); t0 = performance.now(); haptic(6); raf = requestAnimationFrame(step); });
    const stop = () => { cancelAnimationFrame(raf); arc.style.strokeDashoffset = String(C); };
    ["pointerup", "pointerleave", "pointercancel"].forEach((ev) => btn.addEventListener(ev, stop));
  } else {
    const cells = Array(9).fill(null);
    challenge.tiles.forEach((t) => (cells[t.cell] = t));
    const order = challenge.tiles.map((t) => t.label).sort((a, b) => a - b);
    box.innerHTML = `<div class="label" style="margin-bottom:14px">Tap from smallest to largest</div>
      <div class="tiles">${cells.map((t) => t ? `<button class="tile" data-id="${t.id}" data-n="${t.label}">${t.label}</button>` : `<div class="tile empty"></div>`).join("")}</div>`;
    $$(".tile[data-id]", box).forEach((b) => b.addEventListener("click", () => {
      if (+b.dataset.n !== order[picked.length]) {
        b.classList.remove("wrong"); void b.offsetWidth; b.classList.add("wrong");
        haptic([30, 30, 30]);
        return;
      }
      haptic(10);
      picked.push(b.dataset.id);
      b.classList.add("done");
      if (picked.length === order.length) submit(root, picked);
    }));
  }
}

async function submit(root, answer) {
  const r = await api("/api/dismiss", { token: challenge.token, answer });
  if (r.ok) {
    clearInterval(timer);
    haptic([12, 50, 12, 50, 40]);
    toast("You're up");
    refresh();
  } else {
    toast(r.message || "Try again", true);
    if (r.challenge) { challenge = r.challenge; draw(root); }
  }
}
