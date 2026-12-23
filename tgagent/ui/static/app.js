"use strict";
// Every piece of text is set with textContent, never innerHTML: agent output and file
// contents are data and must not be able to add markup or scripts to this page.

let S = null;           // last /api/state
let step = "machine";

function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k === "text") el.textContent = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  for (const c of kids.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}
const $ = (id) => document.getElementById(id);
const fill = (id, ...kids) => { const el = $(id); el.replaceChildren(...kids.flat().filter(Boolean)); return el; };
const gb = (b) => (b / 2 ** 30).toFixed(1) + " GB";

async function api(path, body) {
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  const j = await r.json();
  if (!r.ok) throw new Error(j.error || r.statusText);
  return j;
}

function progress() {
  const bar = h("i");
  const wrap = h("div", { class: "bar indet" }, bar);
  const msg = h("div", { class: "msg" });
  const el = h("div", { class: "progress", role: "status" }, wrap, msg);
  el.update = (m, f) => {
    const parts = String(m || "").split(/(https?:\/\/\S+)/);
    msg.replaceChildren(...parts.map((x, i) => i % 2 ? h("a", { href: x, target: "_blank", rel: "noopener noreferrer", text: "this link" }) : x));
    if (typeof f === "number") { wrap.classList.remove("indet"); bar.style.width = Math.round(f * 100) + "%"; }
    else wrap.classList.add("indet");
  };
  return el;
}

async function runJob(path, body, where) {
  const p = progress();
  where.replaceChildren(p);
  const { job } = await api(path, body);
  for (;;) {
    await new Promise((r) => setTimeout(r, 700));
    const j = await api("/api/job/" + job);
    p.update(j.message, j.fraction);
    if (j.status === "done") { p.remove(); return j.result; }
    if (j.status === "error") { p.remove(); throw new Error(j.error); }
  }
}

function error(where, e) { where.append(h("div", { class: "err", text: e.message || String(e) })); }

async function refresh() {
  S = await api("/api/state");
  $("ver").textContent = "v" + S.version;
  $("home").textContent = "Data folder: " + S.home;
  fill("status",
    h("span", {}, h("span", { class: "dot" + (S.plan ? " on" : "") }), S.plan ? S.plan.processor.toUpperCase() + " · " + S.models[S.plan.model].name : "Not set up"),
    h("span", {}, h("span", { class: "dot" + (S.running ? " on" : "") }), S.running ? "Model running" : "Model stopped"),
    h("span", {}, h("span", { class: "dot" + (S.large_model.enabled ? " on" : "") }), S.large_model.enabled ? "Large model allowed" : "Large model off"));
  const done = {
    machine: !!S.plan, install: S.runtime_installed && S.model_installed && S.running,
    test: !!S.selftest, packages: S.agents.length > 0, sources: S.sources.some((c) => c.status.result === "ok"),
    check: S.agents.some((a) => a.ready) && S.agents.filter((a) => a.ready).every((a) => a.snapshot && a.snapshot.state === "confirmed"), ask: false };
  for (const b of document.querySelectorAll("#steps button")) {
    b.classList.toggle("active", b.dataset.step === step);
    b.classList.toggle("done", done[b.dataset.step]);
  }
  render();
}

function go(s) {
  step = s;
  history.replaceState(null, "", "#" + s);
  for (const p of document.querySelectorAll(".panel")) p.hidden = p.id !== s;
  refresh();
  window.scrollTo(0, 0);
}

function render() {
  ({ machine: renderMachine, install: renderInstall, test: renderTest, packages: renderPackages, sources: renderSources, check: renderCheck, ask: renderAsk })[step]();
}

// ---- 1. machine ----------------------------------------------------------------------
function renderMachine() {
  const hw = S.hardware;
  if (!hw) { fill("hw"); fill("plan"); return; }
  const gpu = hw.gpus.length ? hw.gpus.map((g) => `${g.name} (${g.kind === "integrated" ? "integrated, shares system memory" : g.kind + (g.vram_gb ? ", " + g.vram_gb + " GB" : "")})`).join("; ") : "None usable";
  const npu = hw.npus.length ? hw.npus.map((n) => `${n.name}: ${n.runtime ? "supported" : "not supported yet"}`).join("; ") : "None found";
  fill("hw", h("div", { class: "grid" },
    tile("Processor", hw.cpu.name, `${hw.cpu.cores || "?"} cores, ${hw.cpu.threads || "?"} threads`),
    tile("Memory", hw.ram_gb + " GB", "The model needs about 3 GB of it"),
    tile("Graphics", gpu, hw.gpus.length ? "Used through Vulkan" : ""),
    tile("NPU", npu, (hw.npus.find((n) => n.note) || {}).note || ""),
    tile("Power", hw.battery.present ? (hw.battery.on_battery ? "On battery" : "Plugged in") : "Desktop", hw.os)));
  if (!hw.supported) { fill("plan", h("div", { class: "err", text: "This version runs on Windows only." })); return; }
  renderPlan();
}

