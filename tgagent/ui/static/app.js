"use strict";
// Every piece of text is set with textContent, never innerHTML: agent output and file
// contents are data and must not be able to add markup or scripts to this page.

let S = null;            // last /api/state
let view = "", viewArg = "";
let chatAgent = "";      // "" = any agent: the orchestrator picks
let chatItems = [];
let busy = 0;            // jobs started from the chat (asking, sending): polling waits for them
let routineDraft = null; // filled by "Repeat this as a routine"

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
const put = (el, ...kids) => { el.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false)); return el; };
const fill = (id, ...kids) => { const el = $(id); el.replaceChildren(...kids.flat().filter(Boolean)); return el; };
const agentName = (id) => (S.agents.find((a) => a.id === id) || {}).name || id;
const when = (iso) => iso ? iso.replace("T", " ").slice(0, 16) : "";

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

function thinking() {
  // one quiet line while the answer is worked out, like "Sending to Claude Code…"
  const msg = h("span");
  const el = h("div", { class: "thinking", role: "status" }, h("span", { class: "spin", "aria-hidden": "true" }), msg);
  el.update = (m) => { msg.textContent = m || "Working…"; };
  el.update("Answering on this PC…");
  return el;
}

async function runJob(path, body, where, indicator) {
  const p = indicator || progress();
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

function tile(k, v, s) { return h("div", { class: "tile" }, h("div", { class: "k", text: k }), h("div", { class: "v", text: v }), s ? h("div", { class: "s", text: s }) : null); }

function confirmText(where, text, onYes, box = "Also delete its data") {
  const cb = h("input", { type: "checkbox", id: "confirm-cb" });
  where.replaceChildren(h("div", { class: "warn" }, h("div", { text }),
    box ? h("label", { class: "switch" }, cb, box) : null,
    h("div", { class: "row" }, h("button", { class: "secondary", onclick: () => where.replaceChildren() }, "Cancel"),
      h("button", { class: "primary", onclick: () => onYes(cb.checked) }, "Yes, go ahead"))));
}

// ---- navigation ----------------------------------------------------------------------------
function go(v, arg = "") {
  const target = arg ? `${v}/${encodeURIComponent(arg)}` : v;
  if (location.hash.slice(1) === target) show(); else location.hash = target;
}

async function show() {
  let [v, a] = location.hash.slice(1).split("/");
  a = decodeURIComponent(a || "");
  S = await api("/api/state");
  const views = ["chat", "agents", "agent", "routines", "activity", "setup"];
  if (!S.setup_done && v !== "setup") { v = "setup"; a = ""; }
  if (!views.includes(v)) v = "chat";
  view = v; viewArg = a;
  for (const sec of document.querySelectorAll(".view")) sec.hidden = sec.id !== "v-" + v;
  chrome();
  render();
  if (v !== "chat") window.scrollTo(0, 0);
}

function chrome() {
  document.body.classList.toggle("first-run", !S.setup_done);
  $("ver").textContent = "v" + S.version;
  $("home").textContent = "Data folder: " + S.home;
  fill("status",
    h("span", {}, h("span", { class: "dot" + (S.plan ? " on" : "") }), S.plan ? S.plan.processor.toUpperCase() + " · " + S.models[S.plan.model].name : "Not set up"),
    h("span", {}, h("span", { class: "dot" + (S.running ? " on" : "") }), S.running ? "Model running" : "Model stopped"),
    h("span", {}, h("span", { class: "dot" + (S.large_model.enabled ? " on" : "") }), S.large_model.enabled ? "Large model: " + S.large_model.provider_name : "Large model off"));
  for (const b of document.querySelectorAll("#side button")) b.classList.toggle("active", b.dataset.view === (view === "agent" ? "agents" : view));
  $("n-agents").textContent = S.agents.length ? S.agents.length : "";
  $("n-routines").textContent = S.routines.length ? S.routines.length : "";
}

function render() {
  ({ setup: renderSetup, chat: renderChat, agents: renderAgents, agent: renderAgent, routines: renderRoutines, activity: renderActivity })[view]();
}

async function refresh() { S = await api("/api/state"); chrome(); render(); }

// ---- setup ----------------------------------------------------------------------------------
function renderSetup() {
  const step = ["machine", "install", "test"].includes(viewArg) ? viewArg :
    !S.plan ? "machine" : !(S.runtime_installed && S.model_installed) ? "install" : "test";
  const done = { machine: !!S.plan, install: S.runtime_installed && S.model_installed, test: S.setup_done };
  for (const b of document.querySelectorAll("#steps button")) {
    b.classList.toggle("active", b.dataset.step === step);
    b.classList.toggle("done", !!done[b.dataset.step]);
  }
  for (const p of document.querySelectorAll(".step-panel")) p.hidden = p.id !== step;
  ({ machine: renderMachine, install: renderInstall, test: renderTest })[step]();
  renderSettings();
}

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
    choice.append(h("label", { for: id, class: p && p.processor === o.processor ? "sel" : "" },
      h("input", { type: "radio", name: "proc", id, value: o.processor, checked: p ? p.processor === o.processor : null }),
      h("div", {}, h("strong", { text: `${o.processor.toUpperCase()}: ${o.device_name || ""}` }),
        h("div", { class: "d", text: PROC_TEXT[o.processor] }))));
  }
  box.append(choice);
  const sel = h("select", { id: "model" }, Object.entries(S.models).map(([k, m]) =>
    h("option", { value: k, selected: p && p.model === k ? true : null, disabled: S.hardware.ram_gb < m.min_ram_gb ? true : null },
      `${m.name}${m.tested ? "" : " (not yet tested by us)"}${S.hardware.ram_gb < m.min_ram_gb ? " — needs " + m.min_ram_gb + " GB" : ""}`)));
  box.append(h("label", { for: "model", text: "Model" }), sel);
  box.append(h("div", { class: "row" },
    h("button", { class: "secondary", onclick: () => choose({ prefer: "speed" }) }, "Recommend for speed"),
    h("button", { class: "secondary", onclick: () => choose({ prefer: "battery" }) }, "Recommend for battery"),
    h("button", { class: "primary", onclick: () => {
      const r = document.querySelector("input[name=proc]:checked");
      choose({ processor: r ? r.value : null, model: $("model").value });
    } }, "Use this setup"),
    p ? h("button", { class: "primary", onclick: () => go("setup", "install") }, "Next: install →") : null));
}

async function choose(body) {
  try { await api("/api/plan", body); await refresh(); }
  catch (e) { error($("plan"), e); }
}

function renderInstall() {
  const p = S.plan;
  if (!p) { fill("install-body", h("p", { text: "Check your machine first." }), h("button", { class: "primary", onclick: () => go("setup", "machine") }, "Check this machine")); return; }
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
    S.running ? h("button", { class: "primary", onclick: () => go("setup", "test") }, "Next: self-test →") : null), out);
}

