"""Your sources, and the consent behind each one.

A connection is one source you've added: a connector plus where it reads from (a folder you
chose, or an MCP server). Like an Account Aggregator consent, each states:

    sees      the record types it brings in, from that one place
    can_do    "read" - nothing in this version can act on your behalf
    purpose   why it is being read
    expires   until when; after that, agents can't use its records and it won't refresh
    revoke    any time: the connection, its records and any stored sign-in are deleted

Every consent, refresh and revocation goes into the audit log.
"""
from __future__ import annotations

import json
import secrets
import shutil
import time
from datetime import date, datetime, timedelta
from pathlib import Path

from . import audit, mcp_link, packages, paths, records

EXPIRY_DAYS = (30, 90, 365)
MAX_FILES = 500


class ConnectionError_(Exception):
    pass


# ---- the registry ------------------------------------------------------------------------
def all_connections() -> list[dict]:
    if not paths.CONNECTIONS.exists():
        return []
    return json.loads(paths.CONNECTIONS.read_text(encoding="utf-8")).get("connections", [])


def _save_all(conns: list[dict]) -> None:
    paths.ensure()
    tmp = paths.CONNECTIONS.with_suffix(".tmp")
    tmp.write_text(json.dumps({"connections": conns}, indent=2), encoding="utf-8")
    tmp.replace(paths.CONNECTIONS)


def get(conn_id: str) -> dict:
    c = next((c for c in all_connections() if c["id"] == conn_id), None)
    if not c:
        raise ConnectionError_(f"no source {conn_id}")
    return c


def _update(conn_id: str, **changes) -> dict:
    conns = all_connections()
    for c in conns:
        if c["id"] == conn_id:
            c.update(changes)
            _save_all(conns)
            return c
    raise ConnectionError_(f"no source {conn_id}")


def consent_live(c: dict, today: date | None = None) -> bool:
    return (today or date.today()).isoformat() <= c["consent"]["expires"]


def live() -> list[dict]:
    """Connections whose consent is still in force."""
    return [c for c in all_connections() if consent_live(c)]


def describe(meta: dict, config: dict) -> str:
    if meta["kind"] == "folder":
        return f"files matching {config.get('pattern', '*')} in {config['path']} (not its subfolders)"
    return f"the MCP server at {meta['mcp']['url']}"


def consent_text(meta: dict, config: dict) -> dict:
    """What the consent screen shows, generated from the manifest, so it can't say less than the code does."""
    out = {"sees": meta["provides"], "where": describe(meta, config), "can_do": "Read only",
           "network": "None" if meta["kind"] == "folder" else ", ".join(meta["mcp"]["hosts"]),
           "purpose": meta.get("purpose", f"Let your agents answer questions using your {meta['name'].lower()}.")}
    if meta["kind"] == "mcp":
        def arg(k, v):
            return f"{k}: any" if v == "*" else f"{k}: " + " | ".join(map(str, v))
        out["tools"] = [f"{t}(" + ", ".join(arg(k, v) for k, v in a.items()) + ")"
                        for t, a in meta["mcp"]["allow"].items()]
        out["never"] = meta["mcp"].get("never", "Anything not listed above, such as placing or changing orders")
    return out


def add(connector_id: str, config: dict, label: str = "", expires_days: int = 90, purpose: str = "") -> dict:
    meta = packages.connectors().get(connector_id)
    if not meta:
        raise ConnectionError_(f"connector {connector_id} isn't installed")
    if expires_days not in EXPIRY_DAYS:
        raise ConnectionError_(f"consent can last {', '.join(map(str, EXPIRY_DAYS))} days")
    config = dict(config or {})
    if meta["kind"] == "folder":
        folder = Path(config.get("path") or "").expanduser()
        if not folder.is_absolute() or not folder.is_dir():
            raise ConnectionError_("Choose an existing folder (a full path, such as D:\\Statements).")
        config = {"path": str(folder.resolve()),
                  "pattern": (config.get("pattern") or meta.get("folder", {}).get("pattern") or "*").strip()}
        if any(x in config["pattern"] for x in ("/", "\\", "..")):
            raise ConnectionError_("The file pattern can't contain a folder, such as *.csv or statement*.pdf.")
    else:
        config = {"url": meta["mcp"]["url"]}           # fixed by the manifest; not editable
    today = date.today()
    text = consent_text(meta, config)
    conn = {
        "id": "c-" + secrets.token_hex(4), "connector": connector_id, "package": meta["package"],
        "label": (label or meta["name"]).strip()[:60], "kind": meta["kind"], "config": config,
        "consent": {**text, "purpose": purpose or text["purpose"], "granted": today.isoformat(),
                    "expires": (today + timedelta(days=expires_days)).isoformat()},
        "status": {"result": "never", "message": "Not read yet."},
    }
    _save_all(all_connections() + [conn])
    audit.log("consent_granted", connection=conn["id"], label=conn["label"], connector=connector_id,
              sees=meta["provides"], where=text["where"], expires=conn["consent"]["expires"])
    return conn


