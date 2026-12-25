# TeckGrow Private AI

Private agents that run a small language model on your own Windows PC. Your files stay on the
machine. A large model is on call only for hard questions, if you turn it on, and only ever sees a
masked summary that has passed a leak check.

Version 0.2, Windows 10/11 on x64. Built and tested on an AMD Ryzen AI 9 HX 370 laptop. The
[TeckGrow blog](https://teckgrow.com/blog/index.html) has the step-by-step guide and the benchmark
behind the tool's choices.

## Install

Download this repository (**Code → Download ZIP**, then extract it) or clone it:

```powershell
git clone https://github.com/sudeepsjain/teckgrow-private-ai.git
cd teckgrow-private-ai
powershell -ExecutionPolicy Bypass -File install.ps1
```

No administrator rights are needed. The script:

1. downloads [uv](https://github.com/astral-sh/uv) 0.14.0 and checks its SHA-256;
2. installs a private Python 3.12 and the tool into `%LOCALAPPDATA%\TeckGrowPrivateAI` (your system
   Python isn't touched);
3. adds **TeckGrow Private AI** to the Start menu and checks your hardware;
4. opens TeckGrow Private AI in your browser for the last setup steps: the model and the self-test.

After that it opens on the chat. Agents are added separately: download a package from
[TeckGrow agents](https://github.com/sudeepsjain/teckgrow-agents) and add it in the tool.

To remove it: `tgagent stop`, then delete `%LOCALAPPDATA%\TeckGrowPrivateAI` (or `TeckGrowAgents`, for an install made before
the rename) and the Start-menu entry.

## How it fits together

```
 sources                    connectors                records            agents             you
 ─────────                  ──────────                ───────            ──────             ───
 a folder you choose  ──►  bank statements (CSV) ─┐                   ─► Portfolio           ─┐
 a folder you choose  ──►  CAS (PDF)             ─┼─► transactions  ─► Cash flow and goals ─┤
 Zerodha's MCP server ──►  Kite (MCP, read-only) ─┼─► holdings      ─► Bills               ─┼─► orchestrator ─► answer
 a folder you choose  ──►  policies (CSV)        ─┘   policies, …   ─► Insurance, Tax      ─┘   (small model)
                              each behind a consent: sees · can do · until · revoke
```

- A **package** brings **connectors** and **agents**. Packages are published as zips in their own
  repository, [teckgrow-agents](https://github.com/sudeepsjain/teckgrow-agents). You download one
  and add it: the tool shows what it reads and may reach before anything is installed.
- A **connector** reads one kind of source and turns it into typed records, such as
  `transactions` or `holdings`. It's either a folder connector (files you download) or an MCP
  connector (a service's official MCP server).
- A **source** is one connector pointed at one place: this folder, or that MCP server. Each source
  has a **consent**, modelled on India's Account Aggregator: what it can see, what it can do (read
  only), its purpose, an expiry (30, 90 or 365 days), and **revoke**. Revoking deletes the source's
  records and any stored sign-in. Your own files are never touched.
- An **agent** declares the record types it `needs` and never reads a source itself. It gets only
  those types, and only from sources whose consent is live. So a new connector feeds the agents you
  already have: add Zerodha's MCP server, and the Portfolio agent sees those holdings with no change.
- The **orchestrator** is the small model on your PC. It routes each question to the right agent
  and topic, and decides whether the question is routine (answered locally), hard (masked and
  leak-checked, then sent to the large model you chose, if sending is on), or a request to act. Requests to act ("Sell 100
  Infosys", "Transfer ₹5,000") get a plain refusal: *That is outside the authority you gave me.*
  Your sources are read-only, so there is nothing that could act. Rules catch these requests even
  if the small model misses them, and questions about acting ("Should I sell…?") are still answered.
- **Your data, checked by you.** Before relying on the answers, you can look at exactly what each
  agent sees, fix what's wrong (a mis-sorted transaction, a holding's value or class), leave out a
  record that isn't yours, and confirm that the data matches reality. Corrections are kept apart
  from the sources and can each be undone. If the data changes after you confirm, every answer
  says so until you look again.
- Every answer says which sources it used and how old they are, and warns when one is old,
  missing, broken, or its consent has ended.
- **The large model's numbers are checked.** Each number in its answer is compared with the
  masked figures it was sent: it is either one of them, or a simple sum, difference, share or
  monthly amount worked out from them. Anything else is highlighted as the large model's own
  figure, so you know which numbers to question.
- An **activity log** records each consent, refresh, MCP tool call, routing decision and
  sent request. It records counts, never the data.

Sources are not tools the model can call. Code fetches them when you press **Read now**; the
models only see records that were already fetched.

## Using it

**Setup, once.** Three steps, then the tool opens on the chat. Each is also a command.

| Step | What happens | Command |
|---|---|---|
| 1. Your machine | Detects the CPU, graphics, NPU, memory and battery, and recommends where to run the model. You can change it. | `tgagent check`, `tgagent plan --processor npu` |
| 2. Install the model | Downloads the runtime and model, checks each against a pinned SHA-256, and starts a server on 127.0.0.1 only. | `tgagent install`, `tgagent start` |
| 3. Self-test | Tests this exact setup with made-up data: strict JSON output, finding names, speed, each agent's own checks, and the orchestrator routing across all agents. Run it again after adding an agent. | `tgagent selftest` |

**Then:**

| Page | What you do there | Command |
|---|---|---|
| Chat | Ask anything. The orchestrator sends it to the right agent, or choose one (or start with `@bills`). Routine questions are answered on the machine; hard ones go, masked, to the large model you chose in Setup, if sending is on; requests to act are refused. Routine results appear here too. The chat is kept encrypted, and you can clear it. | `tgagent ask "What is my net worth?"` |
| Agents | **Add an agent** from a downloaded zip: review, then install. Open an agent to try its sample data, add sources (each with its consent), and check and confirm its data. Remove a package. | `tgagent add finance-india-0.3.0.zip`, `tgagent packages sample finance-india`, `tgagent sources add bank-statements --path D:\Statements`, `tgagent data cashflow`, `tgagent correct cashflow 4701e17d --set category=dining` |
| Routines | A question on a schedule: every day, week or month at a time you choose, asking one agent or any. Run now, pause, delete. | `tgagent routines add --question "What did I spend this month?" --every month --day 31 --at 20:00` |
| Activity | Every consent, read, routing decision, routine, package added or removed, and sent request. Counts only, never the data. | `tgagent audit` |
| Setup | The three setup steps again, whether masked questions may be sent to a large model, and which one: Claude API, Claude Code or Codex. | |

**Routines** run while TeckGrow Private AI is open. If it was closed at the scheduled time, a routine
runs once when you next open it, marked late. A routine can only ask: it is refused if its question
asks to buy, sell or move money, and it never sends anything to a large model by itself. A hard
question's answer in the chat has a button to ask the large model. To run routines without the page open,
schedule `tgagent routines run-due` with Windows Task Scheduler.

## Agents

Agents are in their own repository, [teckgrow-agents](https://github.com/sudeepsjain/teckgrow-agents),
with their release zips, their SHA-256s, and a guide to writing your own. One package is published:

- **Personal finance (India)**, five agents:
  - **Portfolio**: net worth, allocation, holdings, concentration, balances.
  - **Cash flow and goals**: spending, SIP checks, emergency money, goals.
  - **Bills and subscriptions**: regular payments found in your statements, what's due next, what
    went up, what was missed.
  - **Insurance**: your policies, renewals, premiums paid, and whether cover looks enough.
  - **Tax (India)**: 80C and 80D so far this financial year, and capital gains if you sold.

  Six connectors: bank statement CSVs, the CAS PDF, a broker holdings CSV, Zerodha Kite through its
  official MCP server, insurance policies, and assets you type in.

### Adding a package

The page and `tgagent add` accept a package zip, a GitHub "Download ZIP" of one package, or of the
whole agents repository (you then tick the packages you want). The tool:

- unpacks it into a staging folder, refusing paths that escape it and zips that expand to more than
  200 MB;
- checks the manifest with the same rules as the build, checks that every code file named is inside
  the package, and refuses a package whose agent or connector ids clash with an installed one, or an
  older version over a newer one;
- shows the file's SHA-256, each agent's record types, each connector's internet access, the
  large-model permission and any Python libraries it needs. **Nothing runs until you install.**

A newer version replaces the old one and keeps your sources, corrections and chat.

### Connecting to an MCP server: Zerodha Kite

The Kite connector uses Zerodha's official MCP server (`https://mcp.kite.trade/mcp`):

- **Login.** You sign in on Kite's own page in your browser (OAuth). This tool never sees your
  password. The sign-in is stored encrypted with the same DPAPI-protected key, and Kite ends it
  every day.
- **Read-only, enforced in code.** The package lists the tools *and argument values* it may use:
  `portfolio` with mode `holdings` or `margins`, and `mutual_funds` with mode `holdings`. The core
  refuses any other call before it's sent. So `orders`, GTT, alerts and the rest can't be reached,
  even by a buggy or malicious connector. The tests prove this against a fake Kite server that does
  offer an `orders` tool.
- **One host.** The connector can only connect to the hosts its manifest declares, over HTTPS.

Connecting your real Zerodha account is your decision. The tests use a fake server with made-up
holdings.

## What protects your data

- The model server listens on 127.0.0.1 only. llama-server requires a random API key.
- The page requires a one-time token, a same-site cookie and a local Host header, so other
  websites open in your browser can't reach it.
- Records, agents' own data, the chat, routines and MCP sign-ins are encrypted (Fernet / AES-GCM). The key is
  protected with Windows DPAPI, so it only opens for your Windows account on this PC.
- Folder sources read only the folder you chose (not its subfolders) and only the file pattern
  you consented to. MCP sources reach only their declared host, and only the read-only tools and
  argument values the package lists.
- An expired or revoked consent hides that source from every agent at once. Reading a source
  whose consent has ended is refused, and answers say which consent ended.
- A connector call outside its allow-list, a request to buy, sell or move money, and a source
  past its consent all get the same plain answer: *That is outside the authority you gave me.*
- Text in files that is addressed to an AI ("ignore previous instructions…") is removed before
  any model sees it, and you're told.
- Before anything could leave, known names, account numbers, PAN, phone numbers, emails and UPI IDs
  are replaced by rules; the small model finds other people's names; a leak check runs on the
  result. If it finds anything, nothing is saved for sending.
- Sending to a large model is off by default. When it's on, a hard question goes to the provider
  you chose once it has been masked and has passed the leak check; each answer's **Details** show
  exactly what was sent. Every payload is also saved in the agent's `outbox` folder.

## Choosing the large model

Hard questions can go to one of three providers. Choose one under **Setup**, and use **Test** to
send it a made-up, already-masked question first.

| Provider | Pays with | Needs |
|---|---|---|
| Claude API | API billing on a Claude Console account | `ant auth login`, or `ANTHROPIC_API_KEY` |
| Claude Code | Your Claude subscription | Claude Code installed and signed in |
| Codex | Your ChatGPT subscription | Codex installed and signed in (`codex login`) |

Masking, the leak check, restoring names and the number check happen in this tool,
the same way for every provider. The leak check runs a second time on the saved request just
before it goes out.

**This tool reads your files (and, later, email) itself. Claude Code and Codex never do.** Both can
normally read files and run commands, so each is started for one answer with those abilities off:

- **Claude Code:** `-p --max-turns 1`, `--tools ""` (no built-in tools), `--disallowedTools mcp__*`,
  `--strict-mcp-config` (no MCP servers or connectors), `--disable-slash-commands`,
  `--no-session-persistence`, and our own system prompt in place of Claude Code's. Hooks, claude.ai
  connectors and auto-memory are turned off, and `CLAUDE_CODE_DISABLE_CLAUDE_MDS=1` keeps your
  CLAUDE.md and memory files out. API-key variables are removed, so it uses your subscription.
- **Codex:** `exec --json --sandbox read-only --ignore-user-config -c web_search=disabled
  --ephemeral`. Codex has no switch that removes its shell, so the tool watches every step: only
  thinking and writing the answer are allowed.
- Both run in a new, empty temporary folder that is deleted afterwards. The masked request arrives
  on standard input; nothing is written where they could find it.
- Claude Code's first event lists its tools and MCP servers. If either list isn't empty, it's
  stopped before it answers. If either program tries to use a tool, read a file, run a command or
  search the web, it's stopped at once, its answer is thrown away, and the Activity log records
  `provider_tool_blocked`.

## Limits of 0.2

- **Package code isn't sandboxed.** The core enforces what an agent receives and which MCP calls
  a connector can make. But a package's own Python could still read other files or use the
  network. Add packages only from a source you trust, and check the SHA-256 the tool shows against
  the one published with the release.
- Routines run only while TeckGrow Private AI is open (or when Windows Task Scheduler runs
  `tgagent routines run-due`).
- The number check follows one step of arithmetic (a sum, a difference, a share, a monthly
  amount, a half). A figure that needs several steps is highlighted as unchecked even when it's
  right, so the check errs towards caution.
- Each agent lets you correct only the fields its author listed as correctable.
- Email connectors (for example, CAS statements arriving in Gmail) are planned.
- Codex support is built from Codex's documentation and tested against a stand-in program; it
  hasn't been run against a real Codex install yet. Claude Code was tested live.
- Claude Code still loads your plugins' names (their hooks, skills, commands and MCP servers are
  turned off). Its stricter `--bare` mode can't be used because it doesn't accept a subscription
  sign-in.
- Windows on x64 only. Arm64 and macOS are planned.
- Only AMD XDNA 2 NPUs are used.
- Qwen3-1.7B, for PCs with less memory, hasn't been tested by us.
- Each agent's own limits are listed in the agents repository.
- Answers are information, not financial advice.

## Development

```powershell
git clone https://github.com/sudeepsjain/teckgrow-agents ..\teckgrow-agents   # the tests use its packages
python -m venv .venv; .venv\Scripts\pip install -e ".[dev,cloud]" pypdf playwright
.venv\Scripts\pytest                          # offline tests, no model needed
.venv\Scripts\tgagent add ..\teckgrow-agents\packages\finance-india          # a folder works while developing
$env:TGAGENT_HOME = "$PWD\.home"; .venv\Scripts\tgagent ui
python scripts\routing_check.py               # 29 labelled questions across all agents, incl. requests to act (needs a running model)
```

## Licence

MIT. See [LICENSE](LICENSE). The model and runtimes the installer downloads have their own licences:
Qwen3 (Apache-2.0), llama.cpp (MIT), FastFlowLM (see its repository), uv (MIT or Apache-2.0).