function tile(k, v, s) { return h("div", { class: "tile" }, h("div", { class: "k", text: k }), h("div", { class: "v", text: v }), s ? h("div", { class: "s", text: s }) : null); }

const PROC_TEXT = {
  gpu: "Fastest for many short questions. Uses more power.",
  npu: "Uses about half the power and reads long documents fastest, but each request has about 2.5 s of fixed delay.",
  cpu: "Works everywhere. Slowest; use it if the others fail the self-test.",
};

function renderPlan() {
  const p = S.plan;
  const box = fill("plan", h("h2", { text: p ? "Your setup" : "Recommended setup" }));
  if (p) {
    box.append(h("div", { class: "why" }, h("strong", { text: `${p.processor.toUpperCase()} · ${S.models[p.model].name} · ${S.runtime_name}` }), h("ul", { class: "reads" }, [].concat(p.why).map((w) => h("li", { text: w })))));
    for (const w of p.warnings || []) box.append(h("div", { class: "warn", text: w }));
  }
  box.append(h("h3", { text: "Run the model on" }));
  const choice = h("div", { class: "choice" });
  for (const o of S.options) {
    const id = "proc-" + o.processor;
    const lab = h("label", { for: id, class: p && p.processor === o.processor ? "sel" : "" },
      h("input", { type: "radio", name: "proc", id, value: o.processor, checked: p ? p.processor === o.processor : null }),
      h("div", {}, h("strong", { text: `${o.processor.toUpperCase()}: ${o.device_name || ""}` }),
        h("div", { class: "d", text: PROC_TEXT[o.processor] })));
    choice.append(lab);
  }
  box.append(choice);
  const sel = h("select", { id: "model" }, Object.entries(S.models).map(([k, m]) =>
    h("option", { value: k, selected: p && p.model === k ? true : null, disabled: S.hardware.ram_gb < m.min_ram_gb ? true : null },
      `${m.name}${m.tested ? "" : " (not yet tested by us)"}${S.hardware.ram_gb < m.min_ram_gb ? " — needs " + m.min_ram_gb + " GB" : ""}`)));
  box.append(h("h3", { text: "Model" }), sel);
  box.append(h("div", { class: "row" },
    h("button", { class: "secondary", onclick: () => choose({ prefer: "speed" }) }, "Recommend for speed"),
    h("button", { class: "secondary", onclick: () => choose({ prefer: "battery" }) }, "Recommend for battery"),
    h("button", { class: "primary", onclick: () => {
      const r = document.querySelector("input[name=proc]:checked");
      choose({ processor: r ? r.value : null, model: $("model").value });
    } }, "Use this setup"),
    p ? h("button", { class: "primary", onclick: () => go("install") }, "Next: install →") : null));
}

async function choose(body) {
  try { await api("/api/plan", body); await refresh(); }
  catch (e) { error($("plan"), e); }
}

// ---- 2. install ----------------------------------------------------------------------
function renderInstall() {
  const p = S.plan;
  if (!p) { fill("install-body", h("p", { text: "Check your machine first." }), h("button", { class: "primary", onclick: () => go("machine") }, "Go to step 1")); return; }
  const box = fill("install-body",
    h("table", {}, h("tr", {}, h("th", { text: "Part" }), h("th", { text: "What" }), h("th", { text: "Status" })),
      h("tr", {}, h("td", { text: "Runtime" }), h("td", { text: S.runtime_name }), h("td", { text: S.runtime_installed ? "Installed, checksum verified" : "Not installed" })),
      h("tr", {}, h("td", { text: "Model" }), h("td", { text: S.models[p.model].name + (p.runtime === "flm" ? " (NPU build, fetched by FastFlowLM)" : " (Q4_K_M or Q8_0 GGUF)") }),
        h("td", { text: S.model_installed ? "Installed, checksum verified" : "Not installed" })),
      h("tr", {}, h("td", { text: "Server" }), h("td", { text: "127.0.0.1 only; " + (p.runtime === "flm" ? "FastFlowLM" : "llama-server with a private key") }),
        h("td", { text: S.running ? "Running" : "Stopped" }))));
  const out = h("div");
  const ready = S.runtime_installed && S.model_installed;
  box.append(h("div", { class: "row" },
    !ready ? h("button", { class: "primary", onclick: () => act("/api/install", out) }, "Download and install (about 2–3 GB)") : null,
    ready && !S.running ? h("button", { class: "primary", onclick: () => act("/api/start", out) }, "Start the model") : null,
    S.running ? h("button", { class: "secondary", onclick: async () => { await api("/api/stop", {}); refresh(); } }, "Stop the model") : null,
    S.running ? h("button", { class: "primary", onclick: () => go("test") }, "Next: self-test →") : null), out);
}

