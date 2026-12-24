"""Install the chosen runtime and model, and start or stop the local model server.

The server only ever listens on 127.0.0.1. llama-server also requires an API key, so a
web page open in your browser can't use your model behind your back.
"""
from __future__ import annotations

import secrets
import subprocess
import sys
import time
from pathlib import Path
from typing import Callable

import httpx

from . import paths
from .artifacts import MODELS, RUNTIMES
from .download import extract_zip, fetch

Report = Callable[[str, float | None], None]   # (message, fraction done or None)


def _noop(msg: str, frac: float | None = None) -> None:
    pass


def runtime_dir(runtime: str) -> Path:
    return paths.RUNTIMES / runtime


def find_exe(runtime: str) -> Path | None:
    exe = RUNTIMES[runtime]["exe"]
    return next(runtime_dir(runtime).rglob(exe), None)


def model_path(model: str) -> Path:
    return paths.MODELS / MODELS[model]["gguf"]["file"]


def _progress(report: Report, label: str):
    def cb(done: int, total: int) -> None:
        if total:
            report(f"{label}: {done / 2**20:,.0f} of {total / 2**20:,.0f} MB", done / total)
    return cb


def install(plan: dict, report: Report = _noop) -> dict:
    """Download and verify the runtime and model for `plan` (a Plan.to_dict())."""
    paths.ensure()
    rt = RUNTIMES[plan["runtime"]]
    if not find_exe(plan["runtime"]):
        z = paths.RUNTIMES / f"{plan['runtime']}.zip"
        fetch(rt["url"], z, rt["sha256"], _progress(report, f"Downloading {rt['name']}"), rt["size"])
        report(f"Unpacking {rt['name']}", None)
        extract_zip(z, runtime_dir(plan["runtime"]))
        z.unlink(missing_ok=True)
    report(f"{rt['name']} is ready (checksum verified).", 1.0)

    m = MODELS[plan["model"]]
    if plan["runtime"] == "flm":
        flm = find_exe("flm")
        report(f"FastFlowLM is checking the NPU and downloading {m['flm']}…", None)
        v = subprocess.run([str(flm), "validate"], capture_output=True, text=True, timeout=120)
        if v.returncode != 0:
            raise RuntimeError("FastFlowLM couldn't use this NPU:\n" + (v.stdout + v.stderr)[-800:])
        p = subprocess.run([str(flm), "pull", m["flm"]], capture_output=True, text=True, timeout=7200)
        if p.returncode != 0:
            raise RuntimeError("FastFlowLM couldn't download the model:\n" + (p.stdout + p.stderr)[-800:])
        report(f"{m['name']} for the NPU is ready (verified by FastFlowLM).", 1.0)
    else:
        g = m["gguf"]
        fetch(g["url"], model_path(plan["model"]), g["sha256"], _progress(report, f"Downloading {m['name']}"),
              g["size"])
        report(f"{m['name']} is ready (checksum verified).", 1.0)
    cfg = paths.load()
    if not cfg.get("api_key"):
        paths.update(api_key=secrets.token_urlsafe(24))
    return {"runtime": plan["runtime"], "model": plan["model"]}


def endpoint(cfg: dict | None = None) -> dict:
    """How to reach the running model: url, model name to send, headers."""
    cfg = cfg or paths.load()
    plan = cfg.get("plan") or {}
    if plan.get("runtime") == "flm":
        return {"backend": "flm", "url": f"http://127.0.0.1:{cfg['flm_port']}",
                "model": MODELS[plan["model"]]["flm"], "headers": {}}
    return {"backend": "llamacpp", "url": f"http://127.0.0.1:{cfg['llamacpp_port']}", "model": plan.get("model"),
            "headers": {"Authorization": f"Bearer {cfg.get('api_key')}"} if cfg.get("api_key") else {}}


def is_running(cfg: dict | None = None) -> bool:
    ep = endpoint(cfg)
    try:
        path = "/v1/models"
        # Windows waits ~2 s before reporting a refused local port, so give up on connecting sooner
        return httpx.get(ep["url"] + path, headers=ep["headers"],
                         timeout=httpx.Timeout(3, connect=0.5)).status_code == 200
    except httpx.HTTPError:
        return False


def _port_taken(port: int) -> bool:
    """Something already listens there: another copy of this tool, or another program."""
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", port)) == 0


def _free_port() -> int:
    import socket
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start(wait: float = 180) -> dict:
    cfg = paths.load()
    plan = cfg.get("plan")
    if not plan:
        raise RuntimeError("No plan yet. Run the machine check first.")
    if is_running(cfg):
        return {"running": True, "already": True}
    # Windows lets a second server start on a port that's in use, and our requests would then reach
    # the other one. Move to a free port instead (and remember it).
    key = "flm_port" if plan["runtime"] == "flm" else "llamacpp_port"
    if _port_taken(cfg[key]):
        cfg = paths.update(**{key: _free_port()})
        from . import slm
        slm.reset_endpoint()
    exe = find_exe(plan["runtime"])
    if not exe:
        raise RuntimeError("The runtime isn't installed yet.")
    if plan["runtime"] == "flm":
        cmd = [str(exe), "serve", MODELS[plan["model"]]["flm"], "--host", "127.0.0.1", "--port", str(cfg["flm_port"])]
    else:
        layers = "0" if plan["processor"] == "cpu" else "99"
        cmd = [str(exe), "-m", str(model_path(plan["model"])), "--host", "127.0.0.1",
               "--port", str(cfg["llamacpp_port"]), "-ngl", layers, "-c", "8192", "--no-webui", "--jinja",
               "--api-key", cfg["api_key"]]
    log = (paths.HOME / "server.log").open("ab")
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            cwd=str(exe.parent), creationflags=flags)
    paths.update(server_pid=proc.pid)
    t0 = time.time()
    while time.time() - t0 < wait:
        if proc.poll() is not None:
            raise RuntimeError(f"The model server stopped (exit code {proc.returncode}). See {paths.HOME / 'server.log'}")
        if is_running():
            return {"running": True, "pid": proc.pid, "seconds": round(time.time() - t0, 1)}
        time.sleep(1)
    raise RuntimeError("The model server didn't become ready in time.")


def stop() -> bool:
    """Stop only the server this tool started, by its process id."""
    cfg = paths.load()
    pid = cfg.get("server_pid")
    if not pid:
        return False
    if sys.platform == "win32":
        r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, text=True)
        ok = r.returncode == 0
    else:
        import os
        import signal
        try:
            os.kill(pid, signal.SIGTERM)
            ok = True
        except ProcessLookupError:
            ok = False
    paths.update(server_pid=None)
    return ok
