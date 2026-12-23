"""Find, install, load and remove packages.

A package is a folder with a `package.json` and Python code. It can hold:

  connectors  each brings one source's data in: a folder of statements, or an MCP server.
              A connector declares the record types it provides and what it may touch.
  agents      each answers questions from record types it declares it needs. An agent
              never reads a source itself, so a new connector (say, a broker's MCP server)
              feeds existing agents with no change to them.

The catalogue (catalogue.json) lists packages. Each entry points to a folder (development)
or to a zip with a pinned SHA-256. Installing shows the declared permissions first.

What the core enforces: an agent gets only the record types it declared, from sources whose
consent is live; an MCP connector can call only the tools and argument values its manifest
allows, and only on the hosts it declares. What it can't yet enforce: a package's own Python
code runs with your permissions, so install packages only from a catalogue you trust.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from urllib.parse import urlparse

import httpx

from . import __version__, paths
from .agent_api import BaseAgent, Context
from .download import extract_zip, fetch
from .store import Store

REPO_ROOT = Path(__file__).resolve().parents[1]
ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{2,39}$")
TYPE_RE = re.compile(r"^[a-z][a-z0-9_]{1,39}$")
REQUIRED = ("id", "name", "version", "description", "permissions")
KINDS = ("folder", "mcp")


class PackageError(Exception):
    pass


def _ver(v: str) -> tuple:
    return tuple(int(x) for x in re.findall(r"\d+", v)[:3])


def validate(m: dict) -> list[str]:
    errs = [f"missing '{k}'" for k in REQUIRED if k not in m]
    if "id" in m and not ID_RE.match(m["id"]):
        errs.append("id must be 3-40 lowercase letters, digits or hyphens")
    if m.get("min_core") and _ver(m["min_core"]) > _ver(__version__):
        errs.append(f"needs core {m['min_core']} or later (this is {__version__})")
    if "large_model" not in (m.get("permissions") or {}):
        errs.append("permissions.large_model must be declared")
    if not m.get("connectors") and not m.get("agents"):
        errs.append("a package needs at least one connector or agent")
    for c in m.get("connectors", []):
        where = f"connector {c.get('id', '?')}"
        for k in ("id", "name", "kind", "entry", "provides", "description"):
            if k not in c:
                errs.append(f"{where}: missing '{k}'")
        if c.get("id") and not ID_RE.match(c["id"]):
            errs.append(f"{where}: bad id")
        if c.get("kind") not in KINDS:
            errs.append(f"{where}: kind must be one of {KINDS}")
        errs += [f"{where}: bad record type {t!r}" for t in c.get("provides", []) if not TYPE_RE.match(t)]
        if c.get("kind") == "mcp":
            mcp = c.get("mcp") or {}
            url = mcp.get("url", "")
            if urlparse(url).scheme != "https" or urlparse(url).hostname not in mcp.get("hosts", []):
                errs.append(f"{where}: mcp.url must be https and its host listed in mcp.hosts")
            allow = mcp.get("allow")
            if not isinstance(allow, dict) or not allow:
                errs.append(f"{where}: mcp.allow must list the tools it may call")
            else:
                for tool, args in allow.items():
                    if not isinstance(args, dict) or any(v != "*" and not isinstance(v, list) for v in args.values()):
                        errs.append(f"{where}: mcp.allow.{tool} must map each argument to a list of values or '*'")
    for a in m.get("agents", []):
        where = f"agent {a.get('id', '?')}"
        for k in ("id", "name", "entry", "needs", "description"):
            if k not in a:
                errs.append(f"{where}: missing '{k}'")
        if a.get("id") and not ID_RE.match(a["id"]):
            errs.append(f"{where}: bad id")
        errs += [f"{where}: bad record type {t!r}" for t in a.get("needs", []) if not TYPE_RE.match(t)]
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
    for p in cat.get("packages", []):
        p["_base"] = base
    return cat


def installed() -> dict[str, dict]:
    out = {}
    if paths.PACKAGES.exists():
        for d in sorted(paths.PACKAGES.iterdir()):
            mf = d / "package.json"
            if mf.exists():
                out[d.name] = json.loads(mf.read_text(encoding="utf-8"))
    return out


def connectors() -> dict[str, dict]:
    """Every installed connector: id -> its manifest entry, plus the package it belongs to."""
    return {c["id"]: {**c, "package": pid} for pid, m in installed().items() for c in m.get("connectors", [])}


def agents_meta() -> dict[str, dict]:
    return {a["id"]: {**a, "package": pid, "large_model": m["permissions"]["large_model"]}
            for pid, m in installed().items() for a in m.get("agents", [])}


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
        raise PackageError("Couldn't install the package's Python dependencies:\n" + (r.stdout + r.stderr)[-600:])


def install(package_id: str, report=lambda m, f=None: None) -> dict:
    cat = catalogue()
    entry = next((p for p in cat.get("packages", []) if p["id"] == package_id), None)
    if not entry:
        raise PackageError(f"{package_id} isn't in the catalogue")
    src = entry["source"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        if src["type"] == "folder":
            folder = Path(entry["_base"]) / src["path"]
        elif src["type"] == "zip":
            url = src["url"] if src["url"].startswith("https://") else f"{entry['_base']}/{src['url']}"
            z = tmp / "package.zip"
            if url.startswith("https://"):
                fetch(url, z, src["sha256"], lambda d, t: report(f"Downloading {entry['name']}", d / t if t else None))
            else:
                from .download import sha256
                shutil.copy(url, z)
                if sha256(z) != src["sha256"]:
                    raise PackageError("Checksum mismatch: the package was not installed.")
            folder = extract_zip(z, tmp / "x")
        else:
            raise PackageError(f"unknown source type {src['type']!r}")
        mf = folder / "package.json"
        if not mf.exists():
            raise PackageError("The package has no package.json")
        m = json.loads(mf.read_text(encoding="utf-8"))
        errs = validate(m)
        if m.get("id") != package_id:
            errs.append("its id doesn't match the catalogue entry")
        others = {k: v for k, v in installed().items() if k != package_id}
        taken = {c["id"] for o in others.values() for c in o.get("connectors", []) + o.get("agents", [])}
        errs += [f"id {x['id']!r} is already used by another package"
                 for x in m.get("connectors", []) + m.get("agents", []) if x["id"] in taken]
        if errs:
            raise PackageError("The package's manifest has problems: " + "; ".join(errs))
        report(f"Installing dependencies for {m['name']}", None)
        _pip_install(m.get("requires", []))
        dest = paths.PACKAGES / package_id
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(folder, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    _unload(package_id)
    report(f"{m['name']} {m['version']} installed.", 1.0)
    return m


def remove(package_id: str, delete_data: bool = False) -> None:
    from . import connections
    dest = paths.PACKAGES / package_id
    if not ID_RE.match(package_id) or not dest.exists():
        raise PackageError(f"{package_id} isn't installed")
    m = installed()[package_id]
    for conn in connections.all_connections():
        if conn["connector"] in {c["id"] for c in m.get("connectors", [])}:
            connections.revoke(conn["id"], reason="package removed")
    shutil.rmtree(dest)
    _unload(package_id)
    if delete_data:
        for a in m.get("agents", []):
            shutil.rmtree(paths.DATA / "agents" / a["id"], ignore_errors=True)


# ---- loading -----------------------------------------------------------------------------
_modules: dict[str, object] = {}
_agents: dict[str, BaseAgent] = {}


def _pkg_name(package_id: str) -> str:
    return "tgp_" + package_id.replace("-", "_")


def _unload(package_id: str) -> None:
    pkg = _pkg_name(package_id)
    for k in [k for k in sys.modules if k == pkg or k.startswith(pkg + ".")]:
        del sys.modules[k]
    for k in [k for k, v in _modules.items() if k.startswith(package_id + ":")]:
        del _modules[k]
    for k in [k for k, a in _agents.items() if a.ctx.package == package_id]:
        del _agents[k]


def _import(package_id: str, entry: str):
    key = f"{package_id}:{entry}"
    if key in _modules:
        return _modules[key]
    root = paths.PACKAGES / package_id
    pkg = _pkg_name(package_id)
    if pkg not in sys.modules:
        spec = importlib.util.spec_from_file_location(pkg, root / "__init__.py", submodule_search_locations=[str(root)])
        module = importlib.util.module_from_spec(spec)
        sys.modules[pkg] = module
        spec.loader.exec_module(module)
    mod = importlib.import_module(f"{pkg}." + entry.removesuffix(".py").replace("/", "."))
    _modules[key] = mod
    return mod


def connector_module(connector_id: str):
    meta = connectors().get(connector_id)
    if not meta:
        raise PackageError(f"connector {connector_id} isn't installed")
    return meta, _import(meta["package"], meta["entry"])


def load_agent(agent_id: str) -> BaseAgent:
    if agent_id in _agents:
        return _agents[agent_id]
    meta = agents_meta().get(agent_id)
    if not meta:
        raise PackageError(f"agent {agent_id} isn't installed")
    mod = _import(meta["package"], meta["entry"])
    agent = mod.Agent(Context(agent_id=agent_id, package=meta["package"], root=paths.PACKAGES / meta["package"],
                              store=Store(agent_id)))
    agent.manifest = meta
    agent.needs = list(meta["needs"])
    agent.name = meta.get("name", agent.name)
    _agents[agent_id] = agent
    return agent


def sample_folders(package_id: str) -> dict[str, Path]:
    """connector id -> the package's made-up sample folder for it."""
    m = installed()[package_id]
    root = paths.PACKAGES / package_id
    return {cid: root / rel for cid, rel in (m.get("sample") or {}).get("folders", {}).items()}


def sample_options(package_id: str) -> dict[str, dict]:
    """connector id -> refresh options for the sample (e.g. the made-up CAS password)."""
    return (installed()[package_id].get("sample") or {}).get("options", {})