async function act(path, out) {
  try { await runJob(path, {}, out); await refresh(); }
  catch (e) { error(out, e); }
}

// ---- 3. self-test --------------------------------------------------------------------
function renderTest() {
  const r = S.selftest;
  $("btn-test").disabled = !S.running;
  const box = fill("test-body", !S.running ? h("div", { class: "warn", text: "Start the model first (step 2)." }) : null);
  if (!r) return;
  const same = r.plan && S.plan && r.plan.processor === S.plan.processor && r.plan.model === S.plan.model;
  if (!same) box.append(h("div", { class: "warn", text: "This result is for a different setup from the one you're using now. Run the self-test again." }));
  const all = [...r.checks, ...Object.values(r.agents || {}).flatMap((a) => a.checks || [])];
  const verdict = { pass: "Everything passed.", warn: "It works, with warnings: read them before relying on it.", fail: "Something failed: try another processor or model in step 1." }[r.verdict];
  box.append(h("div", { class: r.verdict === "fail" ? "err" : r.verdict === "warn" ? "warn" : "why" },
    h("strong", { text: verdict }), h("div", { class: "msg", text: `Tested ${r.at.replace("T", " ")} on ${r.plan ? r.plan.processor.toUpperCase() + " · " + S.models[r.plan.model].name : "?"} in ${r.seconds} s.` })));
  box.append(h("table", {}, h("tr", {}, h("th", { text: "Check" }), h("th", { text: "Result" }), h("th", { text: "Detail" })),
    all.map((c) => h("tr", {}, h("td", { text: c.name }), h("td", {}, h("span", { class: "badge " + c.result, text: c.result })), h("td", { text: c.detail })))));
  box.append(h("div", { class: "row" }, h("button", { class: "primary", onclick: () => go("packages") }, "Next: packages →")));
}

// ---- 4. packages -----------------------------------------------------------------------
const TYPE_TEXT = (types) => types.filter((t) => t !== "identifiers").join(", ");

function renderPackages() {
  const box = fill("packages-body");
  if (S.catalogue_error) box.append(h("div", { class: "err", text: "Couldn't read the catalogue: " + S.catalogue_error }));
  for (const p of S.catalogue) box.append(packageCard(p));
  box.append(h("p", { class: "msg", text: "The tool enforces two things: an agent gets only the record types it declares, and an MCP connector can call only the tools it lists. A package's own code still runs with your permissions, so install packages only from a catalogue you trust." }));
}

function packageCard(p) {
  const out = h("div");
  const card = h("div", { class: "card" },
    h("h3", { text: p.name }), h("div", { class: "meta", text: `${p.category || ""} · v${p.version} · by ${p.author || "unknown"}` }),
    h("p", { text: p.description }),
    (p.agents || []).length ? h("h4", { text: "Agents" }) : null,
    h("ul", { class: "reads" }, (p.agents || []).map((a) => h("li", {}, h("strong", { text: a.name + ": " }), a.description,
      h("div", { class: "meta", text: "Reads: " + TYPE_TEXT(a.needs) })))),
    (p.connectors || []).length ? h("h4", { text: "Connectors" }) : null,
    h("ul", { class: "reads" }, (p.connectors || []).map((c) => h("li", {}, h("strong", { text: c.name + ": " }), c.description,
      h("div", { class: "meta", text: `Brings in: ${TYPE_TEXT(c.provides)} · ` + (c.kind === "mcp" ? `Internet: ${c.mcp.hosts.join(", ")} only, read-only tools` : "Internet: none, reads a folder you choose") })))),
    h("dl", { class: "perms" }, h("dt", { text: "Large model" }), h("dd", { text: p.permissions.large_model })));
  if (!p.installed) {
    card.append(h("div", { class: "row" }, h("button", { class: "primary", onclick: async () => {
      try { await runJob("/api/packages/install", { id: p.id }, out); await refresh(); } catch (e) { error(out, e); }
    } }, "Install " + p.name)), out);
    return card;
  }
  card.append(h("div", { class: "row" },
    h("span", { class: "badge pass", text: "installed v" + p.installed_version }),
    h("button", { class: "primary", onclick: () => go("sources") }, "Add your sources →"),
    p.has_sample ? h("button", { class: "secondary", disabled: !S.running, onclick: async () => {
      try {
        const r = await runJob("/api/packages/sample", { id: p.id }, out);
        out.replaceChildren(h("div", { class: "why", text: `Added ${r.length} sample source(s): ` + r.map((x) => `${x.result} (${x.message})`).join("; ") }));
        await refresh();
      } catch (e) { error(out, e); }
    } }, "Try it with sample data") : null,
    h("button", { class: "link", onclick: () => confirmText(out, `Remove ${p.name}? Its code is deleted and every source using its connectors is revoked. Tick the box to delete its agents' own data too.`, async (deleteData) => {
      try { await api("/api/packages/remove", { id: p.id, delete_data: deleteData }); await refresh(); } catch (e) { error(out, e); }
    }) }, "Remove")),
    p.sample_note ? h("p", { class: "meta", text: p.sample_note }) : null, out);
  return card;
}