async function act(path, out) {
  try { await runJob(path, {}, out); await refresh(); }
  catch (e) { error(out, e); }
}

function renderTest() {
  const r = S.selftest;
  $("btn-test").disabled = !S.running;
  const box = fill("test-body", !S.running ? h("div", { class: "warn", text: "Start the model first, in step 2." }) : null);
  if (!r) return;
  const same = r.plan && S.plan && r.plan.processor === S.plan.processor && r.plan.model === S.plan.model;
  if (!same) box.append(h("div", { class: "warn", text: "This result is for a different setup from the one you're using now. Run the self-test again." }));
  const untested = S.agents.filter((a) => !a.selftested);
  if (untested.length) box.append(h("div", { class: "warn", text: `Added since this test: ${untested.map((a) => a.name).join(", ")}. Run the self-test again so ${untested.length > 1 ? "they are" : "it is"} tested on this machine.` }));
  const all = [...r.checks, ...Object.values(r.agents || {}).flatMap((a) => a.checks || [])];
  const verdict = { pass: "Everything passed.", warn: "It works, with warnings: read them before relying on it.", fail: "Something failed: try another processor or model in step 1." }[r.verdict];
  box.append(h("div", { class: r.verdict === "fail" ? "err" : r.verdict === "warn" ? "warn" : "why" },
    h("strong", { text: verdict }), h("div", { class: "msg", text: `Tested ${when(r.at)} on ${r.plan ? r.plan.processor.toUpperCase() + " · " + S.models[r.plan.model].name : "?"} in ${r.seconds} s.` })));
  box.append(h("table", {}, h("tr", {}, h("th", { text: "Check" }), h("th", { text: "Result" }), h("th", { text: "Detail" })),
    all.map((c) => h("tr", {}, h("td", { text: c.name }), h("td", {}, h("span", { class: "badge " + c.result, text: c.result })), h("td", { text: c.detail })))));
  if (S.setup_done) box.append(h("div", { class: "row" }, h("button", { class: "primary", onclick: () => go(S.agents.length ? "chat" : "agents") }, S.agents.length ? "Open the chat →" : "Next: add your first agent →")));
}

function renderSettings() {
  const box = $("settings");
  box.hidden = !S.setup_done;
  if (!S.setup_done) return;
  const list = h("div", { class: "choice" }, h("div", { class: "msg", text: "Looking for Claude Code and Codex on this PC…" }));
  const out = h("div");
  box.replaceChildren(h("h2", { text: "Large model for hard questions" }),
    h("p", { class: "msg", text: "Simple questions are answered on this PC. Hard ones are masked here first (names, account numbers and amounts are replaced) and checked for leaks; the provider you choose gets only that masked text. Names are restored here, and every number in its answer is checked. Each answer's Details show exactly what was sent." }),
    h("label", { class: "switch" }, h("input", { type: "checkbox", checked: S.large_model.enabled ? true : null, onchange: async (e) => {
      await api("/api/settings", { large_model_enabled: e.target.checked }); S = await api("/api/state"); chrome(); } }),
      "Send hard questions to the large model. Anything that fails the leak check is never sent."),
    list, out,
    h("p", { class: "msg", text: "Claude Code and Codex can normally read files and run commands. Here they run with their file, shell, web and MCP tools turned off, in an empty folder, without your own instruction or memory files; if one tries to use a tool anyway, it is stopped and its answer thrown away. This tool reads your files itself and passes on only the masked text." }),
    h("p", { class: "msg", text: "Your data, chat and routines are in " + S.home + ", encrypted for your Windows account." }));
  api("/api/providers", {}).then(({ providers }) => {
    list.replaceChildren(...providers.map((p) => providerRow(p, out)));
  }).catch((e) => { list.replaceChildren(); error(list, e); });
}

function providerRow(p, out) {
  const id = "prov-" + p.id;
  const model = h("input", { type: "text", id: "model-" + p.id, value: p.model || "", placeholder: p.kind === "api" ? "claude-opus-5-5" : "its default model",
    onchange: async (e) => { if (p.selected) await api("/api/settings", { provider: p.id, model: e.target.value }); } });
  const test = h("button", { class: "secondary", disabled: p.available ? null : true, onclick: async () => {
    try {
      const r = await runJob("/api/providers/test", { id: p.id, model: model.value }, out);
      out.replaceChildren(r.error ? h("div", { class: "err", text: r.error })
        : h("div", { class: "why" }, h("strong", { text: `${r.provider} answered in ${r.seconds} s, with no tools: ` }), r.text,
            h("div", { class: "msg", text: "It was sent this made-up, already-masked question: " + r.sent.replace(/\s+/g, " ") })));
    } catch (e) { error(out, e); }
  } }, "Test");
  return h("label", { for: id, class: p.selected ? "sel" : "" },
    h("input", { type: "radio", name: "provider", id, value: p.id, checked: p.selected ? true : null, onchange: async () => {
      await api("/api/settings", { provider: p.id, model: model.value }); S = await api("/api/state"); chrome(); renderSettings(); } }),
    h("div", { class: "grow" },
      h("div", { class: "row tight spread" }, h("strong", { text: p.name }), h("span", { class: "badge " + (p.available ? "pass" : "warn"), text: p.available ? "ready" : "not ready" })),
      h("div", { class: "d", text: "Uses " + p.uses + "." }),
      h("div", { class: "d", text: p.detail }),
      h("div", { class: "row tight" }, h("span", { class: "d", text: "Model" }), model, test)));
}

$("btn-check").addEventListener("click", async () => {
  const out = $("hw");
  try { await runJob("/api/check", {}, out); await api("/api/plan", { prefer: "speed", save: !S.plan }); await refresh(); }
  catch (e) { error(out, e); }
});
$("btn-test").addEventListener("click", async () => {
  const out = $("test-body");
  try { await runJob("/api/selftest", {}, out); await refresh(); } catch (e) { error(out, e); }
});
for (const b of document.querySelectorAll("#steps button")) b.addEventListener("click", () => go("setup", b.dataset.step));

// ---- chat -----------------------------------------------------------------------------------
let composer = null;

function buildComposer() {
  const sel = h("select", { id: "chat-agent", "aria-label": "Which agent answers", onchange: (e) => { chatAgent = e.target.value; examples(); } });
  const ta = h("textarea", { id: "chat-q", rows: "1", placeholder: "Ask about your data…", "aria-label": "Your question",
    oninput: () => grow(ta),
    onkeydown: (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); ask(); } } });
  const btn = h("button", { class: "send", "aria-label": "Send", title: "Send (Enter)", onclick: () => ask() }, "↑");
  const ex = h("div", { class: "examples" });
  const note = h("div", { class: "fine" });
  composer = { sel, ta, btn, ex, note };
  $("composer").replaceChildren(ex, h("div", { class: "box" }, ta, h("div", { class: "box-foot" }, sel, btn)), note);
}

