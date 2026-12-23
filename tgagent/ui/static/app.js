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
    msg.textContent = m || "";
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
    test: !!S.selftest, agents: Object.keys(S.installed).length > 0, ask: false };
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
  ({ machine: renderMachine, install: renderInstall, test: renderTest, agents: renderAgents, ask: renderAsk })[step]();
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
  box.append(h("div", { class: "row" }, h("button", { class: "primary", onclick: () => go("agents") }, "Next: agents →")));
}

// ---- 4. agents -----------------------------------------------------------------------
function renderAgents() {
  const box = fill("agents-body");
  if (S.catalogue_error) box.append(h("div", { class: "err", text: "Couldn't read the catalogue: " + S.catalogue_error }));
  for (const a of S.catalogue) box.append(agentCard(a));
  box.append(h("p", { class: "msg", text: "In this version, permissions are declarations, shown so you can decide; the tool doesn't yet stop an agent's own code from doing more. Install agents only from a catalogue you trust." }));
}

function agentCard(a) {
  const inst = S.installed[a.id];
  const out = h("div");
  const card = h("div", { class: "card" },
    h("h3", { text: a.name }), h("div", { class: "meta", text: `${a.category || ""} · v${a.version} · by ${a.author || "unknown"}` }),
    h("p", { text: a.description }),
    h("strong", { text: "It reads" }),
    h("ul", { class: "reads" }, (a.reads || []).map((r) => h("li", {}, h("strong", { text: r.label + " " }), h("span", { class: "meta", text: `(${r.files}) ${r.help || ""}` })))),
    h("dl", { class: "perms" },
      h("dt", { text: "Files" }), h("dd", { text: a.permissions.files }),
      h("dt", { text: "Internet" }), h("dd", { text: a.permissions.network }),
      h("dt", { text: "Large model" }), h("dd", { text: a.permissions.large_model })));
  if (!inst) {
    card.append(h("div", { class: "row" }, h("button", { class: "primary", onclick: async () => {
      try { await runJob("/api/agents/install", { id: a.id }, out); await refresh(); } catch (e) { error(out, e); }
    } }, "Install " + a.name)), out);
    return card;
  }
  const opts = h("div");
  for (const o of a.ingest_options || []) {
    opts.append(h("label", { for: "opt-" + a.id + o.id, text: o.label }), h("input", { id: "opt-" + a.id + o.id, "data-opt": o.id, type: o.secret ? "password" : "text", autocomplete: "off" }));
  }
  card.append(
    h("h3", { text: "Add your files" }),
    h("p", { class: "meta", text: "Copy the files into this agent's folder, or try it first with made-up sample data. " + (a.sample_note || "") }),
    h("div", { class: "row" },
      h("button", { class: "secondary", onclick: () => api("/api/agents/open-inbox", { id: a.id }).catch((e) => error(out, e)) }, "Open its folder"),
      h("button", { class: "secondary", onclick: async () => {
        try { const r = await api("/api/agents/sample", { id: a.id }); out.replaceChildren(h("div", { class: "why", text: "Added sample files: " + r.files.join(", ") })); } catch (e) { error(out, e); }
      } }, "Use sample data")),
    h("div", { class: "msg", text: "Folder: " + inst.inbox }),
    opts,
    h("div", { class: "row" },
      h("button", { class: "primary", disabled: !S.running, onclick: () => ingest(a, out, opts) }, "Read the files"),
      inst.has_data ? h("button", { class: "primary", onclick: () => { askAgent = a.id; go("ask"); } }, "Ask " + a.name + " →") : null,
      h("button", { class: "link", onclick: async () => {
        confirmText(out, `Remove ${a.name}? Its code is deleted. Tick the box to delete its data too.`, async (deleteData) => {
          try { await api("/api/agents/remove", { id: a.id, delete_data: deleteData }); await refresh(); } catch (e) { error(out, e); }
        });
      } }, "Remove")),
    out);
  return card;
}

function confirmText(where, text, onYes) {
  const cb = h("input", { type: "checkbox", id: "deldata" });
  where.replaceChildren(h("div", { class: "warn" }, h("div", { text }),
    h("label", { class: "switch" }, cb, "Also delete its data"),
    h("div", { class: "row" }, h("button", { class: "secondary", onclick: () => where.replaceChildren() }, "Cancel"),
      h("button", { class: "primary", onclick: () => onYes(cb.checked) }, "Remove"))));
}

