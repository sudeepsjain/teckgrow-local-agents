# TeckGrow Local Agents

Private agents that run a small language model on your own Windows PC. Your files stay on the
machine. A large model is on call only for hard questions, and only sees a masked summary that you
review and approve first.

Version 0.1, Windows 10/11 on x64. Built and tested on an AMD Ryzen AI 9 HX 370 laptop. The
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
3. copies the agent catalogue, adds **TeckGrow Agents** to the Start menu, checks your hardware;
4. opens the setup page in your browser.

To remove it: `tgagent stop`, then delete `%LOCALAPPDATA%\TeckGrowAgents` and the Start-menu entry.

## The setup flow

The setup page (`tgagent ui`) walks through five steps. Each one is also a command.

| Step | What happens | Command |
|---|---|---|
| 1. Your machine | Detects the CPU, graphics, NPU, memory and battery, and recommends where to run the model. You can change it. | `tgagent check`, `tgagent plan --processor npu` |
| 2. Install the model | Downloads the runtime and model, checks each against a pinned SHA-256, and starts a server on 127.0.0.1 only. | `tgagent install`, `tgagent start` |
| 3. Self-test | Tests this exact setup with made-up data: strict JSON output, routing, finding names, speed, and each agent's own checks. | `tgagent selftest` |
| 4. Agents | Shows what each agent reads and what it may do; installs it; you add your files or sample data, then it reads them. | `tgagent agents install finance-india` |
| 5. Ask | Routine questions are answered on the machine. Hard ones show the exact masked request; you choose whether to send it. | `tgagent ask finance-india "What is my net worth?"` |

### How the setup is chosen

| Your machine | Runs on | Runtime |
|---|---|---|
| A graphics processor (integrated or discrete) | GPU, by default | llama.cpp b13608 (Vulkan) |
| AMD Ryzen AI 300 or Ryzen AI Max (XDNA 2 NPU) | NPU if you prefer battery life, or if there's no usable GPU | FastFlowLM 1.0.17 |
| Neither | CPU | llama.cpp (CPU) |
| 12 GB of memory or more | Qwen3-4B (tested) | |
| 6 to 12 GB | Qwen3-1.7B (not yet tested by us) | |

Why the GPU is the default: agents make many short requests, and in our tests the NPU adds about
2.5 s of fixed delay to each one. The NPU used about half the extra power and read long documents
fastest. Intel and Qualcomm NPUs are detected but not used yet.

Measured on the test laptop (plugged in, Qwen3-4B):

| | GPU | CPU | NPU |
|---|---|---|---|
| Short request | 0.75–1.1 s | 0.84 s | 2.6 s |
| Writing speed | 9–20 tokens/s | 9 tokens/s | 13–16 tokens/s |
| Self-test | pass | not run in 0.1 | pass |

## Agents

An agent knows one kind of data. Two come with 0.1:

- **finance-india**: bank statement CSVs, a broker holdings CSV, the CAMS/KFintech mutual fund
  statement (CAS PDF), and assets and goals entered by hand. Amounts sent to a large model are
  converted to MI, months of your take-home income.
- **movie-notes**: a film diary and a watchlist. A small example showing that agents aren't tied
  to finance.

### Write your own

An agent is a folder with `agent.json` and `agent.py`:

```json
{
  "id": "reading-list",
  "name": "Reading list",
  "version": "0.1.0",
  "description": "Your books and notes.",
  "entry": "agent.py",
  "min_core": "0.1.0",
  "requires": [],
  "reads": [{"label": "Books", "files": "CSV", "help": "title, author, finished_on, rating"}],
  "permissions": {"files": "Only its own inbox folder", "network": "None",
                  "large_model": "Masked summary, only when you approve"},
  "examples": ["How many books did I finish this year?"]
}
```

```python
from tgagent.agent_api import BaseAgent
from tgagent.masking import Vault

class Agent(BaseAgent):
    name = "Reading list"
    data_description = "reading list"
    intents = {"stats": "how many books, when, average ratings"}

    def ingest(self, options=None):        # read self.ctx.inbox, then save
        books = ...
        self.ctx.store.save({"books": books})   # encrypted on disk
        return {"files": [...]}

    def facts(self, intent, question, data):  # plain code does the maths
        return {"books_finished": len(data["books"])}

    def build_vault(self, data):              # identifiers to mask
        return Vault()

    def masked_context(self, data, vault, question):   # the minimum a large model needs
        return f"Books read: {len(data['books'])}"
```

The core handles the rest: routing, explaining facts with every number checked, masking, the
leak check, the injection guard, the encrypted store, the audit log and the large-model call.
Add the agent to `catalogue.json` with `python scripts/build_catalogue.py`. With `--zip URL`, the
script zips each agent and pins its SHA-256 for publishing.

## What protects your data

- The model server listens on 127.0.0.1 only. llama-server requires a random API key.
- The setup page requires a one-time token, a same-site cookie and a local Host header, so other
  websites open in your browser can't reach it.
- Each agent's records are encrypted (Fernet). The key is protected with Windows DPAPI, so it only
  opens for your Windows account on this PC.
- Text in files that is addressed to an AI ("ignore previous instructions…") is removed before
  any model sees it, and you're told.
- Before anything could leave, known names, account numbers, PAN, phone numbers, emails and UPI IDs
  are replaced by rules; the small model finds other people's names; a leak check runs on the
  result. If it finds anything, nothing is saved for sending.
- Sending to a large model is off by default. When on, you still approve each request after
  seeing exactly what it contains. Every payload is saved in the agent's `vault\outbox` folder.

## Limits of 0.1

- **Agent permissions are declarations.** They're shown before install, but the core doesn't yet
  stop an agent's own Python code from reading other files or using the network. Install agents
  only from a catalogue you trust.
- Windows on x64 only. Arm64 and macOS are planned.
- Only AMD XDNA 2 NPUs are used.
- Qwen3-1.7B, for PCs with less memory, hasn't been tested by us.
- The finance agent reads the two sample bank layouts. Real banks' formats need their own
  connectors.
- Connections to outside services (MCP) are planned for 0.2.
- Answers are information, not financial advice.

## Development

```powershell
python -m venv .venv; .venv\Scripts\pip install -e ".[dev,finance,cloud]"
.venv\Scripts\pytest                          # offline tests, no model needed
$env:TGAGENT_HOME = "$PWD\.home"; .venv\Scripts\tgagent ui
python scripts\routing_check.py               # 20 labelled finance questions (needs a running model)
```

## Licence

MIT. See [LICENSE](LICENSE). The model and runtimes the installer downloads have their own licences:
Qwen3 (Apache-2.0), llama.cpp (MIT), FastFlowLM (see its repository), uv (MIT or Apache-2.0).
