"""The setup and question page, served on 127.0.0.1 only.

Opening the page needs a one-time token in the URL, which the server swaps for a
same-site cookie. Every API call must carry that cookie and a Host header naming this
machine, so other websites open in your browser can't reach the tool.
"""
from __future__ import annotations

import json
import mimetypes
import os
import secrets
import sys
import threading
import traceback
import uuid
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import __version__, agents, hardware, paths, pipeline, plan, runtime, selftest, slm
from ..artifacts import MODELS, RUNTIMES

STATIC = Path(__file__).resolve().parent / "static"
TOKEN = secrets.token_urlsafe(24)
JOBS: dict[str, dict] = {}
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


def do_agent_install(agent_id, report):
    return agents.install(agent_id, report)


def do_ingest(agent_id, options, report):
    report("Reading your files and sorting transactions with the small model…")
    return agents.load(agent_id).ingest(options)


def do_ask(agent_id, question, report):
    report("The small model is reading your question…")
    return pipeline.answer(agents.load(agent_id), question)


def do_send(agent_id, pending_id, report):
    report("Sending the masked request…")
    return pipeline.send(agents.load(agent_id), pending_id)


def state() -> dict:
    cfg = paths.load()
    p = cfg.get("plan")
    inst = {}
    try:
        cat = agents.catalogue().get("agents", [])
    except Exception as e:
        cat, inst["catalogue_error"] = [], str(e)
    have = agents.installed()
    for a in cat:
        a.pop("_base", None)
        a["installed"] = a["id"] in have
        a["installed_version"] = have.get(a["id"], {}).get("version")
    out = {
        "version": __version__, "home": str(paths.HOME), "hardware": cfg.get("hardware"), "plan": p,
        "options": plan.options(cfg["hardware"]) if cfg.get("hardware") else [],
        "models": {k: {"name": v["name"], "min_ram_gb": v["min_ram_gb"], "tested": v.get("tested")}
                   for k, v in MODELS.items()},
        "runtime_installed": bool(p and runtime.find_exe(p["runtime"])),
        "model_installed": bool(p and (p["runtime"] == "flm" or runtime.model_path(p["model"]).exists())),
        "running": bool(p) and runtime.is_running(cfg),
        "selftest": selftest.last(),
        "catalogue": cat,
        "installed": {k: {**v, "inbox": str(paths.agent_data(k) / "inbox"),
                          "has_data": (paths.agent_data(k) / "vault" / "store.enc").exists()} for k, v in have.items()},
        "large_model": cfg["large_model"],
        **inst,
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

    def do_POST(self):
        if not self._authed():
            return self._json({"error": "not authorised"}, 403)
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
                return self._json({"job": job(do_agent_install, aid)})
            if p == "/api/agents/remove":
                agents.remove(aid, delete_data=bool(body.get("delete_data")))
                return self._json({"removed": aid})
            if p == "/api/agents/sample":
                a = agents.load(aid)
                return self._json({"files": a.sample_data(a.ctx.inbox)})
            if p == "/api/agents/open-inbox":
                a = agents.load(aid)
                if sys.platform == "win32":
                    os.startfile(a.ctx.inbox)          # opens File Explorer on the agent's inbox
                return self._json({"inbox": str(a.ctx.inbox)})
            if p == "/api/agents/ingest":
                return self._json({"job": job(do_ingest, aid, body.get("options") or {})})
            if p == "/api/agents/audit":
                return self._json({"audit": agents.load(aid).ctx.store.audit_tail(30)})
            if p == "/api/ask":
                q = (body.get("question") or "").strip()[:1000]
                if not q:
                    return self._json({"error": "Type a question."}, 400)
                return self._json({"job": job(do_ask, aid, q)})
            if p == "/api/send":
                return self._json({"job": job(do_send, aid, body.get("pending_id", ""), exclusive=False)})
            if p == "/api/settings":
                lm = paths.load()["large_model"]
                if "large_model_enabled" in body:
                    lm["enabled"] = bool(body["large_model_enabled"])
                paths.update(large_model=lm)
                return self._json({"large_model": lm})
        except (agents.AgentError, FileNotFoundError, RuntimeError, ValueError) as e:
            return self._json({"error": str(e)}, 400)
        return self._json({"error": "not found"}, 404)


def serve(port: int = 0, open_browser: bool = True) -> None:
    paths.ensure()
    httpd = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{httpd.server_port}/?t={TOKEN}"
    print(f"TeckGrow Local Agents is running at:\n  {url}\nKeep this window open. Press Ctrl+C to stop.")
    if open_browser:
        webbrowser.open(url)
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\nStopped.")