function confirmText(where, text, onYes, box = "Also delete its data") {
  const cb = h("input", { type: "checkbox", id: "confirm-cb" });
  where.replaceChildren(h("div", { class: "warn" }, h("div", { text }),
    box ? h("label", { class: "switch" }, cb, box) : null,
    h("div", { class: "row" }, h("button", { class: "secondary", onclick: () => where.replaceChildren() }, "Cancel"),
      h("button", { class: "primary", onclick: () => onYes(cb.checked) }, "Yes, go ahead"))));
}

// ---- 5. sources --------------------------------------------------------------------------
function renderSources() {
  const box = fill("sources-body");
  const conns = Object.entries(S.connectors);
  if (!conns.length) { box.append(h("p", { text: "Install a package first: it brings the connectors." }), h("button", { class: "primary", onclick: () => go("packages") }, "Go to packages")); return; }
  if (S.sources.length) {
    box.append(h("h2", { text: "Your sources" }));
    for (const c of S.sources) box.append(sourceCard(c));
  } else {
    box.append(h("p", { class: "msg", text: "No sources yet. Add one below, or try the sample data from the Packages step." }));
  }
  box.append(h("h2", { text: "Add a source" }), addSourceForm());
  const act = h("div");
  box.append(h("h2", { text: "Activity" }), h("p", { class: "msg", text: "What was accessed, by which source or agent, and what was done. Counts only, never the data." }),
    h("button", { class: "secondary", onclick: async () => {
      const r = await api("/api/audit", { n: 40 });
      const SKIP = ["at", "event", "connection", "connector", "where", "sees", "expires"];
      const val = (v) => typeof v !== "object" || v === null ? v : Array.isArray(v) ? v.join(", ") : Object.entries(v).map(([k, n]) => `${n} ${k}`).join(", ");
      act.replaceChildren(h("div", { class: "scroll" }, h("table", { class: "activity" }, h("tr", {}, h("th", { text: "When" }), h("th", { text: "Event" }), h("th", { text: "Detail" })),
        r.audit.reverse().map((e) => h("tr", {}, h("td", { text: e.at.slice(5, 16).replace("T", " ") }), h("td", { text: e.event.replace(/_/g, " ") }),
          h("td", { text: Object.entries(e).filter(([k]) => !SKIP.includes(k)).map(([k, v]) => `${k.replace(/_/g, " ")}: ${val(v)}`).join(" · ") }))))));
    } }, "Show recent activity"), act);
}

const RESULT_BADGE = { ok: "pass", warning: "warn", broken: "fail", never: "warn" };

function sourceCard(c) {
  const meta = S.connectors[c.connector] || { name: c.connector, refresh_options: [] };
  const out = h("div");
  const opts = h("div");
  for (const o of meta.refresh_options || []) opts.append(h("label", { for: "opt-" + c.id + o.id, text: o.label }), h("input", { id: "opt-" + c.id + o.id, "data-opt": o.id, type: o.secret ? "password" : "text", autocomplete: "off" }));
  const st = c.status;
  const card = h("div", { class: "card" + (c.live ? "" : " expired") },
    h("div", { class: "row" }, h("h3", { text: c.label }), h("span", { class: "badge " + (RESULT_BADGE[st.result] || "warn"), text: st.result === "never" ? "not read yet" : st.result })),
    h("div", { class: "meta", text: `${meta.name} · ${c.consent.where}` }),
    h("dl", { class: "perms" },
      h("dt", { text: "Sees" }), h("dd", { text: TYPE_TEXT(c.consent.sees) }),
      h("dt", { text: "Can do" }), h("dd", { text: c.consent.can_do + (c.consent.tools ? ": " + c.consent.tools.join("; ") : "") }),
      c.consent.never ? h("dt", { text: "Never" }) : null, c.consent.never ? h("dd", { text: c.consent.never }) : null,
      h("dt", { text: "Internet" }), h("dd", { text: c.consent.network }),
      h("dt", { text: "Purpose" }), h("dd", { text: c.consent.purpose }),
      h("dt", { text: "Consent" }), h("dd", { text: c.live ? `Given ${c.consent.granted}, until ${c.consent.expires}` : `Ended ${c.consent.expires}: agents can't use this source until you renew it` }),
      h("dt", { text: "Last read" }), h("dd", { text: (st.at ? st.at.replace("T", " ") + ": " : "") + st.message + (st.counts && Object.keys(st.counts).length ? " (" + Object.entries(st.counts).filter(([k]) => k !== "identifiers").map(([k, v]) => `${v} ${k}`).join(", ") + ")" : "") })),
    (st.files || []).some((f) => f.status !== "ok") ? h("details", {}, h("summary", { text: "Files" }),
      h("table", {}, (st.files || []).map((f) => h("tr", {}, h("td", { text: f.file }), h("td", { text: f.status }), h("td", { text: f.detail }))))) : null,
    opts,
    h("div", { class: "row" },
      c.live ? h("button", { class: "primary", onclick: () => refreshSource(c, opts, out) }, c.kind === "mcp" ? "Connect and read" : "Read now") : null,
      c.kind === "folder" ? h("button", { class: "secondary", onclick: () => api("/api/sources/open", { id: c.id }).catch((e) => error(out, e)) }, "Open the folder") : null,
      h("button", { class: "secondary", onclick: async () => { try { await api("/api/sources/renew", { id: c.id, days: 90 }); await refresh(); } catch (e) { error(out, e); } } }, c.live ? "Extend 90 days" : "Renew for 90 days"),
      h("button", { class: "link", onclick: () => confirmText(out, `Revoke ${c.label}? The source, its records and any stored sign-in are deleted. Your own files are not touched.`, async () => {
        try { await api("/api/sources/revoke", { id: c.id }); await refresh(); } catch (e) { error(out, e); }
      }, null) }, "Revoke")),
    out);
  return card;
}

