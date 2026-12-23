"""Find, install, load and remove agents.

The catalogue (catalogue.json) lists agents. Each entry points either to a folder (for
development) or to a zip with a pinned SHA-256. Installing shows the agent's declared
permissions first, then copies or unpacks it into agents/<id>/ and installs the Python
packages it needs.

A note on permissions: in this version they are declarations, shown before you install
and checked in review. The core doesn't yet stop an agent's own code from doing more,
so install only agents from a catalogue you trust.
"""
from __future__ import annotations

import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import httpx

from . import __version__, paths
from .agent_api import BaseAgent, Context
from .download import extract_zip, fetch
from .store import Store

REPO_ROOT = Path(__file__).resolve().parents[1]
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,39}$")
REQUIRED = ("id", "name", "version", "description", "entry", "permissions", "reads")


class AgentError(Exception):
    pass


def _ver(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def validate(m: dict) -> list[str]:
    errs = [f"missing '{k}'" for k in REQUIRED if k not in m]
    if "id" in m and not ID_RE.match(m["id"]):
        errs.append("id must be 3-40 lowercase letters, digits or hyphens")
    if m.get("min_core") and _ver(m["min_core"]) > _ver(__version__):
        errs.append(f"needs core {m['min_core']} or later (this is {__version__})")
    perms = m.get("permissions") or {}
    for k in ("network", "large_model", "files"):
        if k not in perms:
            errs.append(f"permissions.{k} must be declared")
    for r in m.get("requires", []):
        if not re.match(r"^[A-Za-z0-9_.\-]+(\[[A-Za-z0-9_,\-]+\])?([<>=!~]=?[\w.*]+)?(,[<>=!~]=?[\w.*]+)*$", r):
            errs.append(f"unusual requirement: {r!r}")
    return errs


# ---- catalogue ---------------------------------------------------------------------------
def catalogue() -> dict:
    src = paths.load().get("catalogue") or str(REPO_ROOT / "catalogue.json")
    if src.startswith(("https://", "http://")):
        cat = httpx.get(src, timeout=30, follow_redirects=True).json()
        base = src.rsplit("/", 1)[0]
    else:
        cat = json.loads(Path(src).read_text(encoding="utf-8"))
        base = str(Path(src).parent)
    for a in cat.get("agents", []):
        a["_base"] = base
    return cat


def installed() -> dict[str, dict]:
    out = {}
    if paths.AGENTS.exists():
        for d in paths.AGENTS.iterdir():
            mf = d / "agent.json"
            if mf.exists():
                out[d.name] = json.loads(mf.read_text(encoding="utf-8"))
    return out


def _pip_install(reqs: list[str]) -> None:
    if not reqs:
        return
    uv = paths.BIN / "uv.exe"
    if uv.exists():
        cmd = [str(uv), "pip", "install", "--python", sys.executable, *reqs]
    else:
        cmd = [sys.executable, "-m", "pip", "install", "--quiet", *reqs]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        raise AgentError("Couldn't install the agent's Python packages:\n" + (r.stdout + r.stderr)[-600:])


def install(agent_id: str, report=lambda m, f=None: None) -> dict:
    cat = catalogue()
    entry = next((a for a in cat.get("agents", []) if a["id"] == agent_id), None)
    if not entry:
        raise AgentError(f"{agent_id} isn't in the catalogue")
    src = entry["source"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if src["type"] == "folder":
            folder = Path(entry["_base"]) / src["path"]
        elif src["type"] == "zip":
            url = src["url"] if src["url"].startswith("https://") else f"{entry['_base']}/{src['url']}"
            z = tmp / "agent.zip"
            if url.startswith("https://"):
                fetch(url, z, src["sha256"], lambda d, t: report(f"Downloading {entry['name']}", d / t if t else None))
            else:
                from .download import sha256
                shutil.copy(url, z)
                if sha256(z) != src["sha256"]:
                    raise AgentError("Checksum mismatch: the agent was not installed.")
            folder = extract_zip(z, tmp / "x")
        else:
            raise AgentError(f"unknown source type {src['type']!r}")
        mf = folder / "agent.json"
        if not mf.exists():
            raise AgentError("The agent has no agent.json")
        m = json.loads(mf.read_text(encoding="utf-8"))
        errs = validate(m)
        if m.get("id") != agent_id:
            errs.append("its id doesn't match the catalogue entry")
        if errs:
            raise AgentError("The agent's manifest has problems: " + "; ".join(errs))
        report(f"Installing packages for {m['name']}", None)
        _pip_install(m.get("requires", []))
        dest = paths.AGENTS / agent_id
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(folder, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    paths.agent_data(agent_id)
    report(f"{m['name']} {m['version']} installed.", 1.0)
    return m


def remove(agent_id: str, delete_data: bool = False) -> None:
    dest = paths.AGENTS / agent_id
    if not ID_RE.match(agent_id) or not dest.exists():
        raise AgentError(f"{agent_id} isn't installed")
    shutil.rmtree(dest)
    _loaded.pop(agent_id, None)
    if delete_data and (paths.DATA / agent_id).exists():
        shutil.rmtree(paths.DATA / agent_id)


_loaded: dict[str, BaseAgent] = {}


def load(agent_id: str) -> BaseAgent:
    if agent_id in _loaded:
        return _loaded[agent_id]
    root = paths.AGENTS / agent_id
    mf = root / "agent.json"
    if not mf.exists():
        raise AgentError(f"{agent_id} isn't installed")
    m = json.loads(mf.read_text(encoding="utf-8"))
    pkg = "tga_" + agent_id.replace("-", "_")
    spec = importlib.util.spec_from_file_location(pkg, root / "__init__.py", submodule_search_locations=[str(root)])
    module = importlib.util.module_from_spec(spec)
    sys.modules[pkg] = module
    spec.loader.exec_module(module)
    entry = importlib.import_module(f"{pkg}.{Path(m['entry']).stem}")
    agent = entry.Agent(Context(agent_id=agent_id, root=root, store=Store(agent_id)))
    agent.manifest = m
    _loaded[agent_id] = agent
    return agent
