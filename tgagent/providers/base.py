"""What every large-model provider does: take the masked text, return text.

A provider never sees your files, records or the vault that maps tokens back to names. It
gets one string that the tool built, masked, leak-checked and showed you before you approved
it. Providers that are agents in their own right (Claude Code, Codex) can normally read
files and run commands; they are started with every tool turned off, in an empty temporary
folder, and watched: if one tries to use a tool anyway, it is stopped and its answer discarded.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

TIMEOUT = 300


class ToolAttempt(Exception):
    """The provider reached for a tool (files, shell, web, MCP). Nothing it says is used."""


class Provider:
    id = ""
    name = ""
    uses = ""                 # how it is paid for, in plain words
    kind = "api"              # "api" or "cli"
    default_model = ""

    def available(self) -> tuple[bool, str]:
        raise NotImplementedError

    def prompt(self, system: str, user: str) -> str:
        """The exact text a CLI provider receives on stdin (API providers send system and user apart)."""
        return f"{system}\n\n{user}"

    def ask(self, system: str, user: str, model: str = "", report=lambda m, f=None: None) -> dict:
        """-> {"text": ..., "usage": {...}} or {"error": ...}"""
        raise NotImplementedError


def find_exe(name: str, extra: list[Path] = ()) -> str | None:
    found = shutil.which(name)
    if found:
        return found
    for p in extra:
        if p.is_file():
            return str(p)
    return None


def _kill(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if sys.platform == "win32":          # a .cmd shim starts node: end the whole tree
        subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
    else:
        proc.kill()


def run_cli(cmd: list[str], stdin_text: str, on_event, env: dict | None = None, timeout: float = TIMEOUT,
            cwd: Path | None = None) -> str:
    """Run a CLI that prints one JSON event per line. on_event(evt) may raise ToolAttempt, which stops
    the process at once. Runs in an empty temporary folder unless cwd is given. Returns stderr's tail."""
    own = cwd is None
    cwd = Path(tempfile.mkdtemp(prefix="tg-llm-")) if own else cwd
    flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
    proc = subprocess.Popen(cmd, cwd=str(cwd), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8", errors="replace",
                            env=env, creationflags=flags)
    timer = threading.Timer(timeout, _kill, args=(proc,))
    timer.start()
    err: list[str] = []
    reader = threading.Thread(target=lambda: err.extend(proc.stderr), daemon=True)
    reader.start()
    try:
        try:
            proc.stdin.write(stdin_text)
            proc.stdin.close()
        except OSError:
            pass
        for line in proc.stdout:
            line = line.strip()
            if not line.startswith("{"):
                continue
            try:
                evt = json.loads(line)
            except ValueError:
                continue
            on_event(evt)
        proc.wait()
    except ToolAttempt:
        _kill(proc)
        raise
    finally:
        timer.cancel()
        _kill(proc)
        if own:
            shutil.rmtree(cwd, ignore_errors=True)
    if proc.returncode and not err:
        err.append(f"exit code {proc.returncode}")
    return "".join(err)[-800:]


def child_env(drop: tuple[str, ...] = ()) -> dict:
    env = dict(os.environ)
    for k in drop:
        env.pop(k, None)
    return env
