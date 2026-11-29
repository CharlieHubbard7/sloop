import { S, $, api, asDate, chime, clock, haptic, mmss, nowMs, refresh, toast } from "../core.js";
import { I } from "../components.js";
import { openEvidence } from "./science.js";

const C = 2 * Math.PI * 46;
const TIPS = [
  ["Get daylight", "Open the curtains or step outside. Bright morning light raises alertness.", "Moderate", "morning-light"],
  ["Give it 15 to 30 minutes", "Grogginess usually fades within half an hour. Stay upright until it does.", "Strong", "deep-sleep-inertia"],
  ["Cool water", "Cooling your face or hands lifted self-rated alertness in small studies.", "Limited", "morning-light"],
];

export default {
  key: () => String(!!(S.st.night && S.st.night.checkin_open_until)),
  html() {
    const open = S.st.night.checkin_open_until;
    return `<div class="page full" style="gap:26px">
      <div class="topbar"><div class="wordmark">${I.sail}Sloop</div><span class="label">Stay-awake guard</span></div>
      <div class="stack" style="text-align:center;align-items:center">
        <div class="h1">${open ? "Still with us?" : "You're up. Stay up."}</div>
        <p class="body" style="max-width:330px">${open ? "Tap below so Sloop knows you didn't drift back to sleep." : "Your lights stay bright while your body catches up. Sloop will check in a couple of times."}</p>
      </div>
      <div class="ring">
        <svg viewBox="0 0 100 100"><circle cx="50" cy="50" r="46" fill="none" stroke="var(--ink-4)" stroke-width="1.6"/>
          <circle id="g-arc" cx="50" cy="50" r="46" fill="none" stroke="var(--accent)" stroke-width="2.4" stroke-linecap="round"
            stroke-dasharray="${C}" stroke-dashoffset="0" style="transition:stroke-dashoffset 1s linear"/></svg>
        <div class="c"><div><div class="big-num" id="g-left">--:--</div><div class="small muted" style="margin-top:8px">${open ? "to check in" : "until you're done"}</div></div></div>
      </div>
      ${open ? `<button class="btn accent breathe" data-act="checkin" style="height:64px;font-size:18px">${I.check}I'm up</button>`
        : `<section class="card" style="padding:6px 20px">${TIPS.map(([t, s, g, id]) => `
          <button class="tip" data-ev="${id}" style="text-align:left;width:100%"><span class="t">${t}</span>
          <span class="grade ${g.toLowerCase()}">${g}</span><span class="s">${s}</span></button>`).join("")}</section>
          <p class="small faint" style="text-align:center" id="g-next"></p>`}
    </div>`;
  },
  mount(root) {
    if (S.st.night.checkin_open_until) { chime(2); haptic([200, 120, 200]); }
    root.onclick = async (e) => {
      const ev = e.target.closest("[data-ev]");
      if (ev) return openEvidence([ev.dataset.ev]);
      const b = e.target.closest("[data-act=checkin]");
      if (!b) return;
      haptic([10, 40, 10]);
      await api("/api/checkin", {});
      toast("Nice. Keep going.");
      refresh();
    };
  },
  update(root) {
    const n = S.st.night;
    if (!n || !$("#g-left", root)) return;
    const now = nowMs() / 1000;
    let left, total;
    if (n.checkin_open_until) { left = n.checkin_open_until - now; total = 120; }
    else { left = (n.guardEndsTs || now) - now; total = Math.max(1, (n.guardEndsTs || now) - (n.dismissed_ts || now)); }
    $("#g-left", root).textContent = mmss(left);
    $("#g-arc", root).style.strokeDashoffset = String(C * (1 - Math.max(0, Math.min(1, left / total))));
    const nx = $("#g-next", root);
    if (nx) nx.textContent = n.nextCheckinTs ? `Next check-in around ${clock(asDate(n.nextCheckinTs))}` : "";
  },
};