function grow(ta) { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 220) + "px"; }

function composerNote() {
  const lm = S.large_model;
  composer.note.textContent = "Answers come from this PC. " + (lm.enabled
    ? `Hard questions go to ${lm.provider_name} with names and numbers masked.`
    : "Sending hard questions to a large model is off (Setup).") + " Start with @agent to ask one agent.";
}

function examples() {
  const ready = S.agents.filter((a) => a.ready);
  const pick = chatAgent ? ready.filter((a) => a.id === chatAgent) : ready;
  const list = chatItems.length && !chatAgent ? [] : pick.flatMap((a) => a.examples.slice(0, chatAgent ? 4 : 2));
  composer.ex.replaceChildren(...list.map((x) => h("button", { onclick: () => { composer.ta.value = x; composer.ta.focus(); } }, x)));
}

function renderChat() {
  if (!composer) buildComposer();
  if (chatAgent && !S.agents.some((a) => a.id === chatAgent)) chatAgent = "";
  composer.sel.replaceChildren(
    h("option", { value: "", selected: chatAgent ? null : true, text: S.agents.length > 1 ? "Any agent: the orchestrator picks" : "Any agent" }),
    ...S.agents.map((a) => h("option", { value: a.id, selected: a.id === chatAgent ? true : null, text: a.name + (a.ready ? "" : " (no data yet)") })));
  composer.btn.disabled = !S.running || !S.agents.length;
  composerNote();
  const top = fill("chat-top");
  if (!S.running) {
    const out = h("div");
    top.append(h("div", { class: "warn" }, "The model is stopped, so questions and routines can't run. ",
      h("button", { class: "link", onclick: async () => { try { await runJob("/api/start", {}, out); refresh(); } catch (e) { error(out, e); } } }, "Start it"), out));
  }
  loadChat(true);
}

async function loadChat(force) {
  const { items } = await api("/api/chat", {});
  const changed = force || items.length !== chatItems.length || (items.at(-1) || {}).id !== (chatItems.at(-1) || {}).id;
  chatItems = items;
  if (!changed) return;
  const log = $("chat-log");
  log.replaceChildren(...(chatItems.length ? chatItems.map(turnView) : [emptyChat()]));
  examples();
  const target = viewArg && $("item-" + viewArg);
  if (target) { target.scrollIntoView({ block: "start" }); target.classList.add("flash"); }
  else window.scrollTo(0, document.body.scrollHeight);
}

function emptyChat() {
  if (!S.agents.length) {
    return h("div", { class: "empty" }, h("h2", { text: "Add your first agent" }),
      h("p", { text: "Agents answer questions from data you connect. Download an agent package, add it, and try it with its sample data." }),
      h("button", { class: "primary", onclick: () => go("agents") }, "Add an agent"));
  }
  const ready = S.agents.filter((a) => a.ready);
  return h("div", { class: "empty" }, h("h2", { text: "Ask about your data" }),
    h("p", { text: ready.length ? `Your agents: ${S.agents.map((a) => a.name).join(", ")}. Ask anything; the orchestrator sends it to the right one. Or choose an agent below.`
      : "None of your agents has data yet. Open one to add a source, or try its sample data." }),
    ready.length ? null : h("button", { class: "primary", onclick: () => go("agents") }, "Go to your agents"));
}

async function ask() {
  const text = composer.ta.value.trim();
  if (!text || busy || !S.running) return;
  let agent = chatAgent, question = text;
  const m = text.match(/^@(\S+)\s+([\s\S]+)$/);
  if (m) {
    const key = m[1].toLowerCase();
    const a = S.agents.find((x) => x.id === key || x.name.toLowerCase().replace(/\s+/g, "").startsWith(key));
    if (a) { agent = a.id; question = m[2]; }
  }
  busy++;
  composer.btn.disabled = true;
  composer.ta.value = "";
  grow(composer.ta);
  const slot = h("div");
  const turn = h("div", { class: "turn" }, youBubble(question, agent, new Date().toISOString()), slot);
  const log = $("chat-log");
  if (!chatItems.length) log.replaceChildren();
  log.append(turn);
  window.scrollTo(0, document.body.scrollHeight);
  try {
    const item = await runJob("/api/ask", { question, agent }, slot, thinking());
    chatItems.push(item);
    turn.replaceWith(turnView(item));
  } catch (e) { error(slot, e); composer.ta.value = text; }
  finally { busy--; composer.btn.disabled = !S.running; examples(); window.scrollTo(0, document.body.scrollHeight); }
}

function youBubble(q, agent, at) {
  return h("div", { class: "you" }, h("div", { class: "bubble", title: when(at) + (agent ? " · asked " + agentName(agent) : ""), text: q }));
}

function turnView(it) {
  const t = h("div", { class: "turn", id: "item-" + it.id });
  if (it.kind === "routine") {
    t.append(h("div", { class: "routine-tag", text: `Routine · ${it.routine.name} · ${it.routine.schedule}${it.late ? " · ran late" : ""}` }));
  }
  t.append(youBubble(it.question, it.agent_choice, it.at), answerView(it.result, it));
  return t;
}

$("btn-clear").addEventListener("click", () => {
  const top = $("chat-top");
  confirmText(top, "Clear the chat? Every question and answer, including routine results, is deleted from this computer. The activity log keeps its record of what happened, without the content.", async () => {
    await api("/api/chat/clear", {}); top.replaceChildren(); loadChat(true);
  }, null);
});

// ---- a small, safe Markdown renderer: builds elements, never HTML strings ----
function inline(text, marks) {
  const out = [];
  // no underscore emphasis: masked tokens such as EQ_1 or PERSON_1 contain underscores
  const re = /(`[^`]+`|\*\*[^*]+\*\*|\*[^*\s][^*]*\*)/g;
  let last = 0, m;
  const plain = (str) => {
    if (!marks || !marks.length) { out.push(str); return; }
    str.split(marks).forEach((part, i) => part && out.push(i % 2 ? h("mark", { title: "Not in your data and not simple arithmetic on it", text: part }) : part));
  };
  while ((m = re.exec(text))) {
    if (m.index > last) plain(text.slice(last, m.index));
    const t = m[0];
    if (t[0] === "`") out.push(h("code", { text: t.slice(1, -1) }));
    else if (t.startsWith("**")) out.push(h("strong", {}, ...inline(t.slice(2, -2), marks)));
    else out.push(h("em", {}, ...inline(t.slice(1, -1), marks)));
    last = m.index + t.length;
  }
  if (last < text.length) plain(text.slice(last));
  return out;
}