def renew(conn_id: str, expires_days: int = 90) -> dict:
    if expires_days not in EXPIRY_DAYS:
        raise ConnectionError_(f"consent can last {', '.join(map(str, EXPIRY_DAYS))} days")
    c = get(conn_id)
    consent = {**c["consent"], "granted": date.today().isoformat(),
               "expires": (date.today() + timedelta(days=expires_days)).isoformat()}
    audit.log("consent_renewed", connection=conn_id, expires=consent["expires"])
    return _update(conn_id, consent=consent)


def revoke(conn_id: str, reason: str = "you revoked it") -> None:
    c = get(conn_id)
    had = records.delete(conn_id)
    meta = packages.connectors().get(c["connector"])
    if c["kind"] == "mcp" and meta and not any(x["connector"] == c["connector"] for x in all_connections()
                                               if x["id"] != conn_id):
        mcp_link.forget_login(meta)
    _save_all([x for x in all_connections() if x["id"] != conn_id])
    audit.log("consent_revoked", connection=conn_id, label=c["label"], records_deleted=had, reason=reason)


# ---- reading -----------------------------------------------------------------------------
def read_folder(module, folder: Path, pattern: str, options: dict) -> tuple[dict, list[dict]]:
    """Run a folder connector over the matching files. Returns (records, per-file report)."""
    out: dict[str, list] = {}
    report = []
    files = sorted(p for p in folder.glob(pattern) if p.is_file())[:MAX_FILES]
    for path in files:
        try:
            mine = module.detect(path)
        except Exception:
            mine = False
        if not mine:
            report.append({"file": path.name, "status": "ignored", "detail": "not this source's format"})
            continue
        try:
            got = module.parse(path, options)
        except Exception as e:
            report.append({"file": path.name, "status": "failed", "detail": str(e)[:300]})
            continue
        for k, v in got.items():
            out.setdefault(k, []).extend(v if isinstance(v, list) else [v])
        report.append({"file": path.name, "status": "ok",
                       "detail": ", ".join(f"{len(v)} {k}" for k, v in got.items() if k != "identifiers")})
    return out, report


def _health(report: list[dict], recs: dict) -> tuple[str, str]:
    ok = [r for r in report if r["status"] == "ok"]
    failed = [r for r in report if r["status"] == "failed"]
    n = sum(len(v) for k, v in recs.items() if k != "identifiers")
    if failed and not ok:
        return "broken", f"{len(failed)} file(s) look like this source but couldn't be read: {failed[0]['detail']}"
    if not ok:
        return "warning", "No files in this source's format were found."
    if failed:
        return "warning", f"{len(ok)} file(s) read; {len(failed)} couldn't be read."
    if n == 0:
        return "warning", "The files were read but held no records."
    return "ok", f"{len(ok)} file(s) read."


