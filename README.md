# TeckGrow Local Agents

Private agents that run a small language model on your own Windows PC. Your files stay on the
machine. A large model is on call only for hard questions, and only sees a masked summary that you
review and approve first.

Version 0.2, Windows 10/11 on x64. Built and tested on an AMD Ryzen AI 9 HX 370 laptop. The
[TeckGrow blog](https://teckgrow.com/blog/index.html) has the step-by-step guide and the benchmark
behind the tool's choices.

## Install

Download this repository (**Code → Download ZIP**, then extract it) or clone it:

```powershell
git clone https://github.com/sudeepsjain/teckgrow-local-agents.git
cd teckgrow-local-agents
powershell -ExecutionPolicy Bypass -File install.ps1
```

No administrator rights are needed. The script:

1. downloads [uv](https://github.com/astral-sh/uv) 0.14.0 and checks its SHA-256;
2. installs a private Python 3.12 and the tool into `%LOCALAPPDATA%\TeckGrowAgents` (your system
   Python isn't touched);
3. copies the package catalogue, adds **TeckGrow Agents** to the Start menu, checks your hardware;
4. opens the setup page in your browser.

To remove it: `tgagent stop`, then delete `%LOCALAPPDATA%\TeckGrowAgents` and the Start-menu entry.

## How it fits together

```
 sources                    connectors                records            agents             you
 ─────────                  ──────────                ───────            ──────             ───
 a folder you choose  ──►  bank statements (CSV) ─┐
 a folder you choose  ──►  CAS (PDF)             ─┼─► transactions  ─► Cash flow and goals ─┐
 Zerodha's MCP server ──►  Kite (MCP, read-only) ─┼─► holdings      ─► Portfolio           ─┼─► orchestrator ─► answer
 a folder you choose  ──►  film diary (CSV)      ─┘   films, …      ─► Movie notes         ─┘   (small model)
                              each behind a consent: sees · can do · until · revoke
```

- A **package** brings **connectors** and **agents**. You install packages from a catalogue.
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
  and topic, and decides whether the question is routine (answered locally), hard (masked, then
  shown to you before it can go to a large model), or a request to act. Requests to act ("Sell 100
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

## The setup flow

The setup page (`tgagent ui`) walks through seven steps. Each one is also a command.

| Step | What happens | Command |
|---|---|---|
| 1. Your machine | Detects the CPU, graphics, NPU, memory and battery, and recommends where to run the model. You can change it. | `tgagent check`, `tgagent plan --processor npu` |
| 2. Install the model | Downloads the runtime and model, checks each against a pinned SHA-256, and starts a server on 127.0.0.1 only. | `tgagent install`, `tgagent start` |
| 3. Self-test | Tests this exact setup with made-up data: strict JSON output, finding names, speed, each agent's own checks, and the orchestrator routing across all agents. | `tgagent selftest` |
| 4. Packages | Shows each package's agents (what they read) and connectors (what they bring in, and whether they use the internet). Install, or try it with sample data. | `tgagent packages install finance-india`, `tgagent packages sample finance-india` |
| 5. Sources | Add a source: choose a folder (or an MCP server), read the consent, choose how long it lasts. Then read it. Renew, revoke, see the activity log. | `tgagent sources add bank-statements --path D:\Statements`, `tgagent sources refresh <id>`, `tgagent sources revoke <id>`, `tgagent audit` |
| 6. Check your data | Choose an agent and see what it sees. Fix a value, leave out a record, undo either, and confirm the data matches reality. | `tgagent data cashflow`, `tgagent correct cashflow 4701e17d --set category=dining`, `tgagent correct portfolio 9c0f --exclude`, `tgagent data cashflow --confirm` |
| 7. Ask | The orchestrator picks the agent. Routine questions are answered on the machine. Hard ones show the exact masked request; you choose whether to send it. | `tgagent ask "What is my net worth?"` |

## Packages

Two come with 0.2:

- **finance-india** has two agents:
  - **Portfolio**: net worth, allocation, holdings, concentration and balances.
  - **Cash flow and goals**: spending, SIP checks, emergency money and goals.

  It has five connectors:
  - **Bank statement CSVs**: the two sample layouts for now.
  - **CAS PDF**: the CAMS/KFintech statement. You enter its password at each read, and it isn't
    stored.
  - **Broker holdings CSV**.
  - **Zerodha Kite (MCP)**: see below.
  - **Assets and goals you type in**.

  Amounts sent to a large model become shares of your investments (Portfolio) or MI, months of
  take-home income (Cash flow).
- **movie-notes** is a film-diary connector and an agent. It's a small example showing that
  agents aren't tied to finance.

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

### Write your own connector and agent

A package is a folder with `package.json`, `connectors/` and `agents/`:

```json
{
  "id": "reading-list", "name": "Reading list", "version": "0.1.0", "min_core": "0.2.0",
  "description": "Your books and notes.", "requires": [],
  "connectors": [{"id": "books-csv", "name": "Books (CSV)", "kind": "folder",
                  "entry": "connectors/books.py", "provides": ["books"],
                  "description": "title, author, finished_on, rating",
                  "folder": {"pattern": "*.csv", "help": "Where you keep books.csv"}}],
  "agents": [{"id": "books", "name": "Reading list", "entry": "agents/books.py",
              "needs": ["books"], "description": "How much you read, and what."}],
  "permissions": {"large_model": "Masked summary, only when you approve"},
  "sample": {"folders": {"books-csv": "sample/books"}}
}
```

```python
# connectors/books.py: a folder connector. It turns one file into records, nothing else.
def detect(path):                 # is this file mine?
    return path.suffix == ".csv"

def parse(path, options=None):    # -> {record type: [records]}
    return {"books": [...]}
```

An MCP connector instead declares `"kind": "mcp"` and `mcp: {url, hosts, allow}`, and implements
`async def fetch(call, report)`, where `call(tool, args)` is checked against `allow`.

```python
# agents/books.py: an agent. It gets only the record types it declared in "needs".
from tgagent.agent_api import BaseAgent
from tgagent.masking import Vault

class Agent(BaseAgent):
    data_description = "reading list"
    intents = {"stats": "how many books, when, average ratings"}

    def facts(self, intent, question, data):          # plain code does the maths
        return {"books_finished": len(data["books"])}

    def build_vault(self, data):                      # identifiers to mask
        return Vault()

    def masked_context(self, data, vault, question):  # the minimum a large model needs
        return f"Books read: {len(data['books'])}"
```

Optional hooks:
- `prepare(data, report)` runs after a source is read. The finance package uses it to sort
  transactions with the small model once, not on every question.
- `view(data)` shapes the records before `facts`.
- `selftest(sample)` adds your own checks to the self-test.
- `correctable = {"books": {"rating": "number", "shelf": ["read", "reading"]}}` lists the fields a
  person may correct, and `snapshot(rows, totals)` lays out what they check and confirm.

The core handles the rest:
- consent, records, corrections, confirmation, provenance and the activity log;
- routing, refusing requests to act, explaining facts with every number checked, and checking
  the large model's numbers;
- masking, the leak check and the injection guard;
- the encrypted store and the large-model call.

Add the package to `catalogue.json` with `python scripts/build_catalogue.py`. With `--zip URL`, the
script zips each package and pins its SHA-256 for publishing.

## What protects your data

- The model server listens on 127.0.0.1 only. llama-server requires a random API key.
- The setup page requires a one-time token, a same-site cookie and a local Host header, so other
  websites open in your browser can't reach it.
- Records, agents' own data and MCP sign-ins are encrypted (Fernet / AES-GCM). The key is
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
- Sending to a large model is off by default. When on, you still approve each request after
  seeing exactly what it contains. Every payload is saved in the agent's `outbox` folder.

## Limits of 0.2

- **Package code isn't sandboxed.** The core enforces what an agent receives and which MCP calls
  a connector can make. But a package's own Python could still read other files or use the
  network. Install packages only from a catalogue you trust.
- The number check follows one step of arithmetic (a sum, a difference, a share, a monthly
  amount, a half). A figure that needs several steps is highlighted as unchecked even when it's
  right, so the check errs towards caution.
- Each agent lets you correct only the fields its author listed as correctable.
- The Kite connector is tested against a fake server only. Zerodha's own page for its MCP server
  is the reference for what it offers.
- Email connectors (for example, CAS statements arriving in Gmail) are planned.
- Windows on x64 only. Arm64 and macOS are planned.
- Only AMD XDNA 2 NPUs are used.
- Qwen3-1.7B, for PCs with less memory, hasn't been tested by us.
- The bank connector reads the two sample bank layouts. Real banks' formats need their own
  modules.
- Answers are information, not financial advice.

## Development

```powershell
python -m venv .venv; .venv\Scripts\pip install -e ".[dev,finance,cloud]" playwright
.venv\Scripts\pytest                          # offline tests, no model needed
$env:TGAGENT_HOME = "$PWD\.home"; .venv\Scripts\tgagent ui
python scripts\routing_check.py               # 29 labelled questions across all agents, incl. requests to act (needs a running model)
```

## Licence

MIT. See [LICENSE](LICENSE). The model and runtimes the installer downloads have their own licences:
Qwen3 (Apache-2.0), llama.cpp (MIT), FastFlowLM (see its repository), uv (MIT or Apache-2.0).