function markdown(src, unchecked = []) {
  const esc = unchecked.map((u) => u.replace(/[.*+?^${}()|[\]\\]/g, "\\$&")).sort((a, b) => b.length - a.length);
  const marks = esc.length ? new RegExp("(" + esc.join("|") + ")") : null;
  const lines = String(src || "").replace(/\r/g, "").split("\n");
  const root = h("div", { class: "md" });
  let i = 0;
  const isTable = (l) => /^\s*\|.*\|\s*$/.test(l);
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    if (line.startsWith("```")) {
      const code = []; i++;
      while (i < lines.length && !lines[i].startsWith("```")) code.push(lines[i++]);
      i++; root.append(h("pre", {}, h("code", { text: code.join("\n") }))); continue;
    }
    const hd = line.match(/^(#{1,6})\s+(.*)$/);
    if (hd) { root.append(h("h" + Math.min(hd[1].length + 1, 5), {}, ...inline(hd[2], marks))); i++; continue; }
    if (/^\s*([-*_])\s*\1\s*\1[\s\1]*$/.test(line)) { root.append(h("hr")); i++; continue; }
    if (isTable(line) && i + 1 < lines.length && /^\s*\|[\s:|-]+\|\s*$/.test(lines[i + 1])) {
      const cells = (l) => l.trim().replace(/^\||\|$/g, "").split("|").map((c) => c.trim());
      const head = cells(line); i += 2;
      const rows = [];
      while (i < lines.length && isTable(lines[i])) rows.push(cells(lines[i++]));
      root.append(h("div", { class: "md-table" }, h("table", {},
        h("thead", {}, h("tr", {}, ...head.map((c) => h("th", {}, ...inline(c, marks))))),
        h("tbody", {}, ...rows.map((r) => h("tr", {}, ...r.map((c) => h("td", {}, ...inline(c, marks)))))))));
      continue;
    }
    if (/^\s*>/.test(line)) {
      const q = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) q.push(lines[i++].replace(/^\s*>\s?/, ""));
      root.append(h("blockquote", {}, ...inline(q.join(" "), marks))); continue;
    }
    const li = /^(\s*)([-*+]|\d+[.)])\s+(.*)$/;
    if (li.test(line)) {
      const ordered = /\d/.test(line.match(li)[2]);
      const list = h(ordered ? "ol" : "ul");
      let cur = null;
      while (i < lines.length && (li.test(lines[i]) || (/^\s{2,}\S/.test(lines[i]) && cur))) {
        const m = lines[i].match(li);
        if (m && m[1].length < 2) { cur = h("li", {}, ...inline(m[3], marks)); list.append(cur); }
        else if (m) { let sub = cur.querySelector(":scope > ul, :scope > ol"); if (!sub) { sub = h(/\d/.test(m[2]) ? "ol" : "ul"); cur.append(sub); } sub.append(h("li", {}, ...inline(m[3], marks))); }
        else cur.append(" ", ...inline(lines[i].trim(), marks));
        i++;
      }
      root.append(list); continue;
    }
    const para = [];
    while (i < lines.length && lines[i].trim() && !/^(#{1,6}\s|```|\s*>|\s*([-*+]|\d+[.)])\s)/.test(lines[i]) && !isTable(lines[i])) para.push(lines[i++].trim());
    if (!para.length) { para.push(lines[i++].trim()); }
    root.append(h("p", {}, ...inline(para.join(" "), marks)));
  }
  return root;
}

// ---- answers ----
function provenanceView(p) {
  if (!p) return null;
  const warn = [...p.stale.map((x) => "Old data: " + x), ...p.missing.map((x) => "Missing: no " + x + " from any source"), ...p.broken.map((x) => "Broken source: " + x), ...(p.expired || [])];
  return h("div", {}, h("div", { text: "Based on: " + (p.sources.map((s) => `${s.source} (as of ${s.as_of})`).join("; ") || "no sources") }),
    warn.length ? h("div", { class: "warn", text: warn.join(". ") + "." }) : null);
}

function snapshotNote(st, agentId) {
  if (!st || st.state === "confirmed") return null;
  return h("div", { class: "note" }, st.text + " ", h("button", { class: "link", onclick: () => go("agent", agentId) }, "Check it"));
}

function checkTable(s) {
  if (!s.number_check || !s.number_check.length) return null;
  return h("div", {}, h("h4", { text: "How each number was checked" }),
    h("table", {}, s.number_check.map((c) => h("tr", {}, h("td", { text: c.text }),
      h("td", { text: c.status === "unchecked" ? "not checked" : c.status === "given" ? "in your data" : "worked out" }),
      h("td", { text: c.status === "computed" ? c.how : "" })))));
}

function foot(parts, details, it) {
  const bits = parts.filter(Boolean).join(" · ");
  const row = h("div", { class: "foot-line" }, h("span", { text: bits }));
  if (details.some(Boolean)) {
    const box = h("div", { class: "details", hidden: true }, ...details.filter(Boolean));
    row.append(h("button", { class: "link", onclick: (e) => { box.hidden = !box.hidden; e.target.textContent = box.hidden ? "Details" : "Hide details"; } }, "Details"));
    if (it && it.kind === "ask") row.append(h("button", { class: "link", onclick: () => { routineDraft = { question: it.question, agent: it.agent_choice || "" }; go("routines"); } }, "Repeat on a schedule"));
    return h("div", {}, row, box);
  }
  return row;
}

function sentAnswer(r, s, it) {
  if (s.status === "error") {
    const out = h("div");
    return h("div", { class: "assistant" }, h("div", { class: "err", text: s.answer }),
      h("button", { class: "link", onclick: () => sendNow(r, it, out) }, "Try again"), out);
  }
  const unchecked = s.unchecked || [];
  return h("div", { class: "assistant" }, markdown(s.answer, unchecked),
    unchecked.length ? h("div", { class: "note", text: s.note }) : null,
    snapshotNote(r.snapshot, r.agent),
    foot([s.provider || "Large model", s.seconds ? s.seconds + " s" : "", "names restored on this PC", unchecked.length ? "" : "numbers checked"],
      [s.note && !unchecked.length ? h("div", { text: s.note }) : null, checkTable(s), provenanceView(r.provenance),
       h("h4", { text: "What was sent (masked)" }), h("pre", { text: r.masked_context + "\n\n" + r.masked_question })], it));
}

async function sendNow(r, it, out) {
  busy++;
  try {
    const s = await runJob("/api/send", { pending_id: r.pending_id }, out, thinking());
    const el = out.closest(".assistant");
    (el || out).replaceWith(sentAnswer(r, s, it));
  } catch (e) { error(out, e); }
  finally { busy--; }
}

function answerView(r, it) {
  const who = r.agent_name ? r.agent_name : "";
  if (r.status === "error") return h("div", { class: "assistant" }, h("div", { class: "err", text: r.answer }));
  if (r.status === "refused" || r.status === "blocked") {
    return h("div", { class: "assistant" }, markdown(r.answer), foot([r.status === "blocked" ? "Stopped by the leak check: nothing was sent" : "Refused: the tool only answers questions"], []));
  }
  if (r.status === "no_data") {
    return h("div", { class: "assistant" }, markdown(r.answer),
      h("button", { class: "secondary", onclick: () => go("agent", r.agent) }, `Set up ${r.agent_name}`));
  }
  if (r.status === "answered" || r.status === "withheld") {
    return h("div", { class: "assistant" },
      r.status === "withheld" ? h("div", { class: "note", text: r.note }) : markdown(r.answer),
      snapshotNote(r.snapshot, r.agent),
      foot(["On this PC", who, r.seconds + " s"], [provenanceView(r.provenance), h("h4", { text: "The computed facts it used" }), h("pre", { text: r.facts })], it));
  }
  // a hard question
  if (it && it.sent) return sentAnswer(r, it.sent, it);
  const out = h("div");
  return h("div", { class: "assistant" },
    h("p", { text: S.large_model.enabled ? "This one needs a large model." : "This one needs a large model, and sending is turned off." }),
    h("div", { class: "row" },
      h("button", { class: "secondary", onclick: async () => {
        if (!S.large_model.enabled) { await api("/api/settings", { large_model_enabled: true }); S = await api("/api/state"); chrome(); composerNote(); }
        sendNow(r, it, out); } }, S.large_model.enabled ? `Ask ${S.large_model.provider_name}` : `Turn on sending and ask ${S.large_model.provider_name}`)),
    out, foot([who, "masked and leak-checked, not sent"], [h("h4", { text: "What would be sent (masked)" }), h("pre", { text: r.masked_context + "\n\n" + r.masked_question })]));
}

// ---- agents ---------------------------------------------------------------------------------
const TYPE_TEXT = (types) => types.filter((t) => t !== "identifiers").join(", ");

function agentBadge(a) {
  if (!a.ready) return h("span", { class: "badge warn", text: "needs data" });
  if (!a.snapshot || a.snapshot.state !== "confirmed") return h("span", { class: "badge warn", text: "data not confirmed" });
  return h("span", { class: "badge pass", text: "ready" });
}

function renderAgents() {
  const box = fill("agents-body");
  const out = h("div");
  const file = h("input", { type: "file", id: "pkg-file", accept: ".zip,application/zip" });
  box.append(h("div", { class: "card add" },
    h("h2", { text: "Add an agent" }),
    h("p", {}, "Download an agent package (a .zip file) from the ",
      h("a", { href: S.agents_page, target: "_blank", rel: "noopener noreferrer", text: "TeckGrow agents page" }),
      ", then choose it here. You'll see what it reads and what it may reach before anything is installed."),
    h("label", { for: "pkg-file", text: "Agent package (.zip)" }),
    h("div", { class: "row" }, file, h("button", { class: "primary", onclick: () => upload(file, out) }, "Upload and review")),
    out));
  if (!S.packages.length) { box.append(h("p", { class: "msg", text: "No agents yet." })); return; }
  box.append(h("h2", { text: "Your agents" }));
  for (const p of S.packages) box.append(packageCard(p));
}

async function upload(input, out) {
  const f = input.files[0];
  out.replaceChildren();
  if (!f) return error(out, new Error("Choose the .zip file you downloaded."));
  out.append(progress());
  try {
    const r = await fetch("/api/agents/upload", { method: "POST", body: f,
      headers: { "Content-Type": "application/zip", "X-Filename": encodeURIComponent(f.name) } });
    const j = await r.json();
    if (!r.ok) throw new Error(j.error || r.statusText);
    input.value = "";
    out.replaceChildren(previewView(j, out));
  } catch (e) { out.replaceChildren(); error(out, e); }
}

function previewView(pv, out) {
  const picks = {};
  const cards = pv.packages.map((p) => {
    const ok = !p.errors.length;
    const cb = h("input", { type: "checkbox", id: "pick-" + p.id, checked: ok ? true : null, disabled: ok ? null : true });
    picks[p.id] = cb;
    return h("div", { class: "card" + (ok ? "" : " expired") },
      h("label", { class: "switch", for: "pick-" + p.id }, cb, h("strong", { text: `${p.name} ${p.version || ""}` })),
      h("div", { class: "meta", text: `${p.category || "Agent package"} · by ${p.author || "unknown"}` + (p.installed_version ? ` · replaces version ${p.installed_version}; your sources, corrections and chat are kept` : "") }),
      p.description ? h("p", { text: p.description }) : null,
      (p.agents || []).length ? h("h4", { text: "Agents" }) : null,
      h("ul", { class: "reads" }, (p.agents || []).map((a) => h("li", {}, h("strong", { text: a.name + ": " }), a.description,
        h("div", { class: "meta", text: "Reads: " + TYPE_TEXT(a.needs) })))),
      (p.connectors || []).length ? h("h4", { text: "Connectors" }) : null,
      h("ul", { class: "reads" }, (p.connectors || []).map((c) => h("li", {}, h("strong", { text: c.name + ": " }), c.description,
        h("div", { class: "meta", text: `Brings in: ${TYPE_TEXT(c.provides)} · ` + (c.kind === "mcp" ? `Internet: ${c.mcp.hosts.join(", ")} only, read-only tools` : "Internet: none, reads a folder you choose") })))),
      p.permissions ? h("dl", { class: "perms" }, h("dt", { text: "Large model" }), h("dd", { text: p.permissions.large_model || "not declared" }),
        (p.requires || []).length ? h("dt", { text: "Also installs" }) : null, (p.requires || []).length ? h("dd", { text: p.requires.join(", ") + " (Python libraries, from PyPI)" }) : null) : null,
      p.errors.length ? h("div", { class: "err", text: "Can't be installed: " + p.errors.join("; ") }) : null);
  });
  const res = h("div");
  const installable = pv.packages.filter((p) => !p.errors.length);
  return h("div", { class: "preview" },
    h("h3", { text: "Review before installing" }),
    h("div", { class: "meta", text: `${pv.file}` + (pv.sha256 ? ` · SHA-256 ${pv.sha256}` : "") }),
    pv.sha256 ? h("p", { class: "msg", text: "The TeckGrow agents page lists the SHA-256 of each release. If it doesn't match this one, the file isn't the one we published: don't install it." }) : null,
    ...cards,
    h("div", { class: "warn", text: "A package's code runs on this computer with your permissions. The tool limits which records each agent gets and which calls each connector can make, but add packages only from a source you trust." }),
    h("div", { class: "row" },
      installable.length ? h("button", { class: "primary", onclick: async () => {
        const ids = Object.entries(picks).filter(([, cb]) => cb.checked).map(([id]) => id);
        if (!ids.length) return error(res, new Error("Tick at least one package."));
        try {
          const done = await runJob("/api/agents/install", { token: pv.token, ids }, res);
          await refresh();
          $("agents-body").prepend(h("div", { class: "why" }, h("strong", { text: `Installed ${done.map((m) => m.name + " " + m.version).join(", ")}.` }),
            h("div", { class: "msg", text: "Open an agent below to try it with sample data or add your own sources. Then run the self-test again, so the new agent is tested on this machine." }),
            h("button", { class: "link", onclick: () => go("setup", "test") }, "Run the self-test")));
        } catch (e) { error(res, e); }
      } }, installable.length > 1 ? "Install the ticked packages" : "Install") : null,
      h("button", { class: "secondary", onclick: async () => { await api("/api/agents/discard", { token: pv.token }); out.replaceChildren(); } }, "Cancel")),
    res);
}

function packageCard(p) {
  const out = h("div");
  const card = h("div", { class: "card" },
    h("div", { class: "row spread" }, h("h3", { text: p.name }), h("span", { class: "meta", text: `v${p.version} · by ${p.author || "unknown"}` + (p.installed.installed_at ? ` · added ${p.installed.installed_at.slice(0, 10)}` : "") })),
    ...p.agents.map((id) => {
      const a = S.agents.find((x) => x.id === id);
      if (!a) return null;
      return h("div", { class: "agent-row" },
        h("div", {}, h("div", { class: "row tight" }, h("strong", { text: a.name }), agentBadge(a)), h("div", { class: "meta", text: a.description })),
        h("button", { class: "secondary", onclick: () => go("agent", a.id) }, "Open"));
    }),
    h("div", { class: "row" },
      p.has_sample ? h("button", { class: "link", disabled: !S.running, onclick: () => addSamples(p, out) }, "Try it with sample data") : null,
      h("button", { class: "link", onclick: () => confirmText(out, `Remove ${p.name}? Its code is deleted and every source using its connectors is revoked. Routines that ask its agents stop finding them. Tick the box to delete its agents' own data too.`, async (deleteData) => {
        try { await api("/api/packages/remove", { id: p.id, delete_data: deleteData }); await refresh(); } catch (e) { error(out, e); }
      }) }, "Remove")),
    p.sample_note && p.has_sample ? h("p", { class: "meta", text: p.sample_note }) : null, out);
  return card;
}

async function addSamples(p, out) {
  try {
    const r = await runJob("/api/packages/sample", { id: p.id }, out);
    await refresh();
    const where = view === "agent" ? $("agent-body") : $("agents-body");
    where.prepend(h("div", { class: "why", text: `Added ${r.length} sample source(s): ` + r.map((x) => `${x.result} (${x.message})`).join("; ") }));
  } catch (e) { error(out, e); }
}

function renderAgent() {
  const a = S.agents.find((x) => x.id === viewArg);
  const box = fill("agent-body");
  if (!a) { box.append(h("p", { text: "That agent isn't installed." }), h("button", { class: "primary", onclick: () => go("agents") }, "Back to agents")); return; }
  const pkg = S.packages.find((p) => p.id === a.package) || {};
  const out = h("div");
  put(box,
    h("button", { class: "link back", onclick: () => go("agents") }, "← Agents"),
    h("div", { class: "row spread" }, h("h1", { text: a.name }), agentBadge(a)),
    h("p", { class: "lead", text: a.description }),
    h("div", { class: "row" },
      h("button", { class: "primary", onclick: () => { chatAgent = a.id; go("chat"); } }, `Ask ${a.name}`),
      pkg.has_sample ? h("button", { class: "secondary", disabled: !S.running, onclick: () => addSamples(pkg, out) }, "Try it with sample data") : null),
    out,
    a.selftested ? null : h("div", { class: "warn" }, "This agent hasn't been through the self-test on this machine yet. ",
      h("button", { class: "link", onclick: () => go("setup", "test") }, "Run the self-test")));

  box.append(h("h2", { text: "Sources" }),
    h("p", { class: "msg", text: "Where this agent's data comes from. Each source works like an Account Aggregator consent: what it can see, what it can do, until when, and you can revoke it at any time." }));
  const mine = S.sources.filter((c) => a.sources.includes(c.id));
  if (mine.length) for (const c of mine) box.append(sourceCard(c));
  else box.append(h("p", { class: "msg", text: "No sources yet. Add one below" + (pkg.has_sample ? ", or try the sample data." : ".") }));
  box.append(h("details", { class: "add-source", open: mine.length ? null : true }, h("summary", { text: "Add a source" }), addSourceForm(a.connectors)));

  box.append(h("h2", { text: "Check the data" }),
    h("p", { class: "msg", text: "Before you rely on the answers, look at what this agent sees. Correct anything that's wrong, leave out anything that isn't yours, then confirm it matches reality. Corrections are kept separately and can each be undone; your files aren't changed." }));
  const check = h("div");
  box.append(check);
  if (a.ready) loadCheck(a.id, check); else check.append(h("p", { class: "msg", text: "Add a source and read it first." }));

  box.append(h("h2", { text: "What it may do" }), h("dl", { class: "perms" },
    h("dt", { text: "Reads" }), h("dd", { text: TYPE_TEXT(a.needs) + ", only from sources whose consent is live" }),
    h("dt", { text: "Large model" }), h("dd", { text: a.large_model }),
    h("dt", { text: "Acting" }), h("dd", { text: "Never. Requests to buy, sell, pay or move money get: “That is outside the authority you gave me.”" }),
    h("dt", { text: "Package" }), h("dd", { text: `${pkg.name || a.package} ${pkg.version || ""}` + (pkg.installed && pkg.installed.sha256 ? ` · SHA-256 ${pkg.installed.sha256.slice(0, 16)}…` : "") })));
}

const RESULT_BADGE = { ok: "pass", warning: "warn", broken: "fail", never: "warn" };

function sourceCard(c) {
  const meta = S.connectors[c.connector] || { name: c.connector, refresh_options: [] };
  const out = h("div");
  const opts = h("div");
  for (const o of meta.refresh_options || []) opts.append(h("label", { for: "opt-" + c.id + o.id, text: o.label }), h("input", { id: "opt-" + c.id + o.id, "data-opt": o.id, type: o.secret ? "password" : "text", autocomplete: "off" }));
  const st = c.status;
  return h("div", { class: "card" + (c.live ? "" : " expired") },
    h("div", { class: "row spread" }, h("h3", { text: c.label }), h("span", { class: "badge " + (RESULT_BADGE[st.result] || "warn"), text: st.result === "never" ? "not read yet" : st.result })),
    h("div", { class: "meta", text: `${meta.name} · ${c.consent.where}` }),
    h("dl", { class: "perms" },
      h("dt", { text: "Sees" }), h("dd", { text: TYPE_TEXT(c.consent.sees) }),
      h("dt", { text: "Can do" }), h("dd", { text: c.consent.can_do + (c.consent.tools ? ": " + c.consent.tools.join("; ") : "") }),
      c.consent.never ? h("dt", { text: "Never" }) : null, c.consent.never ? h("dd", { text: c.consent.never }) : null,
      h("dt", { text: "Internet" }), h("dd", { text: c.consent.network }),
      h("dt", { text: "Purpose" }), h("dd", { text: c.consent.purpose }),
      h("dt", { text: "Consent" }), h("dd", { text: c.live ? `Given ${c.consent.granted}, until ${c.consent.expires}` : `Ended ${c.consent.expires}: agents can't use this source until you renew it` }),
      h("dt", { text: "Last read" }), h("dd", { text: (st.at ? when(st.at) + ": " : "") + st.message + (st.counts && Object.keys(st.counts).length ? " (" + Object.entries(st.counts).filter(([k]) => k !== "identifiers").map(([k, v]) => `${v} ${k}`).join(", ") + ")" : "") })),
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
}

async function refreshSource(c, opts, out) {
  const options = {};
  for (const i of opts.querySelectorAll("input[data-opt]")) if (i.value) options[i.dataset.opt] = i.value;
  try {
    const r = await runJob("/api/sources/refresh", { id: c.id, options }, out);
    for (const i of opts.querySelectorAll("input[data-opt]")) i.value = "";
    const held = Object.values(r.prepared || {}).flatMap((p) => p.held_back || []);
    await refresh();
    if (held.length) $("agent-body").prepend(h("div", { class: "warn", text: `${held.length} item(s) contained text addressed to an AI. That text was kept away from the models.` }));
  } catch (e) { error(out, e); }
}

function addSourceForm(connectorIds) {
  const out = h("div");
  const consent = h("div");
  const ids = connectorIds.filter((id) => S.connectors[id]);
  const sel = h("select", { id: "new-connector" }, h("option", { value: "", text: "Choose a connector…" }),
    ids.map((id) => { const m = S.connectors[id]; return h("option", { value: id, text: `${m.name} (${m.kind === "mcp" ? "MCP server" : "folder"})` }); }));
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
  if (!ids.length) return h("p", { class: "msg", text: "None of your packages has a connector for this agent's data yet." });
  return h("div", { class: "card" }, h("label", { for: "new-connector", text: "Connector" }), sel, fields, consent,
    h("div", { class: "row" }, h("button", { class: "primary", onclick: async () => {
      const m = S.connectors[sel.value];
      if (!m) return error(out, new Error("Choose a connector."));
      try {
        await api("/api/sources/add", { connector: sel.value, label: label.value, days: Number(days.value),
          config: m.kind === "folder" ? { path: path.value, pattern: pattern.value } : {} });
        await refresh();
        $("agent-body").prepend(h("div", { class: "why", text: "Source added. Read it now from its card." }));
      } catch (e) { error(out, e); }
    } }, "Give consent and add")), out);
}

// ---- checking an agent's data ---------------------------------------------------------------
const SNAP_CLASS = { confirmed: "why", changed: "warn", unconfirmed: "warn" };
const money = (v) => typeof v === "number" ? (v < 0 ? "−₹" : "₹") + Math.abs(v).toLocaleString("en-IN", { maximumFractionDigits: 0 }) : v;
const cellText = (v, kind) => v === null || v === undefined ? "" : Array.isArray(v) ? v.join(", ") :
  kind === "money" ? money(v) : typeof v === "number" ? v.toLocaleString("en-IN", { maximumFractionDigits: 3 }) : String(v);

async function loadCheck(agentId, body) {
  body.replaceChildren(h("div", { class: "msg", text: "Loading…" }));
  let snap;
  try { snap = await api("/api/snapshot", { id: agentId }); } catch (e) { body.replaceChildren(); return error(body, e); }
  const out = h("div");
  const again = () => loadCheck(agentId, body);
  body.replaceChildren();
  put(body,
    h("div", { class: SNAP_CLASS[snap.status.state] || "warn", text: snap.status.text }),
    snap.summary.length ? h("div", { class: "grid" }, snap.summary.map(([k, v]) => tile(k, v, ""))) : null,
    ...snap.sections.map((sec) => snapshotSection(snap.agent, sec, again)),
    h("div", { class: "row" }, h("button", { class: "primary", onclick: async () => {
      try { const st = await api("/api/snapshot/confirm", { id: snap.agent }); S = await api("/api/state"); chrome(); await again(); body.append(h("div", { class: "why", text: st.text })); }
      catch (e) { error(out, e); }
    } }, snap.status.state === "confirmed" ? "Confirm again" : "This matches reality: confirm"),
      h("span", { class: "msg", text: "Confirming records exactly this data. New or changed data will ask you to look again." })),
    out);
}

function snapshotSection(agentId, sec, again) {
  const fields = Object.keys(sec.editable || {});
  const table = h("table", { class: "snap" },
    h("tr", {}, sec.columns.map((c) => h("th", { text: c[1] })), h("th", { text: "" })),
    sec.rows.map((r) => {
      const tr = h("tr", { class: (r.excluded ? "excluded" : "") + (r.corrected.length ? " corrected" : "") });
      for (const [key, , kind] of sec.columns) {
        const fixed = r.corrected.includes(key);
        tr.append(h("td", fixed ? { class: "fixed", title: "You corrected this", text: cellText(r.cells[key], kind) + " ✎" } : { text: cellText(r.cells[key], kind) }));
      }
      const act = h("td", { class: "fix" });
      if (r.excluded || r.corrected.length) {
        act.append(h("span", { class: "msg", text: r.excluded ? "Left out" : "" }),
          h("button", { class: "link", onclick: () => api("/api/correct/undo", { record: r.id }).then(again) }, "Undo"));
      }
      if (!r.excluded) {
        if (fields.length) act.append(h("button", { class: "link", onclick: () => editRow(agentId, sec, r, tr, again) }, "Fix"));
        act.append(h("button", { class: "link", onclick: () => api("/api/correct", { id: agentId, type: sec.type, record: r.id, exclude: true }).then(again) }, "Leave out"));
      }
      tr.append(act);
      return tr;
    }));
  return h("div", {}, h("h3", { class: "sec", text: `${sec.title} (${sec.rows.length})` }), sec.note ? h("p", { class: "msg", text: sec.note }) : null,
    h("div", { class: "scroll snap-wrap" }, table));
}

function editRow(agentId, sec, r, tr, again) {
  const form = h("div", { class: "row" });
  const inputs = {};
  for (const [field, spec] of Object.entries(sec.editable)) {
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
      again();
    } catch (e) { error(msg, e); }
  } }, "Save"), h("button", { class: "secondary", onclick: () => again() }, "Cancel"), msg);
  tr.after(h("tr", {}, h("td", { colspan: sec.columns.length + 1 }, form)));
}

