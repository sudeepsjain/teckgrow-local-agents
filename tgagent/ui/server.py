"""TeckGrow Private AI in your browser, served on 127.0.0.1 only: setup, then the chat, your agents
and your routines. A scheduler thread runs routines while this server is up.

Opening the page needs a one-time token in the URL, which the server swaps for a
same-site cookie. Every API call must carry that cookie and a Host header naming this
machine, so other websites open in your browser can't reach the tool.
"""
from __future__ import annotations

import json
import mimetypes
import os
import secrets
import subprocess
import sys
import threading
import time
import traceback
import uuid
import webbrowser
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, unquote, urlparse

from .. import (__version__, audit, chat, connections, corrections, hardware, llm, mcp_link, packages, paths,
               pipeline, plan, providers, routines, runtime, selftest, slm, snapshot)
from ..artifacts import MODELS, RUNTIMES

STATIC = Path(__file__).resolve().parent / "static"
TOKEN = secrets.token_urlsafe(24)
JOBS: dict[str, dict] = {}
AGENTS_PAGE = "https://github.com/sudeepsjain/teckgrow-agents"   # where packages are published
LOCK = threading.Lock()          # one model-heavy job at a time


def job(fn, *args, exclusive: bool = True) -> str:
    jid = uuid.uuid4().hex[:10]
    JOBS[jid] = {"status": "running", "message": "Starting…", "fraction": None}

    def report(msg, frac=None):
        JOBS[jid].update(message=msg, fraction=frac)

    def run():
        try:
            if exclusive:
                if not LOCK.acquire(timeout=0.1):
                    report("Waiting for the previous task to finish…")
                    LOCK.acquire()
            try:
                JOBS[jid].update(status="done", result=fn(*args, report=report))
            finally:
                if exclusive:
                    LOCK.release()
        except Exception as e:                       # shown to the user, logged in full locally
            (paths.HOME / "ui-errors.log").open("a", encoding="utf-8").write(traceback.format_exc() + "\n")
            JOBS[jid].update(status="error", error=f"{e}")

    threading.Thread(target=run, daemon=True).start()
    return jid


# ---- actions ---------------------------------------------------------------------------
def do_check(report):
    report("Looking at your processor, graphics, NPU and memory…")
    hw = hardware.detect()
    paths.update(hardware=hw)
    return hw


def do_install(report):
    p = paths.load()["plan"]
    return runtime.install(p, report)


def do_start(report):
    report("Starting the model server (the first start can take a minute)…")
    slm.reset_endpoint()
    return runtime.start()


def do_selftest(report):
    return selftest.run(report)


def do_package_install(token, ids, report):
    return packages.install_staged(token, ids, report)


def do_samples(pid, report):
    report("Adding the made-up sample sources and reading them…")
    return connections.add_samples(pid, report)


def do_refresh(conn_id, options, report):
    return connections.refresh(conn_id, options, report)


def do_ask(question, agent_id, report):
    report("Answering on this PC…")
    res = pipeline.answer(question, agent_id=agent_id or None)
    extra = {}
    lm = paths.load()["large_model"]
    if res.get("status") == "ready_to_send" and lm["enabled"]:
        # sending is turned on in Setup: masked, leak-checked and saved, so it goes straight on
        report(f"Sending to {providers.get(lm['provider']).name}…")
        extra["sent"] = pipeline.send(res["pending_id"], report)
    return chat.add("ask", question, res, agent_choice=agent_id, **extra)


def do_send(pending_id, report):
    report(f"Sending to {providers.get(paths.load()['large_model']['provider']).name}…")
    res = pipeline.send(pending_id, report)
    item = chat.find_pending(pending_id)
    if item and res.get("status") != "error":
        chat.update(item["id"], sent=res)
    return res


def do_provider_test(pid, model, report):
    return llm.test(pid, model, report)


def do_routine(rid, report):
    report("Running the routine…")
    return routines.run(rid)


