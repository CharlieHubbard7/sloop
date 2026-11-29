// The science: every behaviour, what the research shows, and how strong that evidence is.
import { S, $, api, esc, sheet } from "../core.js";
import { I } from "../components.js";

async function registry() {
  if (!S.science) {
    const r = await api("/api/science");
    S.science = r.ok ? r.evidence : [];
  }
  return S.science;
}

function card(e, open = false) {
  return `<article class="card" style="padding:20px">
    <div class="row between" style="align-items:flex-start;gap:14px"><div class="h3">${esc(e.title)}</div>
      <span class="grade ${e.grade.split(" ")[0].toLowerCase()}">${esc(e.grade)}</span></div>
    <p class="body small" style="margin-top:10px">${esc(e.finding)}</p>
    <p class="small" style="margin-top:12px"><span class="label" style="display:block;margin-bottom:4px">In Sloop</span>${esc(e.inSloop)}</p>
    ${e.refs.length ? `<details ${open ? "open" : ""} style="margin-top:14px"><summary class="small faint" style="cursor:pointer">${e.refs.length} reference${e.refs.length > 1 ? "s" : ""}</summary>
      <ol class="small" style="padding-left:18px;margin-top:10px;display:grid;gap:8px;color:var(--ink-2)">
      ${e.refs.map((r) => `<li><a href="${esc(r.url)}" target="_blank" rel="noopener">${esc(r.cite)}</a></li>`).join("")}</ol></details>` : ""}
  </article>`;
}

export async function openEvidence(ids) {
  const all = await registry();
  const items = all.filter((e) => ids.includes(e.id));
  sheet(`<div class="label">The science</div><div class="stack" style="margin-top:14px">${items.map((e) => card(e, true)).join("")}</div>
    <button class="btn text" data-act="all" style="margin-top:12px">See all the evidence</button>`, {
    onAction: (act) => { if (act === "all") { window.sloopGo(S.tab, "science"); } },
  });
}

export default {
  key: () => (S.science ? "s" : "loading"),
  html() {
    if (!S.science) { registry().then(() => window.sloopGo(S.tab, "science")); return `<div class="page"><div class="skeleton" style="height:300px"></div></div>`; }
    const order = ["Strong", "Moderate", "Mixed", "Limited", "Design choice"];
    const counts = order.map((g) => [g, S.science.filter((e) => e.grade === g).length]).filter(([, n]) => n);
    return `<div class="page">
      <div class="topbar"><button class="iconbtn" data-act="back" aria-label="Back">${I.back}</button><span class="label">The science</span><span style="width:40px"></span></div>
      <header class="stack">
        <h1 class="h1">What Sloop does, and why.</h1>
        <p class="body">Every behaviour, the research behind it, and how strong that evidence really is. Where it's weak or mixed, this says so.</p>
        <div class="row" style="flex-wrap:wrap;gap:8px">${counts.map(([g, n]) => `<span class="grade ${g.split(" ")[0].toLowerCase()}">${n} ${g}</span>`).join("")}</div>
      </header>
      <div class="stack">${S.science.map((e) => card(e)).join("")}</div>
      <p class="small faint" style="text-align:center">Sloop is not a medical device. Sleep stages from a wrist strap are estimates.</p>
    </div>`;
  },
  mount(root) {
    root.onclick = (e) => { if (e.target.closest("[data-act=back]")) window.sloopGo(S.tab); };
  },
};