// ---- routines -------------------------------------------------------------------------------
const WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"];
const STATUS_TEXT = { answered: "answered", withheld: "answer held back", ready_to_send: "needs the large model: ask it in the chat", no_data: "no data",
  refused: "refused", blocked: "stopped by the leak check", error: "failed" };

function renderRoutines() {
  const box = fill("routines-body");
  if (S.routines.length) {
    for (const r of S.routines) box.append(routineCard(r));
  } else {
    box.append(h("p", { class: "msg", text: "No routines yet." }));
  }
  box.append(h("h2", { text: "New routine" }), routineForm(routineDraft || {}));
  routineDraft = null;
  box.append(h("p", { class: "msg", text: "Routines run while TeckGrow Private AI is open (the Start-menu shortcut keeps it running in its window). If it was closed at the scheduled time, the routine runs once when you next open it, marked late. A routine can only ask: it never sends anything to the large model by itself (a hard question's answer in the chat has a button to ask it), and requests to buy, sell or move money are refused." }));
}

function routineCard(r) {
  const out = h("div");
  const last = r.last_run ? `Last ran ${when(r.last_run)}: ${STATUS_TEXT[r.last_status] || r.last_status}` : "Hasn't run yet";
  return h("div", { class: "card" + (r.enabled ? "" : " expired") },
    h("div", { class: "row spread" }, h("h3", { text: r.name }), h("span", { class: "badge " + (r.enabled ? "pass" : "warn"), text: r.enabled ? "on" : "paused" })),
    h("p", { class: "pre-wrap", text: "“" + r.question + "”" }),
    h("dl", { class: "perms" },
      h("dt", { text: "Asks" }), h("dd", { text: r.agent ? agentName(r.agent) : "Any agent: the orchestrator picks" }),
      h("dt", { text: "When" }), h("dd", { text: r.schedule + (r.enabled ? `. Next: ${when(r.next_run)}` : "") }),
      h("dt", { text: "Last run" }), h("dd", {}, last, r.last_item ? h("button", { class: "link gap", onclick: () => go("chat", r.last_item) }, "See the answer") : null)),
    h("div", { class: "row" },
      h("button", { class: "secondary", disabled: !S.running, onclick: async () => {
        try { const item = await runJob("/api/routines/run", { id: r.id }, out); go("chat", item.id); } catch (e) { error(out, e); }
      } }, "Run now"),
      h("button", { class: "secondary", onclick: async () => { try { await api("/api/routines/update", { id: r.id, enabled: !r.enabled }); refresh(); } catch (e) { error(out, e); } } }, r.enabled ? "Pause" : "Resume"),
      h("button", { class: "link", onclick: () => confirmText(out, `Delete the routine “${r.name}”? Answers it already gave stay in the chat.`, async () => {
        try { await api("/api/routines/remove", { id: r.id }); refresh(); } catch (e) { error(out, e); }
      }, null) }, "Delete")),
    out);
}