async function refreshSource(c, opts, out) {
  const options = {};
  for (const i of opts.querySelectorAll("input[data-opt]")) if (i.value) options[i.dataset.opt] = i.value;
  try {
    const r = await runJob("/api/sources/refresh", { id: c.id, options }, out);
    for (const i of opts.querySelectorAll("input[data-opt]")) i.value = "";
    const held = Object.values(r.prepared || {}).flatMap((p) => p.held_back || []);
    await refresh();
    const where = document.querySelector("#sources-body");
    if (held.length && where) where.prepend(h("div", { class: "warn", text: `${held.length} item(s) contained text addressed to an AI. That text was kept away from the models.` }));
  } catch (e) { error(out, e); }
}

function addSourceForm() {
  const out = h("div");
  const consent = h("div");
  const sel = h("select", { id: "new-connector" }, h("option", { value: "", text: "Choose a connector…" }),
    Object.entries(S.connectors).map(([id, m]) => h("option", { value: id, text: `${m.name} (${m.kind === "mcp" ? "MCP server" : "folder"})` })));
  const fields = h("div");
  const label = h("input", { type: "text", id: "new-label", placeholder: "A name for this source, such as 'Savings account statements'" });
  const days = h("select", { id: "new-days" }, S.expiry_days.map((d) => h("option", { value: d, selected: d === 90 ? true : null, text: `${d} days` })));
  const path = h("input", { type: "text", id: "new-path", placeholder: "D:\\Statements\\Bank" });
  const pattern = h("input", { type: "text", id: "new-pattern" });
  const preview = async () => {
    consent.replaceChildren();
    const m = S.connectors[sel.value];
    if (!m) return;
    try {
      const t = await api("/api/sources/consent", { connector: sel.value, config: m.kind === "folder" ? { path: path.value, pattern: pattern.value } : {} });
      consent.replaceChildren(h("div", { class: "consent" },
        h("h3", { text: "Your consent" }),
        h("dl", { class: "perms" },
          h("dt", { text: "Reads" }), h("dd", { text: t.where }),
          h("dt", { text: "Sees" }), h("dd", { text: TYPE_TEXT(t.sees) }),
          h("dt", { text: "Can do" }), h("dd", { text: t.can_do + (t.tools ? ": " + t.tools.join("; ") : "") }),
          t.never ? h("dt", { text: "Never" }) : null, t.never ? h("dd", { text: t.never }) : null,
          h("dt", { text: "Internet" }), h("dd", { text: t.network }),
          h("dt", { text: "Purpose" }), h("dd", { text: t.purpose }),
          h("dt", { text: "Until" }), h("dd", {}, days, h("span", { class: "meta", text: " You can revoke it at any time." })))));
    } catch (e) { error(consent, e); }
  };
  const show = () => {
    const m = S.connectors[sel.value];
    fields.replaceChildren();
    if (!m) { consent.replaceChildren(); return; }
    fields.append(h("p", { class: "meta", text: m.description }));
    if (m.kind === "folder") {
      pattern.value = (m.folder || {}).pattern || "*";
      fields.append(h("label", { for: "new-path", text: (m.folder || {}).help || "Folder" }),
        h("div", { class: "row" }, path, h("button", { class: "secondary", onclick: async () => {
          const r = await api("/api/pick-folder", {}); if (r.path) { path.value = r.path; preview(); }
        } }, "Browse…")),
        h("label", { for: "new-pattern", text: "Which files (only this folder, not its subfolders)" }), pattern);
    } else {
      fields.append(h("p", { text: `Server: ${m.mcp.url}. When you connect, your browser opens the provider's own login page. This tool never sees your password.` }));
    }
    fields.append(h("label", { for: "new-label", text: "Name" }), label);
    preview();
  };
  sel.addEventListener("change", show);
  path.addEventListener("change", preview);
  pattern.addEventListener("change", preview);
  return h("div", { class: "card" }, h("label", { for: "new-connector", text: "Connector" }), sel, fields, consent,
    h("div", { class: "row" }, h("button", { class: "primary", onclick: async () => {
      const m = S.connectors[sel.value];
      if (!m) return error(out, new Error("Choose a connector."));
      try {
        await api("/api/sources/add", { connector: sel.value, label: label.value, days: Number(days.value),
          config: m.kind === "folder" ? { path: path.value, pattern: pattern.value } : {} });
        out.replaceChildren(h("div", { class: "why", text: "Added. Read it now from its card above." }));
        await refresh();
      } catch (e) { error(out, e); }
    } }, "Give consent and add")), out);
}

