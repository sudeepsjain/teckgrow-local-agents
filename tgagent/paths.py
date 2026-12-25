"""Where everything lives, and the saved settings.

Everything stays under one folder in the user's profile (override with TGAGENT_HOME):

    TeckGrowPrivateAI/          (TeckGrowAgents/ for installs made before the rename)
      config.json        chosen plan, server ports, settings
      runtimes/          llama.cpp and FastFlowLM, as downloaded
      models/            model files (.gguf)
      packages/<id>/     installed packages: their connectors and agents
      staging/           a package you've uploaded but not installed yet (cleared after 2 hours)
      connections.json   your sources: where each one reads from, and its consent
      data/records/      records from each source, encrypted, one file per source
      data/agents/<id>/  each agent's own derived data and outbox, encrypted
      data/chat.enc      the chat, including routine results, encrypted
      data/routines.enc  your routines, encrypted
      audit.jsonl        every consent, fetch, revocation, routing decision and send
      oauth/             sign-in tokens for MCP servers, encrypted
      keys/              the store key, protected with Windows DPAPI
      selftest.json      the last self-test on this machine
"""
from __future__ import annotations

import json
import os
from pathlib import Path

_LOCAL = Path(os.environ.get("LOCALAPPDATA", Path.home()))
# installs made before the rename to TeckGrow Private AI live in TeckGrowAgents: keep using it
HOME = Path(os.environ.get("TGAGENT_HOME") or (_LOCAL / "TeckGrowAgents" if (_LOCAL / "TeckGrowAgents").is_dir()
                                              and not (_LOCAL / "TeckGrowPrivateAI").exists() else _LOCAL / "TeckGrowPrivateAI"))
CONFIG = HOME / "config.json"
RUNTIMES = HOME / "runtimes"
MODELS = HOME / "models"
PACKAGES = HOME / "packages"
DATA = HOME / "data"
RECORDS = DATA / "records"
CONNECTIONS = HOME / "connections.json"
AUDIT = HOME / "audit.jsonl"
OAUTH = HOME / "oauth"
SAMPLES = HOME / "samples"
KEYS = HOME / "keys"
SELFTEST = HOME / "selftest.json"
BIN = HOME / "bin"

DEFAULTS = {
    "plan": None,                 # set by `tgagent plan` or the setup UI
    "llamacpp_port": 8780,
    "flm_port": 52625,
    "server_pid": None,
    "api_key": None,              # llama-server requires it, so other programs can't use the model
    # sending masked requests: off until you turn it on; provider: claude-api, claude-code or codex
    "large_model": {"enabled": False, "provider": "claude-api",
                    "models": {"claude-api": "claude-opus-5-5", "claude-code": "", "codex": ""}},
}


def ensure() -> None:
    for d in (HOME, RUNTIMES, MODELS, PACKAGES, DATA, RECORDS, KEYS):
        d.mkdir(parents=True, exist_ok=True)


def load() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        cfg.update(json.loads(CONFIG.read_text(encoding="utf-8")))
    from .providers import settings          # 0.2 configs had {"enabled", "model"}
    cfg["large_model"] = settings(cfg)
    return cfg


def save(cfg: dict) -> None:
    ensure()
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(cfg, indent=2), encoding="utf-8")
    tmp.replace(CONFIG)


def update(**changes) -> dict:
    cfg = load()
    cfg.update(changes)
    save(cfg)
    return cfg


def agent_data(agent_id: str) -> Path:
    p = DATA / "agents" / agent_id
    (p / "outbox").mkdir(parents=True, exist_ok=True)
    return p