def _ensure_model():
    cfg = paths.load()
    if not runtime.is_running(cfg):
        slm.reset_endpoint()
        runtime.start()


def setup_done(cfg: dict | None = None) -> bool:
    """Installed and self-tested on the setup in use. The chat opens after this."""
    cfg = cfg or paths.load()
    p, st = cfg.get("plan"), selftest.last()
    if not (p and runtime.find_exe(p["runtime"]) and (p["runtime"] == "flm" or runtime.model_path(p["model"]).exists())):
        return False
    return bool(st and st.get("plan") and st["plan"].get("processor") == p["processor"]
                and st["plan"].get("model") == p["model"] and st.get("verdict") != "fail")


SCHED = {"checked": None, "error": None}


def scheduler(stop: threading.Event, every: float = 30) -> None:
    """Runs due routines while the server is up. A missed run (the tool was closed) runs once, late."""
    while not stop.wait(every):
        try:
            SCHED["checked"] = datetime.now().isoformat(timespec="seconds")
            if not routines.due() or not setup_done():
                continue
            with LOCK:
                _ensure_model()
                routines.run_due()
            SCHED["error"] = None
        except Exception as e:
            SCHED["error"] = str(e)
            (paths.HOME / "ui-errors.log").open("a", encoding="utf-8").write(traceback.format_exc() + "\n")


def pick_folder() -> str:
    """The Windows folder picker, run in its own process so it can't block the server."""
    if sys.platform != "win32":
        return ""
    ps = ("Add-Type -AssemblyName System.Windows.Forms; $d = New-Object System.Windows.Forms.FolderBrowserDialog; "
          "$d.Description = 'Choose the folder this source reads'; $d.ShowNewFolderButton = $false; "
          "$f = New-Object System.Windows.Forms.Form -Property @{TopMost=$true}; "
          "if ($d.ShowDialog($f) -eq 'OK') { [Console]::Out.Write($d.SelectedPath) }")
    r = subprocess.run(["powershell", "-NoProfile", "-STA", "-Command", ps], capture_output=True, text=True,
                       timeout=600, creationflags=0x08000000)
    return r.stdout.strip()


def state() -> dict:
    cfg = paths.load()
    p = cfg.get("plan")
    have = packages.installed()
    ready = {a.ctx.agent_id for a in pipeline.ready_agents()} if have else set()
    conns = connections.all_connections()
    for c in conns:
        c["live"] = connections.consent_live(c)
    conn_meta = packages.connectors()
    st = selftest.last() or {}
    agents = []
    for aid, m in packages.agents_meta().items():
        a = packages.load_agent(aid)
        needs = set(m["needs"]) - {"identifiers"}
        feeds = [c["id"] for c in conns if needs & set((conn_meta.get(c["connector"]) or {}).get("provides", []))]
        agents.append({"id": aid, "name": m["name"], "package": m["package"], "needs": m["needs"],
                       "description": m["description"], "examples": a.examples, "ready": aid in ready,
                       "large_model": m["large_model"], "sources": feeds,
                       "connectors": [cid for cid, cm in conn_meta.items() if needs & set(cm["provides"])],
                       "selftested": aid in (st.get("agents") or {}),
                       "snapshot": snapshot.status(aid, pipeline.raw_records(a)) if aid in ready else None})
    pkgs = [{"id": pid, "name": m["name"], "version": m["version"], "author": m.get("author"),
             "description": m["description"], "agents": [a["id"] for a in m.get("agents", [])],
             "connectors": m.get("connectors", []), "permissions": m.get("permissions", {}),
             "has_sample": bool(m.get("sample")), "sample_note": (m.get("sample") or {}).get("note", ""),
             "installed": packages.install_info(pid)} for pid, m in have.items()]
    rts = routines.all_routines()
    for r in rts:
        r["schedule"] = routines.describe(r)
    out = {
        "version": __version__, "home": str(paths.HOME), "hardware": cfg.get("hardware"), "plan": p,
        "options": plan.options(cfg["hardware"]) if cfg.get("hardware") else [],
        "models": {k: {"name": v["name"], "min_ram_gb": v["min_ram_gb"], "tested": v.get("tested")}
                   for k, v in MODELS.items()},
        "runtime_installed": bool(p and runtime.find_exe(p["runtime"])),
        "model_installed": bool(p and (p["runtime"] == "flm" or runtime.model_path(p["model"]).exists())),
        "running": bool(p) and runtime.is_running(cfg),
        "selftest": selftest.last(),
        "setup_done": setup_done(cfg),
        "packages": pkgs,
        "connectors": conn_meta,
        "sources": conns,
        "agents": agents,
        "routines": rts,
        "scheduler": SCHED,
        "expiry_days": list(connections.EXPIRY_DAYS),
        "large_model": {**cfg["large_model"], "provider_name": providers.get(cfg["large_model"]["provider"]).name},
        "agents_page": AGENTS_PAGE,
    }
    if p:
        out["runtime_name"] = RUNTIMES[p["runtime"]]["name"]
    return out