// ---- 6. check --------------------------------------------------------------------------------
let checkAgent = "";
const SNAP_CLASS = { confirmed: "why", changed: "warn", unconfirmed: "warn" };
const money = (v) => typeof v === "number" ? (v < 0 ? "−₹" : "₹") + Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 0 }) : v;
const cellText = (v, kind) => v === null || v === undefined ? "" : Array.isArray(v) ? v.join(", ") :
  kind === "money" ? money(v) : typeof v === "number" ? v.toLocaleString("en-IN", { maximumFractionDigits: 3 }) : String(v);

async function renderCheck() {
  const box = fill("check-body");
  const ready = S.agents.filter((a) => a.ready);
  if (!ready.length) { box.append(h("p", { text: "Add a source and read it first." }), h("button", { class: "primary", onclick: () => go("sources") }, "Go to sources")); return; }
  if (!ready.some((a) => a.id === checkAgent)) checkAgent = ready[0].id;
  box.append(h("div", { class: "row" }, h("label", { for: "check-pick", text: "Agent" }),
    h("select", { id: "check-pick", onchange: (e) => { checkAgent = e.target.value; renderCheck(); } },
      ready.map((a) => h("option", { value: a.id, selected: a.id === checkAgent ? true : null,
        text: a.name + (a.snapshot && a.snapshot.state === "confirmed" ? " (confirmed)" : "") })))));
  const body = h("div", { text: "Loading…" });
  box.append(body);
  let snap;
  try { snap = await api("/api/snapshot", { id: checkAgent }); } catch (e) { body.replaceChildren(); return error(body, e); }
  const out = h("div");
  body.replaceChildren(
    h("div", { class: SNAP_CLASS[snap.status.state] || "warn", text: snap.status.text }),
    snap.summary.length ? h("div", { class: "grid" }, snap.summary.map(([k, v]) => tile(k, v, ""))) : null,
    ...snap.sections.map((sec) => snapshotSection(snap.agent, sec)),
    h("div", { class: "row" }, h("button", { class: "primary", onclick: async () => {
      try { const st = await api("/api/snapshot/confirm", { id: snap.agent }); await refresh(); out.replaceChildren(h("div", { class: "why", text: st.text })); }
      catch (e) { error(out, e); }
    } }, snap.status.state === "confirmed" ? "Confirm again" : "This matches reality: confirm"),
      h("span", { class: "msg", text: "Confirming records exactly this data. New or changed data will ask you to look again." })),
    out);
}

function snapshotSection(agentId, sec) {
  const ed = sec.editable || {};
  const fields = Object.keys(ed);
  const table = h("table", { class: "snap" },
    h("tr", {}, sec.columns.map((c) => h("th", { text: c[1] })), h("th", { text: "" })),
    sec.rows.map((r) => {
      const tr = h("tr", { class: (r.excluded ? "excluded" : "") + (r.corrected.length ? " corrected" : "") });
      for (const [key, , kind] of sec.columns) {
        const fixed = r.corrected.includes(key);
        const td = h("td", fixed ? { class: "fixed", title: "You corrected this", text: cellText(r.cells[key], kind) + " ✎" }
                                 : { text: cellText(r.cells[key], kind) });
        tr.append(td);
      }
      const act = h("td", { class: "fix" });
      if (r.excluded || r.corrected.length) {
        act.append(h("span", { class: "msg", text: r.excluded ? "Left out" : "" }),
          h("button", { class: "link", onclick: () => api("/api/correct/undo", { record: r.id }).then(renderCheck) }, "Undo"));
      }
      if (!r.excluded) {
        if (fields.length) act.append(h("button", { class: "link", onclick: () => editRow(agentId, sec, r, tr) }, "Fix"));
        act.append(h("button", { class: "link", onclick: () => api("/api/correct", { id: agentId, type: sec.type, record: r.id, exclude: true }).then(renderCheck) }, "Leave out"));
      }
      tr.append(act);
      return tr;
    }));
  return h("div", {}, h("h2", { text: `${sec.title} (${sec.rows.length})` }), sec.note ? h("p", { class: "msg", text: sec.note }) : null,
    h("div", { class: "scroll snap-wrap" }, table));
}