async function ingest(a, out, opts) {
  const options = {};
  for (const i of opts.querySelectorAll("input[data-opt]")) if (i.value) options[i.dataset.opt] = i.value;
  try {
    const r = await runJob("/api/agents/ingest", { id: a.id, options }, out);
    for (const i of opts.querySelectorAll("input[data-opt]")) i.value = "";
    out.replaceChildren(
      h("table", {}, h("tr", {}, h("th", { text: "File" }), h("th", { text: "Read by" }), h("th", { text: "Result" })),
        r.files.map((f) => h("tr", {}, h("td", { text: f.file }), h("td", { text: f.connector || "" }),
          h("td", { text: f.status === "ok" ? Object.entries(f).filter(([k]) => !["file", "connector", "status"].includes(k)).map(([k, v]) => `${v} ${k.replace("_", " ")}`).join(", ") || "ok" : f.status })))),
      r.sorted_by ? h("p", { class: "msg", text: "Transactions sorted by: " + Object.entries(r.sorted_by).map(([k, v]) => `${k} ${v}`).join(", ") }) : null,
      (r.quarantined || []).length ? h("div", { class: "warn", text: `${r.quarantined.length} item(s) contained text addressed to an AI. That text was kept away from the models.` }) : null);
    await refresh();
  } catch (e) { error(out, e); }
}

// ---- 5. ask --------------------------------------------------------------------------
let askAgent = null;
function renderAsk() {
  const ids = Object.keys(S.installed).filter((k) => S.installed[k].has_data);
  const box = fill("ask-body");
  if (!S.running) box.append(h("div", { class: "warn", text: "Start the model first (step 2)." }));
  if (!ids.length) { box.append(h("p", { text: "Install an agent and read some files first." }), h("button", { class: "primary", onclick: () => go("agents") }, "Go to agents")); return; }
  if (!ids.includes(askAgent)) askAgent = ids[0];
  const a = S.installed[askAgent];
  const q = h("textarea", { id: "q", placeholder: "Ask about your " + (a.name || "data") + "…" });
  const out = h("div");
  box.append(
    h("div", { class: "row" }, h("label", { for: "agent-pick", text: "Agent" }),
      h("select", { id: "agent-pick", onchange: (e) => { askAgent = e.target.value; renderAsk(); } },
        ids.map((k) => h("option", { value: k, selected: k === askAgent ? true : null }, S.installed[k].name)))),
    h("div", { class: "examples" }, (a.examples || []).map((x) => h("button", { onclick: () => { q.value = x; } }, x))),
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
    const r = await runJob("/api/ask", { id: askAgent, question }, out);
    out.replaceChildren(answerView(r));
  } catch (e) { error(out, e); }
}

function answerView(r) {
  const route = r.route;
  if (r.status === "answered" || r.status === "withheld") {
    return h("div", { class: "answer local" },
      h("div", { class: "tag", text: `Answered on this computer · ${r.seconds} s · routed as ${route.intent}` }),
      r.status === "withheld" ? h("div", { class: "warn", text: r.note }) : null,
      h("div", { text: r.status === "withheld" ? "" : r.answer }),
      h("details", {}, h("summary", { text: "The computed facts it used" }), h("pre", { text: r.facts })));
  }
  if (r.status === "blocked") {
    return h("div", { class: "answer blocked" }, h("div", { class: "tag", text: "Stopped by the leak check" }), h("div", { text: r.answer }));
  }
  const res = h("div");
  const can = S.large_model.enabled;
  return h("div", { class: "answer cloud" },
    h("div", { class: "tag", text: `Needs the large model · ${route.escalated_by_rule ? "sent on by a fixed rule" : "the small model judged it hard"} · ${r.seconds} s` }),
    h("p", { text: r.answer }),
    h("h3", { text: "Your question, as it would be sent" }), h("pre", { text: r.masked_question }),
    h("h3", { text: "The summary that would go with it" }), h("pre", { text: r.masked_context }),
    h("details", {}, h("summary", { text: "The exact request (also saved in the agent's outbox)" }), h("pre", { text: JSON.stringify(r.payload, null, 2) })),
    h("p", { class: "msg", text: "Leak check: nothing that identifies you was found." }),
    h("div", { class: "row" },
      h("button", { class: "primary", disabled: !can, onclick: async () => {
        try {
          const s = await runJob("/api/send", { id: askAgent, pending_id: r.pending_id }, res);
          res.replaceChildren(h("div", { class: s.status === "error" ? "err" : "answer cloud" },
            h("div", { class: "tag", text: s.status === "error" ? "Not sent" : "Answer from the large model, names restored here" }),
            h("div", { class: "pre-wrap", text: s.answer }), s.note ? h("p", { class: "msg", text: s.note }) : null));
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
const STEPS = ["machine", "install", "test", "agents", "ask"];
go(STEPS.includes(location.hash.slice(1)) ? location.hash.slice(1) : "machine");