# ---- HTTP ------------------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    server_version = "tgagent"

    def log_message(self, *a):
        pass

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").split(":")[0]
        return host in ("127.0.0.1", "localhost")

    def _authed(self) -> bool:
        cookies = dict(c.strip().split("=", 1) for c in (self.headers.get("Cookie") or "").split(";") if "=" in c)
        return self._host_ok() and secrets.compare_digest(cookies.get("tg", ""), TOKEN)

    def _send(self, code: int, body: bytes, ctype: str, extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Content-Security-Policy",
                         "default-src 'self'; style-src 'self'; script-src 'self'; img-src 'self' data:; "
                         "connect-src 'self'; frame-ancestors 'none'")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, default=str).encode("utf-8"), "application/json")

    def do_GET(self):
        u = urlparse(self.path)
        if not self._host_ok():
            return self._send(403, b"Forbidden", "text/plain")
        if u.path == "/":
            t = parse_qs(u.query).get("t", [""])[0]
            if t and secrets.compare_digest(t, TOKEN):
                return self._send(303, b"", "text/plain", {
                    "Location": "/app", "Set-Cookie": f"tg={TOKEN}; HttpOnly; SameSite=Strict; Path=/"})
            return self._send(403, b"Open the page from the link the tool printed.", "text/plain")
        if u.path == "/app":
            if not self._authed():
                return self._send(403, b"Open the page from the link the tool printed.", "text/plain")
            return self._send(200, (STATIC / "index.html").read_bytes(), "text/html; charset=utf-8")
        if u.path.startswith("/static/"):
            f = (STATIC / u.path[len("/static/"):]).resolve()
            if STATIC not in f.parents or not f.is_file():
                return self._send(404, b"Not found", "text/plain")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if ctype.startswith("text/") or ctype.endswith("javascript"):
                ctype += "; charset=utf-8"
            return self._send(200, f.read_bytes(), ctype)
        if not self._authed():
            return self._json({"error": "not authorised"}, 403)
        if u.path == "/api/state":
            return self._json(state())
        if u.path.startswith("/api/job/"):
            j = JOBS.get(u.path.rsplit("/", 1)[-1])
            return self._json(j or {"status": "error", "error": "unknown job"})
        return self._json({"error": "not found"}, 404)

    def _upload(self):
        """A package zip, sent as the raw request body. Unpacked into staging only; nothing runs."""
        n = int(self.headers.get("Content-Length") or 0)
        if not 0 < n <= packages.MAX_UPLOAD:
            return self._json({"error": f"Choose a .zip file under {packages.MAX_UPLOAD // 2**20} MB."}, 413)
        name = Path(unquote(self.headers.get("X-Filename") or "package.zip")).name[:120]
        tmp = paths.HOME / "staging" / f"upload-{uuid.uuid4().hex}.zip"
        tmp.parent.mkdir(parents=True, exist_ok=True)
        try:
            with tmp.open("wb") as f:
                left = n
                while left:
                    chunk = self.rfile.read(min(left, 1 << 20))
                    if not chunk:
                        break
                    f.write(chunk)
                    left -= len(chunk)
            return self._json(packages.inspect(tmp, name=name))
        except packages.PackageError as e:
            return self._json({"error": str(e)}, 400)
        finally:
            tmp.unlink(missing_ok=True)

    def do_POST(self):
        if not self._authed():
            return self._json({"error": "not authorised"}, 403)
        if urlparse(self.path).path == "/api/agents/upload":
            return self._upload()
        n = int(self.headers.get("Content-Length") or 0)
        if n > 1_000_000:
            return self._json({"error": "too large"}, 413)
        try:
            body = json.loads(self.rfile.read(n) or b"{}")
        except json.JSONDecodeError:
            return self._json({"error": "bad JSON"}, 400)
        p = urlparse(self.path).path
        aid = body.get("id", "")
        try:
            if p == "/api/check":
                return self._json({"job": job(do_check, exclusive=False)})
            if p == "/api/plan":
                cfg = paths.load()
                if not cfg.get("hardware"):
                    return self._json({"error": "Check the machine first."}, 400)
                pl = plan.recommend(cfg["hardware"], prefer=body.get("prefer", "speed"),
                                    processor=body.get("processor"), model=body.get("model")).to_dict()
                if body.get("save", True):
                    if cfg.get("plan") and cfg["plan"] != pl and runtime.is_running(cfg):
                        runtime.stop()
                    paths.update(plan=pl)
                    slm.reset_endpoint()
                return self._json(pl)
            if p == "/api/install":
                return self._json({"job": job(do_install)})
            if p == "/api/start":
                return self._json({"job": job(do_start)})
            if p == "/api/stop":
                return self._json({"stopped": runtime.stop()})
            if p == "/api/selftest":
                return self._json({"job": job(do_selftest)})
            if p == "/api/agents/install":
                ids = [str(x) for x in body.get("ids") or []]
                return self._json({"job": job(do_package_install, body.get("token", ""), ids, exclusive=False)})
            if p == "/api/agents/discard":
                packages.discard(body.get("token", ""))
                return self._json({"ok": True})
            if p == "/api/packages/remove":
                packages.remove(aid, delete_data=bool(body.get("delete_data")))
                return self._json({"removed": aid})
            if p == "/api/packages/sample":
                return self._json({"job": job(do_samples, aid)})
            if p == "/api/sources/consent":
                meta = packages.connectors().get(body.get("connector", ""))
                if not meta:
                    return self._json({"error": "Choose a connector."}, 400)
                cfg = body.get("config") or {}
                cfg.setdefault("pattern", meta.get("folder", {}).get("pattern", "*"))
                return self._json(connections.consent_text(meta, {**cfg, "path": cfg.get("path") or "(choose a folder)"}))
            if p == "/api/sources/add":
                c = connections.add(body.get("connector", ""), body.get("config") or {}, label=body.get("label", ""),
                                    expires_days=int(body.get("days") or 90))
                return self._json(c)
            if p == "/api/sources/refresh":
                opts = {k: str(v) for k, v in (body.get("options") or {}).items() if v}
                return self._json({"job": job(do_refresh, aid, opts)})
            if p == "/api/sources/renew":
                return self._json(connections.renew(aid, int(body.get("days") or 90)))
            if p == "/api/sources/revoke":
                connections.revoke(aid)
                return self._json({"revoked": aid})
            if p == "/api/sources/open":
                c = connections.get(aid)
                if c["kind"] == "folder" and sys.platform == "win32" and Path(c["config"]["path"]).is_dir():
                    os.startfile(c["config"]["path"])          # opens File Explorer on that folder
                return self._json({"ok": True})
            if p == "/api/snapshot":
                return self._json(pipeline.snapshot_view(aid))
            if p == "/api/snapshot/confirm":
                return self._json(pipeline.confirm_snapshot(aid))
            if p == "/api/correct":
                agent = packages.load_agent(aid)
                rid, rtype = body.get("record", ""), body.get("type", "")
                if "exclude" in body:
                    corrections.exclude(agent, rtype, rid, bool(body["exclude"]))
                else:
                    corrections.set_field(agent, rtype, rid, body.get("field", ""), body.get("value"))
                return self._json({"ok": True})
            if p == "/api/correct/undo":
                corrections.undo(body.get("record", ""))
                return self._json({"ok": True})
            if p == "/api/pick-folder":
                return self._json({"path": pick_folder()})
            if p == "/api/audit":
                return self._json({"audit": audit.tail(int(body.get("n") or 40))})
            if p == "/api/ask":
                q = (body.get("question") or "").strip()[:1000]
                if not q:
                    return self._json({"error": "Type a question."}, 400)
                return self._json({"job": job(do_ask, q, body.get("agent") or "")})
            if p == "/api/send":
                return self._json({"job": job(do_send, body.get("pending_id", ""), exclusive=False)})
            if p == "/api/chat":
                return self._json({"items": chat.history()})
            if p == "/api/chat/clear":
                chat.clear()
                audit.log("chat_cleared")
                return self._json({"ok": True})
            if p == "/api/routines/add":
                return self._json(routines.add(body.get("name", ""), body.get("question", ""), body.get("agent", ""),
                                               body.get("every", "week"), body.get("at", "09:00"),
                                               body.get("weekday", 0), body.get("day", 1)))
            if p == "/api/routines/update":
                changes = {k: body[k] for k in ("enabled", "name", "question", "agent", "every", "at", "weekday", "day")
                           if k in body}
                return self._json(routines.update(aid, **changes))
            if p == "/api/routines/remove":
                routines.remove(aid)
                return self._json({"ok": True})
            if p == "/api/routines/run":
                return self._json({"job": job(do_routine, aid)})
            if p == "/api/settings":
                lm = paths.load()["large_model"]
                if "large_model_enabled" in body:
                    lm["enabled"] = bool(body["large_model_enabled"])
                if body.get("provider") in providers.REGISTRY:
                    lm["provider"] = body["provider"]
                if "model" in body:
                    lm["models"][lm["provider"]] = str(body["model"] or "").strip()[:80]
                paths.update(large_model=lm)
                audit.log("settings_changed", large_model=lm["enabled"], provider=lm["provider"])
                return self._json({"large_model": lm})
            if p == "/api/providers":
                return self._json({"providers": providers.listing(paths.load())})
            if p == "/api/providers/test":
                pid = body.get("id", "")
                if pid not in providers.REGISTRY:
                    return self._json({"error": "Choose a provider."}, 400)
                return self._json({"job": job(do_provider_test, pid, str(body.get("model") or ""), exclusive=False)})
        except (packages.PackageError, connections.ConnectionError_, mcp_link.NotAllowed, routines.RoutineError,
                FileNotFoundError, RuntimeError, ValueError) as e:
            return self._json({"error": str(e)}, 400)
        return self._json({"error": "not found"}, 404)


def serve(port: int = 0, open_browser: bool = True) -> None:
    paths.ensure()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{httpd.server_port}/?t={TOKEN}"
    print(f"TeckGrow Private AI is running at:\n  {url}\nKeep this window open. Press Ctrl+C to stop.")
    stop = threading.Event()
    threading.Thread(target=scheduler, args=(stop,), daemon=True).start()
    cfg = paths.load()
    if setup_done(cfg) and not runtime.is_running(cfg):
        print("Starting the model…")
        job(do_start)
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
    finally:
        stop.set()
