"""Find, install, load and remove packages.

A package is a folder with a `package.json` and Python code. It can hold:

  connectors  each brings one source's data in: a folder of statements, or an MCP server.
              A connector declares the record types it provides and what it may touch.
  agents      each answers questions from record types it declares it needs. An agent
              never reads a source itself, so a new connector (say, a broker's MCP server)
              feeds existing agents with no change to them.

Packages are published in their own repository (teckgrow-agents) as zips. A person downloads
one and adds it here: the tool unpacks it into a staging folder, checks the manifest, and shows
what each agent reads and each connector may reach before anything is installed or run.

What the core enforces: an agent gets only the record types it declared, from sources whose
consent is live; an MCP connector can call only the tools and argument values its manifest
allows, and only on the hosts it declares. What it can't yet enforce: a package's own Python
code runs with your permissions, so add packages only from a source you trust.
"""
from __future__ import annotations

import importlib
import importlib.util
import json
import re
import shutil
import subprocess
import secrets
import sys
import time
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlparse

from . import __version__, audit, paths
from .agent_api import BaseAgent, Context
from .download import extract_zip, sha256
from .store import Store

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


# ---- adding a package from a zip or a folder ----------------------------------------------
STAGING_HOURS = 2
MAX_UPLOAD = 50 * 2**20          # the zip itself
MAX_UNPACKED = 200 * 2**20       # what it expands to: refuses zip bombs
MAX_FILES = 3000
TOKEN_RE = re.compile(r"^[0-9a-f]{16}$")


def installed() -> dict[str, dict]:
    out = {}
    if paths.PACKAGES.exists():
        for d in sorted(paths.PACKAGES.iterdir()):
            mf = d / "package.json"
            if mf.exists():
                out[d.name] = json.loads(mf.read_text(encoding="utf-8"))
    return out


def install_info(package_id: str) -> dict:
    """When and from what file a package was added."""
    f = paths.PACKAGES / package_id / ".install.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}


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


def _staging() -> Path:
    d = paths.HOME / "staging"
    d.mkdir(parents=True, exist_ok=True)
    cutoff = time.time() - STAGING_HOURS * 3600
    for old in d.iterdir():
        if old.stat().st_mtime < cutoff:
            shutil.rmtree(old, ignore_errors=True)
    return d


def _manifests(root: Path) -> list[Path]:
    """package.json files up to three folders deep: a package zip, a GitHub 'Download ZIP' of one
    package (one wrapping folder), or of the whole agents repository (folder/packages/<id>/)."""
    found: list[Path] = []
    for depth in range(4):
        for p in sorted(root.glob("/".join(["*"] * depth + ["package.json"]))):
            if p.is_file() and not any(f.parent in p.parents for f in found):    # not inside a package already found
                found.append(p)
    return found


def _check_zip(z: Path) -> None:
    if z.stat().st_size > MAX_UPLOAD:
        raise PackageError(f"That file is larger than {MAX_UPLOAD // 2**20} MB, which no agent package needs.")
    if not zipfile.is_zipfile(z):
        raise PackageError("That isn't a zip file. Agent packages are .zip files.")
    with zipfile.ZipFile(z) as zf:
        infos = zf.infolist()
        if len(infos) > MAX_FILES or sum(i.file_size for i in infos) > MAX_UNPACKED:
            raise PackageError("That zip expands to far more than an agent package should, so it wasn't opened.")


def _summary(m: dict, mf: Path, have: dict) -> dict:
    errs = validate(m)
    root = mf.parent
    for part in m.get("connectors", []) + m.get("agents", []):
        entry = part.get("entry", "")
        target = (root / entry).resolve()
        if not entry or root.resolve() not in target.parents or not target.is_file():
            errs.append(f"{part.get('id', '?')}: its code file {entry!r} isn't in the package")
    others = {k: v for k, v in have.items() if k != m.get("id")}
    taken = {x["id"]: pid for pid, o in others.items() for x in o.get("connectors", []) + o.get("agents", [])}
    errs += [f"{x['id']!r} is already used by the installed package {taken[x['id']]!r}"
             for x in m.get("connectors", []) + m.get("agents", []) if x.get("id") in taken]
    old = have.get(m.get("id"), {}).get("version")
    if old and not errs and _ver(m["version"]) < _ver(old):
        errs.append(f"version {m['version']} is older than the installed {old}")
    return {"id": m.get("id"), "name": m.get("name"), "version": m.get("version"), "author": m.get("author"),
            "category": m.get("category"), "description": m.get("description"),
            "agents": m.get("agents", []), "connectors": m.get("connectors", []),
            "permissions": m.get("permissions", {}), "requires": m.get("requires", []),
            "sample_note": (m.get("sample") or {}).get("note", ""), "installed_version": old,
            "errors": errs, "folder": mf.parent.as_posix()}


