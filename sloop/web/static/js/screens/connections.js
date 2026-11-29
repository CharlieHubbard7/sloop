// Connection sheets shared by Settings and Setup: strap, lights, phone, pairing, morning routine.
import { S, $, $$, api, esc, refresh, sheet, closeSheet, toast } from "../core.js";
import { I } from "../components.js";

export async function loadSetup() {
  const r = await api("/api/setup");
  if (r.ok) S.setup = r;
  return S.setup;
}

// ------------------------------------------------------------------ strap
export const SOURCES = [
  { kind: "whoop_direct", model: "whoop5", haptics: "whoop_direct", ic: I.strap, t: "WHOOP 5.0 / MG", tag: "Direct",
    d: "Sloop pairs with your strap over Bluetooth: live heart rate, buzz, and the strap's own backup alarm. Best on a Raspberry Pi or any computer by your bed." },
  { kind: "whoop_direct", model: "whoop4", haptics: "whoop_direct", ic: I.strap, t: "WHOOP 4.0", tag: "Direct",
    d: "The same direct connection for a WHOOP 4.0: live heart rate and R-R, buzz, and the strap's own backup alarm." },
  { kind: "noop_db", haptics: "noop_shortcut", ic: I.monitor, t: "NOOP on this Mac",
    d: "NOOP keeps your strap (4.0 or 5.0) connected. Sloop reads its data and buzzes through NOOP's Buzz Strap shortcut." },
  { kind: "noop_push", haptics: "none", ic: I.android, t: "NOOP on Android", d: "NOOP pushes each sync to Sloop. Your phone holds the strap, so buzzing stays with NOOP's own alarm." },
  { kind: "hr_broadcast", haptics: "noop_shortcut", ic: I.heart, t: "Heart-rate broadcast", d: "Live heart rate without taking the strap away from NOOP. No motion data." },
  { kind: "demo", haptics: "simulated", ic: I.flask, t: "Demo", d: "A simulated sleeper, strap and lights. Nothing real is touched." },
];
const keyOf = (s) => s.kind + (s.model ? ":" + s.model : "");