def refresh(conn_id: str, options: dict | None = None, report=lambda m, f=None: None,
            mcp_server=None) -> dict:
    """Fetch a source again, replace its records, and let the agents that need them prepare."""
    c = get(conn_id)
    if not consent_live(c):
        from .authority import expired_consent
        raise ConnectionError_(expired_consent(c["label"], c["consent"]["expires"]))
    meta, module = packages.connector_module(c["connector"])
    t0 = time.perf_counter()
    files, calls = [], []
    try:
        if c["kind"] == "folder":
            report(f"Reading {c['label']}…", None)
            folder = Path(c["config"]["path"])
            if not folder.is_dir():
                raise ConnectionError_(f"The folder {folder} no longer exists.")
            recs, files = read_folder(module, folder, c["config"]["pattern"], options or {})
            result, message = _health(files, recs)
        else:
            report(f"Connecting to {c['label']}…", None)
            recs, calls = mcp_link.fetch(meta, module, c, report, server=mcp_server)
            n = sum(len(v) for k, v in recs.items() if k != "identifiers")
            result, message = ("ok", f"{n} records fetched.") if n else ("warning", "The server returned no records.")
    except (mcp_link.NotAllowed, mcp_link.MCPFailure, ConnectionError_) as e:
        result, message, recs = "broken", str(e), None
    except Exception as e:                      # keep the old records; say what went wrong
        result, message, recs = "broken", f"{type(e).__name__}: {e}"[:300], None
    keep = [t for t in meta["provides"]]
    if recs is not None:
        undeclared = sorted(set(recs) - set(keep))
        recs = {k: v for k, v in recs.items() if k in keep}     # a connector can't add types it didn't declare
        records.save(c, recs)
        if undeclared:
            message += f" Ignored undeclared record types: {', '.join(undeclared)}."
    status = {"result": result, "message": message, "at": datetime.now().isoformat(timespec="seconds"),
              "counts": records.counts(conn_id), "files": files, "calls": calls}
    _update(conn_id, status=status)
    audit.log("refresh", connection=conn_id, label=c["label"], result=result, counts=status["counts"],
              seconds=round(time.perf_counter() - t0, 1))
    prepared = prepare_agents(set(meta["provides"]), report) if recs is not None else {}
    return {**status, "prepared": prepared}


def prepare_agents(types: set[str], report=lambda m, f=None: None) -> dict:
    """Let every agent that needs one of these record types derive what it needs (e.g. sort
    transactions with the small model). Agents that fail don't stop the others."""
    out = {}
    conns = live()
    for aid, meta in packages.agents_meta().items():
        if not types & set(meta["needs"]):
            continue
        try:
            agent = packages.load_agent(aid)
            data = records.load(agent.needs, conns)
            report(f"{agent.name} is preparing…", None)
            out[aid] = agent.prepare(data, report) or {}
        except Exception as e:
            out[aid] = {"error": f"{type(e).__name__}: {e}"[:200]}
    return out


# ---- sample data -------------------------------------------------------------------------
def add_samples(package_id: str, report=lambda m, f=None: None) -> list[dict]:
    """Copy a package's made-up sample files to their own folders and add a source for each."""
    out = []
    metas = packages.connectors()
    for cid, src in packages.sample_folders(package_id).items():
        dest = paths.SAMPLES / package_id / src.name
        if dest.exists():
            shutil.rmtree(dest)
        shutil.copytree(src, dest)
        for old in [c for c in all_connections() if c["connector"] == cid and c["config"].get("path") == str(dest)]:
            revoke(old["id"], reason="replaced by fresh sample data")
        conn = add(cid, {"path": str(dest)}, label=f"Sample: {metas[cid]['name']}", expires_days=30,
                   purpose="Try the tool with made-up data.")
        out.append(refresh(conn["id"], packages.sample_options(package_id).get(cid), report))
    return out


def sample_records(package_id: str, options: dict | None = None) -> dict:
    """A package's sample records, read straight from its sample folders without saving.
    Used by self-tests, which must never touch the person's own data."""
    data: dict[str, list] = {}
    fake = {"id": "selftest", "label": "Sample"}
    for cid, folder in packages.sample_folders(package_id).items():
        meta, module = packages.connector_module(cid)
        opts = (options or packages.sample_options(package_id)).get(cid, {})
        recs, _ = read_folder(module, folder, meta.get("folder", {}).get("pattern", "*"), opts)
        for k, v in records.stamp(fake, recs).items():
            data.setdefault(k, []).extend(v)
    return data