function routineForm(d) {
  const out = h("div");
  const name = h("input", { type: "text", id: "rt-name", placeholder: "For example: Monthly spending", value: d.name || "" });
  const q = h("textarea", { id: "rt-q", placeholder: "For example: What did I spend this month, by category?" });
  q.value = d.question || "";
  const agent = h("select", { id: "rt-agent" }, h("option", { value: "", text: "Any agent: the orchestrator picks" }),
    S.agents.map((a) => h("option", { value: a.id, selected: a.id === d.agent ? true : null, text: a.name })));
  const every = h("select", { id: "rt-every" }, [["day", "Every day"], ["week", "Every week"], ["month", "Every month"]].map(([v, t]) => h("option", { value: v, selected: v === "week" ? true : null, text: t })));
  const at = h("input", { type: "time", id: "rt-at", value: "09:00" });
  const weekday = h("select", { id: "rt-weekday" }, WEEKDAYS.map((w, i) => h("option", { value: i, text: w })));
  const day = h("input", { type: "number", id: "rt-day", min: "1", max: "31", value: "1" });
  const wdWrap = h("div", { class: "field" }, h("label", { for: "rt-weekday", text: "On" }), weekday);
  const dayWrap = h("div", { class: "field", hidden: true }, h("label", { for: "rt-day", text: "Day (31 = the last day)" }), day);
  every.addEventListener("change", () => { wdWrap.hidden = every.value !== "week"; dayWrap.hidden = every.value !== "month"; });
  return h("div", { class: "card" },
    h("label", { for: "rt-q", text: "Question" }), q,
    h("div", { class: "fields" },
      h("div", { class: "field grow" }, h("label", { for: "rt-agent", text: "Ask" }), agent),
      h("div", { class: "field" }, h("label", { for: "rt-every", text: "Repeat" }), every),
      wdWrap, dayWrap,
      h("div", { class: "field" }, h("label", { for: "rt-at", text: "At" }), at)),
    h("label", { for: "rt-name", text: "Name (optional)" }), name,
    h("div", { class: "row" }, h("button", { class: "primary", onclick: async () => {
      try {
        await api("/api/routines/add", { name: name.value, question: q.value, agent: agent.value, every: every.value,
          at: at.value, weekday: Number(weekday.value), day: Number(day.value) });
        refresh();
      } catch (e) { out.replaceChildren(); error(out, e); }
    } }, "Save routine")), out);
}