def inspect(src: Path, name: str | None = None) -> dict:
    """Unpack a package zip (or copy a folder) into a staging area and say what it contains and may
    do. Nothing is installed or run: the person reads this first, then installs."""
    src = Path(src)
    token = secrets.token_hex(8)
    stage = _staging() / token
    unpacked = stage / "x"
    digest = None
    if src.is_dir():
        shutil.copytree(src, unpacked, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", ".git"))
    else:
        _check_zip(src)
        digest = sha256(src)
        try:
            extract_zip(src, unpacked)
        except ValueError as e:
            shutil.rmtree(stage, ignore_errors=True)
            raise PackageError(str(e)) from None
    found = _manifests(unpacked)
    if not found:
        shutil.rmtree(stage, ignore_errors=True)
        raise PackageError("There's no package.json in it, so it isn't a TeckGrow agent package.")
    have = installed()
    pkgs = []
    for mf in found:
        try:
            m = json.loads(mf.read_text(encoding="utf-8"))
        except (ValueError, UnicodeDecodeError) as e:
            pkgs.append({"id": None, "name": mf.parent.name, "errors": [f"package.json can't be read: {e}"],
                         "folder": mf.parent.as_posix()})
            continue
        pkgs.append(_summary(m, mf, have))
    preview = {"token": token, "file": name or src.name, "sha256": digest, "packages": pkgs}
    (stage / "preview.json").write_text(json.dumps(preview), encoding="utf-8")
    return preview


def discard(token: str) -> None:
    if TOKEN_RE.match(token or ""):
        shutil.rmtree(_staging() / token, ignore_errors=True)


def install_staged(token: str, ids: list[str], report=lambda m, f=None: None,
                   skip_requirements: bool = False) -> list[dict]:
    if not TOKEN_RE.match(token or ""):
        raise PackageError("Upload the package again.")
    stage = _staging() / token
    pf = stage / "preview.json"
    if not pf.exists():
        raise PackageError("That upload has expired. Upload the package again.")
    preview = json.loads(pf.read_text(encoding="utf-8"))
    done = []
    try:
        for pid in ids:
            p = next((x for x in preview["packages"] if x["id"] == pid), None)
            if not p:
                raise PackageError(f"{pid} isn't in that upload")
            folder = Path(p["folder"])
            m = json.loads((folder / "package.json").read_text(encoding="utf-8"))
            errs = _summary(m, folder / "package.json", installed())["errors"]      # again, at install time
            if errs:
                raise PackageError(f"{m.get('name', pid)} can't be installed: " + "; ".join(errs))
            if not skip_requirements and m.get("requires"):
                report(f"Installing what {m['name']} needs ({', '.join(m['requires'])})…", None)
                _pip_install(m["requires"])
            dest = paths.PACKAGES / pid
            if dest.exists():
                shutil.rmtree(dest)
            shutil.copytree(folder, dest, ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
            (dest / ".install.json").write_text(json.dumps({
                "installed_at": datetime.now().isoformat(timespec="seconds"), "file": preview["file"],
                "sha256": preview["sha256"], "replaced": p.get("installed_version")}), encoding="utf-8")
            _unload(pid)
            audit.log("package_installed", package=pid, version=m["version"], file=preview["file"],
                      sha256=preview["sha256"], replaced=p.get("installed_version"))
            report(f"{m['name']} {m['version']} installed.", 1.0)
            done.append(m)
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return done


def install_from(src: Path, report=lambda m, f=None: None, ids: list[str] | None = None,
                 skip_requirements: bool = False) -> list[dict]:
    """Inspect and install in one go (the command line, after its own prompt, and tests)."""
    preview = inspect(src)
    ids = ids or [p["id"] for p in preview["packages"]]
    return install_staged(preview["token"], ids, report, skip_requirements=skip_requirements)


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
    audit.log("package_removed", package=package_id, version=m.get("version"), deleted_data=delete_data)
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
