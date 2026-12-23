"""Where everything lives, and the saved settings.

Everything stays under one folder in the user's profile (override with TGAGENT_HOME):

    TeckGrowAgents/
      config.json        chosen plan, server ports, settings
      runtimes/          llama.cpp and FastFlowLM, as downloaded
      models/            model files (.gguf)
      agents/<id>/       installed agents
      data/<id>/         each agent's inbox, encrypted store, audit log and outbox
      keys/              the store key, protected with Windows DPAPI
      selftest.json      the last self-test on this machine
"""
from __future__ import annotations

import json
import os
from pathlib import Path

HOME = Path(os.environ.get("TGAGENT_HOME") or Path(os.environ.get("LOCALAPPDATA", Path.home())) / "TeckGrowAgents")
CONFIG = HOME / "config.json"
RUNTIMES = HOME / "runtimes"
MODELS = HOME / "models"
AGENTS = HOME / "agents"
DATA = HOME / "data"
KEYS = HOME / "keys"
SELFTEST = HOME / "selftest.json"
BIN = HOME / "bin"

DEFAULTS = {
    "plan": None,                 # set by `tgagent plan` or the setup UI
    "llamacpp_port": 8780,
    "flm_port": 52625,
    "server_pid": None,
    "api_key": None,              # llama-server requires it, so other programs can't use the model
    "large_model": {"enabled": False, "model": "claude-opus-5-5"},
    "catalogue": None,            # URL or path; None means the catalogue.json shipped with the tool
}


def ensure() -> None:
    for d in (HOME, RUNTIMES, MODELS, AGENTS, DATA, KEYS):
        d.mkdir(parents=True, exist_ok=True)


def load() -> dict:
    cfg = dict(DEFAULTS)
    if CONFIG.exists():
        cfg.update(json.loads(CONFIG.read_text(encoding="utf-8")))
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
    p = DATA / agent_id
    for sub in ("inbox", "vault", "vault/outbox"):
        (p / sub).mkdir(parents=True, exist_ok=True)
    return p