// ---- activity -------------------------------------------------------------------------------
async function renderActivity() {
  const box = fill("activity-body", h("div", { class: "msg", text: "Loading…" }));
  const r = await api("/api/audit", { n: 80 });
  const SKIP = ["at", "event", "connection", "connector", "where", "sees", "expires"];
  const val = (v) => typeof v !== "object" || v === null ? v : Array.isArray(v) ? v.join(", ") : Object.entries(v).map(([k, n]) => `${n} ${k}`).join(", ");
  box.replaceChildren(h("div", { class: "scroll" }, h("table", { class: "activity" }, h("tr", {}, h("th", { text: "When" }), h("th", { text: "Event" }), h("th", { text: "Detail" })),
    r.audit.reverse().map((e) => h("tr", {}, h("td", { text: e.at.slice(5, 16).replace("T", " ") }), h("td", { text: e.event.replace(/_/g, " ") }),
      h("td", { text: Object.entries(e).filter(([k]) => !SKIP.includes(k)).map(([k, v]) => `${k.replace(/_/g, " ")}: ${val(v)}`).join(" · ") }))))));
}

// ---- start ----------------------------------------------------------------------------------
for (const b of document.querySelectorAll("#side button")) b.addEventListener("click", () => go(b.dataset.view));
window.addEventListener("hashchange", show);
setInterval(async () => {          // routine answers and model status arrive without a reload
  if (document.hidden || busy) return;
  try {
    S = await api("/api/state");
    chrome();
    if (view === "chat") { composer.btn.disabled = !S.running || !S.agents.length; await loadChat(false); }
  } catch (e) { /* the server may be restarting */ }
}, 20000);
show();