function sourceDetail(s) {
  const su = S.setup;
  if (s.kind === "whoop_direct") {
    return `${su.bluetooth ? "" : `<div class="note warm">${I.bolt}<div>Install Bluetooth support on the computer running Sloop: <span class="code">pip install 'sloop[bluetooth]'</span></div></div>`}
      <ol class="steps" style="margin-top:12px">
        <li><b>Free the strap.</b> Quit the WHOOP app and NOOP on every phone and computer, or turn their Bluetooth off. A WHOOP pairs with one device at a time.</li>
        ${s.model === "whoop5" ? `<li><b>Pairing mode.</b> Tap the strap firmly, repeatedly, until its lights flash blue.</li>` : `<li><b>Keep it close.</b> Within a few metres of this computer.</li>`}
        <li><b>Tap Use this.</b> Sloop finds the strap, pairs, and you can test the buzz.</li></ol>
      <div class="field" style="margin-top:14px"><span>Bluetooth address (optional)</span><input class="input" id="src-addr" placeholder="Leave empty to find it automatically" value="${esc((su.source || {}).address || "")}"></div>`;
  }
  if (s.kind === "noop_db") {
    return `${su.noopDb ? `<div class="note">${I.check}<div>Found NOOP's data on this Mac.</div></div>` : `<div class="note warm">${I.monitor}<div>Open NOOP on this Mac and connect your strap. If macOS asks, give your terminal Full Disk Access.</div></div>`}
      <ol class="steps" style="margin-top:12px"><li>Open <b>Shortcuts</b> and make a new shortcut.</li><li>Add NOOP's <b>Buzz Strap</b> action. That's the only step.</li>
      <li>Name it <b>${esc(su.shortcutName)}</b>.</li></ol>
      <p class="small faint" style="margin-top:10px">${su.shortcutExists ? "Shortcut found." : su.shortcuts ? "Sloop hasn't found that shortcut yet." : "Shortcuts needs macOS, so this works once Sloop runs on your Mac."}</p>`;
  }
  if (s.kind === "noop_push") {
    return `<p class="small muted">In NOOP: <b>Settings → Experimental → Push export</b>, then paste:</p>
      <div class="stack" style="margin-top:10px"><div class="copyrow"><span class="code">${esc(su.pushUrl)}</span><button class="btn small secondary" data-copy="${esc(su.pushUrl)}">Copy</button></div>
      <div class="copyrow"><span class="code">${esc(su.pushToken)}</span><button class="btn small secondary" data-copy="${esc(su.pushToken)}">Copy</button></div></div>`;
  }
  if (s.kind === "hr_broadcast") return `<p class="small muted">Turn on heart-rate broadcast for your strap in NOOP. Buzzing still goes through the NOOP shortcut on a Mac.</p>`;
  return `<p class="small muted">Perfect for a test drive. Switch to your strap whenever you're ready.</p>`;
}

export function strapSheet(onDone) {
  const cur = S.setup.source || {};
  let pick = SOURCES.find((s) => s.kind === cur.kind && (!s.model || s.model === (cur.model || "whoop5"))) || SOURCES[0];
  if (cur.kind === "whoop4") pick = SOURCES[1];
  sheet(`<div class="h2">Your strap</div><p class="body small" style="margin-bottom:18px">How Sloop sees your sleep and buzzes your wrist.</p>
    <div class="stack" id="src-list">${SOURCES.map((s) => `<button class="choice ${keyOf(s) === keyOf(pick) ? "on" : ""}" data-src="${keyOf(s)}">
      <span class="ic">${s.ic}</span><span><span class="t">${s.t}</span>${s.tag ? `<span class="tag">${s.tag}</span>` : ""}<div class="d">${s.d}</div></span></button>`).join("")}</div>
    <div id="src-detail" style="margin-top:18px">${sourceDetail(pick)}</div>
    <div class="stack" style="margin-top:20px"><button class="btn primary" data-act="save">Use this</button><button class="btn text" data-act="buzz" style="align-self:center">Test buzz</button></div>`, {
    onMount: (el) => $("#src-list", el).addEventListener("click", (e) => {
      const b = e.target.closest("[data-src]");
      if (!b) return;
      pick = SOURCES.find((s) => keyOf(s) === b.dataset.src);
      $$("[data-src]", el).forEach((x) => x.classList.toggle("on", x === b));
      $("#src-detail", el).innerHTML = sourceDetail(pick);
    }),
    onAction: async (act, el) => {
      if (act === "buzz") { const r = await api("/api/test/buzz", {}); toast(r.message, !r.ok); }
      if (act === "save") {
        const addr = $("#src-addr", el);
        const r = await api("/api/setup/source", { kind: pick.kind, model: pick.model, haptics: pick.haptics, address: addr ? addr.value.trim() : undefined });
        toast(r.ok ? `Connected to ${pick.t}` : r.message, !r.ok);
        await loadSetup();
        closeSheet(); refresh(); onDone && onDone();
      }
    },
  });
}

// ------------------------------------------------------------------ lights
const BRANDS = [
  ["hue", "Philips Hue", "Smooth sunrise through your Hue Bridge."],
  ["alexa", "Alexa", "Any light in the Alexa app, through Alexa Routines."],
  ["wiz", "WiZ", "WiZ bulbs on your Wi-Fi."],
  ["homeassistant", "Home Assistant", "Kasa, Sengled, Nanoleaf and everything else."],
  ["lifx", "LIFX", "Smooth sunrise through the LIFX cloud."],
  ["govee", "Govee", "Through the Govee developer API."],
];

export async function lightsSheet(onDone) {
  await loadSetup();
  const lights = S.setup.settings.lights || [];
  sheet(`<div class="h2">Lights</div><p class="body small" style="margin-bottom:18px">Add the lights by your bed. Sloop turns them into a sunrise.</p>
    ${lights.length ? `<section class="card flush" style="margin-bottom:16px">${lights.map((l) => `<div class="list-row"><span class="faint">${I.bulb}</span>
      <span class="grow"><div class="t">${esc(l.name || l.kind)}</div><div class="s">${esc((BRANDS.find((b) => b[0] === l.kind) || [0, l.kind])[1])}</div></span>
      <button class="btn small secondary" data-del="${esc(l.id)}">Remove</button></div>`).join("")}</section>` : ""}
    <div class="label" style="margin-bottom:10px">Add a light</div>
    <div class="stack">${BRANDS.map(([k, t, d]) => `<button class="choice" data-brand="${k}"><span class="ic">${I.bulb}</span><span><span class="t">${t}</span><div class="d">${d}</div></span></button>`).join("")}</div>
    <button class="btn secondary" data-act="test" style="margin-top:16px">Test my lights</button>`, {
    onMount: (el) => el.addEventListener("click", async (e) => {
      const del = e.target.closest("[data-del]");
      if (del) { await api("/api/setup/lights/remove", { id: del.dataset.del }); refresh(); return lightsSheet(onDone); }
      const b = e.target.closest("[data-brand]");
      if (b) brandSheet(b.dataset.brand, onDone);
    }),
    onAction: async (act) => { if (act === "test") { toast("Blinking your lights"); const r = await api("/api/test/lights", {}); toast(r.message, !r.ok); } },
    onClose: onDone,
  });
}

function brandSheet(kind, onDone) {
  const forms = {
    hue: `<button class="btn secondary" data-act="hue-find">Find my bridge</button><div id="hue-out" class="row" style="flex-wrap:wrap;gap:8px"></div>
      <label class="field"><span>Bridge address</span><input class="input" id="hue-ip" placeholder="192.168.1.20" inputmode="decimal"></label>
      <p class="small faint">Press the round button on top of the bridge, then tap Pair within 30 seconds.</p>
      <button class="btn primary" data-act="hue-pair">Pair</button><div id="hue-rooms"></div>`,
    alexa: `<ol class="steps"><li>Create a free account at <b>voicemonkey.io</b> and enable its skill in the Alexa app.</li>
      <li>In Voice Monkey, create these devices: ${S.setup.alexaScenes.map((s) => `<span class="code">sloop-${esc(s.id)}</span>`).join(" ")}</li>
      <li>In the Alexa app, make one Routine per device. <i>When</i> it's pressed, <i>set</i> your bedroom lights:<br>
      ${S.setup.alexaScenes.map((s) => `<span class="small"><span class="code">sloop-${esc(s.id)}</span> ${esc(s.how)}</span>`).join("<br>")}</li></ol>
      <label class="field"><span>Voice Monkey token</span><input class="input" id="vm-token" autocomplete="off"></label>
      <p class="small faint">Alexa-only lights change in seven steps instead of a smooth fade.</p>`,
    wiz: `<button class="btn secondary" data-act="wiz-find">Find WiZ bulbs</button><div id="wiz-out" class="small muted"></div>
      <label class="field"><span>Bulb addresses</span><input class="input" id="wiz-ips" placeholder="192.168.1.40, 192.168.1.41"></label>`,
    homeassistant: `<label class="field"><span>Home Assistant URL</span><input class="input" id="ha-url" placeholder="http://homeassistant.local:8123"></label>
      <label class="field"><span>Long-lived access token</span><input class="input" id="ha-token" autocomplete="off"></label>
      <button class="btn secondary" data-act="ha-load">Load my lights</button><div id="ha-out" class="stack"></div>`,
    lifx: `<label class="field"><span>LIFX token (cloud.lifx.com → Personal access tokens)</span><input class="input" id="lifx-token" autocomplete="off"></label>
      <label class="field"><span>Which lights</span><input class="input" id="lifx-sel" value="all"></label>`,
    govee: `<label class="field"><span>Govee API key (Govee Home → Profile → Apply for API key)</span><input class="input" id="gv-key" autocomplete="off"></label>
      <button class="btn secondary" data-act="gv-load">Load my lights</button><div id="gv-out" class="stack"></div>`,
  };
  const name = BRANDS.find((b) => b[0] === kind)[1];
  const hue = {};
  sheet(`<button class="iconbtn" data-act="back" aria-label="Back" style="margin:-8px 0 4px -10px">${I.back}</button>
    <div class="h2">${esc(name)}</div><div class="stack" style="margin-top:16px">${forms[kind]}
    <label class="field"><span>Name</span><input class="input" id="l-name" value="Bedroom"></label></div>
    <div class="row" style="margin-top:20px"><button class="btn secondary grow" data-act="test">Test</button><button class="btn primary grow" data-act="add">Add light</button></div>`, {
    onAction: async (act, el) => {
      const v = (id) => ($("#" + id, el) ? $("#" + id, el).value.trim() : "");
      const spec = () => {
        const nm = v("l-name") || name;
        if (kind === "hue") return { kind, name: nm, bridge: v("hue-ip"), username: hue.username || "", group: hue.group || null, lights: [] };
        if (kind === "alexa") return { kind, name: nm, token: v("vm-token") };
        if (kind === "wiz") return { kind, name: nm, hosts: v("wiz-ips").split(",").map((x) => x.trim()).filter(Boolean) };
        if (kind === "homeassistant") return { kind, name: nm, url: v("ha-url"), token: v("ha-token"), entities: $$("input[data-ent]:checked", el).map((x) => x.dataset.ent) };
        if (kind === "lifx") return { kind, name: nm, token: v("lifx-token"), selector: v("lifx-sel") || "all" };
        return { kind, name: nm, api_key: v("gv-key"), devices: $$("input[data-gv]:checked", el).map((x) => JSON.parse(x.dataset.gv)) };
      };
      if (act === "back") return lightsSheet(onDone);
      if (act === "hue-find") {
        const r = await api("/api/setup/discover", { kind: "hue" });
        const found = r.found || [];
        $("#hue-out", el).innerHTML = found.length ? found.map((b) => `<button class="chip" data-ip="${esc(b.ip)}">${esc(b.ip)}</button>`).join("") : `<p class="small faint">No bridge found automatically. Enter its address from the Hue app.</p>`;
        $$("[data-ip]", el).forEach((c) => (c.onclick = () => ($("#hue-ip", el).value = c.dataset.ip)));
        if (found.length === 1) $("#hue-ip", el).value = found[0].ip;
      }
      if (act === "hue-pair") {
        const r = await api("/api/setup/hue/pair", { bridge: v("hue-ip") });
        if (!r.ok) return toast(r.error || r.message, true);
        hue.username = r.username;
        const l = await api("/api/setup/hue/list", { bridge: v("hue-ip"), username: r.username });
        if (!l.ok) return toast(l.message, true);
        $("#hue-rooms", el).innerHTML = `<div class="field"><span>Which room?</span><div class="row" style="flex-wrap:wrap;gap:8px">${l.groups.map((g) => `<button class="chip" data-g="${esc(g.id)}">${esc(g.name)}</button>`).join("")}</div></div>`;
        $$("[data-g]", el).forEach((c) => (c.onclick = () => { hue.group = c.dataset.g; $$("[data-g]", el).forEach((x) => { x.style.background = x === c ? "var(--accent)" : ""; x.style.color = x === c ? "var(--accent-ink)" : ""; }); $("#l-name", el).value = c.textContent; }));
        toast("Paired with your bridge");
      }
      if (act === "wiz-find") {
        const r = await api("/api/setup/discover", { kind: "wiz" });
        const ips = (r.found || []).map((b) => b.ip);
        $("#wiz-out", el).textContent = ips.length ? `Found ${ips.length} bulb${ips.length > 1 ? "s" : ""}.` : "None found. Enter addresses from the WiZ app.";
        if (ips.length) $("#wiz-ips", el).value = ips.join(", ");
      }
      if (act === "ha-load") {
        const r = await api("/api/setup/ha/list", { url: v("ha-url"), token: v("ha-token") });
        if (!r.ok) return toast(r.message, true);
        $("#ha-out", el).innerHTML = r.lights.map((l) => `<label class="row small"><input type="checkbox" data-ent="${esc(l.id)}"> ${esc(l.name)}</label>`).join("") || `<p class="small faint">No lights found.</p>`;
      }
      if (act === "gv-load") {
        const r = await api("/api/setup/govee/list", { api_key: v("gv-key") });
        if (!r.ok) return toast(r.message, true);
        $("#gv-out", el).innerHTML = r.devices.map((d) => `<label class="row small"><input type="checkbox" data-gv='${esc(JSON.stringify({ sku: d.sku, device: d.device }))}'> ${esc(d.name || d.sku)}</label>`).join("") || `<p class="small faint">No lights found.</p>`;
      }
      if (act === "test") { toast("Testing"); const r = await api("/api/setup/lights/test", { spec: spec() }); toast(r.message, !r.ok); }
      if (act === "add") {
        const r = await api("/api/setup/lights/add", { spec: spec() });
        if (!r.ok) return toast(r.message, true);
        toast("Light added");
        refresh();
        lightsSheet(onDone);
      }
    },
  });
}

// ------------------------------------------------------------------ phone, pairing, routine
export async function phoneSheet(onDone) {
  await loadSetup();
  const p = S.setup.settings.phone;
  const topic = p.topic || "sloop-" + Math.random().toString(36).slice(2, 10);
  sheet(`<div class="h2">Phone backup alarm</div>
    <p class="body small" style="margin-bottom:16px">If the strap and lights don't get you up, your phone rings too. It also carries the stay-awake check-ins.</p>
    <ol class="steps"><li>Install the free <b>ntfy</b> app.</li><li>Subscribe to the topic below.</li>
    <li>In ntfy, let <b>max priority</b> alerts ring loudly and break through Focus.</li></ol>
    <div class="stack" style="margin-top:16px"><label class="field"><span>Topic (keep it unguessable)</span><input class="input" id="ph-topic" value="${esc(topic)}"></label>
    <label class="field"><span>Server</span><input class="input" id="ph-server" value="${esc(p.server || "https://ntfy.sh")}"></label></div>
    <div class="row" style="margin-top:20px"><button class="btn secondary grow" data-act="off">Turn off</button><button class="btn primary grow" data-act="save">Save and test</button></div>`, {
    onAction: async (act, el) => {
      if (act === "off") await api("/api/settings", { phone: { topic: "" } });
      if (act === "save") {
        await api("/api/settings", { phone: { topic: $("#ph-topic", el).value.trim(), server: $("#ph-server", el).value.trim() } });
        const r = await api("/api/test/phone", {});
        toast(r.message, !r.ok);
      }
      closeSheet(); refresh(); onDone && onDone();
    },
  });
}

export async function pairSheet() {
  await loadSetup();
  sheet(`<div class="h2">Open Sloop on your phone</div>
    <p class="body small" style="margin-bottom:20px">Scan with your camera on the same Wi-Fi. Then tap <b>Share → Add to Home Screen</b> so Sloop opens full-screen, like an app.</p>
    ${S.setup.demo ? `<p class="note">This is the demo. When Sloop runs on your own computer, a pairing code appears here.</p>` : `<div class="qr"><img src="/api/setup/qr.svg" alt="Pairing QR code"></div>`}
    <div class="copyrow" style="margin-top:18px"><span class="code">${esc(S.setup.pairUrl)}</span><button class="btn small secondary" data-copy="${esc(S.setup.pairUrl)}">Copy</button></div>`);
}

export async function routineSheet() {
  await loadSetup();
  const cur = (S.setup.settings.routine.morning || [])[0] || {};
  sheet(`<div class="h2">Morning routine</div>
    <p class="body small" style="margin-bottom:16px">When your stay-awake guard finishes, Sloop can start any Alexa Routine: the news, the coffee maker, the weather.</p>
    <div class="stack"><label class="field"><span>Voice Monkey token</span><input class="input" id="ro-token" value="${esc(cur.token || "")}" autocomplete="off"></label>
    <label class="field"><span>Voice Monkey device</span><input class="input" id="ro-dev" value="${esc(cur.device || "sloop-morning")}"></label></div>
    <div class="row" style="margin-top:20px"><button class="btn secondary grow" data-act="off">Turn off</button><button class="btn primary grow" data-act="save">Save</button></div>`, {
    onAction: async (act, el) => {
      const morning = act === "save" ? [{ type: "alexa", token: $("#ro-token", el).value.trim(), device: $("#ro-dev", el).value.trim() }] : [];
      await api("/api/settings", { routine: { morning } });
      closeSheet(); refresh();
    },
  });
}