function editRow(agentId, sec, r, tr) {
  const ed = sec.editable;
  const form = h("div", { class: "row" });
  const inputs = {};
  for (const [field, spec] of Object.entries(ed)) {
    const id = `fix-${r.id}-${field}`;
    const cur = r.cells[field];
    inputs[field] = Array.isArray(spec)
      ? h("select", { id }, spec.map((v) => h("option", { value: v, selected: String(v) === String(cur) ? true : null, text: String(v) })))
      : h("input", { id, type: "number", step: "any", value: cur ?? "" });
    form.append(h("label", { for: id, text: field.replace(/_/g, " ") }), inputs[field]);
  }
  const msg = h("div");
  form.append(h("button", { class: "primary", onclick: async () => {
    try {
      for (const [field, el] of Object.entries(inputs)) {
        if (String(el.value) !== String(r.cells[field] ?? "")) await api("/api/correct", { id: agentId, type: sec.type, record: r.id, field, value: el.value });
      }
      renderCheck();
    } catch (e) { error(msg, e); }
  } }, "Save"), h("button", { class: "secondary", onclick: () => renderCheck() }, "Cancel"), msg);
  const row = h("tr", {}, h("td", { colspan: sec.columns.length + 1 }, form));
  tr.after(row);
}

// ---- 7. ask --------------------------------------------------------------------------------
let askAgent = "";
function renderAsk() {
  const ready = S.agents.filter((a) => a.ready);
  const box = fill("ask-body");
  if (!S.running) box.append(h("div", { class: "warn", text: "Start the model first (step 2)." }));
  if (!ready.length) { box.append(h("p", { text: "Add a source and read it first: agents answer only from data you've connected." }), h("button", { class: "primary", onclick: () => go("sources") }, "Go to sources")); return; }
  if (askAgent && !ready.some((a) => a.id === askAgent)) askAgent = "";
  const shown = askAgent ? ready.filter((a) => a.id === askAgent) : ready;
  const q = h("textarea", { id: "q", placeholder: "Ask about your data…" });
  const out = h("div");
  box.append(
    h("div", { class: "row" }, h("label", { for: "agent-pick", text: "Ask" }),
      h("select", { id: "agent-pick", onchange: (e) => { askAgent = e.target.value; renderAsk(); } },
        h("option", { value: "", selected: askAgent ? null : true, text: `Any agent: the orchestrator picks (${ready.map((a) => a.name).join(", ")})` }),
        ready.map((a) => h("option", { value: a.id, selected: a.id === askAgent ? true : null, text: a.name })))),
    h("div", { class: "examples" }, shown.flatMap((a) => a.examples.slice(0, askAgent ? 6 : 2)).map((x) => h("button", { onclick: () => { q.value = x; } }, x))),
    q,
    h("div", { class: "row" },
      h("button", { class: "primary", disabled: !S.running, onclick: () => ask(q.value, out) }, "Ask"),
      h("label", { class: "switch" }, h("input", { type: "checkbox", checked: S.large_model.enabled ? true : null, onchange: async (e) => {
        await api("/api/settings", { large_model_enabled: e.target.checked }); refresh(); } }),
        "Allow sending masked questions to " + S.large_model.model + " (you still approve each one)")),
    out);
}

async function ask(question, out) {
  if (!question.trim()) return;
  try {
    const r = await runJob("/api/ask", { question, agent: askAgent }, out);
    out.replaceChildren(answerView(r));
  } catch (e) { error(out, e); }
}

function provenanceView(p) {
  if (!p) return null;
  const warn = [...p.stale.map((x) => "Old data: " + x), ...p.missing.map((x) => "Missing: no " + x + " from any source"), ...p.broken.map((x) => "Broken source: " + x), ...(p.expired || [])];
  return h("div", {}, h("div", { class: "msg", text: "Based on: " + (p.sources.map((s) => `${s.source} (as of ${s.as_of})`).join("; ") || "no sources") }),
    warn.length ? h("div", { class: "warn", text: warn.join(". ") + "." }) : null);
}

function snapshotNote(st) {
  if (!st || st.state === "confirmed") return null;
  return h("div", { class: "msg" }, st.text + " ", h("button", { class: "link", onclick: () => go("check") }, "Check it"));
}

function markUnchecked(text, unchecked) {
  // the large model's answer, with numbers that couldn't be checked marked
  const box = h("div", { class: "pre-wrap" });
  if (!unchecked.length) { box.textContent = text; return box; }
  const esc = unchecked.map((u) => u.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).sort((a, b) => b.length - a.length);
  const parts = text.split(new RegExp("(" + esc.join("|") + ")"));
  box.append(...parts.map((p, i) => i % 2 ? h("mark", { title: "Not in your data and not simple arithmetic on it: the large model's own figure", text: p }) : p));
  return box;
}

function answerView(r) {
  const route = r.route;
  const who = `${r.agent_name} agent · topic ${route.intent}`;
  if (r.status === "refused") {
    return h("div", { class: "answer blocked" }, h("div", { class: "tag", text: "Refused · asks the tool to act" }), h("div", { text: r.answer }));
  }
  if (r.status === "no_data") {
    return h("div", { class: "answer local" }, h("div", { class: "tag", text: `Routed to the ${r.agent_name} agent` }),
      h("div", { text: r.answer }), h("button", { class: "secondary", onclick: () => go("sources") }, "Go to sources"));
  }
  if (r.status === "answered" || r.status === "withheld") {
    return h("div", { class: "answer local" },
      h("div", { class: "tag", text: `Answered on this computer by the ${who} · ${r.seconds} s` }),
      r.status === "withheld" ? h("div", { class: "warn", text: r.note }) : null,
      h("div", { text: r.status === "withheld" ? "" : r.answer }),
      provenanceView(r.provenance), snapshotNote(r.snapshot),
      h("details", {}, h("summary", { text: "The computed facts it used" }), h("pre", { text: r.facts })));
  }
  if (r.status === "blocked") {
    return h("div", { class: "answer blocked" }, h("div", { class: "tag", text: "Stopped by the leak check" }), h("div", { text: r.answer }));
  }
  const res = h("div");
  const can = S.large_model.enabled;
  return h("div", { class: "answer cloud" },
    h("div", { class: "tag", text: `Needs the large model · ${who} · ${route.escalated_by_rule ? "sent on by a fixed rule" : "the small model judged it hard"} · ${r.seconds} s` }),
    h("p", { text: r.answer }), snapshotNote(r.snapshot),
    h("h3", { text: "Your question, as it would be sent" }), h("pre", { text: r.masked_question }),
    h("h3", { text: "The summary that would go with it" }), h("pre", { text: r.masked_context }),
    h("details", {}, h("summary", { text: "The exact request (also saved in the agent's outbox)" }), h("pre", { text: JSON.stringify(r.payload, null, 2) })),
    h("p", { class: "msg", text: "Leak check: nothing that identifies you was found." }),
    h("div", { class: "row" },
      h("button", { class: "primary", disabled: !can, onclick: async () => {
        try {
          const s = await runJob("/api/send", { pending_id: r.pending_id }, res);
          res.replaceChildren(h("div", { class: s.status === "error" ? "err" : "answer cloud" },
            h("div", { class: "tag", text: s.status === "error" ? "Not sent" : "Answer from the large model, names restored here" }),
            s.status === "error" ? h("div", { class: "pre-wrap", text: s.answer }) : markUnchecked(s.answer, s.unchecked || []),
            s.note ? h("p", { class: (s.unchecked || []).length ? "warn" : "msg", text: s.note }) : null,
            s.number_check && s.number_check.length ? h("details", {}, h("summary", { text: "How each number was checked" }),
              h("table", {}, s.number_check.map((c) => h("tr", {}, h("td", { text: c.text }), h("td", { text: c.status === "unchecked" ? "not checked" : c.status === "given" ? "in your data" : "worked out" }), h("td", { text: c.status === "computed" ? c.how : "" }))))) : null));
        } catch (e) { error(res, e); }
      } }, "Send this"),
      !can ? h("span", { class: "msg", text: "Sending is off. Turn it on above if you want to send masked questions." }) : null),
    res);
}

// ---- start -----------------------------------------------------------------------------
for (const b of document.querySelectorAll("#steps button")) b.addEventListener("click", () => go(b.dataset.step));
$("btn-check").addEventListener("click", async () => {
  const out = $("hw");
  try { await runJob("/api/check", {}, out); const r = await api("/api/plan", { prefer: "speed", save: !S.plan }); await refresh(); }
  catch (e) { error(out, e); }
});
$("btn-test").addEventListener("click", async () => {
  const out = $("test-body");
  try { await runJob("/api/selftest", {}, out); await refresh(); } catch (e) { error(out, e); }
});
const STEPS = ["machine", "install", "test", "packages", "sources", "check", "ask"];
go(STEPS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "machine");
